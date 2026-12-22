import os

import numpy
import pytest
from OpenGL import EGL, GL

# The raw entry point records no client pointer, so it works whichever platform PyOpenGL loaded with.
from OpenGL.raw.GL.VERSION.GL_2_0 import glVertexAttribPointer

from sc4pimx.S3DShaders import DAY_PRESET, MAX_S3D_INSTANCES, NIGHT_PRESET, SC4LightingProgram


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


def flat_light(color, **extra):
    """A lighting state whose model light is exactly *color*."""
    state = dict(DAY_PRESET)
    state.update(
        use_environment_map=True,
        environment_color=color,
        terrain_shadow_amount=1.0,
        global_color=(1.0, 1.0, 1.0),
    )
    state.update(extra)
    return state


def ready(lighting_state, texel=(255, 255, 255, 255), **material):
    make_screen()
    use_texture(0, texel)
    program = SC4LightingProgram()
    program.bind(lighting_state, numpy.identity(4))
    program.set_material(**material)
    return program


def test_default_material_shades_the_texture_with_the_model_light():
    ready(flat_light((0.5, 0.25, 1.0)), texel=(200, 200, 100, 255))
    close_to(draw(), *[(100, 50, 100, 255)] * 4)


@pytest.mark.parametrize("preset, expected", [
    # ambient + sun + sky, lifted 60 % towards white, times the global colour
    (DAY_PRESET, (217, 220, 222, 255)),
    (NIGHT_PRESET, (108, 110, 111, 255)),
])
def test_presets_light_a_white_texture(preset, expected):
    ready(preset)
    close_to(draw(), *[expected] * 4)


def test_prelit_state_and_emissive_material_keep_the_texture_colour():
    texel = (200, 160, 80, 255)
    program = ready(flat_light((0.5, 0.5, 0.5), prelit=True), texel=texel)
    close_to(draw(), *[texel] * 4)
    program.bind(flat_light((0.5, 0.5, 0.5)), numpy.identity(4))
    close_to(draw(), *[(100, 80, 40, 255)] * 4)
    program.set_material(emissive=True)
    close_to(draw(), *[texel] * 4)
    program.set_material(emissive=False)
    close_to(draw(), *[(100, 80, 40, 255)] * 4)


def test_untextured_material_draws_lit_red():
    ready(flat_light((0.5, 0.5, 0.5)), texel=(0, 255, 0, 255), textured=False)
    close_to(draw(), *[(128, 0, 0, 255)] * 4)


def test_night_layer_is_laid_over_the_lit_colour_by_its_own_alpha():
    program = ready(flat_light((0.5, 0.5, 0.5)), texel=(200, 200, 200, 255), night=True)
    use_texture(1, (0, 0, 250, 255))
    close_to(draw(), *[(0, 0, 250, 255)] * 4)
    use_texture(1, (0, 0, 250, 0))
    close_to(draw(), *[(100, 100, 100, 255)] * 4)
    use_texture(1, (200, 0, 0, 128))
    close_to(draw(), *[(150, 50, 50, 255)] * 4)
    program.set_material(night=False)
    close_to(draw(), *[(100, 100, 100, 255)] * 4)
    program.set_material(textured=False, night=True)
    close_to(draw(), *[(128, 0, 0, 255)] * 4)


@pytest.mark.parametrize("alpha_func, alpha, threshold, visible", [
    (0, 255, 0.0, False),
    (1, 128, 0.75, True), (1, 128, 0.25, False), (1, 255, 1.0, False),
    (2, 128, 128 / 255, True), (2, 128, 0.25, False), (2, 128, 0.75, False),
    (3, 128, 0.75, True), (3, 128, 0.25, False), (3, 255, 1.0, True),
    (4, 128, 0.25, True), (4, 128, 0.75, False), (4, 255, 1.0, False),
    (5, 128, 0.25, True), (5, 128, 0.75, True), (5, 128, 128 / 255, False),
    (6, 128, 0.25, True), (6, 128, 0.75, False), (6, 255, 1.0, True),
    (7, 0, 1.0, True),
])
def test_alpha_test_discards_fragments(alpha_func, alpha, threshold, visible):
    ready(flat_light((1.0, 1.0, 1.0)), texel=(255, 255, 255, alpha),
          alpha_func=alpha_func, alpha_threshold=threshold)
    expected = (255, 255, 255, alpha) if visible else CLEAR
    close_to(draw(), *[expected] * 4)


def test_a_changed_material_and_a_changed_back_material_both_take_effect():
    program = ready(flat_light((1.0, 1.0, 1.0)), alpha_func=7)
    white = (255, 255, 255, 255)
    close_to(draw(), *[white] * 4)
    program.set_material(alpha_func=0)
    close_to(draw(), *[CLEAR] * 4)
    program.set_material(alpha_func=0)
    close_to(draw(), *[CLEAR] * 4)
    program.set_material(alpha_func=7)
    close_to(draw(), *[white] * 4)


def test_bind_applies_the_row_major_matrix_and_the_new_lighting_state():
    red = flat_light((1.0, 0.0, 0.0))
    blue = flat_light((0.0, 0.0, 1.0))
    program = ready(red)
    close_to(draw(left=-1.0, right=0.0), (255, 0, 0, 255), (255, 0, 0, 255), CLEAR, CLEAR)
    move_right = numpy.identity(4)
    move_right[0, 3] = 1.0
    program.bind(blue, move_right)
    close_to(draw(left=-1.0, right=0.0), CLEAR, CLEAR, (0, 0, 255, 255), (0, 0, 255, 255))
    program.bind(red, numpy.identity(4).tolist(), numpy.identity(3))
    close_to(draw(left=-1.0, right=0.0), (255, 0, 0, 255), (255, 0, 0, 255), CLEAR, CLEAR)


def test_instanced_and_single_draws_alternate():
    program = ready(flat_light((0.0, 1.0, 0.0)))
    green = (0, 255, 0, 255)
    stay = numpy.identity(4)
    shift = numpy.identity(4)
    shift[0, 3] = 1.5
    program.bind_instanced(flat_light((0.0, 1.0, 0.0)), [stay, shift])
    close_to(draw(left=-1.0, right=-0.5, instances=2), green, CLEAR, CLEAR, green)
    # A single bind afterwards uses its own matrix for every instance again.
    program.bind(flat_light((0.0, 1.0, 0.0)), stay)
    close_to(draw(left=-1.0, right=-0.5, instances=2), green, CLEAR, CLEAR, CLEAR)
    program.bind_instanced(flat_light((0.0, 1.0, 0.0)), [shift], [numpy.identity(3)])
    close_to(draw(left=-1.0, right=-0.5), CLEAR, CLEAR, CLEAR, green)


def test_largest_batch_places_its_last_instance():
    program = ready(flat_light((0.0, 1.0, 0.0)))
    mvps = [numpy.identity(4) for _ in range(MAX_S3D_INSTANCES)]
    mvps[-1][0, 3] = 1.5
    program.bind_instanced(flat_light((0.0, 1.0, 0.0)), mvps)
    green = (0, 255, 0, 255)
    close_to(draw(left=-1.0, right=-0.5, instances=256), green, CLEAR, CLEAR, green)


def test_instance_limit():
    assert MAX_S3D_INSTANCES == 256


@pytest.mark.parametrize("count", [0, 257])
def test_batch_size_outside_the_limit_is_rejected(count):
    program = SC4LightingProgram()
    with pytest.raises(ValueError) as error:
        program.bind_instanced(DAY_PRESET, [numpy.identity(4)] * count)
    assert str(error.value) == "S3D instance batch must contain 1..256 transforms"


def test_normal_matrices_must_match_the_transforms_and_a_rejection_leaves_the_program_usable():
    program = ready(flat_light((1.0, 1.0, 1.0)))
    with pytest.raises(ValueError) as error:
        program.bind_instanced(DAY_PRESET, [numpy.identity(4)] * 2, [numpy.identity(3)])
    assert str(error.value) == "S3D instance batch must contain 1..256 matching transforms"
    program.bind_instanced(flat_light((1.0, 0.0, 0.0)), [numpy.identity(4)] * 2)
    close_to(draw(instances=2), *[(255, 0, 0, 255)] * 4)


def test_unbind_then_bind_again_makes_the_program_current_again():
    state = flat_light((1.0, 1.0, 1.0))
    program = ready(state)
    first = int(GL.glGetIntegerv(GL.GL_CURRENT_PROGRAM))
    program.unbind()
    assert int(GL.glGetIntegerv(GL.GL_CURRENT_PROGRAM)) == 0
    program.unbind()
    program.bind(state, numpy.identity(4))
    assert int(GL.glGetIntegerv(GL.GL_CURRENT_PROGRAM)) == first
    close_to(draw(), *[(255, 255, 255, 255)] * 4)
    program.unbind()
    program.bind_instanced(state, [numpy.identity(4)])
    assert int(GL.glGetIntegerv(GL.GL_CURRENT_PROGRAM)) == first


def test_release_gl_deletes_the_program_once_and_may_be_repeated():
    program = ready(flat_light((1.0, 1.0, 1.0)))
    name = int(GL.glGetIntegerv(GL.GL_CURRENT_PROGRAM))
    program.unbind()
    assert GL.glIsProgram(name)
    program.release_gl()
    assert not GL.glIsProgram(name)
    program.release_gl()
    assert GL.glGetError() == GL.GL_NO_ERROR
