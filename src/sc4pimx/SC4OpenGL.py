"""OpenGL 3.3 core canvas."""
import ctypes
import logging
import math
import os
import weakref

import wx
from OpenGL.GL import (
    GL_EXTENSIONS, GL_FRAMEBUFFER_SRGB, GL_NUM_EXTENSIONS, GL_RENDERER, GL_SHADING_LANGUAGE_VERSION, GL_VENDOR,
    GL_VERSION, glEnable, glGetIntegerv, glGetString, glGetStringi, glViewport,
)
from wx import glcanvas
from wx.glcanvas import GLContext

from .SC4Renderer import RenderDevice, quality_summary, rendering_settings

logger = logging.getLogger(__name__)


class MyCanvasBase(glcanvas.GLCanvas):
    """Canvas that drives a `displayer` (init_gl, on_draw); `renderer` exists after the first SetCurrent."""

    @staticmethod
    def _gl_attributes(samples, depth, srgb, stencil=8):
        attribs = wx.glcanvas.GLAttributes()
        attribs.PlatformDefaults().MinRGBA(8, 8, 8, 8).DoubleBuffer().Depth(depth)
        if stencil:
            attribs.Stencil(stencil)
        if srgb:
            attribs.FrameBuffersRGB()
        if samples:
            attribs.SampleBuffers(1).Samplers(samples)
        attribs.EndList()
        return attribs

    @staticmethod
    def _context_attributes():
        attribs = wx.glcanvas.GLContextAttrs()
        attribs.PlatformDefaults().CoreProfile().OGLVersion(3, 3).ForwardCompatible()
        if os.environ.get("SC4PIM_GL_DEBUG"):
            attribs.DebugCtx()
        attribs.EndList()
        return attribs

    @staticmethod
    def _attribute_candidates():
        """(samples, depth, srgb, stencil) configurations, best first: sRGB outranks MSAA, which outranks depth."""
        settings = rendering_settings()
        samples = settings.samples if settings.samples > 1 else 0
        candidates = [(s, depth, srgb, 8)
                      for srgb in ((True, False) if settings.srgb else (False,))
                      for s in dict.fromkeys((samples, 0))
                      for depth in (24, 16)]
        # Last resort without stencil: shadows are then disabled.
        return candidates + [(0, 16, False, 0)]

    def __init__(self, parent, size=(256, 256)):
        for config in self._attribute_candidates():
            attribs = self._gl_attributes(*config)
            if glcanvas.GLCanvas.IsDisplaySupported(attribs):
                break
        else:
            config = (0, 16, False, 0)
            attribs = self._gl_attributes(*config)
        self.samples, _, self.srgb, self.stencil_bits = config
        glcanvas.GLCanvas.__init__(self, parent, attribs, size=size)
        self.context = GLContext(self, ctxAttrs=self._context_attributes())
        if not self.context.IsOK():
            raise RuntimeError("OpenGL 3.3 core profile is required")
        self.renderer = None
        self._frame_call = None
        self._destroying = False
        self._debug_callback = None
        self.displayer = None
        self.init = False
        self.mouseX = self.mouseY = 30
        self.last_x = self.x = 30
        self.last_y = self.y = 30
        self.dx = self.dy = 0
        self.click_x = self.click_y = 0
        self.size = None
        for event, handler in (
            (wx.EVT_ERASE_BACKGROUND, self.on_erase_background), (wx.EVT_SIZE, self.on_size),
            (wx.EVT_PAINT, self.on_paint), (wx.EVT_LEFT_DOWN, self.on_mouse_down),
            (wx.EVT_LEFT_UP, self.on_mouse_up), (wx.EVT_MOTION, self.on_mouse_motion),
            (wx.EVT_WINDOW_DESTROY, self.on_destroy),
        ):
            self.Bind(event, handler)

    def on_erase_background(self, event):
        pass

    def SetCurrent(self, context=None):
        super().SetCurrent(context if context is not None else self.context)
        if self.renderer is not None:
            return
        self.renderer = RenderDevice.create()
        info = []
        for enum in (GL_VENDOR, GL_RENDERER, GL_VERSION, GL_SHADING_LANGUAGE_VERSION):
            raw = glGetString(enum)
            info.append(raw.decode("utf-8", "replace") if raw else "unknown")
        logger.info("OpenGL core context: vendor=%s renderer=%s version=%s GLSL=%s", *info)
        logger.info("OpenGL quality: %s", quality_summary(self.samples, self.srgb))
        if not self.stencil_bits:
            logger.warning("OpenGL stencil buffer unavailable; 3D shadows are disabled")
        if self.srgb:
            glEnable(GL_FRAMEBUFFER_SRGB)
        self._install_debug_output()

    def _install_debug_output(self):
        if not os.environ.get("SC4PIM_GL_DEBUG"):
            return
        try:
            extensions = {glGetStringi(GL_EXTENSIONS, i).decode("ascii", "replace")
                          for i in range(int(glGetIntegerv(GL_NUM_EXTENSIONS)))}
            if "GL_KHR_debug" not in extensions:
                logger.info("GL_KHR_debug is not available")
                return
            from OpenGL.GL.KHR.debug import GL_DEBUG_OUTPUT, GL_DEBUG_OUTPUT_SYNCHRONOUS, glDebugMessageCallback

            def debug_message(_source, _kind, message_id, severity, length, message, _user):
                text = ctypes.string_at(message, length).decode("utf-8", "replace")
                logger.debug("OpenGL debug id=%s severity=0x%X: %s", message_id, severity, text)

            self._debug_callback = debug_message  # must outlive the registration
            glEnable(GL_DEBUG_OUTPUT)
            glEnable(GL_DEBUG_OUTPUT_SYNCHRONOUS)
            glDebugMessageCallback(self._debug_callback, None)
        except Exception:
            logger.exception("Failed to enable OpenGL debug output")

    def GetPhysicalSize(self):
        """Framebuffer size in device pixels (HiDPI), as glViewport needs it."""
        size = self.GetClientSize()
        scale = self.GetContentScaleFactor()
        return int(size[0] * scale), int(size[1] * scale)

    def on_size(self, event):
        self.size = self.GetClientSize()
        if self.context:
            self.SetCurrent(self.context)
            side = min(self.GetPhysicalSize())
            glViewport(0, 0, side, side)
        event.Skip()

    def on_paint(self, event):
        self.SetCurrent(self.context)
        _dc = wx.PaintDC(self)
        if self.displayer:
            if not self.init:
                self.displayer.init_gl()
                self.init = True
            self.displayer.on_draw()

    def request_animation(self, delay_ms=100):
        """One future repaint; requests coalesce."""
        if self._destroying or (self._frame_call is not None and self._frame_call.IsRunning()):
            return
        self._frame_call = wx.CallLater(max(1, int(delay_ms)), MyCanvasBase._dispatch_animation_frame,
                                        weakref.ref(self))

    @staticmethod
    def _dispatch_animation_frame(canvas_ref):
        canvas = canvas_ref()
        if canvas is None or canvas._destroying:
            return
        try:
            canvas._on_animation_frame()
        except RuntimeError:  # the native window died under us
            canvas._destroying = True
            canvas._frame_call = None

    def _on_animation_frame(self):
        self._frame_call = None
        if not self._destroying and not self.IsBeingDeleted() and self.IsShownOnScreen():
            self.Refresh(False)

    def on_destroy(self, event):
        if event.GetEventObject() is not self:
            event.Skip()
            return
        self._destroying = True
        frame_call, self._frame_call = self._frame_call, None
        if frame_call is not None:
            try:
                frame_call.Stop()
            except RuntimeError:
                pass
        if self.renderer is not None:
            try:
                super().SetCurrent(self.context)
                self.renderer.release_gl()
            except RuntimeError:
                pass
            self.renderer = None
        event.Skip()

    def on_mouse_down(self, evt):
        self.CaptureMouse()
        self.click_x, self.click_y = self.x, self.y = self.last_x, self.last_y = evt.GetPosition()

    def on_mouse_up(self, _):
        try:
            self.ReleaseMouse()
        except Exception:
            pass

    def on_mouse_motion(self, evt):
        self.mouseX, self.mouseY = evt.GetPosition()
        if evt.Dragging() and evt.LeftIsDown():
            self.last_x, self.last_y = self.x, self.y
            self.x, self.y = evt.GetPosition()
            # Paints are coalesced, so accumulate every motion until the displayer consumes dx/dy.
            self.dx += self.x - self.last_x
            self.dy += self.y - self.last_y
            self.Refresh(False)


def _cos_sin(angle):
    return math.cos(math.radians(angle)), math.sin(math.radians(angle))


def rotate_around_x(angle, v):
    c, s = _cos_sin(angle)
    return v[0], v[1] * c + v[2] * s, -v[1] * s + v[2] * c


def rotate_around_y(angle, v):
    c, s = _cos_sin(angle)
    return v[0] * c - v[2] * s, v[1], v[0] * s + v[2] * c
