from itertools import product

from OpenGL.GL import (
    GL_BLEND, GL_COLOR_BUFFER_BIT, GL_CULL_FACE, GL_DEPTH_BUFFER_BIT, GL_DEPTH_TEST, GL_LINES, GL_MULTISAMPLE,
    glClear, glClearColor, glClearDepth, glDisable, glEnable, glViewport,
)

from . import SC4Matrix
from .S3DShaders import DAY_PRESET, NIGHT_PRESET, SC4LightingProgram
from .S3DTexturesHolder import S3DTexturesHolder
from .SC4OpenGL import rotate_around_x, rotate_around_y

_BOTTOM, _TOP = (0.15, 0.17, 0.20, 1.0), (0.36, 0.39, 0.42, 1.0)


def draw_gradient(canvas, width, height):
    glViewport(0, 0, max(width, 1), max(height, 1))
    glDisable(GL_DEPTH_TEST)
    glDisable(GL_BLEND)
    canvas.renderer.primitives.quad(((0, 0, 0), (1, 0, 0), (1, 1, 0), (0, 1, 0)),
                                    SC4Matrix.ortho(0, 1, 0, 1, -1, 1), colors=(_BOTTOM, _BOTTOM, _TOP, _TOP))


def _alias(name):
    return property(lambda self: getattr(self, name), lambda self, value: setattr(self, name, value))


class S3DViewer:
    zoomScale = [1.0 / 16.0, 1.0 / 8.0, 1.0 / 4.0, 1.0 / 2.0, 1]
    useBestFit = _alias("use_best_fit")
    angleMul = _alias("angle_mul")
    preAngle = _alias("pre_angle")

    def __init__(self, S3DMesh, openGLCanvas):
        self.openGLCanvas = openGLCanvas
        openGLCanvas.displayer = self
        self.s3d_mesh = S3DMesh
        self.s3d_textures_holder = S3DTexturesHolder(openGLCanvas)
        self.use_best_fit = self.drawAxis = True
        self.zoom = 4
        self.angle_mul = 1
        self.pre_angle = 0
        self.shader_program = None
        self.is_night = self.is_prelit = False
        self.lighting_state = dict(DAY_PRESET)

    def refresh(self, b):
        self.openGLCanvas.displayer = self
        if not getattr(self, "suppress_refresh", False):
            self.openGLCanvas.Refresh(b)

    def init_gl(self):
        self.openGLCanvas.displayer = self
        self.openGLCanvas.SetCurrent()
        self.drawAxis = True
        glClearColor(0.23, 0.25, 0.28, 0.0)
        glClearDepth(1.0)
        glEnable(GL_MULTISAMPLE)
        glDisable(GL_CULL_FACE)
        if self.shader_program is None:
            self.shader_program = self.openGLCanvas.renderer.register(SC4LightingProgram())
        self._update_lighting_state()

    def reinitialize(self):
        self.openGLCanvas.displayer = self
        mesh = self.s3d_mesh
        if mesh is None:
            return
        self.posx = (mesh.maxx + mesh.minx) / 2.0
        self.posy = mesh.miny
        self.posz = (mesh.maxz + mesh.minz) / 2.0

    def on_draw(self):
        self.render_frame()
        self.openGLCanvas.SwapBuffers()

    def _viewport(self, viewport_size):
        if viewport_size is not None:
            return viewport_size
        self.size = self.openGLCanvas.GetClientSize()
        return self.openGLCanvas.GetPhysicalSize()

    def render_frame(self, viewport_size=None):
        glClear(GL_COLOR_BUFFER_BIT | GL_DEPTH_BUFFER_BIT)
        self.draw_background(viewport_size)
        mesh = self.s3d_mesh
        if mesh is None:
            return
        if self.use_best_fit:
            angle = 45
            corners = [rotate_around_x(-self.angle_mul * angle, rotate_around_y(22.5 - self.pre_angle, corner))
                       for corner in product((mesh.minx, mesh.maxx), (mesh.miny, mesh.maxy), (mesh.minz, mesh.maxz))]
            xs, ys, zs = zip(*corners)
            half = max(max(xs) - min(xs), max(ys) - min(ys), 1e-6) * 1.1 / 2.0
            self.posx = (max(xs) + min(xs)) / 2.0
            self.posy = (max(ys) + min(ys)) / 2.0
            self.posz = max(zs)
            width = height = min(self._viewport(viewport_size))
            half_w = half_h = half
        else:
            angle = {4: 45, 3: 45, 2: 40, 1: 35}.get(self.zoom, 30)
            width, height = (max(value, 1) for value in self._viewport(viewport_size))
            half_w, half_h = width * 20.0 / 400.0, height * 20.0 / 400.0
        glViewport(0, 0, width, height)
        self.rx, self.ry, self.rz = self.angle_mul * angle, -22.5 + self.pre_angle, 0
        modelview = SC4Matrix.scale(1, 1, -1)
        if not self.use_best_fit:
            scale = self.zoomScale[self.zoom]
            modelview = modelview @ SC4Matrix.scale(scale, scale, scale)
            canvas = self.openGLCanvas
            self.posx -= canvas.dx * 0.25
            self.posy += canvas.dy * 0.25
            canvas.dx = canvas.dy = 0
        modelview = (modelview @ SC4Matrix.translate(-self.posx, -self.posy, -self.posz)
                     @ SC4Matrix.rotate_x(self.rx) @ SC4Matrix.rotate_y(self.ry))
        self._model_mvp = SC4Matrix.ortho(-half_w, half_w, -half_h, half_h, 40000, -40000) @ modelview
        self._model_normal = SC4Matrix.normal_matrix(modelview)
        self._update_lighting_state()
        if self.drawAxis:
            self._draw_axes_and_bounds(self._model_mvp)
        mesh.draw(self.s3d_textures_holder, self.shader_program, self.lighting_state,
                  mvp=self._model_mvp, normal_matrix=self._model_normal)

    def draw_background(self, viewport_size=None):
        size = viewport_size if viewport_size is not None else self.openGLCanvas.GetPhysicalSize()
        draw_gradient(self.openGLCanvas, *size)

    def _draw_axes_and_bounds(self, mvp):
        """Red, green and blue axes, then the yellow bounding box."""
        mesh = self.s3d_mesh
        positions, colors = [], []
        for axis, length in enumerate((mesh.bboxX, mesh.bboxY, mesh.bboxZ)):
            tip, color = [0, 0, 0], [0, 0, 0, 1]
            tip[axis], color[axis] = length * 2, 1
            positions += [(0, 0, 0), tuple(tip)]
            colors += [tuple(color)] * 2
        # corner index bits: 1 = max x, 2 = max y, 4 = max z
        corners = [(x, y, z) for z, y, x in product((mesh.minz, mesh.maxz), (mesh.miny, mesh.maxy),
                                                    (mesh.minx, mesh.maxx))]
        for bit in (1, 2, 4):
            for start in range(8):
                if not start & bit:
                    positions += [corners[start], corners[start | bit]]
                    colors += [(1, 1, 0, 1)] * 2
        self.openGLCanvas.renderer.primitives.draw(GL_LINES, positions, mvp, colors=colors)

    def set_night_mode(self, enabled):
        return self._set_flag("is_night", enabled)

    def set_prelit(self, enabled):
        return self._set_flag("is_prelit", enabled)

    def _set_flag(self, name, value):
        if bool(value) == getattr(self, name):
            return False
        setattr(self, name, bool(value))
        self._update_lighting_state()
        return True

    def _update_lighting_state(self):
        self.lighting_state = dict(NIGHT_PRESET if self.is_night else DAY_PRESET, prelit=self.is_prelit)
