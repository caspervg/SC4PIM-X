"""OpenGL 3.3 core infrastructure: transforms on the CPU, geometry in VAOs, textures with sampler objects."""
from __future__ import annotations

import ctypes
import functools
import logging
import math
from contextlib import contextmanager
from dataclasses import dataclass

import numpy
from OpenGL.GL import (
    GL_ARRAY_BUFFER, GL_BLEND, GL_CLAMP_TO_EDGE, GL_COLOR_ATTACHMENT0, GL_COLOR_BUFFER_BIT, GL_DEPTH24_STENCIL8,
    GL_DEPTH_STENCIL_ATTACHMENT, GL_DRAW_FRAMEBUFFER, GL_DYNAMIC_DRAW, GL_FALSE, GL_FLOAT, GL_FRAGMENT_SHADER,
    GL_FRAMEBUFFER, GL_FRAMEBUFFER_BINDING, GL_FRAMEBUFFER_COMPLETE, GL_LINE_LOOP, GL_LINE_STRIP, GL_LINEAR,
    GL_LINEAR_MIPMAP_LINEAR, GL_LINES, GL_MAX_SAMPLES, GL_NEAREST, GL_NEAREST_MIPMAP_NEAREST,
    GL_ONE_MINUS_SRC_ALPHA, GL_PACK_ALIGNMENT, GL_R8, GL_READ_FRAMEBUFFER, GL_RED, GL_RENDERBUFFER, GL_RGB,
    GL_RGB8, GL_RGBA, GL_RGBA8, GL_SRC_ALPHA, GL_SRGB8, GL_SRGB8_ALPHA8, GL_STATIC_DRAW, GL_TEXTURE0,
    GL_TEXTURE_2D, GL_TEXTURE_MAG_FILTER, GL_TEXTURE_MIN_FILTER, GL_TEXTURE_WRAP_S, GL_TEXTURE_WRAP_T,
    GL_TRIANGLES, GL_TRUE, GL_UNPACK_ALIGNMENT, GL_UNSIGNED_BYTE, GL_VERTEX_SHADER, GL_VIEWPORT, glActiveTexture,
    glBindBuffer, glBindFramebuffer, glBindRenderbuffer, glBindSampler, glBindTexture, glBindVertexArray,
    glBlendFunc, glBlitFramebuffer, glBufferData, glBufferSubData, glCheckFramebufferStatus, glDeleteBuffers,
    glDeleteFramebuffers, glDeleteProgram, glDeleteRenderbuffers, glDeleteSamplers, glDeleteTextures,
    glDeleteVertexArrays, glDisable, glDrawArrays, glEnable, glEnableVertexAttribArray, glFramebufferRenderbuffer,
    glFramebufferTexture2D, glGenBuffers, glGenerateMipmap, glGenFramebuffers, glGenRenderbuffers, glGenSamplers,
    glGenTextures, glGenVertexArrays, glGetIntegerv, glGetUniformLocation, glIsEnabled, glPixelStorei, glReadPixels,
    glRenderbufferStorage, glRenderbufferStorageMultisample, glSamplerParameterf, glSamplerParameteri, glTexImage2D,
    glTexParameteri, glUniform1f, glUniform1i, glUniform2f, glUniform4f, glUniformMatrix4fv, glUseProgram,
    glVertexAttribPointer, glViewport,
)
from OpenGL.GL.shaders import compileProgram, compileShader
from PIL import Image, ImageDraw, ImageFont

from . import SC4Matrix

try:  # an extension before GL 4.6
    from OpenGL.GL.EXT.texture_filter_anisotropic import (
        GL_MAX_TEXTURE_MAX_ANISOTROPY_EXT,
        GL_TEXTURE_MAX_ANISOTROPY_EXT,
    )
except ImportError:  # pragma: no cover - depends on the PyOpenGL build
    GL_MAX_TEXTURE_MAX_ANISOTROPY_EXT = None
    GL_TEXTURE_MAX_ANISOTROPY_EXT = None

logger = logging.getLogger(__name__)

_QUAD_ORDER = (0, 1, 2, 0, 2, 3)  # quad corners as two triangles
_FLOATS_PER_VERTEX = 9  # xyz, rgba, uv
_WHITE = (1.0, 1.0, 1.0, 1.0)


@functools.lru_cache(maxsize=64)
def _cached_rotation(degrees, x, y, z):
    """Shared result, do not mutate; a lot frame repeats the same few rotations hundreds of times."""
    return SC4Matrix.rotate(degrees, x, y, z)


@dataclass(frozen=True)
class RenderingSettings:
    samples: int = 4
    srgb: bool = True
    mipmaps: bool = True
    anisotropy: float = 8.0


_RENDERING_SETTINGS: RenderingSettings | None = None
_MAX_ANISOTROPY: float | None = None


def rendering_settings() -> RenderingSettings:
    """[Rendering] of config.toml, read once."""
    global _RENDERING_SETTINGS
    if _RENDERING_SETTINGS is None:
        raw: dict = {}
        try:
            from . import config

            raw = config.load_rendering()
        except Exception:
            logger.exception("Failed to load [Rendering] config; using defaults")
        _RENDERING_SETTINGS = RenderingSettings(
            samples=max(0, int(raw.get("Samples", 4))),
            srgb=bool(raw.get("SRGB", True)),
            mipmaps=bool(raw.get("Mipmaps", True)),
            anisotropy=max(1.0, float(raw.get("Anisotropy", 8.0))),
        )
    return _RENDERING_SETTINGS


def _effective_anisotropy() -> float:
    """Configured anisotropy clamped to the GPU maximum; 1.0 = off. Needs a current context."""
    global _MAX_ANISOTROPY
    requested = rendering_settings().anisotropy
    if requested <= 1.0 or GL_TEXTURE_MAX_ANISOTROPY_EXT is None:
        return 1.0
    if _MAX_ANISOTROPY is None:
        try:
            from OpenGL.GL import glGetFloatv

            _MAX_ANISOTROPY = float(glGetFloatv(GL_MAX_TEXTURE_MAX_ANISOTROPY_EXT))
        except Exception:
            _MAX_ANISOTROPY = 1.0
    return max(1.0, min(requested, _MAX_ANISOTROPY))


def quality_summary(samples, srgb) -> str:
    """Effective rendering quality for the log; needs a current context."""
    settings = rendering_settings()
    msaa = f"{int(samples)}x" if int(samples) > 1 else "off"
    anisotropy = _effective_anisotropy()
    if anisotropy > 1.0:
        text = f"{anisotropy:.0f}x(max={_MAX_ANISOTROPY or anisotropy:.0f})"
    else:
        text = "off(unsupported)" if settings.anisotropy > 1.0 else "off"
    return (f"msaa={msaa} srgb={'on' if srgb else 'off'} "
            f"mipmaps={'on' if settings.mipmaps else 'off'} anisotropy={text}")


PRIMITIVE_VERTEX_SHADER = """#version 330 core
layout(location = 0) in vec3 a_position;
layout(location = 1) in vec4 a_color;
layout(location = 2) in vec2 a_texcoord;
uniform mat4 u_mvp;
uniform vec4 u_tint;
out vec4 v_color;
out vec2 v_texcoord;
void main() {
    gl_Position = u_mvp * vec4(a_position, 1.0);
    v_color = a_color * u_tint;
    v_texcoord = a_texcoord;
}
"""

# u_texture_mode: 0 none, 1 RGBA, 2 single-channel glyph atlas.
# u_fade_mode (city context only): 0 off, 1 cursor lens, 2 global ghost, 4 opaque outside the lens.
# u_fade_style: 0 smooth alpha, 1 grain, 2 ordered 4x4, 3 cutaway. Vertex alpha is the share of fading.
PRIMITIVE_FRAGMENT_SHADER = """#version 330 core
uniform sampler2D u_texture;
uniform int u_texture_mode, u_fade_mode, u_fade_style;
uniform vec2 u_fade_center, u_fade_radius;
uniform float u_fade_coverage;
in vec4 v_color;
in vec2 v_texcoord;
out vec4 out_color;
const float BAYER[16] = float[16](0.5, 8.5, 2.5, 10.5, 12.5, 4.5, 14.5, 6.5,
                                  3.5, 11.5, 1.5, 9.5, 15.5, 7.5, 13.5, 5.5);
void main() {
    vec4 texel = vec4(1.0);
    if (u_texture_mode == 1) texel = texture(u_texture, v_texcoord);
    else if (u_texture_mode == 2) texel.a = texture(u_texture, v_texcoord).r;
    float dist = distance(gl_FragCoord.xy, u_fade_center);
    if (u_fade_mode == 4) {
        if (dist < u_fade_radius.y) discard;
    } else if (u_fade_mode != 0) {
        float coverage = u_fade_coverage;
        if (u_fade_mode == 1)
            coverage = mix(coverage, 1.0, smoothstep(u_fade_radius.x, u_fade_radius.y, dist));
        coverage = mix(1.0, coverage, clamp(v_color.a, 0.0, 1.0));
        if (u_fade_style == 0) {
            if (u_fade_mode == 1 && dist >= u_fade_radius.y) discard;
            out_color = vec4(v_color.rgb * texel.rgb, texel.a * coverage);
            return;
        }
        ivec2 pixel = ivec2(gl_FragCoord.xy);
        float threshold = u_fade_style == 1
            ? fract(52.9829189 * fract(dot(vec2(pixel), vec2(0.06711056, 0.00583715))))
            : BAYER[(pixel.y & 3) * 4 + (pixel.x & 3)] / 16.0;
        if (u_fade_style == 3 ? coverage < 0.999 : coverage < threshold) discard;
    }
    out_color = v_color * texel;
}
"""


class TransformStack:
    """Column-vector projection and model matrices; `with stack.pushed():` restores the model."""

    def __init__(self, projection=None, model=None):
        self.projection = numpy.asarray(SC4Matrix.identity() if projection is None else projection,
                                        dtype=numpy.float64)
        self.model = numpy.asarray(SC4Matrix.identity() if model is None else model, dtype=numpy.float64)
        self._stack = []
        self._normal_cache = {}

    @property
    def mvp(self):
        return self.projection @ self.model

    @property
    def normal_matrix(self):
        # A scene reuses a few orientations for hundreds of props: cache by the 3x3 part.
        key = self.model[0:3, 0:3].tobytes()
        cached = self._normal_cache.get(key)
        if cached is None:
            if len(self._normal_cache) >= 256:
                self._normal_cache.clear()
            cached = self._normal_cache[key] = SC4Matrix.normal_matrix(self.model)
        return cached

    def load_identity(self):
        self.model = SC4Matrix.identity()

    def translate(self, x, y, z):
        if x == 0.0 and y == 0.0 and z == 0.0:
            return
        m = self.model
        m[:, 3] = m[:, 0] * x + m[:, 1] * y + m[:, 2] * z + m[:, 3]

    def scale(self, x, y, z):
        if x == 1.0 and y == 1.0 and z == 1.0:
            return
        m = self.model
        m[:, 0] *= x
        m[:, 1] *= y
        m[:, 2] *= z

    def rotate(self, degrees, x, y, z):
        if degrees != 0.0:
            self.model = self.model @ _cached_rotation(degrees, x, y, z)

    def pushed(self):
        return self

    def __enter__(self):
        self._stack.append(self.model.copy())
        return self

    def __exit__(self, exc_type, exc, tb):
        self.model = self._stack.pop()
        return False

    def unproject(self, window_x, window_y, window_z, viewport):
        """Device-pixel window coordinates to object coordinates; zeros when not invertible."""
        vx, vy, width, height = (float(value) for value in viewport)
        if width <= 0 or height <= 0:
            return 0.0, 0.0, 0.0
        ndc = numpy.array(((window_x - vx) * 2.0 / width - 1.0, (window_y - vy) * 2.0 / height - 1.0,
                           window_z * 2.0 - 1.0, 1.0), dtype=numpy.float64)
        try:
            point = numpy.linalg.inv(self.mvp) @ ndc
        except numpy.linalg.LinAlgError:
            return 0.0, 0.0, 0.0
        if abs(point[3]) > 1.0e-12:
            point /= point[3]
        return float(point[0]), float(point[1]), float(point[2])


class SamplerCache:
    def __init__(self):
        self._samplers = {}

    def get(self, min_filter=GL_LINEAR, mag_filter=GL_LINEAR, wrap_s=GL_CLAMP_TO_EDGE, wrap_t=GL_CLAMP_TO_EDGE, *,
            mipmapped=False):
        """Cached sampler; pass mipmapped=True only for textures uploaded with mipmaps."""
        anisotropy = 1.0
        if mipmapped and rendering_settings().mipmaps:
            nearest = int(min_filter) == int(GL_NEAREST)
            min_filter = GL_NEAREST_MIPMAP_NEAREST if nearest else GL_LINEAR_MIPMAP_LINEAR
            anisotropy = _effective_anisotropy()
        key = (int(min_filter), int(mag_filter), int(wrap_s), int(wrap_t), round(anisotropy, 3))
        sampler = self._samplers.get(key)
        if sampler is None:
            sampler = self._samplers[key] = int(glGenSamplers(1))
            for name, value in zip((GL_TEXTURE_MIN_FILTER, GL_TEXTURE_MAG_FILTER, GL_TEXTURE_WRAP_S,
                                    GL_TEXTURE_WRAP_T), key):
                glSamplerParameteri(sampler, name, value)
            if anisotropy > 1.0 and GL_TEXTURE_MAX_ANISOTROPY_EXT is not None:
                glSamplerParameterf(sampler, GL_TEXTURE_MAX_ANISOTROPY_EXT, anisotropy)
        return sampler

    def release_gl(self):
        if self._samplers:
            values = list(self._samplers.values())
            glDeleteSamplers(len(values), values)
            self._samplers.clear()


def create_texture_2d(width, height, pixels, *, channels=4, srgb=True, mipmaps=False):
    """New 2D texture; filtering belongs to samplers, mipmaps also need [Rendering] Mipmaps."""
    internal_format, data_format = {
        1: (GL_R8, GL_RED),
        3: (GL_SRGB8 if srgb else GL_RGB8, GL_RGB),
        4: (GL_SRGB8_ALPHA8 if srgb else GL_RGBA8, GL_RGBA),
    }[channels]
    texture = int(glGenTextures(1))
    glBindTexture(GL_TEXTURE_2D, texture)
    glPixelStorei(GL_UNPACK_ALIGNMENT, 1)
    glTexImage2D(GL_TEXTURE_2D, 0, internal_format, int(width), int(height), 0, data_format, GL_UNSIGNED_BYTE,
                 pixels)
    mipmaps = bool(mipmaps) and pixels is not None and rendering_settings().mipmaps
    if mipmaps:
        glGenerateMipmap(GL_TEXTURE_2D)
    # complete even without a sampler bound
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MIN_FILTER, GL_LINEAR_MIPMAP_LINEAR if mipmaps else GL_LINEAR)
    for name, value in ((GL_TEXTURE_MAG_FILTER, GL_LINEAR), (GL_TEXTURE_WRAP_S, GL_CLAMP_TO_EDGE),
                        (GL_TEXTURE_WRAP_T, GL_CLAMP_TO_EDGE)):
        glTexParameteri(GL_TEXTURE_2D, name, value)
    glBindTexture(GL_TEXTURE_2D, 0)
    return texture


def _define_attributes():
    stride = _FLOATS_PER_VERTEX * 4
    for location, size, offset in ((0, 3, 0), (1, 4, 12), (2, 2, 28)):
        glEnableVertexAttribArray(location)
        glVertexAttribPointer(location, size, GL_FLOAT, GL_FALSE, stride, ctypes.c_void_p(offset))


def _xyz(positions, dtype=numpy.float32):
    """(n, 3) array from (n, 2|3+) or flat input."""
    positions = numpy.asarray(positions, dtype=dtype)
    if positions.ndim != 2:
        positions = positions.reshape(-1, positions.shape[-1])
    if positions.shape[1] == 2:
        positions = numpy.column_stack((positions, numpy.zeros(len(positions), dtype=dtype)))
    return positions[:, :3]


def _quad_vertices(quads, width):
    return numpy.asarray(quads, dtype=numpy.float32).reshape(-1, 4, width)[:, _QUAD_ORDER].reshape(-1, width)


def _static_batch(positions, uvs):
    """(vao, vbo, vertex count) with white vertex colours, re-tinted at draw time."""
    count = len(positions)
    if uvs is None:
        uvs = numpy.zeros((count, 2), dtype=numpy.float32)
    vertices = numpy.ascontiguousarray(
        numpy.column_stack((positions, numpy.ones((count, 4), dtype=numpy.float32), uvs)), dtype=numpy.float32)
    vao = int(glGenVertexArrays(1))
    vbo = int(glGenBuffers(1))
    glBindVertexArray(vao)
    glBindBuffer(GL_ARRAY_BUFFER, vbo)
    glBufferData(GL_ARRAY_BUFFER, vertices.nbytes, vertices, GL_STATIC_DRAW)
    _define_attributes()
    glBindVertexArray(0)
    glBindBuffer(GL_ARRAY_BUFFER, 0)
    return vao, vbo, count


class PrimitiveRenderer:
    """Streaming coloured/textured triangles and lines."""

    def __init__(self, samplers):
        self.samplers = samplers
        self.vao = int(glGenVertexArrays(1))
        self.vbo = int(glGenBuffers(1))
        glBindVertexArray(self.vao)  # macOS validates the program against the bound VAO
        self.program = compileProgram(compileShader(PRIMITIVE_VERTEX_SHADER, GL_VERTEX_SHADER),
                                      compileShader(PRIMITIVE_FRAGMENT_SHADER, GL_FRAGMENT_SHADER))
        self._uniforms = {name: glGetUniformLocation(self.program, "u_" + name) for name in (
            "mvp", "tint", "texture", "texture_mode", "fade_mode", "fade_center", "fade_radius", "fade_coverage",
            "fade_style")}
        self._capacity = 0
        glBindBuffer(GL_ARRAY_BUFFER, self.vbo)
        _define_attributes()
        glBindVertexArray(0)
        self._font_texture = None
        self._font_glyphs = None

    def _begin(self, mvp, tint, texture_mode):
        glUseProgram(self.program)
        glUniformMatrix4fv(self._uniforms["mvp"], 1, GL_TRUE, numpy.ascontiguousarray(mvp, dtype=numpy.float32))
        glUniform4f(self._uniforms["tint"], *(float(value) for value in tint))
        glUniform1i(self._uniforms["texture"], 0)
        glUniform1i(self._uniforms["texture_mode"], int(texture_mode))
        glActiveTexture(GL_TEXTURE0)

    def _end(self):
        glBindSampler(0, 0)
        glBindVertexArray(0)
        glUseProgram(0)

    def draw(self, mode, positions, mvp, *, color=_WHITE, colors=None, uvs=None, texture=0, sampler=0,
             texture_mode=None):
        if numpy.asarray(positions, dtype=numpy.float32).size == 0:
            return
        positions = _xyz(positions)
        count = len(positions)
        if colors is None:
            colors = numpy.tile(numpy.asarray(color, dtype=numpy.float32), (count, 1))
        else:
            colors = numpy.asarray(colors, dtype=numpy.float32).reshape(count, 4)
        if uvs is None:
            uvs = numpy.zeros((count, 2), dtype=numpy.float32)
        else:
            uvs = numpy.asarray(uvs, dtype=numpy.float32).reshape(count, 2)
        self.draw_interleaved(mode, numpy.column_stack((positions, colors, uvs)), mvp, texture=texture,
                              sampler=sampler, texture_mode=texture_mode)

    def draw_interleaved(self, mode, vertices, mvp, *, texture=0, sampler=0, texture_mode=None, fade=None):
        """Draw (n, 9) position/RGBA/UV rows; fade = (mode, centre px, radii px, coverage[, style=2])."""
        vertices = numpy.asarray(vertices, dtype=numpy.float32)
        if vertices.size == 0:
            return
        vertices = numpy.ascontiguousarray(vertices.reshape(-1, _FLOATS_PER_VERTEX))
        glBindVertexArray(self.vao)
        glBindBuffer(GL_ARRAY_BUFFER, self.vbo)
        if vertices.nbytes > self._capacity:
            self._capacity = 1 << max(12, int(math.ceil(math.log2(vertices.nbytes))))
            glBufferData(GL_ARRAY_BUFFER, self._capacity, None, GL_DYNAMIC_DRAW)
        glBufferSubData(GL_ARRAY_BUFFER, 0, vertices.nbytes, vertices)
        self._begin(mvp, _WHITE, (1 if texture else 0) if texture_mode is None else texture_mode)
        if fade is None:
            glUniform1i(self._uniforms["fade_mode"], 0)
        else:
            fade_mode, center, radii, coverage = fade[:4]
            glUniform1i(self._uniforms["fade_mode"], int(fade_mode))
            glUniform2f(self._uniforms["fade_center"], float(center[0]), float(center[1]))
            glUniform2f(self._uniforms["fade_radius"], float(radii[0]), float(radii[1]))
            glUniform1f(self._uniforms["fade_coverage"], float(coverage))
            glUniform1i(self._uniforms["fade_style"], int(fade[4] if len(fade) > 4 else 2))
        glBindTexture(GL_TEXTURE_2D, int(texture or 0))
        glBindSampler(0, int(sampler or 0))
        glDrawArrays(mode, 0, len(vertices))
        self._end()

    def create_static_quad_batch(self, quads, uv_quads=None):
        if numpy.asarray(quads, dtype=numpy.float32).size == 0:
            return None
        return _static_batch(_quad_vertices(quads, 3), None if uv_quads is None else _quad_vertices(uv_quads, 2))

    def create_static_line_batch(self, positions):
        if numpy.asarray(positions, dtype=numpy.float32).size == 0:
            return None
        return _static_batch(_xyz(positions), None)

    def release_static_batch(self, batch):
        if not batch:
            return
        vao, vbo, _ = batch
        if vbo:
            glDeleteBuffers(1, [vbo])
        if vao:
            glDeleteVertexArrays(1, [vao])

    def draw_static_batches(self, mode, batches, mvp, *, tint=_WHITE, sampler=0, texture_mode=1):
        """batches: (texture, (vao, vbo, count)) pairs."""
        if not batches:
            return
        self._begin(mvp, tint, texture_mode)
        glUniform1i(self._uniforms["fade_mode"], 0)
        glBindSampler(0, int(sampler or 0))
        for texture, batch in batches:
            if batch:
                glBindTexture(GL_TEXTURE_2D, int(texture or 0))
                glBindVertexArray(batch[0])
                glDrawArrays(mode, 0, batch[2])
        self._end()

    def quad(self, points, mvp, *, color=_WHITE, colors=None, uvs=None, texture=0, sampler=0):
        def expand(values):
            return None if values is None else [values[i] for i in _QUAD_ORDER]

        self.draw(GL_TRIANGLES, expand(points), mvp, color=color, colors=expand(colors), uvs=expand(uvs),
                  texture=texture, sampler=sampler)

    def quad_batch(self, quads, mvp, *, color=_WHITE, uv_quads=None, texture=0, sampler=0):
        if numpy.asarray(quads, dtype=numpy.float32).size == 0:
            return
        uvs = None if uv_quads is None else _quad_vertices(uv_quads, 2)
        self.draw(GL_TRIANGLES, _quad_vertices(quads, 3), mvp, color=color, uvs=uvs, texture=texture,
                  sampler=sampler)

    def rect(self, minx, miny, maxx, maxy, mvp, *, z=0.0, color=_WHITE, filled=True, width=1.0):
        points = ((minx, miny, z), (maxx, miny, z), (maxx, maxy, z), (minx, maxy, z))
        if filled:
            self.quad(points, mvp, color=color)
        else:
            self.lines(points, mvp, color=color, width=width, loop=True)

    def lines(self, positions, mvp, *, color=_WHITE, width=1.0, strip=False, loop=False):
        """Lines `width` pixels wide; core profile only guarantees 1, so wider ones become NDC quads."""
        positions = numpy.asarray(positions, dtype=numpy.float64)
        if len(positions) < 2:
            return
        positions = _xyz(positions, numpy.float64)
        if width <= 1.0:
            self.draw(GL_LINE_LOOP if loop else GL_LINE_STRIP if strip else GL_LINES, positions, mvp, color=color)
            return
        count = len(positions)
        if strip or loop:
            pairs = [(i, i + 1) for i in range(count - 1)] + ([(count - 1, 0)] if loop else [])
        else:
            pairs = [(i, i + 1) for i in range(0, count - 1, 2)]
        clip = numpy.column_stack((positions, numpy.ones(count))) @ numpy.asarray(mvp, dtype=numpy.float64).T
        valid = numpy.abs(clip[:, 3]) > 1.0e-12
        ndc = numpy.zeros((count, 3))
        ndc[valid] = clip[valid, :3] / clip[valid, 3:4]
        viewport = glGetIntegerv(GL_VIEWPORT)
        view = numpy.maximum((float(viewport[2]), float(viewport[3])), 1.0)
        pairs = numpy.asarray(pairs)
        pairs = pairs[valid[pairs].all(axis=1)]
        a, b = ndc[pairs[:, 0]], ndc[pairs[:, 1]]
        delta = (b[:, :2] - a[:, :2]) * view * 0.5
        length = numpy.hypot(delta[:, 0], delta[:, 1])
        keep = length > 1.0e-9
        if not keep.any():
            return
        a, b, delta, length = a[keep], b[keep], delta[keep], length[keep]
        offset = numpy.zeros_like(a)
        offset[:, :2] = numpy.column_stack((-delta[:, 1], delta[:, 0])) / length[:, None] * float(width) / view
        corners = numpy.stack((a + offset, a - offset, b - offset, b + offset), axis=1)
        self.draw(GL_TRIANGLES, corners[:, _QUAD_ORDER].reshape(-1, 3), SC4Matrix.identity(), color=color)

    def _ensure_font_atlas(self):
        """Printable ASCII in a 16-column atlas of 16x18 cells."""
        if self._font_texture is not None:
            return
        cell_w, cell_h, columns = 16, 18, 16
        image = Image.new("L", (columns * cell_w, math.ceil(95 / columns) * cell_h), 0)
        draw = ImageDraw.Draw(image)
        try:
            font = ImageFont.load_default(size=14)
        except TypeError:
            font = ImageFont.load_default()
        glyphs = {}
        for index in range(95):
            char = chr(32 + index)
            x, y = index % columns * cell_w, index // columns * cell_h
            draw.text((x + 1, y), char, fill=255, font=font)
            glyphs[char] = (x / image.width, y / image.height,
                            (x + cell_w) / image.width, (y + cell_h) / image.height)
        self._font_texture = create_texture_2d(image.width, image.height, image.tobytes(), channels=1)
        self._font_glyphs = glyphs

    def text(self, x, y, text, mvp, *, color=_WHITE, scale=0.12, rotation=0.0, z=0.0, flip_y=False):
        """flip_y mirrors the glyphs (not the layout) for model matrices that negate Y."""
        self._ensure_font_atlas()
        positions, uvs, cursor = [], [], 0.0
        c, s = math.cos(math.radians(rotation)), math.sin(math.radians(rotation))
        width, height = 10.6 * scale, 12.0 * scale
        for char in str(text):
            u0, v0, u1, v1 = self._font_glyphs.get(char, self._font_glyphs["?"])
            quad = [(x + px * c - py * s, y + px * s + py * c, z) for px, py in (
                (cursor, 0.0), (cursor + width, 0.0), (cursor + width, height), (cursor, height))]
            bottom, top = (v0, v1) if flip_y else (v1, v0)
            corners = ((u0, bottom), (u1, bottom), (u1, top), (u0, top))
            positions.extend(quad[i] for i in _QUAD_ORDER)
            uvs.extend(corners[i] for i in _QUAD_ORDER)
            cursor += width * 0.78
        sampler = self.samplers.get(GL_LINEAR, GL_LINEAR, GL_CLAMP_TO_EDGE, GL_CLAMP_TO_EDGE)
        # The glyph is an alpha mask: without blending the quad would fill solid.
        was_blend = bool(glIsEnabled(GL_BLEND))
        glEnable(GL_BLEND)
        glBlendFunc(GL_SRC_ALPHA, GL_ONE_MINUS_SRC_ALPHA)
        self.draw(GL_TRIANGLES, positions, mvp, color=color, uvs=uvs, texture=self._font_texture, sampler=sampler,
                  texture_mode=2)
        if not was_blend:
            glDisable(GL_BLEND)

    def release_gl(self):
        if self._font_texture:
            glDeleteTextures([self._font_texture])
            self._font_texture = None
        if self.vbo:
            glDeleteBuffers(1, [self.vbo])
            self.vbo = 0
        if self.vao:
            glDeleteVertexArrays(1, [self.vao])
            self.vao = 0
        if self.program:
            glDeleteProgram(self.program)
            self.program = 0


def _clamp_samples(samples):
    samples = int(samples)
    if samples <= 1:
        return 0
    try:
        maximum = int(glGetIntegerv(GL_MAX_SAMPLES))
    except Exception:
        maximum = 0
    return max(0, min(samples, maximum))


class RenderTarget:
    """Offscreen colour + depth/stencil target; with MSAA it resolves into `color` on read."""

    def __init__(self, width, height, *, srgb=True, samples=None):
        self.width = max(1, int(width))
        self.height = max(1, int(height))
        self.samples = _clamp_samples(rendering_settings().samples if samples is None else samples)
        self.framebuffer = int(glGenFramebuffers(1))
        self.color = create_texture_2d(self.width, self.height, None, channels=4, srgb=srgb)
        glBindFramebuffer(GL_FRAMEBUFFER, self.framebuffer)
        glFramebufferTexture2D(GL_FRAMEBUFFER, GL_COLOR_ATTACHMENT0, GL_TEXTURE_2D, self.color, 0)
        self._ms_fbo = self._ms_color = 0
        self.depth = int(glGenRenderbuffers(1))
        if self.samples:
            self._ms_color = int(glGenRenderbuffers(1))
            self._storage(self._ms_color, GL_SRGB8_ALPHA8 if srgb else GL_RGBA8)
            self._storage(self.depth, GL_DEPTH24_STENCIL8)
            self._ms_fbo = int(glGenFramebuffers(1))
            glBindFramebuffer(GL_FRAMEBUFFER, self._ms_fbo)
            glFramebufferRenderbuffer(GL_FRAMEBUFFER, GL_COLOR_ATTACHMENT0, GL_RENDERBUFFER, self._ms_color)
        else:
            self._storage(self.depth, GL_DEPTH24_STENCIL8)
        glFramebufferRenderbuffer(GL_FRAMEBUFFER, GL_DEPTH_STENCIL_ATTACHMENT, GL_RENDERBUFFER, self.depth)
        status = glCheckFramebufferStatus(GL_FRAMEBUFFER)
        glBindFramebuffer(GL_FRAMEBUFFER, 0)
        if status != GL_FRAMEBUFFER_COMPLETE:
            self.release_gl()
            raise RuntimeError(f"Incomplete OpenGL framebuffer: 0x{status:04X}")

    def _storage(self, buffer, internal_format):
        glBindRenderbuffer(GL_RENDERBUFFER, buffer)
        if self.samples:
            glRenderbufferStorageMultisample(GL_RENDERBUFFER, self.samples, internal_format, self.width, self.height)
        else:
            glRenderbufferStorage(GL_RENDERBUFFER, internal_format, self.width, self.height)

    @property
    def _draw_framebuffer(self):
        return self._ms_fbo or self.framebuffer

    @contextmanager
    def bound(self):
        framebuffer = int(glGetIntegerv(GL_FRAMEBUFFER_BINDING))
        viewport = tuple(int(value) for value in glGetIntegerv(GL_VIEWPORT))
        glBindFramebuffer(GL_FRAMEBUFFER, self._draw_framebuffer)
        glViewport(0, 0, self.width, self.height)
        try:
            yield self
        finally:
            glBindFramebuffer(GL_FRAMEBUFFER, framebuffer)
            glViewport(*viewport)

    def resolve(self):
        """Fill `color` from the MSAA buffer; leaves framebuffers bound."""
        if self._ms_fbo:
            glBindFramebuffer(GL_READ_FRAMEBUFFER, self._ms_fbo)
            glBindFramebuffer(GL_DRAW_FRAMEBUFFER, self.framebuffer)
            size = (0, 0, self.width, self.height)
            glBlitFramebuffer(*size, *size, GL_COLOR_BUFFER_BIT, GL_NEAREST)

    def read_rgb(self, x=0, y=0, width=None, height=None):
        width = self.width if width is None else int(width)
        height = self.height if height is None else int(height)
        self.resolve()
        glBindFramebuffer(GL_READ_FRAMEBUFFER, self.framebuffer)
        glPixelStorei(GL_PACK_ALIGNMENT, 1)
        return glReadPixels(int(x), int(y), width, height, GL_RGB, GL_UNSIGNED_BYTE)

    def release_gl(self):
        for name, delete in (("_ms_fbo", glDeleteFramebuffers), ("_ms_color", glDeleteRenderbuffers),
                             ("depth", glDeleteRenderbuffers), ("color", None),
                             ("framebuffer", glDeleteFramebuffers)):
            handle = getattr(self, name, 0)
            if handle:
                if delete is None:
                    glDeleteTextures([handle])
                else:
                    delete(1, [handle])
                setattr(self, name, 0)


@dataclass
class RenderDevice:
    samplers: SamplerCache
    primitives: PrimitiveRenderer
    resources: list

    @classmethod
    def create(cls):
        samplers = SamplerCache()
        return cls(samplers=samplers, primitives=PrimitiveRenderer(samplers), resources=[])

    def register(self, resource):
        """Release `resource` together with this device."""
        if resource not in self.resources:
            self.resources.append(resource)
        return resource

    def release_gl(self):
        for resource in reversed(self.resources):
            try:
                resource.release_gl()
            except Exception:
                logger.exception("Failed to release GL resource %r", resource)
        self.resources.clear()
        self.primitives.release_gl()
        self.samplers.release_gl()
