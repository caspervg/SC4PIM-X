"""T21 Properties dialog: tile IDs, placement pattern, rotations, flips, zones, wealth and slope."""

from __future__ import annotations

import logging
from typing import Callable, Optional, Tuple

import wx
import wx.lib.sized_controls as sc

from . import UITheme
from .SC4LETools import BitmapFromPIL
from .SC4T21Data import (
    FLIP_ANY,
    FLIP_FLIPPED_ONLY,
    FLIP_UNFLIPPED_ONLY,
    WEALTH_NAMES,
    ZONE_NAMES,
    T21Config,
    apply_t21_config,
    invert_pattern,
    normalize_pattern,
    normalize_pattern_size,
    parse_t21_config,
    parse_tile_id_text,
    pattern_cell_active,
    replace_tile_id,
    set_pattern_cell,
    t21_problems,
)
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
        pattern: Tuple[int, int, int, int] = (0x0F, 0x0F, 0x0F, 0x0F),
        grid_size: int = 4,
        on_change: Optional[Callable[[Tuple[int, int, int, int], int], None]] = None,
    ):
        super().__init__(parent)
        self._pattern = normalize_pattern(pattern, default_all=False)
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
                grid.Add(btn, 0, wx.ALIGN_CENTER)
        outer.Add(grid, 0, wx.ALL, 4)

        presets = wx.BoxSizer(wx.HORIZONTAL)
        for label, handler in zip(LEXT21PatternPresets, (self._preset_all, self._preset_checker, self._preset_diag,
                                                         self._preset_invert, self._preset_clear)):
            b = wx.Button(self, label=label, size=(-1, 24), style=wx.BU_EXACTFIT)
            b.Bind(wx.EVT_BUTTON, handler)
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

    def set_grid_size(self, grid_size: int) -> None:
        self._grid_size = normalize_pattern_size(grid_size)
        self._sync_ui()
        self._notify()

    def set_pattern(self, pattern: Tuple[int, int, int, int]) -> None:
        self._pattern = normalize_pattern(pattern, default_all=False)
        self._sync_ui()
        self._notify()

    def _on_cell_toggle(self, gx: int, gz: int, evt) -> None:
        self._pattern = set_pattern_cell(self._pattern, self._grid_size, gx, gz, bool(evt.IsChecked()))
        self._sync_ui()
        self._notify()

    def _preset_all(self, _evt) -> None:
        mask = (1 << self._grid_size) - 1
        self.set_pattern(tuple(mask if r < self._grid_size else 0 for r in range(4)))

    def _preset_checker(self, _evt) -> None:
        vals = [0, 0, 0, 0]
        for gz in range(self._grid_size):
            for gx in range(self._grid_size):
                if (gx + gz) % 2 == 0:
                    vals[gz] |= 1 << gx
        self.set_pattern(tuple(vals))

    def _preset_diag(self, _evt) -> None:
        vals = [0, 0, 0, 0]
        for i in range(self._grid_size):
            vals[i] = 1 << i
        self.set_pattern(tuple(vals))

    def _preset_invert(self, _evt) -> None:
        self.set_pattern(invert_pattern(self._pattern, self._grid_size))

    def _preset_clear(self, _evt) -> None:
        self.set_pattern((0, 0, 0, 0))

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


class T21PropertiesDialog(sc.SizedDialog):
    """Modal dialog for the rules that decide where the game places a T21."""

    def __init__(self, parent, exemplar, virtual_dat, read_only: bool = False):
        super().__init__(parent, wx.ID_ANY, LEXT21PropertiesTitle, style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER)
        self.exemplar = exemplar
        self.virtual_dat = virtual_dat
        self.read_only = bool(read_only)
        self.cfg = parse_t21_config(exemplar)
        self._tile_ids = tuple(t for t in self.cfg.tile_ids if t) or ()
        self._resolver = virtual_dat.GetNetworkTileResolver() if virtual_dat is not None else None

        outer = self.GetContentsPane()
        outer.SetSizerType("vertical")
        pane = wx.Panel(outer)
        pane.SetSizer(wx.BoxSizer(wx.VERTICAL))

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
        id_box.Add(tiles_row, 0, wx.EXPAND | wx.ALL, 4)

        preview_row = wx.BoxSizer(wx.HORIZONTAL)
        self.thumb_bmp = wx.StaticBitmap(sb, size=(64, 64))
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
        left_box.Add(id_box, 0, wx.EXPAND | wx.BOTTOM, 6)

        rot_box = _group(pane, LEXT21GroupRotations, "0xEC3BD470")
        sb = rot_box.GetStaticBox()
        rot_row = wx.BoxSizer(wx.HORIZONTAL)
        self.rot_checks = []
        for idx in range(4):
            cb = wx.CheckBox(sb, label=LEXT21RotationNames[idx])
            cb.SetValue(bool((self.cfg.rotations >> idx) & 1))
            self.rot_checks.append(cb)
            rot_row.Add(cb, 0, wx.RIGHT, 8)
        rot_box.Add(rot_row, 0, wx.ALL, 4)
        left_box.Add(rot_box, 0, wx.EXPAND | wx.BOTTOM, 6)

        flip_box = _group(pane, LEXT21GroupFlips, "0xCC3E4755")
        sb = flip_box.GetStaticBox()
        self.flip_radios = {}
        for i, (val, label) in enumerate(zip((FLIP_ANY, FLIP_FLIPPED_ONLY, FLIP_UNFLIPPED_ONLY), LEXT21FlipNames)):
            rb = wx.RadioButton(sb, label=label, style=wx.RB_GROUP if i == 0 else 0)
            rb.SetValue(self.cfg.flips == val)
            self.flip_radios[val] = rb
            flip_box.Add(rb, 0, wx.ALL, 2)
        left_box.Add(flip_box, 0, wx.EXPAND)
        top_row.Add(left_box, 1, wx.EXPAND | wx.RIGHT, 8)

        pat_box = _group(pane, LEXT21GroupPattern, "0x49D55951, 0xCA81B8D4")
        sb = pat_box.GetStaticBox()
        size_row = wx.BoxSizer(wx.HORIZONTAL)
        size_row.Add(wx.StaticText(sb, label=LEXT21GridSizeLabel), 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 6)
        self.size_choice = wx.Choice(sb, choices=["1 x 1", "2 x 2", "3 x 3", "4 x 4"])
        self.size_choice.SetSelection(normalize_pattern_size(self.cfg.pattern_size) - 1)
        self.size_choice.Bind(wx.EVT_CHOICE, self._on_grid_size_change)
        size_row.Add(self.size_choice, 0)
        pat_box.Add(size_row, 0, wx.ALL, 4)
        if self.cfg.pattern_size == 0:
            warn = wx.StaticText(sb, label=LEXT21SizeZeroWarning)
            warn.SetForegroundColour(wx.Colour(220, 65, 65))
            warn.Wrap(220)
            pat_box.Add(warn, 0, wx.ALL, 4)
        self.pattern_grid = PatternGridControl(sb, self.cfg.pattern, self.cfg.pattern_size)
        pat_box.Add(self.pattern_grid, 0, wx.ALL, 2)
        pat_help = wx.StaticText(sb, label=LEXT21PatternGridHelp)
        pat_help.Wrap(220)
        pat_box.Add(pat_help, 0, wx.ALL, 4)
        top_row.Add(pat_box, 0, wx.EXPAND)
        pane.GetSizer().Add(top_row, 0, wx.EXPAND | wx.ALL, 6)

        bot_row = wx.BoxSizer(wx.HORIZONTAL)
        zone_box = _group(pane, LEXT21GroupZones, "0x88EDC793")
        sb = zone_box.GetStaticBox()
        self.zone_list = wx.CheckListBox(sb, choices=[ZONE_NAMES[z] for z in range(16)], size=(-1, 130))
        for z in self.cfg.zones:
            self.zone_list.Check(z, True)
        zone_box.Add(self.zone_list, 1, wx.EXPAND | wx.ALL, 4)
        z_btns = wx.BoxSizer(wx.HORIZONTAL)
        for label, zvals in zip(LEXT21ZoneButtons, (range(16), range(1, 7), (0,), ())):
            b = wx.Button(sb, label=label, size=(-1, 22), style=wx.BU_EXACTFIT)
            b.Bind(wx.EVT_BUTTON, lambda _e, vals=zvals: self._set_zones(vals))
            z_btns.Add(b, 0, wx.RIGHT, 3)
        zone_box.Add(z_btns, 0, wx.LEFT | wx.RIGHT | wx.BOTTOM, 4)
        bot_row.Add(zone_box, 1, wx.EXPAND | wx.RIGHT, 8)

        ws_col = wx.BoxSizer(wx.VERTICAL)
        wealth_box = _group(pane, LEXT21GroupWealth, "0x88EDC795")
        sb = wealth_box.GetStaticBox()
        w_row = wx.BoxSizer(wx.HORIZONTAL)
        self.wealth_checks = {}
        for w in range(4):
            cb = wx.CheckBox(sb, label=WEALTH_NAMES[w])
            cb.SetValue(w in self.cfg.wealths)
            self.wealth_checks[w] = cb
            w_row.Add(cb, 0, wx.RIGHT, 10)
        wealth_box.Add(w_row, 0, wx.ALL, 4)
        ws_col.Add(wealth_box, 0, wx.EXPAND | wx.BOTTOM, 6)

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
        ws_col.Add(slope_box, 0, wx.EXPAND)
        bot_row.Add(ws_col, 1, wx.EXPAND)
        pane.GetSizer().Add(bot_row, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 6)

        if self.read_only:
            for ctrl in (self.name_ctrl, self.size_choice, self.pattern_grid, self.zone_list, self.slope_cb,
                         *self.tile_buttons, *self.rot_checks, *self.flip_radios.values(),
                         *self.wealth_checks.values()):
                ctrl.Enable(False)

        self.SetButtonSizer(dialog_button_sizer(self, wx.CANCEL if self.read_only else (wx.OK | wx.CANCEL)))
        self.Bind(wx.EVT_BUTTON, self._on_ok, id=wx.ID_OK)
        self._fill_tile_list(0)
        self._sync_slope()
        self.Fit()
        self.SetMinSize(self.GetSize())
        UITheme.apply_app_icon(self)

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
        from .T21ManagerDlg import NetworkTilePickerDlg

        dlg = NetworkTilePickerDlg(self, self.virtual_dat, initial_tile_id=initial)
        try:
            return dlg.selected_tile_id if dlg.ShowModal() == wx.ID_OK else None
        finally:
            dlg.Destroy()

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
        self.thumb_bmp.SetBitmap(BitmapFromPIL(self._resolver.get_tile_thumbnail_pil(tid, variation=var, size=64)))

    # Other rules

    def _set_zones(self, vals) -> None:
        target = set(vals)
        for z in range(16):
            self.zone_list.Check(z, z in target)

    def _on_grid_size_change(self, _evt) -> None:
        self.pattern_grid.set_grid_size(self.size_choice.GetSelection() + 1)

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
            msg = LEXT21NeverAppearsMsg % "\n".join("- " + p for p in problems)
            if wx.MessageBox(msg, self.GetTitle(), wx.YES_NO | wx.ICON_WARNING, self) != wx.YES:
                return
        evt.Skip()

    def get_config(self) -> T21Config:
        rot_mask = sum(1 << idx for idx, cb in enumerate(self.rot_checks) if cb.IsChecked())
        flip_val = next((val for val, rb in self.flip_radios.items() if rb.GetValue()), FLIP_ANY)
        grid_size = self.pattern_grid.grid_size
        name = self.name_ctrl.GetValue().strip()
        return T21Config(
            name=name,
            has_name_prop=bool(name),
            tile_ids=tuple(self._tile_ids) or (0,),
            pattern=self.pattern_grid.pattern,
            has_pattern_prop=True,
            pattern_size=grid_size,
            has_pattern_size_prop=(grid_size != 4 or self.cfg.has_pattern_size_prop),
            rotations=rot_mask,
            flips=flip_val,
            zones=tuple(z for z in range(16) if self.zone_list.IsChecked(z)),
            wealths=tuple(w for w in range(4) if self.wealth_checks[w].IsChecked()),
            min_slope=float(self.min_slope_ctrl.GetValue()),
            max_slope=float(self.max_slope_ctrl.GetValue()),
            slope_kind="network" if self.slope_cb.IsChecked() else "none",
        )

    def apply_to_exemplar(self) -> bool:
        if self.read_only:
            return False
        new_cfg = self.get_config()
        apply_t21_config(self.exemplar, new_cfg, self.virtual_dat.properties)
        self.cfg = new_cfg
        return True
