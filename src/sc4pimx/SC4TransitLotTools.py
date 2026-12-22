"""Inspector panel and GL overlays of transit-enabled lot objects; their values live in TransitData."""
import math

import wx
from OpenGL.GL import GL_BLEND, GL_DEPTH_TEST, GL_ONE_MINUS_SRC_ALPHA, GL_SRC_ALPHA, glBlendFunc, glDisable, glEnable

from .SC4PathPicker import pick_sc4path
from .SC4PathReader import point_to_lot_2d, point_to_lot_3d
from .TablerIcons import set_button_icon
from .TransitData import (
    DEFAULT_TRANSIT_SETTINGS, DIRECTION_BYTE_SHIFTS, EDGE_PRESETS, NETWORK_TO_TRANSPORTS, NETWORK_TYPES,
    ROTATION_CHOICES, TRANSIT_OBJECT_TYPE, VALID_DIRECTION_VALUES, cached_transit, direction_bytes,
    ensure_transit_values, format_hex32, is_transit_object, make_transit_values, mask_label, network_label,
    network_short_label, pack_direction, parse_hex32, quad_for_values, remove_cached_transit, tile_quad,
    transit_path_info, transit_path_status)
from .translation import *

_EDGE_MASKS = [mask for _, mask in EDGE_PRESETS]


class TransitInspectorPanel(wx.Panel):
    """Controls for type-7 lot objects and placement defaults; edits go to editor.ApplyTransitInspectorEdit."""

    def __init__(self, parent, editor):
        wx.Panel.__init__(self, parent, -1)
        self.editor = editor
        self._updating = False
        self._has_selection = False
        self._dir_mask = 0
        sizer = wx.StaticBoxSizer(wx.StaticBox(self, -1, LEXTransitInspector), wx.VERTICAL)

        def choice(labels, handler):
            ctrl = wx.Choice(self, -1, choices=labels)
            ctrl.Bind(wx.EVT_CHOICE, handler)
            return ctrl

        def field(value="", **kwargs):
            ctrl = wx.TextCtrl(self, -1, value, **kwargs)
            ctrl.Bind(wx.EVT_TEXT_ENTER, self.OnTextControl)
            ctrl.Bind(wx.EVT_KILL_FOCUS, self.OnTextControl)
            return ctrl

        def button(label, icon, handler):
            ctrl = wx.Button(self, -1, label, style=wx.BU_EXACTFIT)
            set_button_icon(ctrl, icon)
            ctrl.Bind(wx.EVT_BUTTON, handler)
            return ctrl

        self.networkChoice = choice(["%d - %s" % (value, label) for value, label, _ in NETWORK_TYPES], self.OnControl)
        self.rotationChoice = choice(["%d - %s" % item for item in ROTATION_CHOICES], self.OnControl)
        self.directionPresetChoice = choice([label for label, _ in EDGE_PRESETS], self.OnPreset)
        self.directionHex = wx.TextCtrl(self, -1, "", style=wx.TE_READONLY | wx.TE_CENTER)
        self.rep14Hex = field(style=wx.TE_PROCESS_ENTER)
        self.rep16Hex = field(style=wx.TE_PROCESS_ENTER)
        self.pickPathButton = button(LEXTransitPickPath, "route", self.OnPickPath)
        self.clearPathButton = button(LEXTransitClearPath, "route-off", self.OnClearPath)
        path_row = wx.BoxSizer(wx.HORIZONTAL)
        path_row.Add(self.rep16Hex, 1, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 4)
        path_row.Add(self.pickPathButton, 0, wx.RIGHT, 2)
        path_row.Add(self.clearPathButton, 0)

        self.dirCtrls = []  # one per DIRECTION_BYTE_SHIFTS edge
        for _ in DIRECTION_BYTE_SHIFTS:
            ctrl = field("00", size=(36, 22), style=wx.TE_PROCESS_ENTER | wx.TE_CENTER)
            ctrl.SetMaxLength(2)
            self.dirCtrls.append(ctrl)
        north, west, south, east = zip((LEXFacingNorth, LEXFacingWest, LEXFacingSouth, LEXFacingEast), self.dirCtrls)
        cross = wx.GridSizer(3, 3, 2, 2)
        for cell in (None, north, None, west, None, east, None, south, None):
            if cell is None:
                cross.Add((0, 0))
                continue
            pair = wx.BoxSizer(wx.HORIZONTAL)
            pair.Add(wx.StaticText(self, -1, cell[0]), 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 2)
            pair.Add(cell[1], 0)
            cross.Add(pair, 0, wx.ALIGN_CENTER)

        grid = wx.FlexGridSizer(0, 2, 4, 6)
        grid.AddGrowableCol(1, 1)
        for label, ctrl in ((LEXTransitNetworkType, self.networkChoice), (LEXInspectorFacing, self.rotationChoice),
                            (LEXTransitDirectionPreset, self.directionPresetChoice),
                            (LEXTransitDirectionHex, self.directionHex), (LEXTransitRep14, self.rep14Hex),
                            (LEXTransitRep16, path_row)):
            grid.Add(wx.StaticText(self, -1, label), 0, wx.ALIGN_CENTER_VERTICAL)
            grid.Add(ctrl, 1, wx.EXPAND)
        sizer.Add(grid, 0, wx.EXPAND | wx.ALL, 4)
        sizer.Add(wx.StaticText(self, -1, LEXTransitDirectionEdges), 0, wx.LEFT | wx.RIGHT | wx.TOP, 4)
        sizer.Add(cross, 0, wx.ALIGN_CENTER | wx.ALL, 4)
        self.status = wx.StaticText(self, -1, "")
        sizer.Add(self.status, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 4)
        self.SetSizer(sizer)

    def ShowFor(self, values_list, defaults):
        self._has_selection = bool(values_list)
        self._updating = True
        if values_list:
            first = ensure_transit_values(values_list[0][:])
            self.status.SetLabel(LEXTransitSelectedObjects % len(values_list))
            settings = {"network": first[12], "rotation": first[2] & 3, "rep14": first[13],
                        "direction_mask": first[14], "rep16": first[15]}
        else:
            self.status.SetLabel(LEXTransitDefaults)
            settings = defaults
        network = int(settings["network"])
        self.networkChoice.SetSelection(next((i for i, item in enumerate(NETWORK_TYPES) if item[0] == network), 0))
        self.rotationChoice.SetSelection(int(settings.get("rotation", 0)) & 3)
        self._dir_mask = int(settings["direction_mask"]) & 0xFFFFFFFF
        for ctrl, byte in zip(self.dirCtrls, direction_bytes(self._dir_mask)):
            ctrl.SetValue("%02X" % byte)
            ctrl.SetBackgroundColour(wx.NullColour)
        self._show_direction(self._dir_mask)
        self.rep14Hex.SetValue(format_hex32(settings["rep14"]))
        self.rep16Hex.SetValue(format_hex32(settings["rep16"]))
        self._updating = False
        self.Show()
        self.Layout()

    def _show_direction(self, mask):
        self.directionHex.SetValue(format_hex32(mask))
        self.directionPresetChoice.SetSelection(_EDGE_MASKS.index(mask) if mask in _EDGE_MASKS else wx.NOT_FOUND)

    def _read_direction_mask(self):
        """Mask of the four edge fields; invalid ones are highlighted and raise ValueError."""
        values = []
        for ctrl in self.dirCtrls:
            try:
                byte = int(ctrl.GetValue().strip() or "0", 16)
            except ValueError:
                byte = None
            ctrl.SetBackgroundColour(wx.NullColour if byte in VALID_DIRECTION_VALUES else wx.Colour(255, 220, 220))
            ctrl.Refresh()
            values.append(byte)
        if any(value not in VALID_DIRECTION_VALUES for value in values):
            raise ValueError("invalid edge direction value")
        return pack_direction(*values)

    def _choice_network(self):
        index = self.networkChoice.GetSelection()
        return NETWORK_TYPES[0 if index == wx.NOT_FOUND else index][0]

    def OnControl(self, event):
        self._apply_controls(event)

    def OnTextControl(self, event):
        self._apply_controls(event)

    def OnPreset(self, event):
        index = self.directionPresetChoice.GetSelection()
        if not self._updating and index != wx.NOT_FOUND:
            self._updating = True
            self._dir_mask = _EDGE_MASKS[index]
            for ctrl, byte in zip(self.dirCtrls, direction_bytes(self._dir_mask)):
                ctrl.SetValue("%02X" % byte)
            self._show_direction(self._dir_mask)
            self._updating = False
        self._apply_controls(event)

    def _apply_controls(self, event):
        if not self._updating:
            self._submit()
        if hasattr(event, "Skip"):
            event.Skip()

    def _submit(self):
        try:
            mask = self._read_direction_mask()
        except ValueError:
            self.status.SetLabel(LEXTransitInvalidDirValue)
            return
        try:
            values = {"network": self._choice_network(), "rotation": max(self.rotationChoice.GetSelection(), 0),
                      "direction_mask": mask, "rep14": parse_hex32(self.rep14Hex.GetValue()),
                      "rep16": parse_hex32(self.rep16Hex.GetValue())}
        except ValueError:
            self.status.SetLabel(LEXTransitInvalidHex)
            return
        self._updating = True
        self._show_direction(mask)
        self._dir_mask = mask
        self._updating = False
        self.editor.ApplyTransitInspectorEdit(values)

    def OnPickPath(self, event):
        virtual_dat = getattr(self.editor, "virtualDAT", None)
        chosen = None
        if virtual_dat is not None:
            try:
                current = parse_hex32(self.rep16Hex.GetValue())
            except ValueError:
                current = 0
            chosen = pick_sc4path(self, virtual_dat, current_iid=current,
                                  preselect_transports=NETWORK_TO_TRANSPORTS.get(self._choice_network(), ()))
        if chosen is None:
            event.Skip()
            return
        self.rep16Hex.SetValue(format_hex32(chosen))
        self._apply_controls(event)

    def OnClearPath(self, event):
        self.rep16Hex.SetValue(format_hex32(0))
        self._apply_controls(event)


# Per N, E, S, W edge: its mask bits and, in tile units, its midpoint and the inner end of its arm (+y is south).
_EDGE_ARMS = (
    (0x06000000, (0.5, 0.0), (0.5, 0.38)),
    (0x00000006, (1.0, 0.5), (0.62, 0.5)),
    (0x00000600, (0.5, 1.0), (0.5, 0.62)),
    (0x00060000, (0.0, 0.5), (0.38, 0.5)),
)
_TRANSPORT_COLOURS = {
    1: (0.45, 1.0, 0.45), 2: (0.18, 0.48, 1.0), 3: (1.0, 0.42, 0.42), 4: (1.0, 0.9, 0.12),
    5: (0.72, 0.72, 0.72), 6: (1.0, 0.42, 0.82), 7: (0.72, 0.52, 1.0),
}
_STOP_OUTLINE = (0.06, 0.04, 0.04, 0.95)
_STOP_FILL = (0.78, 0.05, 0.04, 0.85)
_WARNING = (1.0, 0.55, 0.0, 0.95)


def _blend():
    glEnable(GL_BLEND)
    glBlendFunc(GL_SRC_ALPHA, GL_ONE_MINUS_SRC_ALPHA)


def draw_transit_overlay(editor, tex_data, active, rot2d, scaling):
    orientation = tex_data[2] & 15
    object_id = tex_data[5] if len(tex_data) > 5 else None
    selected = object_id in getattr(editor, "selected", [])
    minx = tex_data[0] * 16 - editor.lotSizeXOffset
    miny = tex_data[1] * 16 - editor.lotSizeYOffset
    maxx, maxy = minx + 16, miny + 16
    mvp = editor._render_context.mvp
    primitives = editor.glCanvas2D.renderer.primitives
    _blend()
    primitives.rect(minx, miny, maxx, maxy, mvp, color=(0.10, 0.52, 0.95, 0.42) if selected else
                    (0.08, 0.36, 0.78, 0.30 if active else 0.20))
    glDisable(GL_BLEND)

    def edges(mask, colour, width):
        points = []
        for direction, (bits, *_) in enumerate(_EDGE_ARMS):
            if mask & bits:
                arm = _EDGE_ARMS[(direction + (orientation & 3)) % 4]  # turned clockwise with the object
                edge, inner = ((minx + x * 16, miny + y * 16) for x, y in arm[1:])
                points += [(minx + 8, miny + 8), inner, inner, edge]
        primitives.lines(tuple(points), mvp, color=colour, width=width)

    edges(tex_data[6] if len(tex_data) > 6 else 0, (0.1, 0.32, 0.95, 1.0), 1.5)
    edges(tex_data[4], (0.95, 0.15, 0.12, 1.0), 2.5)
    primitives.lines(((minx, miny, 0), (maxx, miny, 0), (maxx, maxy, 0), (minx, maxy, 0)), mvp,
                     color=(0.02, 0.16, 0.35, 1.0), loop=True)
    if active or selected:
        primitives.text(minx + 3, miny + 10, network_short_label(tex_data[3][0]), mvp,
                        color=(1, 1, 1, 1), scale=0.12, rotation=-rot2d, flip_y=True)


def _draw_sc4path(editor, tex_data, active, solid):
    """Paths, direction arrows and stops; solid draws in 3D where height is y."""
    info = transit_path_info(tex_data)
    if not info or not int(info.get("iid", 0) or 0):
        return
    tile_x, tile_y, orientation = tex_data[0], tex_data[1], tex_data[2] & 15
    selected = tex_data[5] in getattr(editor, "selected", [])
    mvp = editor._render_context.mvp
    primitives = editor.glCanvas2D.renderer.primitives
    offset_x, offset_y = editor.lotSizeXOffset, editor.lotSizeYOffset
    if solid:
        glEnable(GL_DEPTH_TEST)
    _blend()

    def place(x, z, height):
        """Offset lot coordinates to a vertex; height is dropped in 2D."""
        return (x - offset_x, height, z - offset_y) if solid else (x - offset_x, z - offset_y)

    def lot(point):
        if solid:
            x, height, z = point_to_lot_3d(tile_x, tile_y, orientation, point)
            return x, z, height
        return (*point_to_lot_2d(tile_x, tile_y, orientation, point), 0)

    def draw(vertices, colour, width=1.0, **kwargs):
        primitives.lines(tuple(place(*vertex) for vertex in vertices), mvp, color=colour, width=width, **kwargs)

    path_file = info.get("path_file")
    if path_file is None:
        x0, z0, x1, z1 = tile_x * 16 + 2, tile_y * 16 + 2, tile_x * 16 + 14, tile_y * 16 + 14
        draw(((x0, z0, 0.25), (x1, z1, 0.25), (x0, z1, 0.25), (x1, z0, 0.25)), _WARNING, 2.0)
        glDisable(GL_BLEND)
        return
    width = 3.0 if selected else 2.0 if active else 1.5
    alpha = 0.95 if selected or active else 0.76 if solid else 0.72
    for path in path_file.paths:
        if len(path.points) < 2:
            continue
        colour = (*_TRANSPORT_COLOURS.get(int(path.transport), (0.95, 0.95, 0.95)), alpha)
        points = [lot(point) for point in path.points]
        draw(points, colour, width, strip=True)
        (x1, z1, _), (x2, z2, height) = points[-2:]
        length = math.hypot(x2 - x1, z2 - z1)
        if length < 0.01:
            continue
        dx, dz = (x2 - x1) / length * 1.4, (z2 - z1) / length * 1.4
        bx, bz = x2 - dx, z2 - dz
        tip = (x2, z2, height)
        draw((tip, (bx - dz * 0.55, bz + dx * 0.55, height), tip, (bx + dz * 0.55, bz - dx * 0.55, height)),
             colour, width)
    for stop in path_file.stops:
        x, z, height = lot(stop.point)
        # A dark cross under a smaller red one; 3D adds a post.
        for size, lift, post, colour, line_width in ((0.75, 0.0, 1.2, _STOP_OUTLINE, 2.0),
                                                     (0.75 * 0.55, 0.02, 0.8, _STOP_FILL, 1.0)):
            y = height + lift
            cross = [(x - size, z - size, y), (x + size, z + size, y), (x - size, z + size, y),
                     (x + size, z - size, y)]
            if solid:
                cross += [(x, z, y), (x, z, height + post)]
            draw(cross, colour, line_width)
    glDisable(GL_BLEND)


def draw_sc4path_overlay_2d(editor, tex_data, active=False):
    _draw_sc4path(editor, tex_data, active, False)


def draw_sc4path_overlay_3d(editor, tex_data, active=False):
    _draw_sc4path(editor, tex_data, active, True)
