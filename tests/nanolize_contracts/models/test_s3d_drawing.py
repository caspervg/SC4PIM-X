"""Drawing a mesh: what S3D asks of the shader and texture holder it is given,
and what it puts on the screen.

The holder is an S3DTexturesHolder that records the texture calls; the viewer and
canvas are recording objects passed as arguments. Draws run in Mesa's surfaceless
EGL context, which needs no display and no GPU.
"""
import os
import struct

# PyOpenGL picks its window system when it is first imported.
PREVIOUS_PLATFORM = os.environ.get("PYOPENGL_PLATFORM")
os.environ["PYOPENGL_PLATFORM"] = "egl"
from OpenGL import EGL, GL, platform  # noqa: E402

if PREVIOUS_PLATFORM is None:
    del os.environ["PYOPENGL_PLATFORM"]
else:
    os.environ["PYOPENGL_PLATFORM"] = PREVIOUS_PLATFORM

import numpy  # noqa: E402
import pytest  # noqa: E402

from sc4pimx.S3DReader import S3D  # noqa: E402
from sc4pimx.S3DShaders import (  # noqa: E402
    DAY_PRESET,
    MAX_S3D_INSTANCES,
    SC4LightingProgram,
    SC4ShadowProgram,
)
from sc4pimx.S3DTexturesHolder import S3DTexturesHolder  # noqa: E402
from sc4pimx.SC4Constants import FSH_TYPE, NETWORK_FSH_GROUP, NETWORK_S3D_GROUP  # noqa: E402
from sc4pimx.SC4DatTools import SC4Entry  # noqa: E402

GROUP = 0x5A1B2C3D


def chunk(tag, payload):
    return tag + struct.pack("<I", len(payload) + 8) + payload


def material(flags, textures, src=4, dst=5):
    data = struct.pack("<IBBBBHIBB", flags, 2, 3, src, dst, 0xFFFF, 0, 0, len(textures))
    for texture_id in textures:
        data += struct.pack("<IBBBBHHB", texture_id, 1, 0, 1, 0, 0, 0, 0)
    return data


def model(materials, meshes):
    """A wall in the x/y plane; *meshes* lists each mesh's material number per frame."""
    body = chunk(b"HEAD", struct.pack("<HH", 1, 5))
    vert = struct.pack("<HHI", 0, 3, 2)
    for x, y, u, v in ((0, 0, 0, 0), (2, 0, 1, 0), (0, 4, 0, 1)):
        vert += struct.pack("<5f", x, y, 0, u, v)
    body += chunk(b"VERT", struct.pack("<I", 1) + vert)
    body += chunk(b"INDX", struct.pack("<IHHH3H", 1, 0, 2, 3, 0, 1, 2))
    body += chunk(b"PRIM", struct.pack("<IHIII", 1, 1, 0, 0, 3))
    body += chunk(b"MATS", struct.pack("<I", len(materials)) + b"".join(materials))
    frame_count = len(meshes[0]) if meshes else 1
    anim = struct.pack("<HHHIfH", frame_count, 10 if frame_count > 1 else 0, 1, 0, 0.0, len(meshes))
    for frames in meshes:
        anim += struct.pack("<BB", 2, 0) + b"m\x00"
        for mats_block in frames:
            anim += struct.pack("<HHHH", 0, 0, 0, mats_block)
    body += chunk(b"ANIM", anim)
    return b"3DMD" + struct.pack("<I", len(body) + 8) + body


def mesh_for(tmp_path, content, group=GROUP, name="model.dat"):
    path = tmp_path / name
    path.write_bytes(content)
    header = struct.pack("<5I", 0x5AD0E817, group, 0x10632000, 0, len(content))
    return S3D(SC4Entry(header, 0, str(path)))


class Dat:
    def __init__(self, *present):
        self.present = set(present)

    def getEntry(self, type_id, group, instance):
        key = (type_id, group, instance)
        return key if key in self.present else None


class Canvas:
    def __init__(self):
        self.delays = []

    def SetCurrent(self):
        pass

    def request_animation(self, delay):
        self.delays.append(delay)


class Holder(S3DTexturesHolder):
    """Records the texture calls. *texture* is a GL texture bound for every key."""

    def __init__(self, missing=(), texture=None):
        super().__init__(Canvas())
        self.missing = set(missing)
        self.texture = texture
        self.precached = []
        self.bound = []

    def PrecacheTex(self, key, day_entry, night_entry=None):
        self.precached.append((key, day_entry, night_entry))

    def SetCurrentTex(self, key, layer=0, min_filter=None, mag_filter=None, wrap_s=None, wrap_t=None):
        self.bound.append((key, min_filter, mag_filter, wrap_s, wrap_t))
        if key[1] in self.missing:
            return None
        if self.texture is not None:
            GL.glBindTexture(GL.GL_TEXTURE_2D, self.texture)
        return (1, 1)


class Shader:
    def __init__(self):
        self.batches = []
        self.materials = []
        self.uv_bounds = []
        self.unbound = 0

    def bind_instanced(self, lighting_state, mvps, normal_matrices=None):
        self.batches.append((lighting_state, mvps, normal_matrices))

    def set_material(self, **values):
        self.materials.append(values)

    def set_uv_bounds(self, bounds):
        self.uv_bounds.append(tuple(bounds))

    def unbind(self):
        self.unbound += 1


@pytest.fixture
def gl_context():
    previous = os.environ.get("EGL_PLATFORM")
    os.environ["EGL_PLATFORM"] = "surfaceless"
    display = EGL.eglGetDisplay(EGL.EGL_DEFAULT_DISPLAY)
    major, minor = EGL.EGLint(), EGL.EGLint()
    assert EGL.eglInitialize(display, major, minor)
    if previous is None:
        del os.environ["EGL_PLATFORM"]
    else:
        os.environ["EGL_PLATFORM"] = previous
    EGL.eglBindAPI(EGL.EGL_OPENGL_API)
    wanted = (EGL.EGLint * 5)(
        EGL.EGL_SURFACE_TYPE, EGL.EGL_PBUFFER_BIT,
        EGL.EGL_RENDERABLE_TYPE, EGL.EGL_OPENGL_BIT, EGL.EGL_NONE,
    )
    configs, count = (EGL.EGLConfig * 1)(), EGL.EGLint()
    assert EGL.eglChooseConfig(display, wanted, configs, 1, count)
    version = (EGL.EGLint * 7)(
        EGL.EGL_CONTEXT_MAJOR_VERSION, 3, EGL.EGL_CONTEXT_MINOR_VERSION, 3,
        EGL.EGL_CONTEXT_OPENGL_PROFILE_MASK, EGL.EGL_CONTEXT_OPENGL_CORE_PROFILE_BIT,
        EGL.EGL_NONE,
    )
    context = EGL.eglCreateContext(display, configs[0], EGL.EGL_NO_CONTEXT, version)
    assert EGL.eglMakeCurrent(display, EGL.EGL_NO_SURFACE, EGL.EGL_NO_SURFACE, context)
    usable = bool(platform.PLATFORM.GetCurrentContext())
    if usable:
        make_screen(8, 8)  # a surfaceless context has no framebuffer of its own
        yield
    EGL.eglMakeCurrent(display, EGL.EGL_NO_SURFACE, EGL.EGL_NO_SURFACE, EGL.EGL_NO_CONTEXT)
    EGL.eglDestroyContext(display, context)
    if not usable:
        pytest.skip("PyOpenGL was loaded for another window system before this file")


def make_screen(width, height):
    framebuffer = GL.glGenFramebuffers(1)
    GL.glBindFramebuffer(GL.GL_FRAMEBUFFER, framebuffer)
    color = GL.glGenRenderbuffers(1)
    GL.glBindRenderbuffer(GL.GL_RENDERBUFFER, color)
    GL.glRenderbufferStorage(GL.GL_RENDERBUFFER, GL.GL_RGBA8, width, height)
    GL.glFramebufferRenderbuffer(GL.GL_FRAMEBUFFER, GL.GL_COLOR_ATTACHMENT0, GL.GL_RENDERBUFFER, color)
    GL.glViewport(0, 0, width, height)


def clear_screen():
    GL.glClearColor(0.0, 0.0, 0.0, 0.0)
    GL.glClear(GL.GL_COLOR_BUFFER_BIT)


def read_screen(width, height):
    """RGBA values, indexed [row from the bottom, column]."""
    data = GL.glReadPixels(0, 0, width, height, GL.GL_RGBA, GL.GL_UNSIGNED_BYTE)
    return numpy.frombuffer(data, dtype=numpy.uint8).reshape(height, width, 4)


def texture_2x2(*texels):
    """Texels in the order (u, v) = low low, high low, low high, high high."""
    texture = GL.glGenTextures(1)
    GL.glBindTexture(GL.GL_TEXTURE_2D, texture)
    GL.glTexImage2D(GL.GL_TEXTURE_2D, 0, GL.GL_RGBA8, 2, 2, 0, GL.GL_RGBA, GL.GL_UNSIGNED_BYTE,
                    bytes(value for texel in texels for value in texel))
    GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_MIN_FILTER, GL.GL_NEAREST)
    GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_MAG_FILTER, GL.GL_NEAREST)
    return texture


def onto_screen(row_x, row_y, row_z=(0, 0, 0, 0)):
    return numpy.array((row_x, row_y, row_z, (0, 0, 0, 1)), dtype=numpy.float32)


class RecordingShadowProgram(SC4ShadowProgram):
    def __init__(self):
        super().__init__()
        self.materials = []
        self.uv_bounds = []
        self.unbound = 0

    def set_material(self, **values):
        self.materials.append(values)
        super().set_material(**values)

    def set_uv_bounds(self, bounds):
        self.uv_bounds.append(tuple(bounds))
        super().set_uv_bounds(bounds)

    def unbind(self):
        self.unbound += 1
        super().unbind()


LIGHT = ((0.0, -1.0, 1.0), 0.0)
OPAQUE = 0
CUTOUT = 0x01
GLOW = 0x10


def test_le_init_precaches_each_texture_once_with_its_night_sibling(tmp_path):
    materials = [material(OPAQUE, (0x100,)), material(OPAQUE, (0x200,)), material(OPAQUE, ())]
    mesh = mesh_for(tmp_path, model(materials, [[0, 1], [0, 2], [9, 0]]))
    dat = Dat(
        (FSH_TYPE, GROUP, 0x100), (FSH_TYPE, GROUP, 0x8100),
        (FSH_TYPE, NETWORK_FSH_GROUP, 0x200), (FSH_TYPE, NETWORK_FSH_GROUP, 0x100),
    )
    holder = Holder()

    mesh.LEInit(dat, holder)

    assert holder.precached == [
        ((GROUP, 0x100), (FSH_TYPE, GROUP, 0x100), (FSH_TYPE, GROUP, 0x8100)),
        ((NETWORK_FSH_GROUP, 0x200), (FSH_TYPE, NETWORK_FSH_GROUP, 0x200), None),
    ]


def test_le_init_keeps_the_own_group_for_a_texture_found_nowhere(tmp_path):
    mesh = mesh_for(tmp_path, model([material(OPAQUE, (0x100,))], [[0]]))
    holder = Holder()

    mesh.LEInit(Dat(), holder)

    assert holder.precached == [((GROUP, 0x100), None, None)]


@pytest.mark.parametrize("group", [NETWORK_S3D_GROUP, NETWORK_FSH_GROUP])
def test_le_init_takes_network_textures_from_the_network_group_only(tmp_path, group):
    mesh = mesh_for(tmp_path, model([material(OPAQUE, (0x100,))], [[0]]), group=group)
    holder = Holder()

    mesh.LEInit(Dat((FSH_TYPE, group, 0x100)), holder)

    day = (FSH_TYPE, group, 0x100) if group == NETWORK_FSH_GROUP else None
    assert holder.precached == [((NETWORK_FSH_GROUP, 0x100), day, None)]


def test_le_init_without_an_entry_does_nothing():
    holder = Holder()

    assert S3D(None).LEInit(Dat(), holder) is None
    assert holder.precached == []


@pytest.mark.parametrize("mvps, normals", [
    ([], None),
    ([None] * (MAX_S3D_INSTANCES + 1), None),
    ([None, None], [None]),
])
def test_a_bad_instance_batch_is_refused(mvps, normals):
    shader = Shader()

    with pytest.raises(ValueError) as error:
        S3D(None).draw_instanced(Holder(), shader, None, mvps, normals)

    assert str(error.value) == "S3D instance batch must contain 1..%d matching transforms" % MAX_S3D_INSTANCES
    assert shader.batches == []


def test_a_mesh_without_an_entry_or_not_yet_read_draws_nothing(tmp_path):
    shader = Shader()
    unread = mesh_for(tmp_path, model([material(OPAQUE, ())], [[0]]))

    assert S3D(None).draw(Holder(), shader, None, "mvp", "normal") is None
    assert unread.draw_instanced(Holder(), shader, None, ["mvp"] * MAX_S3D_INSTANCES) is None
    assert shader.batches == []
    assert shader.unbound == 0


def test_draw_binds_one_instance_and_draws_the_geometry(tmp_path, gl_context):
    mesh = mesh_for(tmp_path, model([material(CUTOUT, (0x100,))], [[0]]))
    holder = Holder()
    mesh.LEInit(Dat(), holder)
    shader = Shader()

    mesh.draw(holder, shader, "light", "mvp", "normal")

    assert shader.batches == [("light", ["mvp"], ["normal"])]
    assert holder.bound == [((GROUP, 0x100), 0, 1, 1, 0)]
    assert shader.materials == [{
        "alpha_func": 2, "alpha_threshold": 1.0, "textured": True, "emissive": False, "night": False,
    }]
    assert shader.unbound == 1

    # The same draw with the lighting shader: the wall's triangle, x 0..2 and y 0..4,
    # fills the screen below its diagonal, with u along x and v along y.
    make_screen(8, 4)
    clear_screen()
    holder.texture = texture_2x2((255, 0, 0, 255), (0, 255, 0, 255), (0, 0, 255, 255), (255, 255, 0, 255))
    wall_to_screen = onto_screen((1, 0, 0, -1), (0, 0.5, 0, -1))

    mesh.draw(holder, SC4LightingProgram(), DAY_PRESET, wall_to_screen, numpy.eye(3))

    screen = read_screen(8, 4)

    def channels(column, row):
        return tuple(bool(value) for value in screen[row, column])

    assert channels(1, 0) == (True, False, False, True)  # low u, low v
    assert channels(5, 0) == (False, True, False, True)  # high u, low v
    assert channels(1, 2) == (False, False, True, True)  # low u, high v
    assert channels(6, 3) == (False, False, False, False)  # beyond the diagonal
    assert channels(7, 1) == (False, False, False, False)


def test_keep_bound_leaves_the_shader_bound(tmp_path, gl_context):
    mesh = mesh_for(tmp_path, model([material(OPAQUE, ())], [[0]]))
    mesh.ReadFile()
    shader = Shader()

    mesh.draw_instanced(Holder(), shader, None, ["a", "b"], keep_bound=True)
    assert shader.unbound == 0
    mesh.draw_instanced(Holder(), shader, None, ["a", "b"])

    assert shader.unbound == 1
    assert shader.batches == [(None, ["a", "b"], None)] * 2


def test_blended_meshes_are_drawn_after_opaque_ones(tmp_path, gl_context):
    materials = [material(GLOW, (0x100,)), material(OPAQUE, (0x200,)), material(OPAQUE, ())]
    mesh = mesh_for(tmp_path, model(materials, [[0], [1], [2]]))
    holder = Holder()
    mesh.LEInit(Dat(), holder)
    shader = Shader()

    mesh.draw(holder, shader, None, "mvp", "normal")
    mesh.draw(holder, shader, None, "mvp", "normal")

    drawn = [(m["textured"], m["emissive"], m["alpha_func"]) for m in shader.materials]
    assert drawn == [(True, False, 7), (False, False, 7), (True, True, 7)] * 2
    assert [bound[0][1] for bound in holder.bound] == [0x200, 0x100] * 2


def test_a_shadow_without_a_projection_draws_nothing(tmp_path, gl_context):
    mesh = mesh_for(tmp_path, model([material(OPAQUE, (0x100,))], [[0]]))
    holder = Holder(texture=texture_2x2(*[(255, 255, 255, 255)] * 4))
    mesh.LEInit(Dat(), holder)
    shader = RecordingShadowProgram()
    # Both the wall itself (height y) and its shadow on the ground (depth z) would be seen.
    either_to_screen = onto_screen((1, 0, 0, -1), (0, 0.5, 0.5, -1))
    make_screen(8, 8)
    clear_screen()
    # Leave the program ready to colour whatever might be drawn with it.
    shader.bind_instanced(None, [either_to_screen])
    shader.set_material(alpha_func=7, textured=False)
    shader.unbind()
    shader.materials.clear()
    shader.unbound = 0

    mesh.draw(holder, shader, None, either_to_screen, "normal", shadow=True)
    assert shader.unbound == 1
    mesh.draw_instanced(holder, shader, None, [either_to_screen], shadow=True, keep_bound=True)

    assert shader.unbound == 1
    assert shader.materials == []
    assert not read_screen(8, 8).any()


def test_shadows_follow_the_projection_each_time_it_changes(tmp_path, gl_context):
    mesh = mesh_for(tmp_path, model([material(CUTOUT, (0x100,))], [[0]]))
    opaque, clear = (255, 255, 255, 255), (0, 0, 0, 0)
    # Only low u, low v casts, so the covered quarter shows how the texture lies.
    holder = Holder(texture=texture_2x2(opaque, clear, clear, clear))
    mesh.LEInit(Dat(), holder)
    shader = RecordingShadowProgram()
    other = ((0.0, -1.0, -1.0), -2.0)
    # Each view shows x 0..2 and the ground the shadow lies on: z 0..4 at y = 0,
    # and z -6..-2 at y = -2. Anything more than 1 off that height is clipped away.
    first_view = onto_screen((1, 0, 0, -1), (0, 0, 0.5, -1), (0, 1, 0, 0))
    second_view = onto_screen((1, 0, 0, -1), (0, 0, 0.5, 2), (0, 1, 0, 2))
    near_z = numpy.zeros((8, 8), dtype=bool)
    near_z[:4, :4] = True  # v grows with z
    far_z = numpy.zeros((8, 8), dtype=bool)
    far_z[4:, :4] = True  # v falls with z
    make_screen(8, 8)

    for projection, view, expected in (
        (LIGHT, first_view, near_z), (LIGHT, first_view, near_z),
        (other, second_view, far_z), (LIGHT, first_view, near_z),
    ):
        clear_screen()
        mesh.draw(holder, shader, None, view, "normal", shadow=True, shadow_projection=projection)
        numpy.testing.assert_array_equal(read_screen(8, 8)[:, :, 3] > 0, expected)

    assert shader.uv_bounds == [(0.0, 0.0, 1.0, 1.0)] * 4


def test_only_textured_casting_meshes_throw_a_shadow(tmp_path, gl_context):
    materials = [
        material(OPAQUE, (0x100,)),           # casts
        material(GLOW, (0x200,), src=1, dst=1),  # additive glow
        material(OPAQUE, (0x300,)),           # texture not loaded yet
        material(OPAQUE, ()),                 # no texture
        material(GLOW, (0x400,)),             # ordinary alpha blending casts
        material(CUTOUT, (0x500,)),           # keeps its own alpha test
    ]
    mesh = mesh_for(tmp_path, model(materials, [[n] for n in range(6)]))
    holder = Holder(missing={0x300})
    mesh.LEInit(Dat(), holder)
    shader = Shader()

    mesh.draw(holder, shader, None, "mvp", "normal", shadow=True, shadow_projection=LIGHT)

    tests = [(m["alpha_func"], m["alpha_threshold"], m["emissive"], m["textured"]) for m in shader.materials]
    assert tests == [(7, 1.0, False, True), (2, 1.0, False, True), (4, 1.0 / 255.0, True, True)]


def test_animation_advances_by_elapsed_time_and_loops(tmp_path):
    mesh = mesh_for(tmp_path, model([material(OPAQUE, ())], [[0, 0, 0]]))
    mesh.ReadFile()
    holder = Holder()

    def draw_at(seconds):
        # A shadow pass without a projection still advances the animation.
        mesh.draw(holder, Shader(), None, "mvp", "normal", shadow=True, frame_time=seconds)
        return mesh.currentFrame

    assert draw_at(100.0) == 0
    assert getattr(mesh, "_lastFrameTime") == 100.0
    assert draw_at(100.05) == 0
    assert draw_at(100.25) == 2
    assert getattr(mesh, "_lastFrameTime") == pytest.approx(100.2)
    assert draw_at(100.25) == 2  # the same time again
    assert draw_at(100.35) == 0  # past the last frame
    assert draw_at(100.75) == 1  # four steps at once
    assert holder.glCanvas.delays == [100] * 6


def test_a_single_frame_model_asks_for_no_animation(tmp_path, gl_context):
    mesh = mesh_for(tmp_path, model([material(OPAQUE, ())], [[0]]))
    mesh.ReadFile()
    holder = Holder()

    mesh.draw(holder, Shader(), None, "mvp", "normal", frame_time=5.0)

    assert holder.glCanvas.delays == []
    assert mesh.currentFrame == 0
    assert getattr(mesh, "_lastFrameTime") is None


class Viewer:
    def __init__(self, shown=None):
        self.s3d_mesh = shown
        self.s3d_textures_holder = Holder()
        self.calls = []

    def reinitialize(self):
        self.calls.append(("reinitialize", self.s3d_mesh))

    def refresh(self, value):
        self.calls.append(("refresh", value))


class Shown:
    def __init__(self):
        self.freed = []

    def free_3d(self, holder):
        self.freed.append(holder)


def test_initialize_replaces_the_mesh_in_the_viewer_once(tmp_path):
    mesh = mesh_for(tmp_path, model([material(OPAQUE, (0x100,))], [[0]]))
    previous = Shown()
    viewer = Viewer(previous)

    mesh.initialize(Dat(), viewer)

    assert previous.freed == [viewer.s3d_textures_holder]
    assert viewer.s3d_mesh == mesh
    assert [item[0] for item in viewer.s3d_textures_holder.precached] == [(GROUP, 0x100)]
    assert viewer.calls == [("reinitialize", mesh), ("refresh", False)]

    mesh.initialize(Dat(), viewer)

    assert previous.freed == [viewer.s3d_textures_holder]
    assert len(viewer.s3d_textures_holder.precached) == 1
    assert viewer.calls == [("reinitialize", mesh), ("refresh", False)]


def test_initialize_without_an_entry_frees_the_old_mesh_and_refreshes():
    previous = Shown()
    viewer = Viewer(previous)

    S3D(None).initialize(Dat(), viewer)

    assert previous.freed == [viewer.s3d_textures_holder]
    assert viewer.s3d_mesh == previous
    assert viewer.calls == [("reinitialize", previous), ("refresh", False)]
