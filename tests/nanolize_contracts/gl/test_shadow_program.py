import os

import numpy
import pytest
from OpenGL import EGL, GL

# The raw entry point records no client pointer, so it works whichever platform PyOpenGL loaded with.
from OpenGL.raw.GL.VERSION.GL_2_0 import glVertexAttribPointer

from sc4pimx.S3DShaders import DAY_PRESET, SC4ShadowProgram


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


CLEAR = (0, 0, 0, 0)
WHITE = (255, 255, 255, 255)


def ready(texel=(10, 20, 30, 255), **material):
    make_screen()
    use_texture(0, texel)
    program = SC4ShadowProgram()
    program.bind(DAY_PRESET, numpy.identity(4))
    program.set_material(**material)
    program.set_uv_bounds((0.0, 0.0, 1.0, 1.0))
    return program


def test_covered_fragments_are_white_whatever_the_texture_colour():
    ready()
    close_to(draw(), *[WHITE] * 4)


def test_alpha_test_cuts_the_silhouette():
    program = ready(texel=(255, 255, 255, 64), alpha_func=4, alpha_threshold=0.5)
    close_to(draw(), *[CLEAR] * 4)
    program.set_material(alpha_func=4, alpha_threshold=0.125)
    close_to(draw(), *[WHITE] * 4)
    program.set_material(alpha_func=0)
    close_to(draw(), *[CLEAR] * 4)
    # Without a texture the alpha is one.
    program.set_material(alpha_func=4, alpha_threshold=0.5, textured=False)
    close_to(draw(), *[WHITE] * 4)


def test_texture_coordinates_outside_the_uv_bounds_are_discarded():
    program = ready()
    program.set_uv_bounds((0.25, 0.0, 0.75, 1.0))
    close_to(draw(u=0.5), *[WHITE] * 4)
    close_to(draw(u=0.25), *[WHITE] * 4)
    close_to(draw(u=0.75), *[WHITE] * 4)
    close_to(draw(u=0.125), *[CLEAR] * 4)
    close_to(draw(u=0.875), *[CLEAR] * 4)
    program.set_uv_bounds((0.0, 0.75, 1.0, 1.0))
    close_to(draw(), *[CLEAR] * 4)
    program.set_material(textured=False)
    close_to(draw(), *[WHITE] * 4)


def test_bind_and_bind_instanced_place_the_geometry():
    program = ready()
    stay = numpy.identity(4)
    shift = numpy.identity(4)
    shift[0, 3] = 1.5
    program.bind(DAY_PRESET, shift)
    close_to(draw(left=-1.0, right=-0.5), CLEAR, CLEAR, CLEAR, WHITE)
    program.bind_instanced(DAY_PRESET, [stay, shift])
    close_to(draw(left=-1.0, right=-0.5, instances=2), WHITE, CLEAR, CLEAR, WHITE)
    program.bind(DAY_PRESET, stay)
    close_to(draw(left=-1.0, right=-0.5, instances=2), WHITE, CLEAR, CLEAR, CLEAR)


@pytest.mark.parametrize("count", [0, 257])
def test_batch_size_outside_the_limit_is_rejected(count):
    program = SC4ShadowProgram()
    with pytest.raises(ValueError) as error:
        program.bind_instanced(DAY_PRESET, [numpy.identity(4)] * count)
    assert str(error.value) == "shadow instance batch must contain 1..256 transforms"


def test_unbind_and_release():
    program = ready()
    name = int(GL.glGetIntegerv(GL.GL_CURRENT_PROGRAM))
    program.unbind()
    assert int(GL.glGetIntegerv(GL.GL_CURRENT_PROGRAM)) == 0
    program.bind(DAY_PRESET, numpy.identity(4))
    assert int(GL.glGetIntegerv(GL.GL_CURRENT_PROGRAM)) == name
    program.unbind()
    program.release_gl()
    assert not GL.glIsProgram(name)
    program.release_gl()
    assert GL.glGetError() == GL.GL_NO_ERROR
