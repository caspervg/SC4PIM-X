from OpenGL.GL import (
    GL_COLOR_BUFFER_BIT, GL_DEPTH_BUFFER_BIT, glClear, glClearColor, glClearDepth, glViewport,
)
from wx import Size

from . import SC4Matrix
from .S3DTexturesHolder import S3DTexturesHolder
from .S3DViewer import draw_gradient


class ATCViewer:
    ZOOM_SCALE = [1.0 / 16.0, 1.0 / 8.0, 1.0 / 4.0, 1.0 / 2.0, 1.0]

    def __init__(self, atc, opengl_canvas):
        self.opengl_canvas = opengl_canvas
        opengl_canvas.displayer = self
        self.s3d_textures_holder = S3DTexturesHolder(opengl_canvas)
        self.s3d_mesh = atc
        self.use_best_fit = True
        self.size = Size(0, 0)
        self.zoom = 4
        self.angle_mul = 1
        self.pre_angle = 0

    def refresh(self, erase_background):
        self.opengl_canvas.displayer = self
        self.opengl_canvas.Refresh(erase_background)

    def init_gl(self):
        self.opengl_canvas.displayer = self
        self.opengl_canvas.SetCurrent()
        glClearColor(0.15, 0.17, 0.20, 0.0)
        glClearDepth(1.0)

    def reinitialize(self):
        self.opengl_canvas.displayer = self

    def draw_background(self):
        draw_gradient(self.opengl_canvas, *self.opengl_canvas.GetPhysicalSize())

    def on_draw(self):
        glClear(GL_COLOR_BUFFER_BIT | GL_DEPTH_BUFFER_BIT)
        self.draw_background()
        if self.s3d_mesh is not None:
            self.size = self.opengl_canvas.GetClientSize()
            glViewport(0, 0, *self.opengl_canvas.GetPhysicalSize())
            if self.use_best_fit:
                half_w, half_h = self.s3d_mesh.size
            else:
                half_w, half_h = self.size[0] / 4.0, self.size[1] / 4.0
            self.s3d_mesh.DrawGL(self.s3d_textures_holder, self.opengl_canvas.renderer,
                                 SC4Matrix.ortho(-half_w, half_w, -half_h, half_h, -1000, 1000), SC4Matrix.identity())
        self.opengl_canvas.SwapBuffers()
