"""ATC (animated texture) and AVP (frame table) readers and drawing."""
import struct
import time

from OpenGL.GL import GL_BLEND, GL_ONE_MINUS_SRC_ALPHA, GL_SRC_ALPHA, glBlendFunc, glEnable

from . import SC4Matrix
from .S3DTexturesHolder import S3DTexturesHolder
from .SC4DatTools import SC4Entry
from .SC4VirtualDat import VirtualDat

ATC_PREVIEW_FPS = 30  # ATC headers carry no frame rate; the lot editor grid uses the same one
ATC_PREVIEW_FRAME_MS = 1000 // ATC_PREVIEW_FPS
_SHEET = 256  # texture sheet edge in pixels


def _read(entry):
    entry.read_file(None, True, True)
    content = entry.content
    entry.content = entry.rawContent = None
    return content


class ATC:
    def __init__(self, entry: SC4Entry, virtual_dat: VirtualDat):
        self.entry = entry
        if entry is None:
            return
        self.tgi = entry.tgi
        self.virtual_dat = virtual_dat
        self.current_frame = 0
        self._lastFrameTime = None
        self.type = self.fsh_tgi = self.avp_tid = self.avp_gid = self.avp_iids = self.num_frames = self.hotspot = None

    def read_file(self):
        if self.entry is None or self.fsh_tgi is not None:
            return
        values = struct.unpack_from("<12I", _read(self.entry))
        self.type, self.fsh_tgi = values[0], values[1:4]
        self.avp_tid, self.avp_gid = values[4:6]
        self.avp_iids, self.num_frames = values[6:11], values[11]

    def free_3d(self, s3d_textures_holder: S3DTexturesHolder):
        s3d_textures_holder.Free()

    def initialize(self, virtual_dat, viewer):
        self.PreLoad(virtual_dat, viewer.s3d_textures_holder)

    def PreLoad(self, virtual_dat, s3d_textures_holder):
        self.read_file()
        if self.fsh_tgi is None:
            return
        fsh_entry = virtual_dat.getEntry(*self.fsh_tgi)
        s3d_textures_holder.PrecacheTex(self.fsh_tgi[1:], fsh_entry)
        if fsh_entry:
            self.avps = [AVP(virtual_dat.getEntry(self.avp_tid, self.avp_gid, iid), _SHEET) if iid else None
                         for iid in self.avp_iids]

    def draw(self, viewer, static_file_name, zoom, rot, state=0):
        viewer.use_best_fit = zoom == -1
        if "avps" not in self.__dict__:
            self.initialize(self.virtual_dat, viewer)
        if "avps" in self.__dict__ and self.draw_le(zoom, rot):
            viewer.s3d_mesh = self
            viewer.reinitialize()
            viewer.refresh(False)

    def draw_le(self, zoom, rot):
        """Set the quad for the current animation frame; False when there is nothing to draw."""
        self.hotspot = (0, 0)
        zoom = 4 if zoom == -1 else zoom
        if "avps" not in self.__dict__ or self.avps[zoom] is None:
            return False
        avp = self.avps[zoom]
        if avp.num_view_point == 8:
            rot *= 2
        if rot >= len(avp.chunks):
            return False
        total = max(1, getattr(self, "num_frames", 1) or 1)
        if total > 1:
            interval = 1.0 / ATC_PREVIEW_FPS
            now = time.monotonic()
            if self._lastFrameTime is None:
                self._lastFrameTime = now
            elif (steps := int((now - self._lastFrameTime) / interval)) > 0:
                self._lastFrameTime += steps * interval
                self.current_frame = (self.current_frame + steps) % total
        layer, (left, top), (width, height), self.hotspot = avp.chunks[rot]
        right, bottom = left + width, top + height
        self.quad_uvs_frame0 = [left, top, right, bottom]
        # Frames run left to right, then in rows, then over FSH layers.
        for _ in range(self.current_frame):
            left, right = left + width, right + width
            if right > _SHEET:
                left, right = 0, width
                top, bottom = top + height, bottom + height
                if bottom > _SHEET:
                    top, bottom = 0, height
                    layer += 1
        self.current_layer = layer
        self.size = (width, height)
        self.quad_uvs = [value / _SHEET for value in (left, top, right, bottom)]
        return True

    def DrawGL(self, s3d_textures_holder: S3DTexturesHolder, renderer, projection, model):
        binding = s3d_textures_holder.SetCurrentTex(self.fsh_tgi[1:], self.current_layer)
        if not binding:
            return
        texture, sampler = binding
        if (getattr(self, "num_frames", 1) or 1) > 1:
            s3d_textures_holder.glCanvas.request_animation(ATC_PREVIEW_FRAME_MS)
        glEnable(GL_BLEND)
        glBlendFunc(GL_SRC_ALPHA, GL_ONE_MINUS_SRC_ALPHA)
        model = model @ SC4Matrix.translate(self.hotspot[0], -self.hotspot[1], 0)
        x, y = self.size[0] / 2, self.size[1] / 2
        u0, v0, u1, v1 = self.quad_uvs
        renderer.primitives.quad(
            ((-x, -y, 1), (-x, y, 1), (x, y, 1), (x, -y, 1)), projection @ model,
            uvs=((u0, v1), (u0, v0), (u1, v0), (u1, v1)), texture=texture, sampler=sampler)


class AVP:
    """chunks: per view [FSH layer, (x, y) on the sheet, (width, height), hotspot]."""

    def __init__(self, entry, img_width):
        self.entry = entry
        if entry is None:
            return
        self.tgi = entry.tgi
        buffer = _read(entry)
        header = struct.unpack_from("<9I", buffer)
        self.magic, self.num_view_point, self.major_version, self.minor_version = header[:4]
        self.reserved, self.count = header[4:8], header[8]
        self.chunks = []
        for index in range(self.count):
            plane, offset, width, height, x, y = struct.unpack_from("<BxHBBBB", buffer, 36 + 8 * index)
            self.chunks.append([plane, (offset % img_width, offset // img_width), (width, height),
                                (width // 2 - x, height // 2 - y)])
