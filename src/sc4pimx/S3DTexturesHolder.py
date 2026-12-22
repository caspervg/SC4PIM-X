"""Per-GL-context cache of model textures and mesh buffers."""
import ctypes
import logging
import os
import time
import weakref
from concurrent.futures import ThreadPoolExecutor

import numpy as np
from OpenGL.GL import (
    GL_ARRAY_BUFFER, GL_CLAMP_TO_EDGE, GL_ELEMENT_ARRAY_BUFFER, GL_FALSE, GL_FLOAT, GL_LINEAR, GL_MIRRORED_REPEAT,
    GL_NEAREST, GL_REPEAT, GL_STATIC_DRAW, GL_TEXTURE0, GL_TEXTURE1, GL_TEXTURE_2D, glActiveTexture, glBindBuffer,
    glBindSampler, glBindTexture, glBindVertexArray, glBufferData, glDeleteBuffers, glDeleteTextures,
    glDeleteVertexArrays, glEnableVertexAttribArray, glGenBuffers, glGenVertexArrays, glVertexAttribPointer,
)
from PIL import Image

from . import FSHConverter
from .SC4DatTools import snapshot_entry_content
from .SC4Renderer import create_texture_2d

logger = logging.getLogger(__name__)

# Decode jobs read through their own file handle, so they can run in parallel; GL uploads stay on the UI thread.
_decode_executor = ThreadPoolExecutor(max_workers=min(8, os.cpu_count() or 1), thread_name_prefix="sc4-fsh-decode")


class _MeshGLBuffers:
    """VAOs of one mesh in one GL context, uploaded once per key."""

    def __init__(self):
        self._meshes = {}  # key -> (vao, vbo, ibo)
        self._buffer_ids, self._vao_ids = [], []

    def _make(self, target, data):
        name = int(glGenBuffers(1))
        glBindBuffer(target, name)
        glBufferData(target, len(data) if isinstance(data, (bytes, bytearray)) else data.nbytes, data, GL_STATIC_DRAW)
        glBindBuffer(target, 0)
        self._buffer_ids.append(name)
        return name

    def mesh_vao(self, key, positions, normals, uvs, indices):
        if key in self._meshes:
            return self._meshes[key][0]
        vertices = np.ascontiguousarray(np.column_stack((positions, normals, uvs)), dtype=np.float32)
        vao = int(glGenVertexArrays(1))
        self._vao_ids.append(vao)
        glBindVertexArray(vao)
        vbo = self._make(GL_ARRAY_BUFFER, vertices)
        ibo = self._make(GL_ELEMENT_ARRAY_BUFFER, indices)
        # _make unbinds, and the attribute pointers below capture the bound array buffer.
        glBindBuffer(GL_ARRAY_BUFFER, vbo)
        glBindBuffer(GL_ELEMENT_ARRAY_BUFFER, ibo)
        for location, (size, offset) in enumerate(((3, 0), (3, 12), (2, 24))):
            glEnableVertexAttribArray(location)
            glVertexAttribPointer(location, size, GL_FLOAT, GL_FALSE, 32, ctypes.c_void_p(offset))
        glBindVertexArray(0)
        glBindBuffer(GL_ARRAY_BUFFER, 0)
        self._meshes[key] = (vao, vbo, ibo)
        return vao

    def delete(self):
        for delete, names in ((glDeleteBuffers, self._buffer_ids), (glDeleteVertexArrays, self._vao_ids)):
            if names:
                try:
                    delete(len(names), names)
                except Exception:
                    pass
        self._buffer_ids, self._vao_ids = [], []
        self._meshes.clear()


def _decode_layers(content):
    """[(size, RGBA bytes)] of FSH bytes, or None."""
    if content is None:
        return None
    try:
        count, _alpha_flag, img, alpha, size = FSHConverter.decodeFSH(content)
        pixels = size[0] * size[1]
        if len(img) < pixels * 3 * count or len(alpha) < pixels * count:
            count = 1
        layers = []
        for index in range(count):
            image = Image.frombytes("RGB", size, img[pixels * 3 * index:pixels * 3 * (index + 1)])
            image.putalpha(Image.frombytes("L", size, alpha[pixels * index:pixels * (index + 1)]))
            layers.append((size, image.tobytes("raw", "RGBA")))
        return layers
    except Exception:
        return None


def _prepare_layers(day_entry, night_entry, night_mode):
    """Worker job: [(size, RGBA, nightlight RGBA or None)]; the shader composes the two."""
    day = _decode_layers(snapshot_entry_content(day_entry))
    night = _decode_layers(snapshot_entry_content(night_entry)) if night_mode else None
    if night and not day:
        return [(size, rgba, None) for size, rgba in night]
    return [(size, rgba, night[i][1] if night and i < len(night) and night[i][0] == size else None)
            for i, (size, rgba) in enumerate(day or [])]


class _Texture:
    """Source entries of one texture ID; gl, gl_bytes and future are per night mode (False, True)."""

    def __init__(self, day, night):
        self.day, self.night = day, night
        self.gl = {False: None, True: None}
        self.gl_bytes = {False: 0, True: 0}
        self.future = {False: None, True: None}
        self.generation = {False: 0, True: 0}
        self.last_used = 0

    def cancel(self):
        for future in self.future.values():
            if future is not None:
                future.cancel()


class S3DTexturesHolder:
    def __init__(self, glCanvas):
        self.textures = {}
        self.glCanvas = glCanvas
        self.night_mode = False
        self.current_night = False  # the last bound texture has a nightlight layer on unit 1
        self.mipmaps = True  # one-shot thumbnail renderers turn this off
        self.notify_on_decode = True
        self.max_texture_bytes = 256 * 1024 * 1024
        self._texture_bytes = 0
        self._use_serial = 0
        self._mesh_buffers = {}  # id(mesh) -> (weakref or None, _MeshGLBuffers)

    def get_mesh_buffers(self, mesh):
        # No SetCurrent: mid-frame it resets the split-pane viewport on macOS. Callers make the context current.
        entry = self._mesh_buffers.get(id(mesh))
        if entry is not None:
            ref, buffers = entry
            if ref is None or ref() is mesh:
                return buffers
            buffers.delete()  # the id was reused by another mesh
        buffers = _MeshGLBuffers()
        try:
            ref = weakref.ref(mesh)
        except TypeError:
            ref = None
        self._mesh_buffers[id(mesh)] = (ref, buffers)
        return buffers

    def drop_mesh_buffers(self, mesh):
        entry = self._mesh_buffers.pop(id(mesh), None)
        if entry is not None:
            self.glCanvas.SetCurrent()
            entry[1].delete()

    def SetNightMode(self, enabled):
        """True when the mode changed and the caller should repaint."""
        enabled = bool(enabled)
        if enabled == self.night_mode:
            return False
        self.night_mode = enabled
        self.glCanvas.SetCurrent()
        for cached in self.textures.values():
            self._ensure_decode(cached)
        return True

    def _effective_mode(self, cached):
        # Without a nightlight sibling both modes look the same, so only the day set is kept.
        return bool(self.night_mode and cached.night is not None)

    def _ensure_decode(self, cached):
        mode = self._effective_mode(cached)
        if cached.gl[mode] is None and cached.future[mode] is None:
            self._schedule_decode(cached, mode)

    def _free_gl_layers(self, cached, mode=None):
        for m in (False, True) if mode is None else (mode,):
            for names in cached.gl[m] or ():
                for name in names:
                    if name is not None:
                        glDeleteTextures([int(name)])
            self._texture_bytes = max(0, self._texture_bytes - cached.gl_bytes[m])
            cached.gl_bytes[m] = 0
            cached.gl[m] = None

    def release_keys(self, keys):
        made_current = False
        for key in keys or ():
            cached = self.textures.pop(key, None)
            if cached is None:
                continue
            cached.cancel()
            if cached.gl[False] or cached.gl[True]:
                if not made_current:
                    self.glCanvas.SetCurrent()
                    made_current = True
                self._free_gl_layers(cached)

    def Free(self):
        self.glCanvas.SetCurrent()
        for cached in self.textures.values():
            cached.cancel()
            self._free_gl_layers(cached)
        self.textures.clear()
        self._texture_bytes = 0
        for _ref, buffers in self._mesh_buffers.values():
            buffers.delete()
        self._mesh_buffers.clear()

    def PrecacheTex(self, textureID, entry, night_entry=None):
        """Register FSH entries and decode those of the active mode; the other mode decodes on demand."""
        old = self.textures.get(textureID)
        if old is not None:
            if old.day is entry and old.night is night_entry:
                self._ensure_decode(old)
                return
            try:
                self.glCanvas.SetCurrent()
                self._free_gl_layers(old)
            except Exception:
                pass
        cached = self.textures[textureID] = _Texture(entry, night_entry)
        self._ensure_decode(cached)

    def _schedule_decode(self, cached, mode):
        generation = cached.generation[mode] = cached.generation[mode] + 1
        if cached.future[mode] is not None:
            cached.future[mode].cancel()
        future = cached.future[mode] = _decode_executor.submit(
            _prepare_layers, cached.day, cached.night if mode else None, mode)
        if not self.notify_on_decode:
            return
        holder_ref = weakref.ref(self)

        def refresh_canvas():
            holder = holder_ref()
            if holder is not None:
                try:
                    holder.glCanvas.Refresh(False)
                except RuntimeError:  # the window was destroyed before this queued call ran
                    pass

        def decoded(_future):
            if holder_ref() is None or cached.generation[mode] != generation:
                return
            try:
                import wx
                wx.CallAfter(refresh_canvas)
            except Exception:
                pass

        future.add_done_callback(decoded)

    def _upload_layers(self, cached, mode):
        """Upload a finished decode; False while it is pending."""
        future = cached.future[mode]
        if future is None:
            self._schedule_decode(cached, mode)
            return False
        if not future.done():
            return False
        try:
            chosen = future.result()
        except Exception:
            logger.exception("Failed to decode S3D texture")
            chosen = []
        cached.future[mode] = None
        layers, uploaded = [], 0
        for size, rgba, night_rgba in chosen:
            try:
                names = tuple(
                    create_texture_2d(size[0], size[1], data, channels=4, srgb=getattr(self.glCanvas, "srgb", False),
                                      mipmaps=self.mipmaps) if data is not None else None
                    for data in (rgba, night_rgba))
                layers.append(names)
                uploaded += int(size[0]) * int(size[1]) * 4 * sum(name is not None for name in names)
            except Exception:
                continue
        self._free_gl_layers(cached, mode)
        cached.gl[mode] = layers
        cached.gl_bytes[mode] = uploaded
        self._texture_bytes += uploaded
        self._evict_texture_layers(cached)
        return True

    def flush_pending(self, timeout=15.0, keys=None):
        """Wait for and upload the active-mode decodes (of *keys* only, if given); False on timeout or failure."""
        self.glCanvas.SetCurrent()
        deadline = time.monotonic() + max(0.0, timeout)
        ready = True
        entries = (list(self.textures.values()) if keys is None
                   else [self.textures[key] for key in keys if key in self.textures])
        for cached in entries:
            future = cached.future[self._effective_mode(cached)]
            if future is None:
                continue
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                logger.warning("flush_pending timed out waiting for texture decode")
                ready = False
                break
            try:
                future.result(timeout=remaining)
            except Exception:
                logger.exception("Texture decode failed during flush_pending")
                ready = False
        for cached in entries:
            mode = self._effective_mode(cached)
            if cached.future[mode] is not None and not self._upload_layers(cached, mode):
                ready = False
        return ready

    def _evict_texture_layers(self, exclude):
        if self._texture_bytes <= self.max_texture_bytes:
            return
        for cached in sorted((t for t in self.textures.values() if t is not exclude and (t.gl[False] or t.gl[True])),
                             key=lambda t: t.last_used):
            self._free_gl_layers(cached)
            if self._texture_bytes <= self.max_texture_bytes:
                break

    def SetCurrentTex(self, textureID, layer=0, min_filter=None, mag_filter=None, wrap_s=None, wrap_t=None):
        """Bind a layer and return (texture, sampler), or False. Filters: 0 nearest; wrap: 1 mirrored."""
        cached = self.textures.get(textureID)
        if cached is None:
            return False
        self._use_serial += 1
        cached.last_used = self._use_serial
        if cached.day is None and cached.night is None:
            return False
        mode = self._effective_mode(cached)
        if cached.future[mode] is not None and cached.future[mode].done():
            self._upload_layers(cached, mode)
        layers = cached.gl[mode]
        if layers is None:
            layers = cached.gl[not mode]  # stand-in while this mode decodes
            if not layers and self._upload_layers(cached, mode):
                layers = cached.gl[mode]
        if not layers:
            return False
        texture, night = layers[min(max(layer, 0), len(layers) - 1)]
        glBindTexture(GL_TEXTURE_2D, texture)
        filters = [GL_LINEAR if value is None or value > 0 else GL_NEAREST for value in (min_filter, mag_filter)]
        wraps = [GL_CLAMP_TO_EDGE if value is None else GL_MIRRORED_REPEAT if value == 1 else GL_REPEAT
                 for value in (wrap_s, wrap_t)]
        samplers = self.glCanvas.renderer.samplers
        sampler = samplers.get(*filters, *wraps, mipmapped=self.mipmaps)
        glBindSampler(0, sampler)
        self.current_night = night is not None
        if night is not None:
            glActiveTexture(GL_TEXTURE1)
            glBindTexture(GL_TEXTURE_2D, night)
            glBindSampler(1, samplers.get(GL_NEAREST, GL_NEAREST, GL_CLAMP_TO_EDGE, GL_CLAMP_TO_EDGE,
                                          mipmapped=self.mipmaps))
            glActiveTexture(GL_TEXTURE0)
        return texture, sampler
