"""Widgets of the lot editor apart from its frame: inspector, icon preview, new lot dialog, thumbnail renderer."""
import logging
import os

import wx
import wx.lib.sized_controls as sc
from OpenGL.GL import (GL_CLAMP_TO_EDGE, GL_COLOR_BUFFER_BIT, GL_DEPTH_BUFFER_BIT, GL_DEPTH_TEST, GL_FRAMEBUFFER,
                       GL_LINEAR, glBindFramebuffer, glClear, glClearColor, glDisable, glViewport)
from PIL import Image

from . import SC4Matrix, UITheme
from .LotData import lot_stage, purpose_wealth
from .S3DViewer import S3DViewer
from .SC4DatTools import hex2str
from .SC4LETools import BitmapFromPIL, BuildImagesForPropStates
from .SC4OpenGL import MyCanvasBase
from .SC4Renderer import RenderTarget
from .SC4TransitLotTools import TransitInspectorPanel
from .SC4VirtualDat import VirtualDat
from .TablerIcons import dialog_button_sizer
from .translation import *  # noqa: F401,F403

logger = logging.getLogger("sc4pimx.SC4LotPreview")

FULL_SCREEN_QUAD = ((-1.0, -1.0, 0.0), (1.0, -1.0, 0.0), (1.0, 1.0, 0.0), (-1.0, 1.0, 0.0))


class LotIconPreviewDlg(wx.Dialog):
    """The four-state 176x44 lot icon with an Apply button."""

    def __init__(self, parent, icon, can_apply):
        wx.Dialog.__init__(self, parent, -1, LEXIconPreviewTitle)
        self.editor = parent
        icon = icon.convert("RGBA")
        flat = Image.new("RGB", icon.size, "white")
        flat.paste(icon, (0, 0), icon)
        sizer = wx.BoxSizer(wx.VERTICAL)
        sizer.Add(wx.StaticText(self, -1, LEXIconPreviewInfo if can_apply else LEXIconPreviewNotALot), 0, wx.ALL, 12)
        big = flat.resize((flat.width * 3, flat.height * 3), Image.NEAREST)
        for image, border in ((big, wx.ALL), (flat, wx.LEFT | wx.RIGHT | wx.BOTTOM)):
            sizer.Add(wx.StaticBitmap(self, -1, BitmapFromPIL(image)), 0, wx.ALIGN_CENTER | border, 12)
        buttons = wx.StdDialogButtonSizer()
        apply_button = wx.Button(self, wx.ID_OK, LEXIconPreviewApply)
        apply_button.Enable(can_apply)
        apply_button.Bind(wx.EVT_BUTTON, self.OnApply)
        buttons.AddButton(apply_button)
        buttons.AddButton(wx.Button(self, wx.ID_CANCEL, LEXIconPreviewClose))
        buttons.Realize()
        sizer.Add(buttons, 0, wx.EXPAND | wx.ALL, 10)
        self.SetSizerAndFit(sizer)

    def OnApply(self, event):
        self.editor.OnUpdateIcon(None)
        self.EndModal(wx.ID_OK)


class LEInspectorPanel(wx.Panel):
    """Summary text, placement fields, transit controls and family variations."""

    def __init__(self, parent, editor):
        wx.Panel.__init__(self, parent, -1)
        self.editor = editor
        self._thumb_cache = {}
        self._family_members, self._family_buttons = [], {}
        self._family_shown = None
        self._last_family_grid_width = -1
        surface = wx.SystemSettings.GetColour(wx.SYS_COLOUR_WINDOW)
        self.SetBackgroundColour(surface)
        self.text = wx.TextCtrl(self, -1, LEXInspectorPrompt, style=wx.TE_MULTILINE | wx.TE_READONLY | wx.BORDER_NONE)
        self.text.SetBackgroundColour(surface)
        self.text.SetMinSize((-1, 200))
        fields = wx.StaticBoxSizer(wx.StaticBox(self, -1, LEXInspectorEditPlacement), wx.VERTICAL)
        grid = wx.FlexGridSizer(3, 2, 4, 6)
        grid.AddGrowableCol(1, 1)
        self.fldX, self.fldY, self.fldH = (wx.TextCtrl(self, style=wx.TE_PROCESS_ENTER) for _ in range(3))
        for label, field in ((LEXInspectorAxisX, self.fldX), (LEXInspectorAxisY, self.fldY),
                             (LEXInspectorHeight, self.fldH)):
            grid.Add(wx.StaticText(self, -1, label), 0, wx.ALIGN_CENTER_VERTICAL)
            grid.Add(field, 1, wx.EXPAND)
            field.Bind(wx.EVT_TEXT_ENTER, self.OnApply)
        fields.Add(grid, 0, wx.EXPAND | wx.ALL, 4)
        row = wx.BoxSizer(wx.HORIZONTAL)
        row.Add(wx.StaticText(self, -1, LEXInspectorFacing), 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 6)
        self.rotButtons = {}
        # Orientation of a lot object: South=0, West=1, North=2, East=3.
        for label, rot in ((LEXFacingNorth, 2), (LEXFacingEast, 3), (LEXFacingSouth, 0), (LEXFacingWest, 1)):
            button = self.rotButtons[rot] = wx.ToggleButton(self, -1, label, size=(34, 26))
            button.Bind(wx.EVT_TOGGLEBUTTON, lambda _e, r=rot: self.OnRotation(r))
            row.Add(button, 0, wx.RIGHT, 2)
        fields.Add(row, 0, wx.EXPAND | wx.ALL, 4)
        self.applyBtn = wx.Button(self, -1, LEXInspectorApply, size=(-1, 26))
        self.applyBtn.Bind(wx.EVT_BUTTON, self.OnApply)
        fields.Add(self.applyBtn, 0, wx.EXPAND | wx.ALL, 4)
        self.transitPanel = TransitInspectorPanel(self, editor)
        family = wx.StaticBoxSizer(wx.StaticBox(self, -1, LEXFamilyVariations), wx.VERTICAL)
        self.familyGrid = wx.ScrolledWindow(self, -1, style=wx.BORDER_NONE | wx.VSCROLL)
        self.familyGrid.SetBackgroundColour(surface)
        self.familyGrid.SetScrollRate(0, 12)
        self.familySizer = wx.WrapSizer(wx.HORIZONTAL, wx.REMOVE_LEADING_SPACES)
        self.familyGrid.SetSizer(self.familySizer)
        self.familyGrid.Bind(wx.EVT_SIZE, self._on_family_grid_size)
        family.Add(self.familyGrid, 1, wx.EXPAND | wx.ALL, 4)
        sizer = wx.BoxSizer(wx.VERTICAL)
        sizer.Add(self.text, 0, wx.EXPAND | wx.ALL, 6)
        for item, grow in ((fields, 0), (self.transitPanel, 0), (family, 1)):
            sizer.Add(item, grow, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 6)
        self.SetSizer(sizer)
        self._outer, self._fields, self._family_fields = sizer, fields, family
        self.HideFields()
        self.HideTransit()
        self.HideFamilyVariations()

    def _show(self, item, show=True):
        self._outer.Show(item, show, recursive=True)
        self.Layout()

    def SetText(self, value):
        self.text.SetValue(value)

    def ShowFields(self, x, y, height, rotation):
        self.HideTransit()
        for field, value in ((self.fldX, x), (self.fldY, y), (self.fldH, height)):
            field.SetValue("%.2f" % value)
        self._check_rotation(rotation)
        self._show(self._fields)

    def HideFields(self):
        self._show(self._fields, False)

    def ShowTransit(self, values_list, defaults):
        self.HideFields()
        self.HideFamilyVariations()
        self.transitPanel.ShowFor(values_list, defaults)
        self._show(self.transitPanel)

    def HideTransit(self):
        self._show(self.transitPanel, False)

    def ShowFamilyVariations(self, family_id, members, selected_tgi):
        self._family_members = list(members)
        shown = (family_id, tuple(desc.exemplar.entry.tgi for desc in self._family_members))
        if shown == self._family_shown:
            # Rebuilding the buttons would decode every thumbnail again on each selection or move.
            for tgi, button in self._family_buttons.items():
                button.SetValue(tgi == selected_tgi)
            return
        self.familySizer.Clear(True)
        self._family_buttons = {}
        for index, desc in enumerate(self._family_members):
            tgi = desc.exemplar.entry.tgi
            bitmap = self._family_member_bitmap(desc)
            item = wx.Panel(self.familyGrid, -1)
            item.SetBackgroundColour(self.familyGrid.GetBackgroundColour())
            button = wx.BitmapToggleButton(item, -1, bitmap, size=(58, 58))
            button.SetValue(tgi == selected_tgi)
            button.SetToolTip("%s\n%s" % (desc.name, hex2str(tgi[2])))
            button.Bind(wx.EVT_TOGGLEBUTTON, lambda _e, i=index: self.OnFamilyVariation(i))
            label = wx.StaticText(item, -1, hex2str(tgi[2]))
            label.SetFont(wx.Font(7, wx.FONTFAMILY_DEFAULT, wx.FONTSTYLE_NORMAL, wx.FONTWEIGHT_NORMAL))
            column = wx.BoxSizer(wx.VERTICAL)
            column.Add(button, 0, wx.ALIGN_CENTER)
            column.Add(label, 0, wx.ALIGN_CENTER | wx.TOP, 1)
            item.SetSizer(column)
            self.familySizer.Add(item, 0, wx.ALL, 2)
            self._family_buttons[tgi] = button
        self.familyGrid.FitInside()
        self.familyGrid.SetMinSize((-1, 76 if len(self._family_members) <= 4 else 136))
        self._show(self._family_fields)
        self._family_shown = shown

    def _on_family_grid_size(self, event):
        event.Skip()
        width = self.familyGrid.GetClientSize().width
        if width != self._last_family_grid_width:
            self._last_family_grid_width = width
            self.familyGrid.Layout()
            self.familyGrid.FitInside()

    def HideFamilyVariations(self):
        self._family_members, self._family_buttons, self._family_shown = [], {}, None
        self.familySizer.Clear(True)
        self._show(self._family_fields, False)

    def _family_member_bitmap(self, desc):
        tgi = desc.exemplar.entry.tgi
        bitmap = self._thumb_cache.get(tgi)
        if bitmap is not None:
            return bitmap
        try:
            bitmap = self._thumb_cache[tgi] = BitmapFromPIL(BuildImagesForPropStates(desc.exemplar, 52)[0])
        except Exception:
            bitmap = wx.Bitmap(52, 52)
            dc = wx.MemoryDC(bitmap)
            dc.SetBackground(wx.Brush(UITheme.select((232, 235, 238), (48, 52, 56))))
            dc.Clear()
            dc.SetTextForeground(UITheme.select((98, 108, 118), (170, 178, 186)))
            dc.DrawLabel("!", wx.Rect(0, 0, 52, 52), wx.ALIGN_CENTER)
            dc.SelectObject(wx.NullBitmap)
        return bitmap

    def OnFamilyVariation(self, idx):
        if 0 <= idx < len(self._family_members):
            self.editor.SetFamilyVariation(self._family_members[idx])

    def OnApply(self, event):
        try:
            values = [float(field.GetValue()) for field in (self.fldX, self.fldY, self.fldH)]
        except ValueError:
            return
        self.editor.ApplyInspectorEdit(*values)

    def _check_rotation(self, rotation):
        for rot, button in self.rotButtons.items():
            button.SetValue(rot == rotation)

    def OnRotation(self, rotation):
        self._check_rotation(rotation)
        self.editor.SetSelectionRotation(rotation)


def _stage_choices(stage):
    return [str(v) for v in range(max(1, stage - 1), min(stage + 2, 16))]


class LotCreatorDlg(sc.SizedDialog):
    """Size and growth stage of a new lot for a building."""

    def __init__(self, parent, exemplar, virtualDAT, bGrowable, bRebuild=False, sizeLot=(0, 0)):
        sc.SizedDialog.__init__(self, parent, -1, title=LotCreationDlgMsg, style=wx.DEFAULT_DIALOG_STYLE)
        self.exemplar, self.virtualDAT, self.bGrowable = exemplar, virtualDAT, bGrowable
        pane = self.GetContentsPane()
        pane.SetSizerType("form")
        width, depth = sizeLot[:2] if bRebuild else self.ComputeMinDimension()
        stage = self.ComputeStage(width, depth) if bGrowable else None

        def combo(label, value, choices):
            wx.StaticText(pane, -1, label)
            return wx.ComboBox(pane, -1, str(value), style=wx.CB_DROPDOWN | wx.CB_READONLY, choices=choices)

        if not bRebuild:
            self.widthCtrl = combo(LotCreationDlgWidth, width, [str(v) for v in range(width, 32)])
            self.depthCtrl = combo(LotCreationDlgHeight, depth, [str(v) for v in range(depth, 32)])
        if bGrowable:
            self.stageCtrl = combo(LotCreationDlgStage, stage, _stage_choices(stage))
        self.SetButtonSizer(dialog_button_sizer(self))
        self.Fit()
        self.SetMinSize(self.GetSize())
        if not bRebuild:
            for control in (self.widthCtrl, self.depthCtrl):
                self.Bind(wx.EVT_COMBOBOX, self.EvtComboBox, control)

    def EvtComboBox(self, event):
        width, depth = int(self.widthCtrl.GetValue()), int(self.depthCtrl.GetValue())
        if self.bGrowable:
            stage = self.ComputeStage(width, depth)
            self.stageCtrl.Clear()
            for choice in _stage_choices(stage):
                self.stageCtrl.Append(choice)
            self.stageCtrl.SetValue(str(stage))

    def ComputeMinDimension(self):
        size = self.exemplar.GetProp(662775824)
        return tuple(1 + int(size[axis]) // 16 for axis in (0, 2))

    def ComputeStage(self, width, depth):
        """Also sets purpose and wealth."""
        groups = self.exemplar.GetProp(0xAA1DD396)
        if groups is None:
            self.purpose, self.wealth = "IR", 0
            return 1
        purpose, wealth = purpose_wealth(groups, "IR", 0)
        stage = lot_stage(self.exemplar.GetProp(662775860), purpose, wealth, width * depth, self.virtualDAT.lotStages)
        self.purpose, self.wealth = purpose, wealth
        return stage


def ComputeStagePurposeWealth(capacitySatisfied, occupantGroup, width, depth):
    purpose, wealth = purpose_wealth(occupantGroup, "N", -1)
    stage = lot_stage(capacitySatisfied, purpose, wealth, width * depth, VirtualDat.this.lotStages)
    return (stage, purpose, wealth)


def _save_thumbnail_pair(dest_path, w, h, raw_rgb):
    """Flip and save the 128 px JPEG (in the sibling *Large folder) and the 64 px one."""
    image = Image.frombytes("RGB", (w, h), raw_rgb).transpose(Image.FLIP_TOP_BOTTOM)
    head, tail = os.path.split(dest_path)
    large = image if (w, h) == (128, 128) else image.resize((128, 128))
    large.save(os.path.join(head + "Large", tail))
    image.resize((64, 64)).save(dest_path)


class ImageDBBuilder(wx.Panel):
    """OpenGL renderer of the model thumbnails made at startup."""

    THUMBNAIL_RENDER_SIZE = 128

    def __init__(self, parent):
        wx.Panel.__init__(self, parent, -1)
        self.glCanvas = MyCanvasBase(self, size=(256, 256))
        self.glCanvas.displayer = self
        self.viewer = S3DViewer(None, self.glCanvas)
        # Each texture is drawn once into a tiny capture and freed: mipmaps and anisotropy would be wasted.
        holder = self.viewer.s3d_textures_holder
        holder.mipmaps = holder.notify_on_decode = False
        holder.max_texture_bytes = 64 * 1024 * 1024
        self.viewer.suppress_refresh = True
        self._gl_initialized = False
        self._prefetch_refs = {}
        self._render_target = self._save_executor = None
        self._pending_saves = []
        outer, inner = wx.BoxSizer(wx.VERTICAL), wx.BoxSizer(wx.HORIZONTAL)
        inner.Add(self.glCanvas, 1, wx.ALL | wx.EXPAND, 5)
        outer.Add(inner, 1, wx.ALL | wx.EXPAND, 5)
        self.SetSizerAndFit(outer)

    def Prefetch(self, sc4data):
        """Start the texture decodes of a model that is drawn later; sc4data is (path, model holder)."""
        model = sc4data[1].sc4Model
        meshes = getattr(model, "s3dMeshes", None)
        if meshes is None:
            mesh = getattr(model, "mainMesh", None)
        else:
            try:
                mesh = meshes[4][0]
            except (IndexError, TypeError):
                return
        virtual_dat = getattr(model, "virtualDAT", None)
        if mesh is None or virtual_dat is None or getattr(mesh, "entry", None) is None:
            return
        try:
            mesh.LEInit(virtual_dat, self.viewer.s3d_textures_holder)
            for key in set(getattr(mesh, "mesh_tex_keys", {}).values()):
                self._prefetch_refs[key] = self._prefetch_refs.get(key, 0) + 1
        except Exception:
            logger.debug("Prefetch skipped for model %s", sc4data[0], exc_info=True)

    def flush_saves(self):
        """Wait for the queued JPEG writes and free the GL state."""
        for future in self._pending_saves:
            try:
                future.result()
            except Exception:
                logger.exception("Failed saving model thumbnail")
        self._pending_saves.clear()
        if self._save_executor is not None:
            self._save_executor.shutdown(wait=True)
            self._save_executor = None
        try:
            self.viewer.s3d_textures_holder.Free()
        except Exception:
            pass
        self._prefetch_refs.clear()
        if self._render_target is not None:
            try:
                self.viewer.openGLCanvas.SetCurrent()
                self._render_target.release_gl()
            except Exception:
                pass
            self._render_target = None

    def Draw(self, sc4data, *, present=True, async_save=False):
        viewer = self.viewer
        holder = viewer.s3d_textures_holder
        if not self._gl_initialized:
            viewer.init_gl()
            glClearColor(0.5, 0.5, 0.5, 0.0)
            self._gl_initialized = True
        viewer.s3d_mesh = None
        viewer.use_best_fit = True
        viewer.drawAxis = False
        sc4data[1].sc4Model.draw(viewer, None, -1, 0)
        mesh = viewer.s3d_mesh
        if mesh is None:
            return
        keys = set(getattr(mesh, "mesh_tex_keys", {}).values())
        holder.flush_pending(keys=keys)
        size = self.THUMBNAIL_RENDER_SIZE
        if self._render_target is None:
            self._render_target = RenderTarget(size, size, srgb=getattr(viewer.openGLCanvas, "srgb", False))
        target = self._render_target
        with target.bound():
            viewer.render_frame(viewport_size=(size, size))
            data = target.read_rgb()
        if present:
            self._present_thumbnail(target.color)
        if async_save:
            if self._save_executor is None:
                from concurrent.futures import ThreadPoolExecutor
                self._save_executor = ThreadPoolExecutor(max_workers=4)
            self._pending_saves.append(self._save_executor.submit(_save_thumbnail_pair, sc4data[0], size, size, data))
            # Bounds the raw images held in memory.
            if len(self._pending_saves) >= 16:
                self._pending_saves.pop(0).result()
        else:
            _save_thumbnail_pair(sc4data[0], size, size, data)
        mesh.FreeMeshOnly(holder)
        unused = []
        for key in keys:
            count = self._prefetch_refs.pop(key, 0)
            if count > 1:
                self._prefetch_refs[key] = count - 1
            else:
                unused.append(key)
        holder.release_keys(unused)
        viewer.s3d_mesh = None

    def _present_thumbnail(self, color_texture):
        """Show the capture in the panel as a quad: a blit fails into a multisampled framebuffer."""
        canvas = self.viewer.openGLCanvas
        width, height = canvas.GetPhysicalSize()
        if width <= 0 or height <= 0:
            return
        glBindFramebuffer(GL_FRAMEBUFFER, 0)
        glViewport(0, 0, width, height)
        glDisable(GL_DEPTH_TEST)
        glClearColor(0.5, 0.5, 0.5, 1.0)
        glClear(GL_COLOR_BUFFER_BIT | GL_DEPTH_BUFFER_BIT)
        sampler = canvas.renderer.samplers.get(GL_LINEAR, GL_LINEAR, GL_CLAMP_TO_EDGE, GL_CLAMP_TO_EDGE)
        canvas.renderer.primitives.quad(FULL_SCREEN_QUAD, SC4Matrix.identity(),
                                        uvs=((0.0, 0.0), (1.0, 0.0), (1.0, 1.0), (0.0, 1.0)),
                                        texture=color_texture, sampler=sampler)
        canvas.SwapBuffers()
