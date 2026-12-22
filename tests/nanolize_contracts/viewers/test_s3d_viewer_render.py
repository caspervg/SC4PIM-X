import itertools
import struct

import numpy as np
import pytest

from sc4pimx.ATCReader import ATC
from sc4pimx.S3DShaders import DAY_PRESET
from sc4pimx.S3DViewer import S3DViewer
from sc4pimx.SC4DatTools import SC4Entry


class Primitives:
    def __init__(self, log):
        self.log = log
        self.quads = []
        self.lines = []

    def quad(self, points, mvp, **options):
        self.log.append("background")
        self.quads.append((points, mvp, options))

    def draw(self, mode, positions, mvp, **options):
        self.log.append("axes")
        self.lines.append((positions, mvp, options))


class Renderer:
    def __init__(self, log):
        self.primitives = Primitives(log)
        self.programs = []

    def register(self, program):
        self.programs.append(program)
        return program


class Canvas:
    def __init__(self, size=(400, 200), pan=(0, 0)):
        self.log = []
        self.renderer = Renderer(self.log)
        self.size = size
        self.dx, self.dy = pan

    def SetCurrent(self):
        self.log.append("current")

    def GetClientSize(self):
        return self.size

    def GetPhysicalSize(self):
        return self.size

    def SwapBuffers(self):
        self.log.append("swap")

    def Refresh(self, erase):
        pass


class Mesh:
    minx, maxx = -8.0, 8.0
    miny, maxy = 0.0, 32.0
    minz, maxz = -4.0, 4.0
    bboxX, bboxY, bboxZ = 16.0, 32.0, 8.0

    def __init__(self, log):
        self.log = log
        self.draws = []

    def draw(self, holder, program, lighting, *, mvp, normal_matrix):
        self.log.append("mesh")
        self.draws.append((holder, program, lighting, mvp, normal_matrix))


class NoSheet:
    def getEntry(self, t, g, i):
        return None


def switch_off_best_fit(viewer, tmp_path):
    """Drawing an ATC at a zoom level leaves the viewer at its fixed zoom; this one has no sheet to show."""
    content = struct.pack("12I", *range(1, 13))
    path = tmp_path / "prop.atc"
    path.write_bytes(content)
    entry = SC4Entry(struct.pack("IIIII", 0x29A5D1EC, 1, 2, 0, len(content)), 0, str(path))
    ATC(entry, NoSheet()).draw(viewer, "", 4, 0)
    assert (viewer.use_best_fit, viewer.useBestFit) == (False, False)


def corners(mesh):
    return np.array([(x, y, z, 1.0) for x, y, z in itertools.product(
        (mesh.minx, mesh.maxx), (mesh.miny, mesh.maxy), (mesh.minz, mesh.maxz))])


def test_without_a_mesh_only_the_background_is_drawn():
    canvas = Canvas()

    S3DViewer(None, canvas).render_frame()

    assert canvas.log == ["background"]
    points, mvp = canvas.renderer.primitives.quads[0][:2]
    # the background quad covers the whole clip square
    clip = np.array([(*p, 1.0) for p in points]) @ np.asarray(mvp).T
    assert sorted(map(tuple, clip[:, :2].tolist())) == [(-1, -1), (-1, 1), (1, -1), (1, 1)]


def test_on_draw_presents_the_frame_after_drawing_it():
    canvas = Canvas()
    mesh = Mesh(canvas.log)

    S3DViewer(mesh, canvas).on_draw()

    assert canvas.log == ["background", "axes", "mesh", "swap"]


def test_best_fit_centres_the_mesh_and_leaves_a_ten_percent_margin():
    canvas = Canvas()
    mesh = Mesh(canvas.log)
    viewer = S3DViewer(mesh, canvas)

    viewer.render_frame()

    [(holder, program, lighting, mvp, normal)] = mesh.draws
    assert holder == viewer.s3d_textures_holder
    assert program is None
    assert lighting == {**DAY_PRESET, "prelit": False}
    assert np.asarray(normal).shape == (3, 3)
    clip = corners(mesh) @ np.asarray(mvp).T
    low, high = clip[:, :2].min(axis=0), clip[:, :2].max(axis=0)
    np.testing.assert_allclose(low + high, [0, 0], atol=1e-5)
    assert max(high - low) == pytest.approx(2 / 1.1, abs=1e-5)


def test_fixed_zoom_shows_twenty_units_per_four_hundred_pixels(tmp_path):
    canvas = Canvas(size=(800, 400))
    mesh = Mesh(canvas.log)
    viewer = S3DViewer(mesh, canvas)
    viewer.reinitialize()

    switch_off_best_fit(viewer, tmp_path)
    viewer.render_frame()

    mvp = np.asarray(mesh.draws[0][3])
    # 800x400 pixels are 80x40 units wide, so one unit is 1/40 and 1/20 of the clip half-width
    assert np.linalg.norm(mvp[0, :3]) == pytest.approx(1 / 40, rel=1e-5)
    assert np.linalg.norm(mvp[1, :3]) == pytest.approx(1 / 20, rel=1e-5)
    # the bottom centre of the mesh is in the middle of the view
    np.testing.assert_allclose((mvp @ (0.0, 0.0, 0.0, 1.0))[:2], [0, 0], atol=1e-6)


def test_fixed_zoom_applies_the_canvas_pan_once(tmp_path):
    canvas = Canvas(pan=(40, 20))
    mesh = Mesh(canvas.log)
    viewer = S3DViewer(mesh, canvas)
    viewer.reinitialize()
    switch_off_best_fit(viewer, tmp_path)

    viewer.render_frame()

    assert (canvas.dx, canvas.dy) == (0, 0)
    assert (viewer.posx, viewer.posy) == (-10.0, 5.0)
    viewer.render_frame()
    assert (viewer.posx, viewer.posy) == (-10.0, 5.0)


def test_axes_and_bounding_box_are_drawn_with_the_mesh_matrix():
    canvas = Canvas()
    mesh = Mesh(canvas.log)

    S3DViewer(mesh, canvas).render_frame()

    [(positions, mvp, options)] = canvas.renderer.primitives.lines
    np.testing.assert_allclose(mvp, mesh.draws[0][3])
    assert len(positions) == len(options["colors"]) == 30
    assert [tuple(p) for p in positions[:6]] == [
        (0, 0, 0), (32, 0, 0), (0, 0, 0), (0, 64, 0), (0, 0, 0), (0, 0, 16)]
    edges = {frozenset((tuple(positions[i]), tuple(positions[i + 1]))) for i in range(6, 30, 2)}
    # the box spans the mesh's smallest and largest corner: an edge joins two corners differing on one axis
    box = itertools.product((mesh.minx, mesh.maxx), (mesh.miny, mesh.maxy), (mesh.minz, mesh.maxz))
    assert edges == {frozenset((a, b)) for a, b in itertools.combinations(box, 2)
                     if sum(p != q for p, q in zip(a, b)) == 1}

