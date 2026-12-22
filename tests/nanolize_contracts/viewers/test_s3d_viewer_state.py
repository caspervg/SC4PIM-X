from sc4pimx.S3DShaders import DAY_PRESET, NIGHT_PRESET
from sc4pimx.S3DTexturesHolder import S3DTexturesHolder
from sc4pimx.S3DViewer import S3DViewer


class Canvas:
    def __init__(self):
        self.refreshed = []

    def Refresh(self, erase):
        self.refreshed.append(erase)


class Mesh:
    minx, maxx = -2.0, 6.0
    miny, maxy = 1.0, 9.0
    minz, maxz = 3.0, 4.0


def test_new_viewer_attaches_itself_to_the_canvas_with_day_defaults():
    canvas = Canvas()
    mesh = Mesh()

    viewer = S3DViewer(mesh, canvas)

    assert canvas.displayer == viewer
    assert viewer.openGLCanvas == canvas
    assert viewer.s3d_mesh == mesh
    assert isinstance(viewer.s3d_textures_holder, S3DTexturesHolder)
    assert viewer.s3d_textures_holder.glCanvas == canvas
    assert (viewer.use_best_fit, viewer.useBestFit) == (True, True)
    assert viewer.zoom == 4
    assert (viewer.angle_mul, viewer.angleMul) == (1, 1)
    assert (viewer.pre_angle, viewer.preAngle) == (0, 0)
    assert viewer.drawAxis is True
    assert viewer.shader_program is None
    assert (viewer.is_night, viewer.is_prelit) == (False, False)
    assert viewer.lighting_state == DAY_PRESET
    assert canvas.refreshed == []


def test_zoom_scales_double_per_zoom_level():
    assert S3DViewer.zoomScale == [0.0625, 0.125, 0.25, 0.5, 1]


def test_night_and_prelit_toggles_report_changes_and_update_the_lighting():
    viewer = S3DViewer(None, Canvas())
    day = dict(DAY_PRESET)
    night = dict(NIGHT_PRESET)

    assert viewer.set_night_mode(False) is False
    assert viewer.set_night_mode(1) is True
    assert viewer.is_night is True
    assert viewer.lighting_state == {**night, "prelit": False}
    assert viewer.set_night_mode(True) is False

    assert viewer.set_prelit("x") is True
    assert viewer.is_prelit is True
    assert viewer.lighting_state == {**night, "prelit": True}
    assert viewer.set_prelit(True) is False

    assert viewer.set_night_mode(0) is True
    assert viewer.lighting_state == {**day, "prelit": True}
    assert viewer.set_prelit(None) is True
    assert viewer.lighting_state == {**day, "prelit": False}
    # the shared presets are left as they were
    assert DAY_PRESET == day
    assert NIGHT_PRESET == night


def test_refresh_reattaches_the_viewer_and_passes_the_erase_flag():
    canvas = Canvas()
    first = S3DViewer(None, canvas)
    second = S3DViewer(None, canvas)
    assert canvas.displayer == second

    first.refresh(False)

    assert canvas.displayer == first
    second.refresh(True)
    assert canvas.displayer == second
    assert canvas.refreshed == [False, True]


def test_reinitialize_aims_at_the_bottom_centre_of_the_mesh():
    canvas = Canvas()
    viewer = S3DViewer(Mesh(), canvas)
    S3DViewer(None, canvas)

    viewer.reinitialize()

    assert canvas.displayer == viewer
    assert (viewer.posx, viewer.posy, viewer.posz) == (2.0, 1.0, 3.5)


def test_reinitialize_without_a_mesh_only_reattaches():
    canvas = Canvas()
    viewer = S3DViewer(None, canvas)
    S3DViewer(None, canvas)

    assert viewer.reinitialize() is None
    assert canvas.displayer == viewer
    assert canvas.refreshed == []
