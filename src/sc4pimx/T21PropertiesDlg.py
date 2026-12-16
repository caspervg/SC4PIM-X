"""T21 Properties dialog: tile IDs, placement pattern, rotations, flips, zones, wealth and slope."""

from __future__ import annotations

import logging
from dataclasses import astuple
from typing import Callable, Optional, Tuple

import wx
import wx.lib.sized_controls as sc

from . import UITheme
from .SC4LETools import BitmapFromPIL
from .SC4T21Data import (
    DEFAULT_PATTERN,
    DEFAULT_PATTERN_SIZE,
    FLIP_ANY,
    FLIP_VALUES,
    PATTERN_PRESETS,
    ZONE_GROUPS,
    T21Config,
    allowed_rotations,
    apply_t21_config,
    edited_pattern_size,
    normalize_pattern,
    normalize_pattern_size,
    parse_t21_config,
    parse_tile_id_text,
    pattern_cell_active,
    pattern_preset,
    pattern_size_prop_needed,
    replace_tile_id,
    set_pattern_cell,
    t21_problems,
)
from .SC4T21Labels import flip_label, problem_text, wealth_label, zone_label
from .T21ManagerDlg import ERROR_TEXT
from .TablerIcons import dialog_button_sizer
from .translation import *  # noqa: F401,F403

logger = logging.getLogger(__name__)


def _group(parent, label: str, prop_ids: str) -> wx.StaticBoxSizer:
    box = wx.StaticBoxSizer(wx.VERTICAL, parent, label)
    box.GetStaticBox().SetToolTip(prop_ids)
    return box


class PatternGridControl(wx.Panel):
    """Clickable N x N grid for kPropertyID_NetworkPlacementPattern: a T21 appears on the checked world cells."""

    def __init__(
        self,
        parent,
        pattern: Tuple[int, int, int, int] = DEFAULT_PATTERN,
        grid_size: int = DEFAULT_PATTERN_SIZE,
        on_change: Optional[Callable[[Tuple[int, int, int, int], int], None]] = None,
    ):
        super().__init__(parent)
        self._pattern = normalize_pattern(pattern)
        self._grid_size = normalize_pattern_size(grid_size)
        self._on_change = on_change
        self._buttons = [[None] * 4 for _ in range(4)]

        outer = wx.BoxSizer(wx.VERTICAL)
        grid = wx.GridSizer(rows=4, cols=4, vgap=3, hgap=3)
        for gz in range(4):
            for gx in range(4):
                btn = wx.ToggleButton(self, label="", size=(34, 28))
                btn.Bind(wx.EVT_TOGGLEBUTTON, lambda evt, x=gx, z=gz: self._on_cell_toggle(x, z, evt))
                self._buttons[gz][gx] = btn
                grid.Add(btn, 0, wx.EXPAND)
        outer.Add(grid, 1, wx.EXPAND | wx.ALL, 4)

        presets = wx.BoxSizer(wx.HORIZONTAL)
        for label, preset in zip(LEXT21PatternPresets, PATTERN_PRESETS):
            b = wx.Button(self, label=label, size=(-1, 24), style=wx.BU_EXACTFIT)
            b.Bind(wx.EVT_BUTTON, lambda _e, p=preset: self.set_pattern(pattern_preset(p, self._pattern, self._grid_size)))
            presets.Add(b, 0, wx.RIGHT, 3)
        outer.Add(presets, 0, wx.LEFT | wx.RIGHT | wx.BOTTOM, 4)

        self.SetSizer(outer)
        self._sync_ui()

    @property
    def pattern(self) -> Tuple[int, int, int, int]:
        return self._pattern

    @property
    def grid_size(self) -> int:
        return self._grid_size

    def load(self, pattern: Tuple[int, int, int, int], grid_size: int) -> None:
        """Show a pattern without calling on_change."""
        self._pattern = normalize_pattern(pattern)
        self._grid_size = normalize_pattern_size(grid_size)
        self._sync_ui()

    def set_grid_size(self, grid_size: int) -> None:
        self._grid_size = normalize_pattern_size(grid_size)
        self._sync_ui()
        self._notify()

    def set_pattern(self, pattern: Tuple[int, int, int, int]) -> None:
        self._pattern = normalize_pattern(pattern)
        self._sync_ui()
        self._notify()

    def _on_cell_toggle(self, gx: int, gz: int, evt) -> None:
        self._pattern = set_pattern_cell(self._pattern, self._grid_size, gx, gz, bool(evt.IsChecked()))
        self._sync_ui()
        self._notify()

    def _sync_ui(self) -> None:
        n = self._grid_size
        for gz in range(4):
            for gx in range(4):
                btn = self._buttons[gz][gx]
                in_range = gx < n and gz < n
                btn.Enable(in_range)
                active = in_range and pattern_cell_active(self._pattern, n, gx, gz)
                btn.SetValue(active)
                btn.SetLabel("●" if active else "")
        self.SetToolTip(LEXT21PatternGridTip % ", ".join("0x%02X" % b for b in self._pattern))

    def _notify(self) -> None:
        if self._on_change is not None:
            self._on_change(self._pattern, self._grid_size)


PATTERN_SIZE_CHOICES = ["%d x %d" % (n, n) for n in range(1, 5)]


class PatternPanel(wx.Panel):
    """The pattern size choice above a PatternGridControl."""

    def __init__(
        self,
        parent,
        pattern: Tuple[int, int, int, int] = DEFAULT_PATTERN,
        grid_size: int = DEFAULT_PATTERN_SIZE,
        on_change: Optional[Callable[[Tuple[int, int, int, int], int], None]] = None,
    ):
        super().__init__(parent)
        col = wx.BoxSizer(wx.VERTICAL)
        size_row = wx.BoxSizer(wx.HORIZONTAL)
        size_row.Add(wx.StaticText(self, label=LEXT21GridSizeLabel), 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 6)
        self.size_choice = wx.Choice(self, choices=PATTERN_SIZE_CHOICES)
        self.size_choice.SetSelection(normalize_pattern_size(grid_size) - 1)
        self.size_choice.Bind(wx.EVT_CHOICE, lambda _e: self.grid.set_grid_size(self.size_choice.GetSelection() + 1))
        size_row.Add(self.size_choice, 0)
        col.Add(size_row, 0, wx.ALL, 4)
        self.grid = PatternGridControl(self, pattern, grid_size, on_change)
        col.Add(self.grid, 1, wx.EXPAND | wx.ALL, 2)
        self.SetSizer(col)

    @property
    def pattern(self) -> Tuple[int, int, int, int]:
        return self.grid.pattern

    @property
    def grid_size(self) -> int:
        return self.grid.grid_size

    def load(self, pattern: Tuple[int, int, int, int], grid_size: int) -> None:
        """Show a pattern and its size without calling on_change."""
        self.size_choice.SetSelection(normalize_pattern_size(grid_size) - 1)
        self.grid.load(pattern, grid_size)


class T21PropertiesDialog(sc.SizedDialog):
    """Modal dialog for the rules that decide where the game places a T21."""

    def __init__(self, parent, exemplar, virtual_dat, read_only: bool = False, read_only_reason: str = "",
                 can_copy: bool = False):
        """*read_only_reason* tells a read-only dialog why the T21 cannot change. With *can_copy*, a read-only
        dialog has a Copy T21 button: it closes the dialog and sets copy_requested, and the caller makes the copy."""
        super().__init__(parent, wx.ID_ANY, LEXT21PropertiesTitle, style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER)
        self.exemplar = exemplar
        self.virtual_dat = virtual_dat
        self.read_only = bool(read_only)
        self.copy_requested = False
        self.cfg = parse_t21_config(exemplar)
        self._tile_ids = tuple(t for t in self.cfg.tile_ids if t) or ()
        self._resolver = virtual_dat.GetNetworkTileResolver() if virtual_dat is not None else None

        outer = self.GetContentsPane()
        outer.SetSizerType("vertical")
        pane = wx.Panel(outer)
        pane.SetSizerProps(expand=True, proportion=1)
        pane.SetSizer(wx.BoxSizer(wx.VERTICAL))
        if self.read_only and read_only_reason:
            note = wx.Panel(pane)
            note.SetBackgroundColour(UITheme.read_only_note_colour())
            note_sizer = wx.BoxSizer(wx.VERTICAL)
            self.read_only_lbl = wx.StaticText(note, label=read_only_reason)
            self.read_only_lbl.Wrap(560)
            note_sizer.Add(self.read_only_lbl, 0, wx.ALL, 6)
            note.SetSizer(note_sizer)
            pane.GetSizer().Add(note, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.TOP, 6)

        top_row = wx.BoxSizer(wx.HORIZONTAL)
        left_box = wx.BoxSizer(wx.VERTICAL)

        # Name and tile IDs
        id_box = _group(pane, LEXT21GroupTile, "0x00000020, 0xC9A5A1BE")
        sb = id_box.GetStaticBox()
        name_row = wx.BoxSizer(wx.HORIZONTAL)
        name_row.Add(wx.StaticText(sb, label=LEXT21NameLabel), 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 6)
        self.name_ctrl = wx.TextCtrl(sb, value=self.cfg.name)
        name_row.Add(self.name_ctrl, 1, wx.EXPAND)
        id_box.Add(name_row, 0, wx.EXPAND | wx.ALL, 4)

        tiles_row = wx.BoxSizer(wx.HORIZONTAL)
        self.tile_list = wx.ListBox(sb, size=(150, 84))
        self.tile_list.Bind(wx.EVT_LISTBOX, lambda _e: self._refresh_tile_preview())
        tiles_row.Add(self.tile_list, 1, wx.EXPAND | wx.RIGHT, 4)
        tile_btns = wx.BoxSizer(wx.VERTICAL)
        self.tile_buttons = []
        for label, handler in zip(LEXT21TileButtons, (self._on_add_tile, self._on_change_tile,
                                                      self._on_type_tiles, self._on_remove_tile)):
            b = wx.Button(sb, label=label, size=(-1, 24))
            b.Bind(wx.EVT_BUTTON, handler)
            tile_btns.Add(b, 0, wx.EXPAND | wx.BOTTOM, 2)
            self.tile_buttons.append(b)
        tiles_row.Add(tile_btns, 0)
        id_box.Add(tiles_row, 1, wx.EXPAND | wx.ALL, 4)

        preview_row = wx.BoxSizer(wx.HORIZONTAL)
        self.thumb_bmp = wx.StaticBitmap(sb, size=(128, 128))
        preview_row.Add(self.thumb_bmp, 0, wx.RIGHT, 8)
        info_col = wx.BoxSizer(wx.VERTICAL)
        self.tile_kind_lbl = wx.StaticText(sb, label="")
        info_col.Add(self.tile_kind_lbl, 0, wx.BOTTOM, 4)
        var_row = wx.BoxSizer(wx.HORIZONTAL)
        var_row.Add(wx.StaticText(sb, label=LEXT21VariationLabel), 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 4)
        self.var_choice = wx.Choice(sb)
        self.var_choice.Bind(wx.EVT_CHOICE, lambda _e: self._refresh_thumbnail())
        var_row.Add(self.var_choice, 0)
        info_col.Add(var_row, 0)
        preview_row.Add(info_col, 1, wx.EXPAND)
        id_box.Add(preview_row, 0, wx.EXPAND | wx.ALL, 4)
        left_box.Add(id_box, 1, wx.EXPAND | wx.BOTTOM, 6)

        rot_box = _group(pane, LEXT21GroupRotations, "0xEC3BD470")
        sb = rot_box.GetStaticBox()
        rot_row = wx.BoxSizer(wx.HORIZONTAL)
        self.rot_checks = []
        for idx in range(4):
            cb = wx.CheckBox(sb, label=LEXT21RotationNames[idx])
            cb.SetValue(idx in allowed_rotations(self.cfg.rotations))
            self.rot_checks.append(cb)
            rot_row.Add(cb, 0, wx.RIGHT, 8)
        rot_box.Add(rot_row, 0, wx.ALL, 4)
        left_box.Add(rot_box, 0, wx.EXPAND | wx.BOTTOM, 6)

        flip_box = _group(pane, LEXT21GroupFlips, "0xCC3E4755")
        sb = flip_box.GetStaticBox()
        self.flip_radios = {}
        for i, val in enumerate(FLIP_VALUES):
            rb = wx.RadioButton(sb, label=flip_label(val), style=wx.RB_GROUP if i == 0 else 0)
            rb.SetValue(self.cfg.flips == val)
            self.flip_radios[val] = rb
            flip_box.Add(rb, 0, wx.ALL, 2)
        left_box.Add(flip_box, 0, wx.EXPAND)
        top_row.Add(left_box, 1, wx.EXPAND | wx.RIGHT, 8)

        pat_box = _group(pane, LEXT21GroupPattern, "0x49D55951, 0xCA81B8D4")
        sb = pat_box.GetStaticBox()
        self.pattern_panel = PatternPanel(sb, self.cfg.pattern, self.cfg.pattern_size)
        if self.cfg.pattern_size == 0:
            warn = wx.StaticText(self.pattern_panel, label=LEXT21SizeZeroWarning)
            warn.SetForegroundColour(wx.Colour(*ERROR_TEXT))
            warn.Wrap(220)
            # Below the size choice.
            self.pattern_panel.GetSizer().Insert(1, warn, 0, wx.ALL, 4)
        pat_box.Add(self.pattern_panel, 1, wx.EXPAND)
        pat_help = wx.StaticText(sb, label=LEXT21PatternGridHelp)
        pat_help.Wrap(220)
        pat_box.Add(pat_help, 0, wx.ALL, 4)
        top_row.Add(pat_box, 1, wx.EXPAND)
        pane.GetSizer().Add(top_row, 1, wx.EXPAND | wx.ALL, 6)

        zone_box = _group(pane, LEXT21GroupZones, "0x88EDC793")
        sb = zone_box.GetStaticBox()
        self.zone_checks = {}
        self._zone_heads = []
        zgrid = wx.FlexGridSizer(0, 2, 4, 12)
        for label, zones in zip(LEXT21ZoneGroups, ZONE_GROUPS):
            if len(zones) == 1:
                head = wx.CheckBox(sb, label=label)
                head.SetToolTip("0x%02X" % zones[0])
                self.zone_checks[zones[0]] = head
                zgrid.Add(head, 0, wx.ALIGN_CENTER_VERTICAL)
                zgrid.AddSpacer(0)
                continue
            head = wx.CheckBox(sb, label=label, style=wx.CHK_3STATE)
            head.Bind(wx.EVT_CHECKBOX, lambda _e, h=head, zs=zones: self._set_zones(
                zs, h.Get3StateValue() == wx.CHK_CHECKED, keep_others=True))
            self._zone_heads.append((head, zones))
            zgrid.Add(head, 0, wx.ALIGN_CENTER_VERTICAL)
            members = wx.BoxSizer(wx.HORIZONTAL)
            for z in zones:
                cb = wx.CheckBox(sb, label=zone_label(z))
                cb.SetToolTip("0x%02X" % z)
                cb.Bind(wx.EVT_CHECKBOX, lambda _e: self._sync_zone_heads())
                self.zone_checks[z] = cb
                members.Add(cb, 0, wx.RIGHT, 10)
            zgrid.Add(members, 0, wx.ALIGN_CENTER_VERTICAL)
        for z, cb in self.zone_checks.items():
            cb.SetValue(z in self.cfg.zones)
        zone_box.Add(zgrid, 0, wx.ALL, 4)
        z_btns = wx.BoxSizer(wx.HORIZONTAL)
        self._zone_buttons = []
        for label, on in zip(LEXT21ZoneButtons, (True, False)):
            b = wx.Button(sb, label=label, size=(-1, 22), style=wx.BU_EXACTFIT)
            b.Bind(wx.EVT_BUTTON, lambda _e, v=on: self._set_zones(range(16), v))
            z_btns.Add(b, 0, wx.RIGHT, 3)
            self._zone_buttons.append(b)
        zone_box.Add(z_btns, 0, wx.LEFT | wx.RIGHT | wx.BOTTOM, 4)
        pane.GetSizer().Add(zone_box, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 6)
        self._sync_zone_heads()

        bot_row = wx.BoxSizer(wx.HORIZONTAL)
        wealth_box = _group(pane, LEXT21GroupWealth, "0x88EDC795")
        sb = wealth_box.GetStaticBox()
        w_row = wx.BoxSizer(wx.HORIZONTAL)
        self.wealth_checks = {}
        for w in range(4):
            cb = wx.CheckBox(sb, label=wealth_label(w))
            cb.SetValue(w in self.cfg.wealths)
            self.wealth_checks[w] = cb
            w_row.Add(cb, 0, wx.RIGHT, 10)
        wealth_box.Add(w_row, 0, wx.ALL, 4)
        bot_row.Add(wealth_box, 1, wx.EXPAND | wx.RIGHT, 8)

        slope_box = _group(pane, LEXT21GroupSlope, "0xAA120972, 0xAA120973")
        sb = slope_box.GetStaticBox()
        self.slope_cb = wx.CheckBox(sb, label=LEXT21LimitSlope)
        self.slope_cb.SetValue(self.cfg.slope_kind == "network")
        self.slope_cb.Bind(wx.EVT_CHECKBOX, lambda _e: self._sync_slope())
        slope_box.Add(self.slope_cb, 0, wx.ALL, 4)
        s_row = wx.BoxSizer(wx.HORIZONTAL)
        s_row.Add(wx.StaticText(sb, label=LEXT21SlopeMin), 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 4)
        self.min_slope_ctrl = wx.SpinCtrlDouble(sb, min=0.0, max=90.0, initial=self.cfg.min_slope, inc=1.0)
        self.min_slope_ctrl.SetDigits(1)
        s_row.Add(self.min_slope_ctrl, 0, wx.RIGHT, 12)
        s_row.Add(wx.StaticText(sb, label=LEXT21SlopeMax), 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 4)
        self.max_slope_ctrl = wx.SpinCtrlDouble(sb, min=0.0, max=90.0, initial=self.cfg.max_slope, inc=1.0)
        self.max_slope_ctrl.SetDigits(1)
        s_row.Add(self.max_slope_ctrl, 0)
        slope_box.Add(s_row, 0, wx.ALL, 4)
        bot_row.Add(slope_box, 1, wx.EXPAND)
        pane.GetSizer().Add(bot_row, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 6)

        if self.read_only:
            for ctrl in (self.name_ctrl, self.pattern_panel, self.slope_cb,
                         *self.tile_buttons, *self.rot_checks, *self.flip_radios.values(),
                         *self.wealth_checks.values(), *self.zone_checks.values(),
                         *(h for h, _zones in self._zone_heads), *self._zone_buttons):
                ctrl.Enable(False)

        if self.read_only:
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

    def _read_only_buttons(self, can_copy: bool) -> wx.Sizer:
        """Copy T21 on the left, if the T21 can be copied, and Close on the right."""
        row = wx.BoxSizer(wx.HORIZONTAL)
        if can_copy:
            self.copy_btn = wx.Button(self, label=LEXT21CopyMenuItem)
            self.copy_btn.SetToolTip(LEXT21MakeCopyTip)
            self.copy_btn.Bind(wx.EVT_BUTTON, self._on_copy)
            row.Add(self.copy_btn, 0)
        row.AddStretchSpacer(1)
        close_btn = wx.Button(self, wx.ID_CANCEL, propertyPageClose)
        close_btn.SetDefault()
        row.Add(close_btn, 0)
        return row

    def _on_copy(self, _evt) -> None:
        self.copy_requested = True
        self.EndModal(wx.ID_CANCEL)

    # Tile IDs

    def _fill_tile_list(self, select: int) -> None:
        self.tile_list.Set(["0x%08X" % t for t in self._tile_ids])
        if self._tile_ids:
            self.tile_list.SetSelection(max(0, min(select, len(self._tile_ids) - 1)))
        self.tile_buttons[1].Enable(bool(self._tile_ids) and not self.read_only)
        self.tile_buttons[3].Enable(len(self._tile_ids) > 1 and not self.read_only)
        self._refresh_tile_preview()

    def _selected_tile(self) -> Optional[int]:
        idx = self.tile_list.GetSelection()
        return self._tile_ids[idx] if 0 <= idx < len(self._tile_ids) else None

    def _pick_tile(self, initial: Optional[int]) -> Optional[int]:
        if self.virtual_dat is None:
            return None
        from .T21ManagerDlg import pick_network_tile

        return pick_network_tile(self, self.virtual_dat, initial)

    def _on_add_tile(self, _evt) -> None:
        tid = self._pick_tile(self._selected_tile())
        if tid is not None and tid not in self._tile_ids:
            self._tile_ids += (tid,)
        if tid is not None:
            self._fill_tile_list(self._tile_ids.index(tid))

    def _on_change_tile(self, _evt) -> None:
        old = self._selected_tile()
        tid = self._pick_tile(old)
        if tid is not None and old is not None:
            self._tile_ids = replace_tile_id(self._tile_ids, old, tid)
            self._fill_tile_list(self._tile_ids.index(tid))

    def _on_type_tiles(self, _evt) -> None:
        text = ", ".join("0x%08X" % t for t in self._tile_ids)
        while True:
            dlg = wx.TextEntryDialog(self, LEXT21TypeTilesMsg, LEXT21PropertiesTitle, text)
            try:
                if dlg.ShowModal() != wx.ID_OK:
                    return
                text = dlg.GetValue()
            finally:
                dlg.Destroy()
            ids, bad = parse_tile_id_text(text)
            if ids and not bad:
                self._tile_ids = ids
                self._fill_tile_list(0)
                return
            wx.MessageBox(LEXT21BadTileIds % ", ".join(bad) if bad else LEXT21NoTileIds,
                          LEXT21PropertiesTitle, wx.OK | wx.ICON_WARNING, self)

    def _on_remove_tile(self, _evt) -> None:
        idx = self.tile_list.GetSelection()
        if len(self._tile_ids) > 1 and idx >= 0:
            self._tile_ids = self._tile_ids[:idx] + self._tile_ids[idx + 1:]
            self._fill_tile_list(idx)

    def _refresh_tile_preview(self) -> None:
        tid = self._selected_tile()
        if self._resolver is None or tid is None:
            self.tile_kind_lbl.SetLabel("")
            self.var_choice.Set([])
            return
        asset = self._resolver.resolve(tid)
        kind = {"fsh": LEXT21KindFlat, "s3d": LEXT21KindModel}.get(asset.kind, LEXT21KindMissing)
        has_path = bool(asset.sc4path_info and asset.sc4path_info.get("path_file") is not None)
        self.tile_kind_lbl.SetLabel(kind + (" · SC4Path" if has_path else ""))
        variations = list(asset.available_variations) or [0]
        self.var_choice.Set([str(v) for v in variations])
        self.var_choice.SetSelection(0)
        self._refresh_thumbnail()

    def _refresh_thumbnail(self) -> None:
        tid = self._selected_tile()
        if self._resolver is None or tid is None:
            return
        var = int(self.var_choice.GetString(self.var_choice.GetSelection()) or 0) if self.var_choice.GetCount() else 0
        self.thumb_bmp.SetBitmap(BitmapFromPIL(self._resolver.get_tile_thumbnail_pil(tid, variation=var, size=128)))

    # Other rules

    def _set_zones(self, zones, on: bool, keep_others: bool = False) -> None:
        for z in range(16):
            if z in zones:
                self.zone_checks[z].SetValue(on)
            elif not keep_others:
                self.zone_checks[z].SetValue(False)
        self._sync_zone_heads()

    def _sync_zone_heads(self) -> None:
        for head, zones in self._zone_heads:
            n = sum(self.zone_checks[z].IsChecked() for z in zones)
            head.Set3StateValue(
                wx.CHK_CHECKED if n == len(zones) else wx.CHK_UNCHECKED if n == 0 else wx.CHK_UNDETERMINED
            )

    def _sync_slope(self) -> None:
        on = self.slope_cb.IsChecked() and not self.read_only
        self.min_slope_ctrl.Enable(on)
        self.max_slope_ctrl.Enable(on)

    def _on_ok(self, evt) -> None:
        if not self._tile_ids:
            wx.MessageBox(LEXT21NoTileIds, self.GetTitle(), wx.OK | wx.ICON_WARNING, self)
            return
        problems = t21_problems(self.get_config())
        if problems:
            msg = LEXT21NeverAppearsMsg % "\n".join("- " + problem_text(p) for p in problems)
            if wx.MessageBox(msg, self.GetTitle(), wx.YES_NO | wx.ICON_WARNING, self) != wx.YES:
                return
        evt.Skip()

    def get_config(self) -> T21Config:
        rot_mask = sum(1 << idx for idx, cb in enumerate(self.rot_checks) if cb.IsChecked())
        flip_val = next((val for val, rb in self.flip_radios.items() if rb.GetValue()), FLIP_ANY)
        grid_size = edited_pattern_size(self.cfg, self.pattern_panel.grid_size)
        name = self.name_ctrl.GetValue().strip()
        return T21Config(
            name=name,
            has_name_prop=bool(name),
            tile_ids=tuple(self._tile_ids) or (0,),
            pattern=self.pattern_panel.pattern,
            has_pattern_prop=True,
            pattern_size=grid_size,
            has_pattern_size_prop=pattern_size_prop_needed(self.cfg, grid_size),
            rotations=rot_mask,
            flips=flip_val,
            zones=tuple(z for z in range(16) if self.zone_checks[z].IsChecked()),
            wealths=tuple(w for w in range(4) if self.wealth_checks[w].IsChecked()),
            min_slope=float(self.min_slope_ctrl.GetValue()),
            max_slope=float(self.max_slope_ctrl.GetValue()),
            slope_kind="network" if self.slope_cb.IsChecked() else "none",
        )

    def apply_to_exemplar(self) -> bool:
        """Write the rules to the exemplar. False if nothing changed: then the exemplar stays as it is."""
        if self.read_only:
            return False
        new_cfg = self.get_config()
        # OK also repairs what the dialog shows fixed: size 0 crashes the game, and tile ID 0 removes the T21.
        repairs = self.cfg.pattern_size == 0 or 0 in self.cfg.tile_ids
        if astuple(new_cfg) == self._shown_values and not repairs:
            return False
        apply_t21_config(self.exemplar, new_cfg, self.virtual_dat.properties)
        self.cfg = new_cfg
        return True
