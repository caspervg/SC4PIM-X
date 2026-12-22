import struct

import numpy as np

from sc4pimx.ATCReader import ATC
from sc4pimx.S3DViewer import S3DViewer
from sc4pimx.SC4DatTools import SC4Entry


def plain(values):
    return (np.round(np.asarray(values, dtype=float), 6) + 0.0).tolist()


class Primitives:
    def __init__(self, log):
        self.log = log

    def quad(self, points, mvp, *, colors=None, **options):
        self.log.append(("background", plain(points), plain(mvp), plain(colors)))

    def draw(self, mode, positions, mvp, *, colors=None, **options):
        self.log.append(("lines", int(mode), plain(positions), plain(colors)))


class Renderer:
    def __init__(self, log):
        self.primitives = Primitives(log)


class Canvas:
    def __init__(self, size, pan=(0, 0)):
        self.log = []
        self.renderer = Renderer(self.log)
        self.size = size
        self.dx, self.dy = pan

    def GetClientSize(self):
        return self.size

    def GetPhysicalSize(self):
        return self.size

    def SwapBuffers(self):
        self.log.append("swap")

    def Refresh(self, erase):
        self.log.append(("refresh", erase))


class Mesh:
    def __init__(self, log, low, high):
        self.log = log
        self.minx, self.miny, self.minz = low
        self.maxx, self.maxy, self.maxz = high
        self.bboxX, self.bboxY, self.bboxZ = (b - a for a, b in zip(low, high))

    def draw(self, holder, program, lighting, *, mvp, normal_matrix):
        self.log.append(("mesh", plain(mvp), plain(normal_matrix)))


class NoSheet:
    def getEntry(self, t, g, i):
        return None


def fix_zoom(viewer, tmp_path):
    content = struct.pack("12I", *range(1, 13))
    path = tmp_path / "prop.atc"
    path.write_bytes(content)
    entry = SC4Entry(struct.pack("IIIII", 0x29A5D1EC, 1, 2, 0, len(content)), 0, str(path))
    ATC(entry, NoSheet()).draw(viewer, "", 4, 0)


def scenario_best_fit_off_centre_mesh_wide_canvas():
    canvas = Canvas((640, 480))
    viewer = S3DViewer(Mesh(canvas.log, (2.0, -1.0, 5.0), (10.0, 3.0, 25.0)), canvas)
    viewer.on_draw()
    return canvas.log, plain([viewer.posx, viewer.posy, viewer.posz]), viewer.rx, viewer.ry, viewer.rz


def scenario_best_fit_flat_and_tall_mesh_tall_canvas():
    canvas = Canvas((100, 900))
    viewer = S3DViewer(Mesh(canvas.log, (-0.5, 0.0, 0.0), (0.5, 100.0, 0.0)), canvas)
    viewer.render_frame(viewport_size=(300, 200))
    return canvas.log, plain([viewer.posx, viewer.posy, viewer.posz])


def scenario_fixed_zoom_with_pan_two_frames(tmp_path):
    canvas = Canvas((400, 200), pan=(-12, 8))
    viewer = S3DViewer(Mesh(canvas.log, (-8.0, 0.0, -8.0), (8.0, 16.0, 8.0)), canvas)
    viewer.reinitialize()
    fix_zoom(viewer, tmp_path)
    viewer.render_frame()
    viewer.render_frame()
    return canvas.log, plain([viewer.posx, viewer.posy, viewer.posz]), canvas.dx, canvas.dy


def scenario_fixed_zoom_empty_canvas(tmp_path):
    canvas = Canvas((0, 0))
    viewer = S3DViewer(Mesh(canvas.log, (-1.0, 0.0, -1.0), (1.0, 2.0, 1.0)), canvas)
    viewer.reinitialize()
    fix_zoom(viewer, tmp_path)
    viewer.render_frame()
    return canvas.log


def scenario_no_mesh_on_draw():
    canvas = Canvas((256, 256))
    viewer = S3DViewer(None, canvas)
    viewer.reinitialize()
    viewer.on_draw()
    viewer.draw_background(viewport_size=(0, 0))
    return canvas.log
