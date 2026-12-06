"""T21 Network Lot Properties dialog (modeled on LotPropertiesDlg.py).

Edits Exemplar Name (0x20), Network Tile ID(s) (0xC9A5A1BE), Placement Pattern
(0x49D55951) + Grid Size (0xCA81B8D4), Rotations Allowed (0xEC3BD470), Flips
Allowed (0xCC3E4755), Zones (0x88EDC793), Wealth (0x88EDC795), and Slopes.
"""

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


class PatternGridControl(wx.Panel):
    """Interactive clickable 4x4 toggle matrix for kPropertyID_NetworkPlacementPattern."""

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

        grid = wx.FlexGridSizer(rows=5, cols=6, vgap=3, hgap=3)
        # Header row: blank, col 0..3, hex
        grid.Add(wx.StaticText(self, label=""), 0, wx.ALIGN_CENTER)
        for gx in range(4):
            lbl = wx.StaticText(self, label=f"X{gx}")
            grid.Add(lbl, 0, wx.ALIGN_CENTER)
        grid.Add(wx.StaticText(self, label="Hex"), 0, wx.ALIGN_CENTER)

        self._row_hex_labels = []
        for gz in range(4):
            grid.Add(wx.StaticText(self, label=f"Z{gz}"), 0, wx.ALIGN_CENTER_VERTICAL)
            for gx in range(4):
                btn = wx.ToggleButton(self, label="", size=(34, 28))
                btn.Bind(wx.EVT_TOGGLEBUTTON, lambda evt, x=gx, z=gz: self._on_cell_toggle(x, z, evt))
                self._buttons[gz][gx] = btn
                grid.Add(btn, 0, wx.ALIGN_CENTER)
            hex_lbl = wx.StaticText(self, label="0x00", size=(42, -1))
            self._row_hex_labels.append(hex_lbl)
            grid.Add(hex_lbl, 0, wx.ALIGN_CENTER_VERTICAL | wx.LEFT, 4)

        outer.Add(grid, 0, wx.ALL, 4)

        self._summary_lbl = wx.StaticText(self, label="")
        outer.Add(self._summary_lbl, 0, wx.LEFT | wx.RIGHT | wx.BOTTOM, 4)

        presets = wx.BoxSizer(wx.HORIZONTAL)
        for label, handler in (
            ("All", self._preset_all),
            ("Checker", self._preset_checker),
            ("Diag", self._preset_diag),
            ("Invert", self._preset_invert),
            ("Clear", self._preset_clear),
        ):
            b = wx.Button(self, label=label, size=(-1, 24))
            b.Bind(wx.EVT_BUTTON, handler)
            presets.Add(b, 0, wx.RIGHT, 4)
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
        vals = [mask if r < self._grid_size else 0 for r in range(4)]
        self.set_pattern(tuple(vals))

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
                btn.SetLabel("X" if active else "")
            self._row_hex_labels[gz].SetLabel("0x%02X" % self._pattern[gz])
        hex_str = ", ".join("0x%02X" % b for b in self._pattern)
        self._summary_lbl.SetLabel(f"Pattern ({n}x{n}): {hex_str}")

    def _notify(self) -> None:
        if self._on_change is not None:
            self._on_change(self._pattern, self._grid_size)


class T21PropertiesDialog(sc.SizedDialog):
    """Modal dialog for editing T21 network lot applicability & pattern properties."""

    def __init__(self, parent, exemplar, virtual_dat, read_only: bool = False):
        title = globals().get("LEXT21PropertiesTitle", "T21 Network Lot Properties")
        super().__init__(
            parent,
            wx.ID_ANY,
            title,
            style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER,
        )
        self.exemplar = exemplar
        self.virtual_dat = virtual_dat
        self.read_only = bool(read_only)
        self.cfg = parse_t21_config(exemplar)
        self._resolver = virtual_dat.GetNetworkTileResolver() if virtual_dat is not None else None

        pane = self.GetContentsPane()
        pane.SetSizerType("vertical")
        _outer = pane
        pane = wx.Panel(_outer)
        pane.SetSizer(wx.BoxSizer(wx.VERTICAL))
        if not pane.GetContainingSizer():
            _outer.GetSizer().Add(pane, 1, wx.EXPAND)

        top_row = wx.BoxSizer(wx.HORIZONTAL)

        # --- Left column: Identity, Tile ID, Rotations, Flips ---
        left_box = wx.BoxSizer(wx.VERTICAL)

        id_box = wx.StaticBoxSizer(wx.VERTICAL, pane, "Identity & Network Tile")
        sb = id_box.GetStaticBox()
        name_row = wx.BoxSizer(wx.HORIZONTAL)
        name_row.Add(wx.StaticText(sb, label="Exemplar Name:"), 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 6)
        self.name_ctrl = wx.TextCtrl(sb, value=self.cfg.name)
        name_row.Add(self.name_ctrl, 1, wx.EXPAND)
        id_box.Add(name_row, 0, wx.EXPAND | wx.ALL, 4)

        tile_row = wx.BoxSizer(wx.HORIZONTAL)
        tile_row.Add(wx.StaticText(sb, label="Tile ID(s):"), 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 6)
        tile_text = ", ".join("0x%08X" % t for t in self.cfg.tile_ids)
        self.tile_ctrl = wx.TextCtrl(sb, value=tile_text)
        self.tile_ctrl.Bind(wx.EVT_TEXT, self._on_tile_text_change)
        tile_row.Add(self.tile_ctrl, 1, wx.EXPAND | wx.RIGHT, 4)
        self.pick_btn = wx.Button(sb, label="Pick Tile...")
        self.pick_btn.Bind(wx.EVT_BUTTON, self._on_pick_tile)
        tile_row.Add(self.pick_btn, 0)
        id_box.Add(tile_row, 0, wx.EXPAND | wx.ALL, 4)

        preview_row = wx.BoxSizer(wx.HORIZONTAL)
        self.thumb_bmp = wx.StaticBitmap(sb, size=(64, 64))
        preview_row.Add(self.thumb_bmp, 0, wx.RIGHT, 8)
        info_col = wx.BoxSizer(wx.VERTICAL)
        self.tile_kind_lbl = wx.StaticText(sb, label="Kind: -")
        self.tile_path_lbl = wx.StaticText(sb, label="SC4Path: -")
        info_col.Add(self.tile_kind_lbl, 0, wx.BOTTOM, 2)
        info_col.Add(self.tile_path_lbl, 0, wx.BOTTOM, 4)
        var_row = wx.BoxSizer(wx.HORIZONTAL)
        var_row.Add(wx.StaticText(sb, label="Preview Var:"), 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 4)
        self.var_choice = wx.Choice(sb, choices=[str(v) for v in range(8)])
        self.var_choice.SetSelection(0)
        self.var_choice.Bind(wx.EVT_CHOICE, lambda _e: self._refresh_tile_preview())
        var_row.Add(self.var_choice, 0)
        info_col.Add(var_row, 0)
        preview_row.Add(info_col, 1, wx.EXPAND)
        id_box.Add(preview_row, 0, wx.EXPAND | wx.ALL, 4)
        left_box.Add(id_box, 0, wx.EXPAND | wx.BOTTOM, 6)

        # Rotations
        rot_box = wx.StaticBoxSizer(wx.VERTICAL, pane, "Rotations Allowed (0xEC3BD470)")
        sb = rot_box.GetStaticBox()
        rot_row = wx.BoxSizer(wx.HORIZONTAL)
        self.rot_checks = []
        for idx, lbl in enumerate(("0 (N)", "1 (E)", "2 (S)", "3 (W)")):
            cb = wx.CheckBox(sb, label=lbl)
            cb.SetValue(bool((self.cfg.rotations >> idx) & 1))
            cb.Bind(wx.EVT_CHECKBOX, self._on_rot_change)
            self.rot_checks.append(cb)
            rot_row.Add(cb, 0, wx.RIGHT, 8)
        rot_box.Add(rot_row, 0, wx.ALL, 4)
        self.rot_mask_lbl = wx.StaticText(sb, label="Mask: 0x%02X" % self.cfg.rotations)
        rot_box.Add(self.rot_mask_lbl, 0, wx.LEFT | wx.BOTTOM, 4)
        left_box.Add(rot_box, 0, wx.EXPAND | wx.BOTTOM, 6)

        # Flips (RE-verified semantics)
        flip_box = wx.StaticBoxSizer(wx.VERTICAL, pane, "Flips Allowed (0xCC3E4755)")
        sb = flip_box.GetStaticBox()
        self.flip_radios = {}
        for val, label, style in (
            (FLIP_ANY, "0: Any (Flipped & Unflipped)", wx.RB_GROUP),
            (FLIP_FLIPPED_ONLY, "1: Flipped Tiles Only", 0),
            (FLIP_UNFLIPPED_ONLY, "2: Unflipped Tiles Only", 0),
        ):
            rb = wx.RadioButton(sb, label=label, style=style)
            rb.SetValue(self.cfg.flips == val)
            self.flip_radios[val] = rb
            flip_box.Add(rb, 0, wx.ALL, 2)
        left_box.Add(flip_box, 0, wx.EXPAND)

        top_row.Add(left_box, 1, wx.EXPAND | wx.RIGHT, 8)

        # --- Right column: Placement Pattern Grid ---
        pat_box = wx.StaticBoxSizer(wx.VERTICAL, pane, "Placement Pattern (0x49D55951)")
        sb = pat_box.GetStaticBox()
        size_row = wx.BoxSizer(wx.HORIZONTAL)
        size_row.Add(wx.StaticText(sb, label="Grid Size (0xCA81B8D4):"), 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 6)
        self.size_choice = wx.Choice(sb, choices=["1 x 1", "2 x 2", "3 x 3", "4 x 4 (default)"])
        self.size_choice.SetSelection(normalize_pattern_size(self.cfg.pattern_size) - 1)
        self.size_choice.Bind(wx.EVT_CHOICE, self._on_grid_size_change)
        size_row.Add(self.size_choice, 0)
        pat_box.Add(size_row, 0, wx.ALL, 4)
        if self.cfg.pattern_size == 0:
            warn = wx.StaticText(sb, label=LEXT21SizeZeroWarning)
            warn.SetForegroundColour(wx.Colour(220, 65, 65))
            warn.Wrap(260)
            pat_box.Add(warn, 0, wx.ALL, 4)

        self.pattern_grid = PatternGridControl(sb, self.cfg.pattern, self.cfg.pattern_size)
        pat_box.Add(self.pattern_grid, 0, wx.ALL, 2)
        top_row.Add(pat_box, 0, wx.EXPAND)

        pane.GetSizer().Add(top_row, 0, wx.EXPAND | wx.ALL, 6)

        # --- Bottom row: Zones + Wealth & Slopes ---
        bot_row = wx.BoxSizer(wx.HORIZONTAL)

        zone_box = wx.StaticBoxSizer(wx.VERTICAL, pane, "Zones (0x88EDC793)")
        sb = zone_box.GetStaticBox()
        zone_labels = [f"0x{z:02X} - {ZONE_NAMES[z]}" for z in sorted(ZONE_NAMES.keys())]
        self.zone_list = wx.CheckListBox(sb, choices=zone_labels, size=(-1, 130))
        zone_set = set(self.cfg.zones)
        for idx, z in enumerate(sorted(ZONE_NAMES.keys())):
            self.zone_list.Check(idx, z in zone_set)
        zone_box.Add(self.zone_list, 1, wx.EXPAND | wx.ALL, 4)
        z_btns = wx.BoxSizer(wx.HORIZONTAL)
        for lbl, zvals in (
            ("All", list(range(16))),
            ("R+C", [1, 2, 3, 4, 5, 6]),
            ("None Only", [0]),
            ("Clear", []),
        ):
            b = wx.Button(sb, label=lbl, size=(-1, 22))
            b.Bind(wx.EVT_BUTTON, lambda _e, vals=zvals: self._set_zones(vals))
            z_btns.Add(b, 0, wx.RIGHT, 4)
        zone_box.Add(z_btns, 0, wx.LEFT | wx.RIGHT | wx.BOTTOM, 4)
        bot_row.Add(zone_box, 1, wx.EXPAND | wx.RIGHT, 8)

        ws_col = wx.BoxSizer(wx.VERTICAL)

        wealth_box = wx.StaticBoxSizer(wx.VERTICAL, pane, "Wealth (0x88EDC795)")
        sb = wealth_box.GetStaticBox()
        w_row = wx.BoxSizer(wx.HORIZONTAL)
        self.wealth_checks = {}
        wealth_set = set(self.cfg.wealths)
        for w in (0, 1, 2, 3):
            cb = wx.CheckBox(sb, label=WEALTH_NAMES[w])
            cb.SetValue(w in wealth_set)
            self.wealth_checks[w] = cb
            w_row.Add(cb, 0, wx.RIGHT, 10)
        wealth_box.Add(w_row, 0, wx.ALL, 4)
        ws_col.Add(wealth_box, 0, wx.EXPAND | wx.BOTTOM, 6)

        slope_box = wx.StaticBoxSizer(wx.VERTICAL, pane, "Slope Limits (m rise per tile)")
        sb = slope_box.GetStaticBox()
        s_row = wx.BoxSizer(wx.HORIZONTAL)
        s_row.Add(wx.StaticText(sb, label="Min:"), 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 4)
        self.min_slope_ctrl = wx.SpinCtrlDouble(sb, min=0.0, max=64.0, initial=self.cfg.min_slope, inc=1.0)
        self.min_slope_ctrl.SetDigits(1)
        s_row.Add(self.min_slope_ctrl, 0, wx.RIGHT, 12)
        s_row.Add(wx.StaticText(sb, label="Max:"), 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 4)
        self.max_slope_ctrl = wx.SpinCtrlDouble(sb, min=0.0, max=64.0, initial=self.cfg.max_slope, inc=1.0)
        self.max_slope_ctrl.SetDigits(1)
        s_row.Add(self.max_slope_ctrl, 0)
        slope_box.Add(s_row, 0, wx.ALL, 4)

        self.slope_kind_choice = wx.Choice(
            sb,
            choices=[
                "None (game default 0-64)",
                "Network Lot Slope (0xAA120972 / 0xAA120973)",
            ],
        )
        kind_idx = 1 if self.cfg.slope_kind == "network" else 0
        self.slope_kind_choice.SetSelection(kind_idx)
        slope_box.Add(self.slope_kind_choice, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 4)
        ws_col.Add(slope_box, 0, wx.EXPAND)

        bot_row.Add(ws_col, 1, wx.EXPAND)
        pane.GetSizer().Add(bot_row, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 6)

        if self.read_only:
            for ctrl in (
                self.name_ctrl,
                self.tile_ctrl,
                self.pick_btn,
                self.size_choice,
                self.pattern_grid,
                self.zone_list,
                self.min_slope_ctrl,
                self.max_slope_ctrl,
                self.slope_kind_choice,
            ):
                ctrl.Enable(False)
            for cb in self.rot_checks:
                cb.Enable(False)
            for rb in self.flip_radios.values():
                rb.Enable(False)
            for cb in self.wealth_checks.values():
                cb.Enable(False)

        btn_flags = wx.CANCEL if self.read_only else (wx.OK | wx.CANCEL)
        self.SetButtonSizer(dialog_button_sizer(self, btn_flags))
        self.Bind(wx.EVT_BUTTON, self._on_ok, id=wx.ID_OK)
        self._refresh_tile_preview()
        self.Fit()
        self.SetMinSize(self.GetSize())
        UITheme.apply_app_icon(self)

    def _set_zones(self, vals) -> None:
        target = set(vals)
        for idx, z in enumerate(sorted(ZONE_NAMES.keys())):
            self.zone_list.Check(idx, z in target)

    def _on_rot_change(self, _evt) -> None:
        mask = 0
        for idx, cb in enumerate(self.rot_checks):
            if cb.IsChecked():
                mask |= 1 << idx
        self.rot_mask_lbl.SetLabel("Mask: 0x%02X" % mask)

    def _on_grid_size_change(self, _evt) -> None:
        self.pattern_grid.set_grid_size(self.size_choice.GetSelection() + 1)

    def _parse_tile_ids(self) -> Tuple[int, ...]:
        return parse_tile_id_text(self.tile_ctrl.GetValue())[0] or (0,)

    def _on_ok(self, evt) -> None:
        ids, bad = parse_tile_id_text(self.tile_ctrl.GetValue())
        if bad or not ids:
            msg = LEXT21BadTileIds % ", ".join(bad) if bad else LEXT21NoTileIds
            wx.MessageBox(msg, self.GetTitle(), wx.OK | wx.ICON_WARNING, self)
            self.tile_ctrl.SetFocus()
            return
        problems = t21_problems(self.get_config())
        if problems:
            msg = LEXT21NeverAppearsMsg % "\n".join("- " + p for p in problems)
            if wx.MessageBox(msg, self.GetTitle(), wx.YES_NO | wx.ICON_WARNING, self) != wx.YES:
                return
        evt.Skip()

    def _on_tile_text_change(self, _evt) -> None:
        self._refresh_tile_preview()

    def _on_pick_tile(self, _evt) -> None:
        if self.virtual_dat is None:
            return
        from .T21ManagerDlg import NetworkTilePickerDlg

        dlg = NetworkTilePickerDlg(self, self.virtual_dat, initial_tile_id=self._parse_tile_ids()[0])
        try:
            if dlg.ShowModal() == wx.ID_OK and dlg.selected_tile_id is not None:
                ids = parse_tile_id_text(self.tile_ctrl.GetValue())[0]
                ids = replace_tile_id(ids, ids[0], dlg.selected_tile_id) if ids else (dlg.selected_tile_id,)
                self.tile_ctrl.SetValue(", ".join("0x%08X" % t for t in ids))
                self._refresh_tile_preview()
        finally:
            dlg.Destroy()

    def _refresh_tile_preview(self) -> None:
        if self._resolver is None:
            return
        tid = self._parse_tile_ids()[0]
        var = max(0, self.var_choice.GetSelection())
        asset = self._resolver.resolve(tid)
        if asset.kind == "fsh":
            vars_str = ",".join(str(v) for v in asset.available_variations) or "0"
            self.tile_kind_lbl.SetLabel(f"Kind: FSH (vars: {vars_str})")
        elif asset.kind == "s3d":
            self.tile_kind_lbl.SetLabel("Kind: 3D S3D Model")
        else:
            self.tile_kind_lbl.SetLabel("Kind: Missing / Not loaded")
        pf = asset.sc4path_info.get("path_file") if asset.sc4path_info else None
        if pf is not None:
            self.tile_path_lbl.SetLabel(f"SC4Path: Yes ({len(getattr(pf, 'paths', ()))} paths)")
        else:
            self.tile_path_lbl.SetLabel("SC4Path: None")

        pil_img = self._resolver.get_tile_thumbnail_pil(tid, variation=var, size=64)
        self.thumb_bmp.SetBitmap(BitmapFromPIL(pil_img))

    def get_config(self) -> T21Config:
        tile_ids = self._parse_tile_ids()
        rot_mask = 0
        for idx, cb in enumerate(self.rot_checks):
            if cb.IsChecked():
                rot_mask |= 1 << idx
        flip_val = FLIP_ANY
        for val, rb in self.flip_radios.items():
            if rb.GetValue():
                flip_val = val
                break
        zones = tuple(z for idx, z in enumerate(sorted(ZONE_NAMES.keys())) if self.zone_list.IsChecked(idx))
        wealths = tuple(w for w in (0, 1, 2, 3) if self.wealth_checks[w].IsChecked())
        slope_kind = ("none", "network")[max(0, self.slope_kind_choice.GetSelection())]
        grid_size = self.pattern_grid.grid_size
        return T21Config(
            name=self.name_ctrl.GetValue().strip(),
            has_name_prop=bool(self.name_ctrl.GetValue().strip()),
            tile_ids=tile_ids,
            pattern=self.pattern_grid.pattern,
            has_pattern_prop=True,
            pattern_size=grid_size,
            has_pattern_size_prop=(grid_size != 4 or self.cfg.has_pattern_size_prop),
            rotations=rot_mask,
            flips=flip_val,
            zones=zones,
            wealths=wealths,
            min_slope=float(self.min_slope_ctrl.GetValue()),
            max_slope=float(self.max_slope_ctrl.GetValue()),
            slope_kind=slope_kind,
        )

    def apply_to_exemplar(self) -> bool:
        if self.read_only:
            return False
        new_cfg = self.get_config()
        apply_t21_config(self.exemplar, new_cfg, self.virtual_dat.properties)
        self.cfg = new_cfg
        return True
