from __future__ import annotations

from dataclasses import astuple
from typing import Optional

import wx
import wx.lib.sized_controls as sc

from . import SC4T21Data as T
from . import UITheme
from .SC4LETools import BitmapFromPIL
from .SC4T21Labels import flip_label, problem_text, wealth_label, zone_label
from .T21ManagerDlg import ERROR_TEXT, control
from .TablerIcons import dialog_button_sizer
from .translation import *  # noqa: F401,F403

PATTERN_SIZE_CHOICES = ["%d x %d" % (n, n) for n in range(1, 5)]


def _group(parent, label, prop_ids):
    box = wx.StaticBoxSizer(wx.VERTICAL, parent, label)
    box.GetStaticBox().SetToolTip(prop_ids)
    return box


def _label(sizer, parent, text, border):
    sizer.Add(wx.StaticText(parent, label=text), 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, border)


class PatternGridControl(wx.Panel):
    """Toggle grid of the placement pattern: the T21 appears on the checked world cells. on_change(pattern, size)."""

    def __init__(self, parent, pattern=T.DEFAULT_PATTERN, grid_size=T.DEFAULT_PATTERN_SIZE,
                 on_change=None):
        super().__init__(parent)
        self._pattern = T.normalize_pattern(pattern)
        self._grid_size = T.normalize_pattern_size(grid_size)
        self._on_change = on_change
        self._buttons = [[None] * 4 for _ in range(4)]  # [z][x]

        outer = wx.BoxSizer(wx.VERTICAL)
        grid = wx.GridSizer(rows=4, cols=4, vgap=3, hgap=3)
        for z in range(4):
            for x in range(4):
                self._buttons[z][x] = control(wx.ToggleButton, self, wx.EVT_TOGGLEBUTTON,
                                              lambda evt, x=x, z=z: self._on_cell_toggle(x, z, evt),
                                              label="", size=(34, 28))
                grid.Add(self._buttons[z][x], 0, wx.EXPAND)
        outer.Add(grid, 1, wx.EXPAND | wx.ALL, 4)

        presets = wx.BoxSizer(wx.HORIZONTAL)
        for label, preset in zip(LEXT21PatternPresets, T.PATTERN_PRESETS):
            presets.Add(control(wx.Button, self, wx.EVT_BUTTON,
                                lambda _e, preset=preset: self.set_pattern(
                                    T.pattern_preset(preset, self._pattern, self._grid_size)),
                                label=label, size=(-1, 24), style=wx.BU_EXACTFIT), 0, wx.RIGHT, 3)
        outer.Add(presets, 0, wx.LEFT | wx.RIGHT | wx.BOTTOM, 4)
        self.SetSizer(outer)
        self._sync_ui()

    @property
    def pattern(self):
        return self._pattern

    @property
    def grid_size(self):
        return self._grid_size

    def load(self, pattern, grid_size):
        """Like the setters, without on_change."""
        self._pattern = T.normalize_pattern(pattern)
        self._grid_size = T.normalize_pattern_size(grid_size)
        self._sync_ui()

    def set_grid_size(self, grid_size):
        self.load(self._pattern, grid_size)
        self._notify()

    def set_pattern(self, pattern):
        self.load(pattern, self._grid_size)
        self._notify()

    def _on_cell_toggle(self, gx, gz, evt):
        self.set_pattern(T.set_pattern_cell(self._pattern, self._grid_size, gx, gz, bool(evt.IsChecked())))

    def _sync_ui(self):
        n = self._grid_size
        for z, row in enumerate(self._buttons):
            for x, button in enumerate(row):
                in_range = x < n and z < n
                button.Enable(in_range)
                active = in_range and T.pattern_cell_active(self._pattern, n, x, z)
                button.SetValue(active)
                button.SetLabel("●" if active else "")
        self.SetToolTip(LEXT21PatternGridTip % ", ".join("0x%02X" % b for b in self._pattern))

    def _notify(self):
        if self._on_change is not None:
            self._on_change(self._pattern, self._grid_size)


class PatternPanel(wx.Panel):
    """A size choice above a PatternGridControl."""

    def __init__(self, parent, pattern=T.DEFAULT_PATTERN, grid_size=T.DEFAULT_PATTERN_SIZE,
                 on_change=None):
        super().__init__(parent)
        column = wx.BoxSizer(wx.VERTICAL)
        row = wx.BoxSizer(wx.HORIZONTAL)
        _label(row, self, LEXT21GridSizeLabel, 6)
        self.size_choice = control(wx.Choice, self, wx.EVT_CHOICE,
                                   lambda _e: self.grid.set_grid_size(self.size_choice.GetSelection() + 1),
                                   choices=PATTERN_SIZE_CHOICES)
        self.size_choice.SetSelection(T.normalize_pattern_size(grid_size) - 1)
        row.Add(self.size_choice)
        column.Add(row, 0, wx.ALL, 4)
        self.grid = PatternGridControl(self, pattern, grid_size, on_change)
        column.Add(self.grid, 1, wx.EXPAND | wx.ALL, 2)
        self.SetSizer(column)

    @property
    def pattern(self):
        return self.grid.pattern

    @property
    def grid_size(self):
        return self.grid.grid_size

    def load(self, pattern, grid_size):
        """Show a pattern without calling on_change."""
        self.size_choice.SetSelection(T.normalize_pattern_size(grid_size) - 1)
        self.grid.load(pattern, grid_size)


class T21PropertiesDialog(sc.SizedDialog):
    """Modal editor of the placement rules of a T21."""

    def __init__(self, parent, exemplar, virtual_dat, read_only: bool = False, read_only_reason: str = "",
                 can_copy: bool = False):
        """can_copy gives a read-only dialog a Copy T21 button, which closes it and sets copy_requested."""
        super().__init__(parent, wx.ID_ANY, LEXT21PropertiesTitle, style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER)
        self.exemplar = exemplar
        self.virtual_dat = virtual_dat
        self.read_only = bool(read_only)
        self.copy_requested = False
        self.cfg = T.parse_t21_config(exemplar)
        self._tile_ids = tuple(t for t in self.cfg.tile_ids if t)
        self._resolver = virtual_dat.GetNetworkTileResolver() if virtual_dat is not None else None

        outer = self.GetContentsPane()
        outer.SetSizerType("vertical")
        pane = wx.Panel(outer)
        pane.SetSizerProps(expand=True, proportion=1)
        root = wx.BoxSizer(wx.VERTICAL)
        pane.SetSizer(root)
        if self.read_only and read_only_reason:
            note = wx.Panel(pane)
            note.SetBackgroundColour(UITheme.read_only_note_colour())
            sizer = wx.BoxSizer(wx.VERTICAL)
            self.read_only_lbl = wx.StaticText(note, label=read_only_reason)
            self.read_only_lbl.Wrap(560)
            sizer.Add(self.read_only_lbl, 0, wx.ALL, 6)
            note.SetSizer(sizer)
            root.Add(note, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.TOP, 6)

        top = wx.BoxSizer(wx.HORIZONTAL)
        left = wx.BoxSizer(wx.VERTICAL)
        left.Add(self._build_identity(pane), 1, wx.EXPAND | wx.BOTTOM, 6)

        box = _group(pane, LEXT21GroupRotations, "0xEC3BD470")
        row = wx.BoxSizer(wx.HORIZONTAL)
        self.rot_checks = []
        for rot in range(4):
            check = wx.CheckBox(box.GetStaticBox(), label=LEXT21RotationNames[rot])
            check.SetValue(rot in T.allowed_rotations(self.cfg.rotations))
            self.rot_checks.append(check)
            row.Add(check, 0, wx.RIGHT, 8)
        box.Add(row, 0, wx.ALL, 4)
        left.Add(box, 0, wx.EXPAND | wx.BOTTOM, 6)

        box = _group(pane, LEXT21GroupFlips, "0xCC3E4755")
        self.flip_radios = {}
        for i, value in enumerate(T.FLIP_VALUES):
            radio = wx.RadioButton(box.GetStaticBox(), label=flip_label(value), style=wx.RB_GROUP if i == 0 else 0)
            radio.SetValue(self.cfg.flips == value)
            self.flip_radios[value] = radio
            box.Add(radio, 0, wx.ALL, 2)
        left.Add(box, 0, wx.EXPAND)
        top.Add(left, 1, wx.EXPAND | wx.RIGHT, 8)

        box = _group(pane, LEXT21GroupPattern, "0x49D55951, 0xCA81B8D4")
        sb = box.GetStaticBox()
        self.pattern_panel = PatternPanel(sb, self.cfg.pattern, self.cfg.pattern_size)
        if self.cfg.pattern_size == 0:
            warning = wx.StaticText(self.pattern_panel, label=LEXT21SizeZeroWarning)
            warning.SetForegroundColour(wx.Colour(*ERROR_TEXT))
            warning.Wrap(220)
            self.pattern_panel.GetSizer().Insert(1, warning, 0, wx.ALL, 4)  # below the size choice
        box.Add(self.pattern_panel, 1, wx.EXPAND)
        help_lbl = wx.StaticText(sb, label=LEXT21PatternGridHelp)
        help_lbl.Wrap(220)
        box.Add(help_lbl, 0, wx.ALL, 4)
        top.Add(box, 1, wx.EXPAND)
        root.Add(top, 1, wx.EXPAND | wx.ALL, 6)

        below = wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM
        root.Add(self._build_zones(pane), 0, below, 6)
        root.Add(self._build_wealth_slope(pane), 0, below, 6)

        if self.read_only:
            for ctrl in (self.name_ctrl, self.pattern_panel, self.slope_cb, *self.tile_buttons, *self.rot_checks,
                         *self.flip_radios.values(), *self.wealth_checks.values(), *self.zone_checks.values(),
                         *(head for head, _zones in self._zone_heads), *self._zone_buttons):
                ctrl.Enable(False)
            self.SetButtonSizer(self._read_only_buttons(can_copy))
        else:
            self.SetButtonSizer(dialog_button_sizer(self, wx.OK | wx.CANCEL))
        self.Bind(wx.EVT_BUTTON, self._on_ok, id=wx.ID_OK)
        self._fill_tile_list(0)
        self._sync_slope()
        self._shown_values = astuple(self.get_config())
        self.Fit()
        self.SetMinSize(self.GetSize())
        UITheme.apply_app_icon(self)

    def _build_identity(self, pane):
        box = _group(pane, LEXT21GroupTile, "0x00000020, 0xC9A5A1BE")
        sb = box.GetStaticBox()
        row = wx.BoxSizer(wx.HORIZONTAL)
        _label(row, sb, LEXT21NameLabel, 6)
        self.name_ctrl = wx.TextCtrl(sb, value=self.cfg.name)
        row.Add(self.name_ctrl, 1, wx.EXPAND)
        box.Add(row, 0, wx.EXPAND | wx.ALL, 4)

        row = wx.BoxSizer(wx.HORIZONTAL)
        self.tile_list = control(wx.ListBox, sb, wx.EVT_LISTBOX, lambda _e: self._refresh_tile_preview(),
                                 size=(150, 84))
        row.Add(self.tile_list, 1, wx.EXPAND | wx.RIGHT, 4)
        buttons = wx.BoxSizer(wx.VERTICAL)
        handlers = (self._on_add_tile, self._on_change_tile, self._on_type_tiles, self._on_remove_tile)
        self.tile_buttons = [control(wx.Button, sb, wx.EVT_BUTTON, handler, label=label, size=(-1, 24))
                             for label, handler in zip(LEXT21TileButtons, handlers)]
        for button in self.tile_buttons:
            buttons.Add(button, 0, wx.EXPAND | wx.BOTTOM, 2)
        row.Add(buttons)
        box.Add(row, 1, wx.EXPAND | wx.ALL, 4)

        row = wx.BoxSizer(wx.HORIZONTAL)
        self.thumb_bmp = wx.StaticBitmap(sb, size=(128, 128))
        row.Add(self.thumb_bmp, 0, wx.RIGHT, 8)
        info = wx.BoxSizer(wx.VERTICAL)
        self.tile_kind_lbl = wx.StaticText(sb, label="")
        info.Add(self.tile_kind_lbl, 0, wx.BOTTOM, 4)
        variation = wx.BoxSizer(wx.HORIZONTAL)
        _label(variation, sb, LEXT21VariationLabel, 4)
        self.var_choice = control(wx.Choice, sb, wx.EVT_CHOICE, lambda _e: self._refresh_thumbnail())
        variation.Add(self.var_choice)
        info.Add(variation)
        row.Add(info, 1, wx.EXPAND)
        box.Add(row, 0, wx.EXPAND | wx.ALL, 4)
        return box

    def _build_zones(self, pane):
        """A group of several zones has a three-state head box; a single zone is a plain box."""
        box = _group(pane, LEXT21GroupZones, "0x88EDC793")
        sb = box.GetStaticBox()
        self.zone_checks = {}
        self._zone_heads = []
        grid = wx.FlexGridSizer(0, 2, 4, 12)
        for label, zones in zip(LEXT21ZoneGroups, T.ZONE_GROUPS):
            if len(zones) == 1:
                head = self.zone_checks[zones[0]] = control(wx.CheckBox, sb, tip="0x%02X" % zones[0], label=label)
                grid.Add(head, 0, wx.ALIGN_CENTER_VERTICAL)
                grid.AddSpacer(0)
                continue
            head = wx.CheckBox(sb, label=label, style=wx.CHK_3STATE)
            head.Bind(wx.EVT_CHECKBOX, lambda _e, head=head, zones=zones: self._set_zones(
                zones, head.Get3StateValue() == wx.CHK_CHECKED, keep_others=True))
            self._zone_heads.append((head, zones))
            grid.Add(head, 0, wx.ALIGN_CENTER_VERTICAL)
            members = wx.BoxSizer(wx.HORIZONTAL)
            for zone in zones:
                self.zone_checks[zone] = control(wx.CheckBox, sb, wx.EVT_CHECKBOX, lambda _e: self._sync_zone_heads(),
                                                 "0x%02X" % zone, label=zone_label(zone))
                members.Add(self.zone_checks[zone], 0, wx.RIGHT, 10)
            grid.Add(members, 0, wx.ALIGN_CENTER_VERTICAL)
        for zone, check in self.zone_checks.items():
            check.SetValue(zone in self.cfg.zones)
        box.Add(grid, 0, wx.ALL, 4)
        buttons = wx.BoxSizer(wx.HORIZONTAL)
        self._zone_buttons = [
            control(wx.Button, sb, wx.EVT_BUTTON, lambda _e, on=on: self._set_zones(range(16), on), label=label,
                    size=(-1, 22), style=wx.BU_EXACTFIT)
            for label, on in zip(LEXT21ZoneButtons, (True, False))]
        for button in self._zone_buttons:
            buttons.Add(button, 0, wx.RIGHT, 3)
        box.Add(buttons, 0, wx.LEFT | wx.RIGHT | wx.BOTTOM, 4)
        self._sync_zone_heads()
        return box

    def _build_wealth_slope(self, pane):
        bottom = wx.BoxSizer(wx.HORIZONTAL)
        box = _group(pane, LEXT21GroupWealth, "0x88EDC795")
        row = wx.BoxSizer(wx.HORIZONTAL)
        self.wealth_checks = {}
        for wealth in range(4):
            check = self.wealth_checks[wealth] = wx.CheckBox(box.GetStaticBox(), label=wealth_label(wealth))
            check.SetValue(wealth in self.cfg.wealths)
            row.Add(check, 0, wx.RIGHT, 10)
        box.Add(row, 0, wx.ALL, 4)
        bottom.Add(box, 1, wx.EXPAND | wx.RIGHT, 8)

        box = _group(pane, LEXT21GroupSlope, "0xAA120972, 0xAA120973")
        sb = box.GetStaticBox()
        self.slope_cb = control(wx.CheckBox, sb, wx.EVT_CHECKBOX, lambda _e: self._sync_slope(), label=LEXT21LimitSlope)
        self.slope_cb.SetValue(self.cfg.slope_kind == "network")
        box.Add(self.slope_cb, 0, wx.ALL, 4)
        row = wx.BoxSizer(wx.HORIZONTAL)
        spins = []
        for label, value, border in ((LEXT21SlopeMin, self.cfg.min_slope, 12),
                                     (LEXT21SlopeMax, self.cfg.max_slope, 0)):
            _label(row, sb, label, 4)
            spin = wx.SpinCtrlDouble(sb, min=0.0, max=90.0, initial=value, inc=1.0)
            spin.SetDigits(1)
            row.Add(spin, 0, wx.RIGHT, border)
            spins.append(spin)
        self.min_slope_ctrl, self.max_slope_ctrl = spins
        box.Add(row, 0, wx.ALL, 4)
        bottom.Add(box, 1, wx.EXPAND)
        return bottom

    def _read_only_buttons(self, can_copy):
        row = wx.BoxSizer(wx.HORIZONTAL)
        if can_copy:
            self.copy_btn = control(wx.Button, self, wx.EVT_BUTTON, self._on_copy, LEXT21MakeCopyTip,
                                    label=LEXT21CopyMenuItem)
            row.Add(self.copy_btn)
        row.AddStretchSpacer(1)
        close = wx.Button(self, wx.ID_CANCEL, propertyPageClose)
        close.SetDefault()
        row.Add(close)
        return row

    def _on_copy(self, _evt):
        self.copy_requested = True
        self.EndModal(wx.ID_CANCEL)

    def _fill_tile_list(self, select):
        self.tile_list.Set(["0x%08X" % t for t in self._tile_ids])
        if self._tile_ids:
            self.tile_list.SetSelection(max(0, min(select, len(self._tile_ids) - 1)))
        self.tile_buttons[1].Enable(bool(self._tile_ids) and not self.read_only)
        self.tile_buttons[3].Enable(len(self._tile_ids) > 1 and not self.read_only)
        self._refresh_tile_preview()

    def _selected_tile(self):
        idx = self.tile_list.GetSelection()
        return self._tile_ids[idx] if 0 <= idx < len(self._tile_ids) else None

    def _pick_tile(self, initial):
        if self.virtual_dat is None:
            return None
        from .T21ManagerDlg import pick_network_tile

        return pick_network_tile(self, self.virtual_dat, initial)

    def _on_add_tile(self, _evt):
        tile = self._pick_tile(self._selected_tile())
        if tile is None:
            return
        if tile not in self._tile_ids:
            self._tile_ids += (tile,)
        self._fill_tile_list(self._tile_ids.index(tile))

    def _on_change_tile(self, _evt):
        old = self._selected_tile()
        tile = self._pick_tile(old)
        if tile is not None and old is not None:
            self._tile_ids = T.replace_tile_id(self._tile_ids, old, tile)
            self._fill_tile_list(self._tile_ids.index(tile))

    def _on_type_tiles(self, _evt):
        text = ", ".join("0x%08X" % t for t in self._tile_ids)
        while True:
            dlg = wx.TextEntryDialog(self, LEXT21TypeTilesMsg, LEXT21PropertiesTitle, text)
            try:
                if dlg.ShowModal() != wx.ID_OK:
                    return
                text = dlg.GetValue()
            finally:
                dlg.Destroy()
            ids, bad = T.parse_tile_id_text(text)
            if ids and not bad:
                self._tile_ids = ids
                self._fill_tile_list(0)
                return
            wx.MessageBox(LEXT21BadTileIds % ", ".join(bad) if bad else LEXT21NoTileIds,
                          LEXT21PropertiesTitle, wx.OK | wx.ICON_WARNING, self)

    def _on_remove_tile(self, _evt):
        idx = self.tile_list.GetSelection()
        if len(self._tile_ids) > 1 and idx >= 0:
            self._tile_ids = self._tile_ids[:idx] + self._tile_ids[idx + 1:]
            self._fill_tile_list(idx)

    def _refresh_tile_preview(self):
        tile = self._selected_tile()
        if self._resolver is None or tile is None:
            self.tile_kind_lbl.SetLabel("")
            self.var_choice.Set([])
            return
        asset = self._resolver.resolve(tile)
        kind = {"fsh": LEXT21KindFlat, "s3d": LEXT21KindModel}.get(asset.kind, LEXT21KindMissing)
        has_path = bool(asset.sc4path_info and asset.sc4path_info.get("path_file") is not None)
        self.tile_kind_lbl.SetLabel(kind + (" · SC4Path" if has_path else ""))
        self.var_choice.Set([str(v) for v in list(asset.available_variations) or [0]])
        self.var_choice.SetSelection(0)
        self._refresh_thumbnail()

    def _refresh_thumbnail(self):
        tile = self._selected_tile()
        if self._resolver is None or tile is None:
            return
        choice = self.var_choice
        variation = int(choice.GetString(choice.GetSelection()) or 0) if choice.GetCount() else 0
        self.thumb_bmp.SetBitmap(BitmapFromPIL(
            self._resolver.get_tile_thumbnail_pil(tile, variation=variation, size=128)))

    def _set_zones(self, zones, on, keep_others=False):
        for zone in range(16):
            if zone in zones:
                self.zone_checks[zone].SetValue(on)
            elif not keep_others:
                self.zone_checks[zone].SetValue(False)
        self._sync_zone_heads()

    def _sync_zone_heads(self):
        for head, zones in self._zone_heads:
            n = sum(self.zone_checks[z].IsChecked() for z in zones)
            head.Set3StateValue(
                wx.CHK_CHECKED if n == len(zones) else wx.CHK_UNCHECKED if n == 0 else wx.CHK_UNDETERMINED)

    def _sync_slope(self):
        on = self.slope_cb.IsChecked() and not self.read_only
        self.min_slope_ctrl.Enable(on)
        self.max_slope_ctrl.Enable(on)

    def _on_ok(self, evt):
        if not self._tile_ids:
            wx.MessageBox(LEXT21NoTileIds, self.GetTitle(), wx.OK | wx.ICON_WARNING, self)
            return
        problems = T.t21_problems(self.get_config())
        if problems:
            message = LEXT21NeverAppearsMsg % "\n".join("- " + problem_text(p) for p in problems)
            if wx.MessageBox(message, self.GetTitle(), wx.YES_NO | wx.ICON_WARNING, self) != wx.YES:
                return
        evt.Skip()

    def get_config(self) -> T.T21Config:
        size = T.edited_pattern_size(self.cfg, self.pattern_panel.grid_size)
        name = self.name_ctrl.GetValue().strip()
        return T.T21Config(
            name=name,
            has_name_prop=bool(name),
            tile_ids=tuple(self._tile_ids) or (0,),
            pattern=self.pattern_panel.pattern,
            has_pattern_prop=True,
            pattern_size=size,
            has_pattern_size_prop=T.pattern_size_prop_needed(self.cfg, size),
            rotations=sum(1 << rot for rot, check in enumerate(self.rot_checks) if check.IsChecked()),
            flips=next((value for value, radio in self.flip_radios.items() if radio.GetValue()), T.FLIP_ANY),
            zones=tuple(z for z in range(16) if self.zone_checks[z].IsChecked()),
            wealths=tuple(w for w in range(4) if self.wealth_checks[w].IsChecked()),
            min_slope=float(self.min_slope_ctrl.GetValue()),
            max_slope=float(self.max_slope_ctrl.GetValue()),
            slope_kind="network" if self.slope_cb.IsChecked() else "none",
        )

    def apply_to_exemplar(self) -> bool:
        """False, with the exemplar untouched, if there is nothing to write."""
        if self.read_only:
            return False
        cfg = self.get_config()
        # An unchanged OK still writes to repair size 0 (crashes the game) and tile ID 0 (removes the T21).
        repairs = self.cfg.pattern_size == 0 or 0 in self.cfg.tile_ids
        if astuple(cfg) == self._shown_values and not repairs:
            return False
        T.apply_t21_config(self.exemplar, cfg, self.virtual_dat.properties)
        self.cfg = cfg
        return True
