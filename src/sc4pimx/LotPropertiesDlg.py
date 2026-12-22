"""The lot editor's Lot Properties dialog: size, road access, foundation, slope tolerance."""
import logging

import wx
from PIL import Image

from . import FSHConverter, UITheme
from .SC4CityContext import ROAD_FLAG_EDGES, road_edges_from_flags
from .SC4Constants import EXEMPLAR_TYPE
from .SC4Data import CreateAPropFromString
from .SC4DataFunctions import LOT_CONFIG_PROPERTY_FIRST, LOT_CONFIG_PROPERTY_LAST
from .SC4DatTools import CreateAProp, Prop, SC4Exemplar
from .SC4LETools import BitmapFromPIL
from .SC4StructuredPropertyEditors import edit_structured_property, option_items
from .TablerIcons import dialog_button_sizer, icon_toggle_button
from .translation import *

logger = logging.getLogger(__name__)

LOT_SIZE_PROP = 0x88EDC790
REQUIRED_ROADS_PROP = 0x4A4A88F0
MAX_SLOPE_BEFORE_FOUNDATION_PROP = 0x88EDC792
FOUNDATION_PROP = 0x88FCD877
RETAINING_WALL_PROP = 0x88EDC798
MAX_SLOPE_ALLOWED_PROP = 0xE99B068C
MIN_SLOPE_ALLOWED_PROP = 0x699B08A4
GROWTH_STAGE_PROP = 0x27812837

# Foundation and retaining-wall exemplars list 5 FSH instances, one per zoom, lowest resolution first.
_WALL_TEXTURE_TYPE = 0x7AB50E44
_FOUNDATION_TEXTURES = (0x68FCFF37, 0x1ABE787D)  # (exemplar property, FSH group)
_RETAINING_WALL_TEXTURES = (0x295961F2, 0x891B0E1A)
_LOT_SYSTEM_GROUP = 0xC977C536  # exemplar group of Maxis's foundation and retaining-wall systems
_THUMB_SIZE = 64


def _parse_exemplar(entry, virtual_dat):
    existing = getattr(entry, "exemplar", None)
    if existing is not None:
        return existing
    entry.read_file(None, True, True)
    exemplar = SC4Exemplar(entry, virtual_dat)
    entry.rawContent = entry.content = None
    return exemplar


def _find_exemplar_by_iid(virtual_dat, iid):
    """Any exemplar with this instance ID, cached on virtual_dat.

    Parsed on demand: the app frees entry.exemplar of retaining walls after startup.
    """
    if not iid:
        return None
    cache = virtual_dat.__dict__.setdefault("_lot_properties_exemplar_cache", {})
    if iid not in cache:
        cache[iid] = None
        for entry in virtual_dat.allEntries:
            if entry.tgi[0] == EXEMPLAR_TYPE and entry.tgi[2] == iid:
                try:
                    cache[iid] = _parse_exemplar(entry, virtual_dat)
                except Exception:
                    logger.exception("Failed to parse exemplar 0x%08X for Lot Properties preview", iid)
                    continue
                break
    return cache[iid]


def _list_retaining_wall_options(virtual_dat):
    """[(iid, name)] by name, of the system group only, so that not every entry gets parsed."""
    options = getattr(virtual_dat, "_retaining_wall_options_cache", None)
    if options is not None:
        return options
    options = []
    for entry in virtual_dat.allEntries:
        if entry.tgi[0] != EXEMPLAR_TYPE or entry.tgi[1] != _LOT_SYSTEM_GROUP:
            continue
        try:
            exemplar = _parse_exemplar(entry, virtual_dat)
            if not exemplar.GetProp(_RETAINING_WALL_TEXTURES[0]):
                continue
            name = exemplar.GetProp(0x20)
        except Exception:
            logger.exception("Failed to inspect exemplar 0x%08X for retaining-wall list", entry.tgi[2])
            continue
        options.append((entry.tgi[2], name[0] if name else "0x%08X" % entry.tgi[2]))
    options.sort(key=lambda item: item[1].casefold())
    virtual_dat._retaining_wall_options_cache = options
    return options


def _wall_texture_preview(virtual_dat, exemplar_iid, textures_of, size=_THUMB_SIZE):
    """(PIL image or None, is_procedural) for a foundation or retaining-wall instance ID."""
    prop_id, group = textures_of
    exemplar = _find_exemplar_by_iid(virtual_dat, exemplar_iid)
    if exemplar is None:
        return None, False
    textures = exemplar.GetProp(prop_id)
    if not textures:
        return None, True
    for tex_iid in reversed(textures):
        entry = virtual_dat.getEntry(_WALL_TEXTURE_TYPE, group, tex_iid)
        if entry is None:
            continue
        try:
            entry.read_file(None, True, True)
            _layers, _alpha, img, _alpha_data, dimensions = FSHConverter.decodeFSH(entry.content)
            return Image.frombytes("RGB", dimensions, img).resize((size, size), Image.BICUBIC), False
        except Exception:
            logger.exception("Failed to decode wall texture preview 0x%08X", tex_iid)
        finally:
            entry.content = entry.rawContent = None
    return None, False


def _blank_thumb_bitmap(size=_THUMB_SIZE):
    # a new wx.Bitmap is uninitialised (often black), so paint it
    bitmap = wx.Bitmap(size, size)
    dc = wx.MemoryDC(bitmap)
    dc.SetBackground(wx.Brush(wx.SystemSettings.GetColour(wx.SYS_COLOUR_BTNFACE)))
    dc.Clear()
    dc.SelectObject(wx.NullBitmap)
    return bitmap


class LotPropertiesDialog(wx.Dialog):
    """After OK: get_changes(), size_changed, retaining_wall_touched.

    The retaining wall is written to the exemplar at once, the other properties are only reported.
    """

    def __init__(self, parent, exemplar, virtual_dat):
        super().__init__(parent, title=lotPropertiesDialogTitle, style=wx.DEFAULT_DIALOG_STYLE)
        UITheme.apply_app_icon(self)
        self._exemplar = exemplar
        self._virtual_dat = virtual_dat
        self._changed_props = {}
        self.size_changed = self.retaining_wall_touched = False
        root = wx.BoxSizer(wx.VERTICAL)
        root.Add(self._build_size_box(), 0, wx.EXPAND | wx.ALL, 8)
        for build in (self._build_corners_box, self._build_foundation_box, self._build_elevation_box,
                      self._build_growth_stage_row):
            root.Add(build(), 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 8)
        buttons = dialog_button_sizer(self)
        ok_button = self.FindWindowById(wx.ID_OK)
        if ok_button is not None:
            ok_button.Bind(wx.EVT_BUTTON, self._on_ok)
        root.Add(buttons, 0, wx.EXPAND | wx.ALL, 8)
        self.SetSizerAndFit(root)
        self.CentreOnParent()

    def _first(self, prop_id, default):
        values = self._exemplar.GetProp(prop_id)
        return values[0] if values else default

    def _static_box(self, label, orientation):
        box = wx.StaticBoxSizer(wx.StaticBox(self, label=label), orientation)
        return box, box.GetStaticBox()

    def _labelled(self, box, parent, label, control, left):
        box.Add(wx.StaticText(parent, label=label), 0, wx.ALIGN_CENTER_VERTICAL | wx.LEFT, left)
        box.Add(control, 0, wx.ALIGN_CENTER_VERTICAL | wx.ALL, 6)
        return control

    def _build_size_box(self):
        box, parent = self._static_box(lotPropertiesSizeLabel, wx.HORIZONTAL)
        size = self._exemplar.GetProp(LOT_SIZE_PROP) or (1, 1)
        choices = [str(v) for v in range(1, 32)]
        self._width_ctrl, self._depth_ctrl = (
            self._labelled(box, parent, label, wx.ComboBox(
                parent, value=str(int(value)), style=wx.CB_DROPDOWN | wx.CB_READONLY, choices=choices), left)
            for label, value, left in ((lotPropertiesWidthLabel, size[0], 8), (lotPropertiesDepthLabel, size[1], 12)))
        return box

    def _build_corners_box(self):
        box, parent = self._static_box(lotPropertiesCornersLabel, wx.HORIZONTAL)
        edges = road_edges_from_flags(int(self._first(REQUIRED_ROADS_PROP, 0)))
        self._corner_toggles = {}
        for edge, icon, tooltip in (("zmin", "border-top", lotPropertiesCornerBehind),
                                    ("xmin", "border-left", lotPropertiesCornerLeft),
                                    ("xmax", "border-right", lotPropertiesCornerRight),
                                    ("zmax", "border-bottom", lotPropertiesCornerFront)):
            toggle = self._corner_toggles[edge] = icon_toggle_button(parent, icon, tooltip)
            toggle.SetValue(edge in edges)
        cross = wx.GridSizer(3, 3, 2, 2)
        for edge in (None, "zmin", None, "xmin", None, "xmax", None, "zmax", None):
            if edge is None:
                cross.Add((0, 0))
            else:
                cross.Add(self._corner_toggles[edge], 0, wx.ALIGN_CENTER)
        box.Add(cross, 0, wx.ALIGN_CENTER | wx.ALL, 6)
        return box

    def _choice_row(self, parent, grid, label):
        grid.Add(wx.StaticText(parent, label=label), 0, wx.ALIGN_CENTER_VERTICAL)
        row = wx.BoxSizer(wx.HORIZONTAL)
        choice = wx.Choice(parent)
        row.Add(choice, 1, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 8)
        thumb = wx.StaticBitmap(parent, size=(_THUMB_SIZE, _THUMB_SIZE))
        row.Add(thumb, 0)
        grid.Add(row, 1, wx.EXPAND)
        return choice, thumb

    def _build_foundation_box(self):
        box, parent = self._static_box(lotPropertiesFoundationLabel, wx.VERTICAL)
        grid = wx.FlexGridSizer(cols=2, vgap=6, hgap=8)
        grid.AddGrowableCol(1)
        grid.Add(wx.StaticText(parent, label=lotPropertiesThresholdLabel), 0, wx.ALIGN_CENTER_VERTICAL)
        self._threshold_ctrl = wx.TextCtrl(
            parent, value="%.2f" % float(self._first(MAX_SLOPE_BEFORE_FOUNDATION_PROP, 5.0)))
        grid.Add(self._threshold_ctrl, 0, wx.EXPAND)

        self._foundation_choice, self._foundation_thumb = self._choice_row(
            parent, grid, lotPropertiesLotFoundationLabel)
        self._foundation_items = []
        prop_def = self._virtual_dat.properties.get(FOUNDATION_PROP)
        current = self._first(FOUNDATION_PROP, None)
        selection = 0
        if prop_def is not None:
            for index, (value, name) in enumerate(option_items(prop_def)):
                self._foundation_items.append(value)
                self._foundation_choice.Append(name)
                if current is not None and value == int(current):
                    selection = index
        if self._foundation_items:
            self._foundation_choice.SetSelection(selection)
        else:
            self._foundation_choice.Disable()
        grid.Add(wx.StaticText(parent, label=""))
        self._foundation_preview_note = wx.StaticText(parent, label="")
        self._foundation_preview_note.SetForegroundColour(wx.SystemSettings.GetColour(wx.SYS_COLOUR_GRAYTEXT))
        grid.Add(self._foundation_preview_note, 1, wx.EXPAND)

        self._wall_choice, self._wall_thumb = self._choice_row(parent, grid, lotPropertiesRetainingWallLabel)
        self._wall_items = []
        box.Add(grid, 0, wx.EXPAND | wx.ALL, 6)
        self._populate_wall_choice()
        self._wall_choice.Bind(wx.EVT_CHOICE, self._on_wall_choice)
        self._foundation_choice.Bind(wx.EVT_CHOICE, self._on_foundation_changed)
        self._update_foundation_preview()
        return box

    def _build_elevation_box(self):
        box, parent = self._static_box(lotPropertiesElevationLabel, wx.HORIZONTAL)
        self._lot_max_ctrl, self._lot_min_ctrl = (
            self._labelled(box, parent, label, wx.TextCtrl(
                parent, value="%.2f" % float(self._first(prop_id, default))), left)
            for label, prop_id, default, left in (
                (lotPropertiesLotMaxLabel, MAX_SLOPE_ALLOWED_PROP, 90.0, 8),
                (lotPropertiesLotMinLabel, MIN_SLOPE_ALLOWED_PROP, 0.0, 12)))
        return box

    def _build_growth_stage_row(self):
        row = wx.BoxSizer(wx.HORIZONTAL)
        stage = self._first(GROWTH_STAGE_PROP, None)
        row.Add(wx.StaticText(self, label=lotPropertiesGrowthStageLabel), 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 6)
        row.Add(wx.StaticText(self, label="?" if stage is None else str(int(stage))), 0, wx.ALIGN_CENTER_VERTICAL)
        return row

    def _show_preview(self, thumb, iid, textures_of):
        """Paint the thumbnail; True when the system is procedural."""
        image, procedural = (None, False) if iid is None else _wall_texture_preview(
            self._virtual_dat, iid, textures_of)
        thumb.SetBitmap(_blank_thumb_bitmap() if image is None else BitmapFromPIL(image))
        return procedural

    def _on_foundation_changed(self, event):
        self._update_foundation_preview()
        event.Skip()

    def _update_foundation_preview(self):
        if not self._foundation_items:
            return
        selection = self._foundation_choice.GetSelection()
        if selection == wx.NOT_FOUND:
            return
        procedural = self._show_preview(self._foundation_thumb, self._foundation_items[selection],
                                        _FOUNDATION_TEXTURES)
        self._foundation_preview_note.SetLabel(lotPropertiesLotFoundationProcedural if procedural else "")
        self.Layout()

    def _populate_wall_choice(self):
        """Known walls, plus the current one if unknown, plus a "Custom..." entry (item None)."""
        self._wall_choice.Clear()
        self._wall_items = []
        current = self._first(RETAINING_WALL_PROP, None)
        current = None if current is None else int(current)
        for iid, name in _list_retaining_wall_options(self._virtual_dat):
            self._wall_items.append(iid)
            self._wall_choice.Append(name)
        if current is not None and current not in self._wall_items:
            self._wall_items.insert(0, current)
            exemplar = _find_exemplar_by_iid(self._virtual_dat, current)
            name = exemplar.GetProp(0x20) if exemplar is not None else None
            self._wall_choice.Insert("%s (0x%08X)" % (name[0], current) if name
                                     else lotPropertiesRetainingWallCurrentUnknown % current, 0)
        self._wall_items.append(None)
        self._wall_choice.Append(lotPropertiesRetainingWallCustom)
        self._wall_choice.SetSelection(0 if current is None else self._wall_items.index(current))
        self._update_wall_preview()

    def _update_wall_preview(self):
        selection = self._wall_choice.GetSelection()
        iid = self._wall_items[selection] if selection != wx.NOT_FOUND else None
        self._show_preview(self._wall_thumb, iid, _RETAINING_WALL_TEXTURES)
        self.Layout()

    def _on_wall_choice(self, event):
        selection = self._wall_choice.GetSelection()
        if selection == wx.NOT_FOUND:
            return
        iid = self._wall_items[selection]
        if iid is None:
            self._edit_retaining_wall_raw()
            return
        prop_def = self._virtual_dat.properties.get(RETAINING_WALL_PROP)
        if prop_def is not None:
            self._exemplar.AddTextProp(CreateAProp(prop_def, (iid,)))
            self._exemplar.modified = self.retaining_wall_touched = True
        self._update_wall_preview()

    def _edit_retaining_wall_raw(self):
        prop_def = self._virtual_dat.properties.get(RETAINING_WALL_PROP)
        if prop_def is None:
            return
        exemplar = self._exemplar
        prop = next((p for p in exemplar.props if p.id == RETAINING_WALL_PROP), None)
        if prop is None:
            exemplar.AddTextProp(CreateAProp(prop_def, tuple(exemplar.GetProp(RETAINING_WALL_PROP) or (0,))))
            prop = next(p for p in exemplar.props if p.id == RETAINING_WALL_PROP)
        text = edit_structured_property(self, lotPropertiesRetainingWallLabel, prop, prop_def)
        if text is not None:
            new_prop = Prop(CreateAPropFromString(prop_def, text), False, exemplar)
            exemplar.props[exemplar.props.index(prop)] = new_prop
            exemplar.modified = self.retaining_wall_touched = True
        self._populate_wall_choice()  # leaves "Custom..." also after a cancel

    def _on_ok(self, event):
        width, depth = int(self._width_ctrl.GetValue()), int(self._depth_ctrl.GetValue())
        current = self._exemplar.GetProp(LOT_SIZE_PROP) or (width, depth)
        if (width, depth) != tuple(int(v) for v in current):
            blocked = self._describe_out_of_bounds(width, depth)
            if blocked:
                wx.MessageBox(lotPropertiesShrinkBlockedMessage % (blocked, width, depth),
                              lotPropertiesShrinkBlockedTitle, wx.OK | wx.ICON_WARNING, self)
                return
            self._changed_props[LOT_SIZE_PROP] = (width, depth)
            self.size_changed = True
        try:
            threshold, lot_max, lot_min = [
                float(c.GetValue()) for c in (self._threshold_ctrl, self._lot_max_ctrl, self._lot_min_ctrl)]
        except ValueError:
            wx.MessageBox(lotPropertiesInvalidNumber, lotPropertiesDialogTitle, wx.OK | wx.ICON_ERROR, self)
            return
        self._maybe_set(MAX_SLOPE_BEFORE_FOUNDATION_PROP, (threshold,))
        self._maybe_set(MAX_SLOPE_ALLOWED_PROP, (lot_max,))
        self._maybe_set(MIN_SLOPE_ALLOWED_PROP, (lot_min,))
        flags = 0
        for bit, edge in ROAD_FLAG_EDGES:
            if self._corner_toggles[edge].GetValue():
                flags |= bit
        self._maybe_set(REQUIRED_ROADS_PROP, (flags,))
        if self._foundation_items:
            selection = self._foundation_choice.GetSelection()
            if selection != wx.NOT_FOUND:
                self._maybe_set(FOUNDATION_PROP, (self._foundation_items[selection],))
        self.EndModal(wx.ID_OK)

    def _maybe_set(self, prop_id, values):
        current = self._exemplar.GetProp(prop_id)
        if current is None or tuple(current) != tuple(values):
            self._changed_props[prop_id] = values

    def _describe_out_of_bounds(self, width, depth):
        """Counted lot objects that would fall outside the new size, or None."""
        from .SC4LotPreview import LotObjectExceedsBounds  # imports this module

        counts = {}
        for lcp in range(LOT_CONFIG_PROPERTY_FIRST, LOT_CONFIG_PROPERTY_LAST + 1):
            values = self._exemplar.GetProp(lcp)
            if values is None:
                break
            if LotObjectExceedsBounds(values, width, depth):
                counts[values[0]] = counts.get(values[0], 0) + 1
        labels = {
            0: lotPropertiesCountBuilding, 1: lotPropertiesCountProp, 2: lotPropertiesCountTexture,
            4: lotPropertiesCountFlora, 5: lotPropertiesCountWaterLand, 6: lotPropertiesCountWaterLand,
            7: lotPropertiesCountTransit,
        }
        return ", ".join(labels.get(kind, "%d item(s)") % count for kind, count in sorted(counts.items())) or None

    def get_changes(self):
        """{property ID: values} of everything changed, the lot size included."""
        return dict(self._changed_props)
