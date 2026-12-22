"""Inputs at the edges of the S3D reader and of drawing."""
import os
import struct

# PyOpenGL picks its window system when it is first imported.
PREVIOUS_PLATFORM = os.environ.get("PYOPENGL_PLATFORM")
os.environ["PYOPENGL_PLATFORM"] = "egl"
from OpenGL import EGL, GL  # noqa: E402

if PREVIOUS_PLATFORM is None:
    del os.environ["PYOPENGL_PLATFORM"]
else:
    os.environ["PYOPENGL_PLATFORM"] = PREVIOUS_PLATFORM

import numpy  # noqa: E402

from sc4pimx.S3DReader import S3D, project_shadow_decal  # noqa: E402
from sc4pimx.S3DTexturesHolder import S3DTexturesHolder  # noqa: E402


class Entry:
    tgi = (0x5AD0E817, 0x5A1B2C3D, 0x00000042)
    fileName = "test.dat"

    def __init__(self, content):
        self.content = content
        self.rawContent = None

    def read_file(self, sc4, readWhole=True, decompress=False):
        return True


class Canvas:
    def __init__(self):
        self.delays = []

    def SetCurrent(self):
        pass

    def request_animation(self, delay):
        self.delays.append(delay)


class Holder(S3DTexturesHolder):
    def __init__(self):
        super().__init__(Canvas())

    def SetCurrentTex(self, key, layer=0, min_filter=None, mag_filter=None, wrap_s=None, wrap_t=None):
        return None


class Shader:
    def __init__(self):
        self.materials = []

    def bind_instanced(self, lighting_state, mvps, normal_matrices=None):
        pass

    def set_material(self, **values):
        self.materials.append([values["alpha_func"], values["textured"], values["emissive"]])

    def unbind(self):
        pass


def plain(array):
    return [[round(float(v), 4) + 0.0 for v in row] for row in array]


def chunk(tag, payload):
    return tag + struct.pack("<I", len(payload) + 8) + payload


def head():
    return chunk(b"HEAD", struct.pack("<HH", 1, 5))


def vert(points):
    data = struct.pack("<HHI", 0, len(points), 2)
    for point in points:
        data += struct.pack("<5f", *point, 0.0, 0.0)
    return chunk(b"VERT", struct.pack("<I", 1) + data)


def indx(values):
    return chunk(b"INDX", struct.pack("<IHHH%dH" % len(values), 1, 0, 2, len(values), *values))


def prim(prims):
    data = struct.pack("<IH", 1, len(prims)) + b"".join(struct.pack("<III", *p) for p in prims)
    return chunk(b"PRIM", data)


def mats(count=1, declared=None):
    one = struct.pack("<IBBBBHIBB", 0, 4, 3, 1, 0, 0, 0, 0, 0)
    return chunk(b"MATS", struct.pack("<I", count if declared is None else declared) + one * count)


def anim(frames=1, rate=0, meshes=((0, 0, 0, 0),)):
    body = struct.pack("<HHHIfH", frames, rate, 1, 0, 0.0, len(meshes))
    for blocks in meshes:
        body += struct.pack("<BB", 2, 0) + b"m\x00" + struct.pack("<HHHH", *blocks) * frames
    return chunk(b"ANIM", body)


POINTS = ((0, 0, 0), (2, 0, 0), (0, 2, 0), (2, 2, 1), (9, 9, 9))


def model(*chunks):
    body = b"".join(chunks)
    return b"3DMD" + struct.pack("<I", len(body) + 8) + body


def whole(points=POINTS[:3], values=(0, 1, 2), prims=((0, 0, 3),), **animation):
    return model(head(), vert(points), indx(values), prim(prims), mats(), anim(**animation))


def summary(content):
    mesh = S3D(Entry(content))
    mesh.ReadFile()
    return {
        "vertices": [len(b["positions"]) for b in mesh.vertexBuffers],
        "indices": [count for _, count in mesh.IndexBlocks],
        "prims": mesh.primBlocks,
        "materials": len(mesh.matBlocks),
        "meshes": len(mesh.anims["animatedMeshes"]),
        "bbox": [mesh.bboxX, mesh.bboxY, mesh.bboxZ],
    }


def scenario_empty_content():
    return summary(b"")


def scenario_wrong_header():
    return summary(b"NOPE1234" + head())


def scenario_header_only():
    return summary(model())


def scenario_index_chunk_missing():
    return summary(model(head(), vert(POINTS[:3]), prim([(0, 0, 3)]), mats(), anim()))


def scenario_material_count_reads_into_animation_chunk():
    return summary(model(head(), vert(POINTS[:3]), indx((0, 1, 2)), prim([(0, 0, 3)]),
                         mats(1, declared=2), anim()))


def scenario_junk_before_head_chunk():
    mesh = S3D(Entry(b""))
    rest = mesh.ReadHead(b"junk!" + head() + b"after")
    return [rest, mesh.majorRevision, mesh.minorRevision]


def scenario_junk_past_the_resync_limit():
    try:
        S3D(Entry(b"")).ReadVert(b"j" * 4097 + vert(POINTS[:3]))
    except OSError as error:
        return str(error)
    return "no error"


def scenario_meshes_pointing_at_missing_blocks():
    meshes = ((5, 0, 0, 0), (0, 5, 0, 0), (0, 0, 5, 0), (0, 0, 0, 5), (0, 0, 0, 0))
    mesh = S3D(Entry(whole(meshes=meshes)))
    mesh.ReadFile()
    shader = Shader()
    # A draw that reaches the geometry needs an OpenGL context: Mesa's surfaceless
    # EGL gives one without a display or a GPU.
    previous = os.environ.get("EGL_PLATFORM")
    os.environ["EGL_PLATFORM"] = "surfaceless"
    display = EGL.eglGetDisplay(EGL.EGL_DEFAULT_DISPLAY)
    major, minor = EGL.EGLint(), EGL.EGLint()
    EGL.eglInitialize(display, major, minor)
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
    EGL.eglChooseConfig(display, wanted, configs, 1, count)
    version = (EGL.EGLint * 7)(
        EGL.EGL_CONTEXT_MAJOR_VERSION, 3, EGL.EGL_CONTEXT_MINOR_VERSION, 3,
        EGL.EGL_CONTEXT_OPENGL_PROFILE_MASK, EGL.EGL_CONTEXT_OPENGL_CORE_PROFILE_BIT,
        EGL.EGL_NONE,
    )
    context = EGL.eglCreateContext(display, configs[0], EGL.EGL_NO_CONTEXT, version)
    EGL.eglMakeCurrent(display, EGL.EGL_NO_SURFACE, EGL.EGL_NO_SURFACE, context)
    try:
        # The context has no framebuffer of its own.
        GL.glBindFramebuffer(GL.GL_FRAMEBUFFER, GL.glGenFramebuffers(1))
        color = GL.glGenRenderbuffers(1)
        GL.glBindRenderbuffer(GL.GL_RENDERBUFFER, color)
        GL.glRenderbufferStorage(GL.GL_RENDERBUFFER, GL.GL_RGBA8, 4, 4)
        GL.glFramebufferRenderbuffer(GL.GL_FRAMEBUFFER, GL.GL_COLOR_ATTACHMENT0, GL.GL_RENDERBUFFER, color)
        mesh.draw(Holder(), shader, None, "mvp", "normal")
    finally:
        EGL.eglMakeCurrent(display, EGL.EGL_NO_SURFACE, EGL.EGL_NO_SURFACE, EGL.EGL_NO_CONTEXT)
        EGL.eglDestroyContext(display, context)
    return shader.materials


def animate(rate, times):
    mesh = S3D(Entry(whole(frames=4, rate=rate)))
    mesh.ReadFile()
    holder = Holder()
    seen = []
    for seconds in times:
        mesh.draw(holder, Shader(), None, "mvp", "normal", shadow=True, frame_time=seconds)
        seen.append([mesh.currentFrame, round(getattr(mesh, "_lastFrameTime"), 4)])
    return [seen, holder.glCanvas.delays]


def scenario_animation_without_a_frame_rate():
    return animate(0, (1.0, 1.25, 1.55))


def scenario_animation_at_thirty_frames_per_second():
    return animate(30, (0.0, 0.05, 0.21))


def scenario_animation_time_going_backwards():
    return animate(10, (5.0, 5.15, 2.0, 5.25))


def scenario_free_mesh_then_read_again_resets_the_animation():
    content = whole(frames=4, rate=10)
    entry = Entry(content)
    mesh = S3D(entry)
    mesh.ReadFile()
    holder = Holder()
    for seconds in (0.0, 0.25):
        mesh.draw(holder, Shader(), None, "mvp", "normal", shadow=True, frame_time=seconds)
    before = mesh.currentFrame
    mesh.FreeMeshOnly(holder)
    entry.content = content
    mesh.ReadFile()
    return [before, mesh.currentFrame, getattr(mesh, "_lastFrameTime")]


def scenario_shadow_fit_of_uvs_that_are_not_affine():
    positions = ((0, 0, 0), (2, 0, 0), (2, 4, 0), (0, 4, 0), (1, 2, 1))
    uvs = ((0, 0), (1, 0), (1, 1), (0, 0.5), (0.9, 0.1))
    quad, quad_uvs, bounds = project_shadow_decal(positions, uvs, (0.5, -1.0, 0.25), 1.0)
    return [plain(quad), plain(quad_uvs), [round(v, 4) for v in bounds]]


def scenario_shadow_of_numpy_arrays_with_light_pointing_up():
    positions = numpy.array(((0, 0, 0), (2, 0, 0), (0, 4, 0)), dtype=numpy.float32)
    uvs = numpy.array(((0, 0), (1, 0), (0, 1)), dtype=numpy.float32)
    quad, quad_uvs, bounds = project_shadow_decal(positions, uvs, numpy.array((0.0, 1.0, 1.0)))
    return [plain(quad), plain(quad_uvs), list(bounds)]
