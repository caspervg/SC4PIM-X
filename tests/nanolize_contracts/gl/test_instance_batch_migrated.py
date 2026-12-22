import os

import numpy
import pytest
from OpenGL import EGL, GL

# The raw entry point records no client pointer, so it works whichever platform PyOpenGL loaded with.
from OpenGL.raw.GL.VERSION.GL_2_0 import glVertexAttribPointer

import sc4pimx.S3DShaders as S3DShaders
import sc4pimx.SC4Matrix as SC4Matrix


@pytest.fixture(autouse=True)
def gl_context():
    # Mesa's surfaceless EGL gives a real core-profile context without a display or a GPU.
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
    yield
    EGL.eglMakeCurrent(display, EGL.EGL_NO_SURFACE, EGL.EGL_NO_SURFACE, EGL.EGL_NO_CONTEXT)
    EGL.eglDestroyContext(display, context)


def make_screen(width=4, height=1):
    """An RGBA8 framebuffer of the test's own, bound and cleared to transparent black."""
    framebuffer = GL.glGenFramebuffers(1)
    GL.glBindFramebuffer(GL.GL_FRAMEBUFFER, framebuffer)
    color = GL.glGenRenderbuffers(1)
    GL.glBindRenderbuffer(GL.GL_RENDERBUFFER, color)
    GL.glRenderbufferStorage(GL.GL_RENDERBUFFER, GL.GL_RGBA8, width, height)
    GL.glFramebufferRenderbuffer(GL.GL_FRAMEBUFFER, GL.GL_COLOR_ATTACHMENT0, GL.GL_RENDERBUFFER, color)
    GL.glViewport(0, 0, width, height)


def use_texture(unit, rgba):
    """Put a 1x1 texture with the colour *rgba* on the texture unit."""
    GL.glActiveTexture(GL.GL_TEXTURE0 + unit)
    texture = GL.glGenTextures(1)
    GL.glBindTexture(GL.GL_TEXTURE_2D, texture)
    GL.glTexImage2D(GL.GL_TEXTURE_2D, 0, GL.GL_RGBA8, 1, 1, 0, GL.GL_RGBA, GL.GL_UNSIGNED_BYTE, bytes(rgba))
    GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_MIN_FILTER, GL.GL_NEAREST)
    GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_MAG_FILTER, GL.GL_NEAREST)
    GL.glActiveTexture(GL.GL_TEXTURE0)


def draw(left=-1.0, right=1.0, instances=1, offset=(0.0, 0.0, 0.0), u=0.5):
    """Draw a full-height quad with whatever program the leaf made current, and
    return the RGBA value of each of the four columns of the screen.

    Each vec3 input of the program is fed the positions and each vec2 input the
    texture coordinate (u, 0.5), whatever the inputs are called or numbered.
    """
    program = int(GL.glGetIntegerv(GL.GL_CURRENT_PROGRAM))
    assert program != 0
    corners = ((left, -1.0), (right, -1.0), (left, 1.0), (right, 1.0))
    positions = numpy.array([(x + offset[0], y + offset[1], offset[2]) for x, y in corners], dtype=numpy.float32)
    uvs = numpy.array([(u, 0.5)] * 4, dtype=numpy.float32)
    GL.glBindVertexArray(GL.glGenVertexArrays(1))
    for index in range(GL.glGetProgramiv(program, GL.GL_ACTIVE_ATTRIBUTES)):
        name, size, kind = GL.glGetActiveAttrib(program, index)
        name = bytes(name).split(b"\0")[0]
        if name.startswith(b"gl_"):
            continue
        location = GL.glGetAttribLocation(program, name)
        data = uvs if kind == GL.GL_FLOAT_VEC2 else positions
        buffer = GL.glGenBuffers(1)
        GL.glBindBuffer(GL.GL_ARRAY_BUFFER, buffer)
        GL.glBufferData(GL.GL_ARRAY_BUFFER, data.nbytes, data, GL.GL_STATIC_DRAW)
        GL.glEnableVertexAttribArray(location)
        glVertexAttribPointer(location, data.shape[1], GL.GL_FLOAT, GL.GL_FALSE, 0, None)
    GL.glClearColor(0.0, 0.0, 0.0, 0.0)
    GL.glClear(GL.GL_COLOR_BUFFER_BIT)
    GL.glDrawArraysInstanced(GL.GL_TRIANGLE_STRIP, 0, 4, instances)
    raw = bytes(GL.glReadPixels(0, 0, 4, 1, GL.GL_RGBA, GL.GL_UNSIGNED_BYTE))
    return [tuple(raw[i:i + 4]) for i in range(0, 16, 4)]


def close_to(columns, *expected):
    assert len(columns) == len(expected)
    for column, wanted in zip(columns, expected):
        assert column == pytest.approx(wanted, abs=2)


def test_shader_programs_accept_up_to_max_instances_and_skip_redundant_material():
    make_screen()
    use_texture(0, (255, 255, 255, 255))
    lighting = S3DShaders.SC4LightingProgram()

    # Use a non-symmetric matrix so row-major vs column-major transpose is verified.
    sample = SC4Matrix.translate(12.0, 34.0, 56.0).astype(numpy.float32)
    batch = numpy.broadcast_to(sample, (S3DShaders.MAX_S3D_INSTANCES, 4, 4)).copy()
    lighting.bind_instanced(S3DShaders.DAY_PRESET, batch)
    lighting.set_material(alpha_func=4, alpha_threshold=0.5, textured=True, emissive=False)
    # A left-half quad placed at minus the translation lands on the left half of
    # the screen only if the translation reaches the shader in the last column.
    def shown():
        columns = draw(left=-1.0, right=0.0, offset=(-12.0, -34.0, -56.0), instances=S3DShaders.MAX_S3D_INSTANCES)
        return [column[3] for column in columns]

    assert shown() == [255, 255, 0, 0]
    untranslated = draw(instances=S3DShaders.MAX_S3D_INSTANCES)
    assert [column[3] for column in untranslated] == [0, 0, 0, 0]

    # The same material again keeps it in effect.
    lighting.set_material(alpha_func=4, alpha_threshold=0.5, textured=True, emissive=False)
    assert shown() == [255, 255, 0, 0]

    with pytest.raises(ValueError):
        lighting.bind_instanced(S3DShaders.DAY_PRESET, [])
    with pytest.raises(ValueError):
        lighting.bind_instanced(
            S3DShaders.DAY_PRESET,
            numpy.zeros((S3DShaders.MAX_S3D_INSTANCES + 1, 4, 4), dtype=numpy.float32),
        )
