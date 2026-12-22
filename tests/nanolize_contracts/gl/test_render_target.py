import os

import pytest
from OpenGL import EGL, GL

from sc4pimx.SC4Renderer import RenderTarget, create_texture_2d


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


def clear(red, green, blue):
    GL.glClearColor(red, green, blue, 1.0)
    GL.glClear(GL.GL_COLOR_BUFFER_BIT)


def viewport():
    return [int(value) for value in GL.glGetIntegerv(GL.GL_VIEWPORT)]


def bound_framebuffer():
    return int(GL.glGetIntegerv(GL.GL_FRAMEBUFFER_BINDING))


@pytest.mark.parametrize("samples", [0, 4])
def test_reads_back_tightly_packed_rows_from_the_bottom_left(samples):
    target = RenderTarget(3, 2, srgb=False, samples=samples)
    assert (target.width, target.height, target.samples) == (3, 2, samples)
    with target.bound():
        clear(1.0, 0.0, 0.0)
        GL.glEnable(GL.GL_SCISSOR_TEST)
        GL.glScissor(2, 1, 1, 1)
        clear(0.0, 0.0, 1.0)
        GL.glDisable(GL.GL_SCISSOR_TEST)
    red, blue = b"\xff\x00\x00", b"\x00\x00\xff"
    assert bytes(target.read_rgb()) == red * 3 + red * 2 + blue
    assert bytes(target.read_rgb(2, 1, 1, 1)) == blue
    assert bytes(target.read_rgb(1, 0, 2, 2)) == red * 3 + blue
    # A second rendering replaces what the first read showed.
    with target.bound():
        clear(0.0, 1.0, 0.0)
    assert bytes(target.read_rgb()) == b"\x00\xff\x00" * 6


@pytest.mark.parametrize("requested", [-3, 0, 1])
def test_sample_counts_up_to_one_mean_no_multisampling(requested):
    assert RenderTarget(1, 1, samples=requested).samples == 0


@pytest.mark.parametrize("size, expected", [((0, -5), (1, 1)), ((2.9, 1), (2, 1))])
def test_size_is_whole_and_at_least_one_pixel(size, expected):
    target = RenderTarget(*size, samples=0)
    assert (target.width, target.height) == expected
    with target.bound():
        assert viewport() == [0, 0, *expected]
    assert len(target.read_rgb()) == expected[0] * expected[1] * 3


@pytest.mark.parametrize("samples", [0, 4])
def test_bound_restores_framebuffer_and_viewport_also_after_an_error(samples):
    outer = RenderTarget(5, 5, samples=0)
    inner = RenderTarget(2, 3, samples=samples)
    GL.glViewport(1, 2, 3, 4)
    assert bound_framebuffer() == 0
    with outer.bound() as entered:
        assert (entered.width, entered.height) == (5, 5)
        outer_name = bound_framebuffer()
        assert outer_name != 0
        with pytest.raises(KeyError):
            with inner.bound():
                assert bound_framebuffer() not in (0, outer_name)
                assert viewport() == [0, 0, 2, 3]
                raise KeyError("boom")
        assert bound_framebuffer() == outer_name
        assert viewport() == [0, 0, 5, 5]
    assert bound_framebuffer() == 0
    assert viewport() == [1, 2, 3, 4]


@pytest.mark.parametrize("samples", [0, 4])
def test_target_has_depth_and_stencil_buffers(samples):
    target = RenderTarget(1, 1, samples=samples)
    with target.bound():
        for attachment, parameter, bits in (
            (GL.GL_DEPTH_ATTACHMENT, GL.GL_FRAMEBUFFER_ATTACHMENT_DEPTH_SIZE, 24),
            (GL.GL_STENCIL_ATTACHMENT, GL.GL_FRAMEBUFFER_ATTACHMENT_STENCIL_SIZE, 8),
        ):
            size = GL.GLint()
            GL.glGetFramebufferAttachmentParameteriv(GL.GL_FRAMEBUFFER, attachment, parameter, size)
            assert size.value == bits


@pytest.mark.parametrize("options, expected", [({}, 188), ({"srgb": True}, 188), ({"srgb": False}, 128)])
def test_srgb_targets_encode_linear_colour(options, expected):
    target = RenderTarget(1, 1, samples=0, **options)
    GL.glEnable(GL.GL_FRAMEBUFFER_SRGB)
    with target.bound():
        clear(0.5, 0.5, 0.5)
    GL.glDisable(GL.GL_FRAMEBUFFER_SRGB)
    assert list(target.read_rgb()) == pytest.approx([expected] * 3, abs=2)


@pytest.mark.parametrize("samples", [0, 4])
def test_release_gl_deletes_the_framebuffer_and_may_be_repeated(samples):
    target = RenderTarget(2, 2, samples=samples)
    with target.bound():
        name = bound_framebuffer()
    assert GL.glIsFramebuffer(name)
    target.release_gl()
    assert not GL.glIsFramebuffer(name)
    target.release_gl()
    assert GL.glGetError() == GL.GL_NO_ERROR


def texture_state(texture):
    GL.glBindTexture(GL.GL_TEXTURE_2D, texture)
    level = [
        int(GL.glGetTexLevelParameteriv(GL.GL_TEXTURE_2D, 0, name))
        for name in (GL.GL_TEXTURE_WIDTH, GL.GL_TEXTURE_HEIGHT, GL.GL_TEXTURE_INTERNAL_FORMAT)
    ]
    sampling = [
        int(GL.glGetTexParameteriv(GL.GL_TEXTURE_2D, name))
        for name in (GL.GL_TEXTURE_MIN_FILTER, GL.GL_TEXTURE_MAG_FILTER,
                     GL.GL_TEXTURE_WRAP_S, GL.GL_TEXTURE_WRAP_T)
    ]
    return level, sampling


def texture_bytes(texture, data_format):
    GL.glBindTexture(GL.GL_TEXTURE_2D, texture)
    GL.glPixelStorei(GL.GL_PACK_ALIGNMENT, 1)
    return bytes(GL.glGetTexImage(GL.GL_TEXTURE_2D, 0, data_format, GL.GL_UNSIGNED_BYTE))


PLAIN_SAMPLING = [int(GL.GL_LINEAR), int(GL.GL_LINEAR), int(GL.GL_CLAMP_TO_EDGE), int(GL.GL_CLAMP_TO_EDGE)]


@pytest.mark.parametrize("options, internal, data_format, channels", [
    ({}, GL.GL_SRGB8_ALPHA8, GL.GL_RGBA, 4),
    ({"srgb": False}, GL.GL_RGBA8, GL.GL_RGBA, 4),
    ({"channels": 3}, GL.GL_SRGB8, GL.GL_RGB, 3),
    ({"channels": 3, "srgb": False}, GL.GL_RGB8, GL.GL_RGB, 3),
    ({"channels": 1}, GL.GL_R8, GL.GL_RED, 1),
])
def test_texture_holds_the_pixels_in_the_requested_format(options, internal, data_format, channels):
    # Three pixels a row: rows are not padded to four bytes.
    pixels = bytes(range(3 * 2 * channels))
    texture = create_texture_2d(3, 2, pixels, **options)
    assert int(GL.glGetIntegerv(GL.GL_TEXTURE_BINDING_2D)) == 0
    assert texture_state(texture) == ([3, 2, int(internal)], PLAIN_SAMPLING)
    assert texture_bytes(texture, data_format) == pixels


def test_each_call_makes_its_own_texture():
    first = create_texture_2d(1, 1, bytes((1, 2, 3, 4)))
    second = create_texture_2d(1, 1, bytes((5, 6, 7, 8)))
    assert first != second
    assert texture_bytes(first, GL.GL_RGBA) == bytes((1, 2, 3, 4))
    assert texture_bytes(second, GL.GL_RGBA) == bytes((5, 6, 7, 8))


def test_texture_without_pixels_is_allocated_without_mipmaps():
    texture = create_texture_2d(4, 2, None, mipmaps=True)
    assert texture_state(texture) == ([4, 2, int(GL.GL_SRGB8_ALPHA8)], PLAIN_SAMPLING)


def test_mipmaps_are_generated_when_requested(tmp_path):
    # An empty per-user directory, so that the shipped [Rendering] settings apply.
    previous = os.environ.get("APPDATA")
    os.environ["APPDATA"] = str(tmp_path)
    try:
        texture = create_texture_2d(4, 2, bytes([200]) * 32, srgb=False, mipmaps=True)
    finally:
        if previous is None:
            del os.environ["APPDATA"]
        else:
            os.environ["APPDATA"] = previous
    level, sampling = texture_state(texture)
    assert sampling[0] == int(GL.GL_LINEAR_MIPMAP_LINEAR)
    assert int(GL.glGetTexLevelParameteriv(GL.GL_TEXTURE_2D, 2, GL.GL_TEXTURE_WIDTH)) == 1
    assert bytes(GL.glGetTexImage(GL.GL_TEXTURE_2D, 2, GL.GL_RGBA, GL.GL_UNSIGNED_BYTE)) == bytes([200]) * 4
