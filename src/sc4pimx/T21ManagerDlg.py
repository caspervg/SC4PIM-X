"""T21 Manager dialogs: Conflict Inspector, Bulk Prop Swap, and Lazy Network Tile Picker."""

from __future__ import annotations

import logging
import os
from concurrent.futures import ThreadPoolExecutor
from typing import Callable, List, Optional

import wx

from . import UITheme
from .SC4LETools import BitmapFromPIL
from .SC4T21Data import (
    PAIR_COMPETES,
    PAIR_DISJOINT,
    PAIR_OVERRIDDEN,
    ZONE_NAMES,
    T21Desc,
    analyze_tile_conflicts,
    compute_pattern_heatmap,
)
from .TablerIcons import dialog_button_sizer
from .translation import *  # noqa: F401,F403

logger = logging.getLogger(__name__)

PAIR_LABELS = {PAIR_COMPETES: "Overlap", PAIR_OVERRIDDEN: "Overridden", PAIR_DISJOINT: "Separate"}


# ---------------------------------------------------------------------------
# Phase 2.3: Conflict & Overlap Inspector Dialog
# ---------------------------------------------------------------------------


class _HeatmapPanel(wx.Panel):
    """4x4 heatmap of how many T21s claim each cell (the game picks 1 of n)."""

    def __init__(self, parent):
        super().__init__(parent, size=(180, 180))
        self._grid: List[List[List[T21Desc]]] = [[[] for _ in range(4)] for _ in range(4)]
        self.SetBackgroundStyle(wx.BG_STYLE_PAINT)
        self.Bind(wx.EVT_PAINT, self._on_paint)
        self.Bind(wx.EVT_MOTION, self._on_motion)

    def set_heatmap(self, grid: List[List[List[T21Desc]]]) -> None:
        self._grid = grid
        self.Refresh()

    def _on_paint(self, _evt) -> None:
        dc = wx.AutoBufferedPaintDC(self)
        w, h = self.GetClientSize()
        dc.SetBackground(wx.Brush(self.GetBackgroundColour()))
        dc.Clear()
        n = max(1, len(self._grid))
        cell_w = max(16, (w - 8) // n)
        cell_h = max(16, (h - 8) // n)
        for gz in range(n):
            for gx in range(n):
                descs = self._grid[gz][gx]
                cnt = len(descs)
                if cnt == 0:
                    fill = wx.Colour(110, 115, 125)
                elif cnt == 1:
                    fill = wx.Colour(46, 158, 96)
                else:
                    fill = wx.Colour(52, 108, 176)
                x0 = 4 + gx * cell_w
                y0 = 4 + gz * cell_h
                dc.SetBrush(wx.Brush(fill))
                dc.SetPen(wx.Pen(wx.Colour(35, 38, 44), 1))
                dc.DrawRectangle(x0, y0, cell_w - 2, cell_h - 2)
                dc.SetTextForeground(wx.Colour(255, 255, 255))
                txt = str(cnt)
                tw, th = dc.GetTextExtent(txt)
                dc.DrawText(txt, x0 + (cell_w - 2 - tw) // 2, y0 + (cell_h - 2 - th) // 2)

    def _on_motion(self, evt) -> None:
        w, h = self.GetClientSize()
        n = max(1, len(self._grid))
        cell_w = max(16, (w - 8) // n)
        cell_h = max(16, (h - 8) // n)
        gx = (evt.GetX() - 4) // cell_w
        gz = (evt.GetY() - 4) // cell_h
        if 0 <= gx < n and 0 <= gz < n:
            descs = self._grid[gz][gx]
            if not descs:
                tip = f"Cell ({gx}, {gz}): Unclaimed"
            else:
                names = "\n".join(f"• {d.name} ({d.status_badge()})" for d in descs[:8])
                tip = f"Cell ({gx}, {gz}): the game selects 1 of {len(descs)}\n{names}"
            self.SetToolTip(tip)


class ConflictInspectorDlg(wx.Dialog):
    """Per Network Tile ID: which T21 the game picks (1 of n) and which T21s are broken."""

    def __init__(
        self,
        parent,
        virtual_dat,
        *,
        initial_tile_id: Optional[int] = None,
        on_open_t21: Optional[Callable[[T21Desc], None]] = None,
        on_copy: Optional[Callable[[T21Desc], object]] = None,
    ):
        super().__init__(
            parent,
            wx.ID_ANY,
            "T21 Overlap Inspector",
            size=(920, 620),
            style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER | wx.MAXIMIZE_BOX,
        )
        self.virtual_dat = virtual_dat
        self._on_open_t21 = on_open_t21
        self._on_copy = on_copy
        self._tile_ids: List[int] = []
        self._current_descs: List[T21Desc] = []

        root = wx.BoxSizer(wx.VERTICAL)

        # Top tile selector bar
        top = wx.BoxSizer(wx.HORIZONTAL)
        top.Add(wx.StaticText(self, label="Network Tile ID:"), 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 6)
        self.tile_choice = wx.Choice(self, size=(280, -1))
        self.tile_choice.Bind(wx.EVT_CHOICE, lambda _e: self._load_selected_tile())
        top.Add(self.tile_choice, 0, wx.RIGHT, 10)

        self.conflicts_only_cb = wx.CheckBox(self, label="Only tiles with errors")
        self.conflicts_only_cb.SetValue(initial_tile_id is None)
        self.conflicts_only_cb.Bind(wx.EVT_CHECKBOX, lambda _e: self._populate_tile_choices(initial_tile_id))
        top.Add(self.conflicts_only_cb, 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 12)

        self.summary_lbl = wx.StaticText(self, label="")
        top.Add(self.summary_lbl, 1, wx.ALIGN_CENTER_VERTICAL)
        root.Add(top, 0, wx.EXPAND | wx.ALL, 8)

        # Middle split: T21 list on left, 4x4 heatmap + scenario controls on right
        mid = wx.BoxSizer(wx.HORIZONTAL)

        self.t21_list = wx.ListCtrl(self, style=wx.LC_REPORT | wx.LC_SINGLE_SEL)
        self.t21_list.InsertColumn(0, "Name", width=210)
        self.t21_list.InsertColumn(1, "IID", width=95)
        self.t21_list.InsertColumn(2, "Rules", width=165)
        self.t21_list.InsertColumn(3, "Status", width=110)
        self.t21_list.InsertColumn(4, "Selected", width=70)
        self.t21_list.InsertColumn(5, "Errors", width=220)
        self.t21_list.InsertColumn(6, "File", width=160)
        self.t21_list.Bind(wx.EVT_LIST_ITEM_ACTIVATED, self._on_activate_t21)
        mid.Add(self.t21_list, 1, wx.EXPAND | wx.RIGHT, 8)

        heat_box = wx.StaticBoxSizer(wx.VERTICAL, self, "4x4 Cell Claim Heatmap")
        self.heatmap = _HeatmapPanel(heat_box.GetStaticBox())
        heat_box.Add(self.heatmap, 0, wx.ALIGN_CENTER | wx.ALL, 4)

        sc_grid = wx.FlexGridSizer(rows=4, cols=2, vgap=4, hgap=6)
        sc_grid.Add(wx.StaticText(heat_box.GetStaticBox(), label="Zone:"), 0, wx.ALIGN_CENTER_VERTICAL)
        self.sc_zone = wx.Choice(heat_box.GetStaticBox(), choices=["Any"] + [f"0x{z:02X} {ZONE_NAMES[z]}" for z in sorted(ZONE_NAMES)])
        self.sc_zone.SetSelection(0)
        self.sc_zone.Bind(wx.EVT_CHOICE, lambda _e: self._refresh_heatmap())
        sc_grid.Add(self.sc_zone, 1, wx.EXPAND)

        sc_grid.Add(wx.StaticText(heat_box.GetStaticBox(), label="Wealth:"), 0, wx.ALIGN_CENTER_VERTICAL)
        self.sc_wealth = wx.Choice(heat_box.GetStaticBox(), choices=["Any", "None", "$", "$$", "$$$"])
        self.sc_wealth.SetSelection(0)
        self.sc_wealth.Bind(wx.EVT_CHOICE, lambda _e: self._refresh_heatmap())
        sc_grid.Add(self.sc_wealth, 1, wx.EXPAND)

        sc_grid.Add(wx.StaticText(heat_box.GetStaticBox(), label="Rotation:"), 0, wx.ALIGN_CENTER_VERTICAL)
        self.sc_rot = wx.Choice(heat_box.GetStaticBox(), choices=["Any", "0 (N)", "1 (E)", "2 (S)", "3 (W)"])
        self.sc_rot.SetSelection(0)
        self.sc_rot.Bind(wx.EVT_CHOICE, lambda _e: self._refresh_heatmap())
        sc_grid.Add(self.sc_rot, 1, wx.EXPAND)

        sc_grid.Add(wx.StaticText(heat_box.GetStaticBox(), label="Flip:"), 0, wx.ALIGN_CENTER_VERTICAL)
        self.sc_flip = wx.Choice(heat_box.GetStaticBox(), choices=["Any", "Unflipped", "Flipped"])
        self.sc_flip.SetSelection(0)
        self.sc_flip.Bind(wx.EVT_CHOICE, lambda _e: self._refresh_heatmap())
        sc_grid.Add(self.sc_flip, 1, wx.EXPAND)

        heat_box.Add(sc_grid, 0, wx.EXPAND | wx.ALL, 4)
        mid.Add(heat_box, 0, wx.EXPAND)

        root.Add(mid, 1, wx.EXPAND | wx.LEFT | wx.RIGHT, 8)

        # Pairwise conflict table
        pair_box = wx.StaticBoxSizer(wx.VERTICAL, self, "Pairwise Comparison")
        self.pair_list = wx.ListCtrl(pair_box.GetStaticBox(), style=wx.LC_REPORT | wx.LC_SINGLE_SEL)
        self.pair_list.InsertColumn(0, "Status", width=120)
        self.pair_list.InsertColumn(1, "T21 A", width=180)
        self.pair_list.InsertColumn(2, "T21 B", width=180)
        self.pair_list.InsertColumn(3, "Where both apply (the game selects one at random)", width=380)
        pair_box.Add(self.pair_list, 1, wx.EXPAND | wx.ALL, 4)
        root.Add(pair_box, 1, wx.EXPAND | wx.ALL, 8)

        # Action bar
        actions = wx.BoxSizer(wx.HORIZONTAL)
        self.open_btn = wx.Button(self, label="Open in Visual Editor")
        self.open_btn.Bind(wx.EVT_BUTTON, self._on_activate_t21)
        actions.Add(self.open_btn, 0, wx.RIGHT, 6)

        self.copy_btn = wx.Button(self, label=LEXT21CopyMenuItem)
        self.copy_btn.Bind(wx.EVT_BUTTON, self._on_copy_clicked)
        actions.Add(self.copy_btn, 0, wx.RIGHT, 6)

        actions.AddStretchSpacer(1)
        close_btn = wx.Button(self, wx.ID_CLOSE, "Close")
        close_btn.Bind(wx.EVT_BUTTON, lambda _e: self.EndModal(wx.ID_CLOSE))
        actions.Add(close_btn, 0)

        root.Add(actions, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 8)
        self.SetSizer(root)

        self._populate_tile_choices(initial_tile_id)
        UITheme.apply_app_icon(self)

    def _populate_tile_choices(self, select_tile_id: Optional[int] = None) -> None:
        index = getattr(self.virtual_dat, "t21TileIndex", {}) or {}
        only_conflicts = self.conflicts_only_cb.IsChecked()
        self._tile_ids = []
        labels = []
        total_problems = 0

        for tid in sorted(index.keys()):
            descs = index[tid]
            rep = analyze_tile_conflicts(descs, tile_id=tid)
            total_problems += rep.problem_count
            if only_conflicts and rep.problem_count == 0 and tid != select_tile_id:
                continue
            self._tile_ids.append(tid)
            suffix = f"  [{rep.problem_count} error(s)]" if rep.problem_count else ""
            if rep.max_odds > 1:
                suffix += f"  [up to 1 of {rep.max_odds}]"
            labels.append(f"0x{tid:08X} ({len(descs)} T21s){suffix}")

        self.tile_choice.Clear()
        if labels:
            self.tile_choice.AppendItems(labels)
            sel = 0
            if select_tile_id is not None and select_tile_id in self._tile_ids:
                sel = self._tile_ids.index(select_tile_id)
            self.tile_choice.SetSelection(sel)
        self.summary_lbl.SetLabel(f"Total tile IDs: {len(index)}  |  T21s with errors: {total_problems}")
        self._load_selected_tile()

    def _selected_t21(self) -> Optional[T21Desc]:
        idx = self.t21_list.GetFirstSelected()
        if 0 <= idx < len(self._current_descs):
            return self._current_descs[idx]
        return None

    def _load_selected_tile(self) -> None:
        self.t21_list.DeleteAllItems()
        self.pair_list.DeleteAllItems()
        self._current_descs = []

        sel = self.tile_choice.GetSelection()
        if sel < 0 or sel >= len(self._tile_ids):
            self._refresh_heatmap()
            return
        tid = self._tile_ids[sel]
        active = self.virtual_dat.FindT21sByTileId(tid)
        shadowed = [
            d for d in getattr(self.virtual_dat, "t21ShadowedDescriptors", ()) if tid in getattr(d, "tile_ids", ())
        ]
        self._current_descs = list(active) + list(shadowed)
        report = analyze_tile_conflicts(active, tile_id=tid, shadowed_list=shadowed)

        for desc in self._current_descs:
            row = self.t21_list.InsertItem(self.t21_list.GetItemCount(), desc.name)
            self.t21_list.SetItem(row, 1, "0x%08X" % desc.tgi[2])
            self.t21_list.SetItem(row, 2, desc.rules_summary())
            self.t21_list.SetItem(row, 3, desc.status_badge())
            n = report.odds.get(desc)
            self.t21_list.SetItem(row, 4, f"1 of {n}" if n else "never")
            problems = report.problems.get(desc)
            self.t21_list.SetItem(row, 5, ", ".join(problems or ()))
            self.t21_list.SetItem(row, 6, os.path.basename(desc.fileName))
            if problems:
                self.t21_list.SetItemTextColour(row, wx.Colour(220, 65, 65))

        order = {PAIR_COMPETES: 0, PAIR_OVERRIDDEN: 1, PAIR_DISJOINT: 2}
        for pair in sorted(report.pairs, key=lambda p: order[p.status]):
            row = self.pair_list.InsertItem(self.pair_list.GetItemCount(), PAIR_LABELS[pair.status])
            self.pair_list.SetItem(row, 1, pair.left.name)
            self.pair_list.SetItem(row, 2, pair.right.name)
            detail = pair.witness.describe() if pair.witness is not None else (
                "Exact TGI override (load order)" if pair.status == PAIR_OVERRIDDEN else "Not on the same cell"
            )
            self.pair_list.SetItem(row, 3, detail)
            if pair.status == PAIR_OVERRIDDEN:
                self.pair_list.SetItemTextColour(row, wx.Colour(220, 65, 65))

        self._refresh_heatmap()

    def _refresh_heatmap(self) -> None:
        z_sel = self.sc_zone.GetSelection()
        zone = None if z_sel <= 0 else sorted(ZONE_NAMES)[z_sel - 1]
        w_sel = self.sc_wealth.GetSelection()
        wealth = None if w_sel <= 0 else (w_sel - 1)
        r_sel = self.sc_rot.GetSelection()
        rot = None if r_sel <= 0 else (r_sel - 1)
        f_sel = self.sc_flip.GetSelection()
        flipped = None if f_sel <= 0 else (f_sel == 2)
        grid = compute_pattern_heatmap(
            self._current_descs, zone=zone, wealth=wealth, rotation=rot, flipped=flipped, grid_size=4
        )
        self.heatmap.set_heatmap(grid)

    def _on_activate_t21(self, _evt) -> None:
        desc = self._selected_t21()
        if desc is not None and self._on_open_t21 is not None:
            self._on_open_t21(desc)

    def _on_copy_clicked(self, _evt) -> None:
        desc = self._selected_t21()
        if desc is not None and self._on_copy is not None and self._on_copy(desc) is not None:
            self._populate_tile_choices(desc.primary_tile_id)


COPY_OVERRIDE = "override"
COPY_VARIANT = "variant"
COPY_REMOVE = "remove"
COPY_COMPLEMENT = "complement"


def copy_default_path(mode: str, stem: str, src_path: str, src_protected: bool, plugins_dir: str) -> str:
    """Suggested output .dat for a copy: next to the source, or in Plugins for a base-game source."""
    folder = os.path.dirname(src_path) if src_path and not src_protected else plugins_dir
    if mode in (COPY_VARIANT, COPY_COMPLEMENT) and src_path and not src_protected:
        if os.path.splitext(src_path)[1].lower() == ".dat":
            return src_path
    name = {
        COPY_OVERRIDE: f"zzz_{stem}_Override.dat",
        COPY_REMOVE: f"zzz_Remove_{stem}.dat",
        COPY_VARIANT: f"{stem}_Variant.dat",
        COPY_COMPLEMENT: f"{stem}_OtherCells.dat",
    }[mode]
    return os.path.join(folder or "", name)


def copy_path_problem(mode: str, path: str, src_path: str, is_protected: Callable[[str], bool]) -> Optional[str]:
    """Why *path* cannot take the copy, or None."""
    if not path.strip():
        return LEXT21CopyNoFile
    if is_protected(path):
        return LEXT21CopyProtectedFile
    same = src_path and os.path.normcase(os.path.abspath(path)) == os.path.normcase(os.path.abspath(src_path))
    if mode in (COPY_OVERRIDE, COPY_REMOVE) and same:
        return LEXT21CopySameFile
    return None


class CopyT21Dlg(wx.Dialog):
    """Copy a T21: an override with the same ID, a new T21 with a new ID, or an empty override."""

    def __init__(self, parent, *, name: str, src_path: str, src_protected: bool, plugins_dir: str,
                 stem: str, suggested_iid: int, iid_in_use: Callable[[int], bool],
                 is_protected: Callable[[str], bool], modes=(COPY_OVERRIDE, COPY_VARIANT, COPY_REMOVE)):
        super().__init__(parent, wx.ID_ANY, LEXT21CopyTitle % name, style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER)
        self._src_path = src_path
        self._src_protected = src_protected
        self._plugins_dir = plugins_dir
        self._stem = stem
        self._iid_in_use = iid_in_use
        self._is_protected = is_protected
        self._modes = list(modes)
        self._path_edited = False
        self.mode = self._modes[0]
        self.path = ""
        self.iid: Optional[int] = None

        labels = {
            COPY_OVERRIDE: (LEXT21CopyOverride, LEXT21CopyOverrideHelp),
            COPY_VARIANT: (LEXT21CopyVariant, LEXT21CopyVariantHelp),
            COPY_REMOVE: (LEXT21CopyRemove, LEXT21CopyRemoveHelp),
            COPY_COMPLEMENT: (LEXT21CopyComplement, LEXT21CopyComplementHelp),
        }
        root = wx.BoxSizer(wx.VERTICAL)
        self._radios = {}
        for i, mode in enumerate(self._modes):
            label, help_text = labels[mode]
            rb = wx.RadioButton(self, label=label, style=wx.RB_GROUP if i == 0 else 0)
            rb.Bind(wx.EVT_RADIOBUTTON, lambda _e, m=mode: self._set_mode(m))
            self._radios[mode] = rb
            root.Add(rb, 0, wx.LEFT | wx.RIGHT | wx.TOP, 10)
            hint = wx.StaticText(self, label=help_text)
            hint.SetForegroundColour(wx.SystemSettings.GetColour(wx.SYS_COLOUR_GRAYTEXT))
            hint.Wrap(460)
            root.Add(hint, 0, wx.LEFT | wx.RIGHT, 30)
        if len(self._modes) == 1:
            self._radios[self.mode].Hide()

        form = wx.FlexGridSizer(cols=2, vgap=6, hgap=8)
        form.AddGrowableCol(1, 1)
        form.Add(wx.StaticText(self, label=LEXT21CopyFile), 0, wx.ALIGN_CENTER_VERTICAL)
        self.file_picker = wx.FilePickerCtrl(
            self, message=LEXT21CopyFile, wildcard="SC4 DAT files (*.dat)|*.dat",
            style=wx.FLP_SAVE | wx.FLP_USE_TEXTCTRL, size=(420, -1))
        self.file_picker.Bind(wx.EVT_FILEPICKER_CHANGED, self._on_path_changed)
        form.Add(self.file_picker, 1, wx.EXPAND)
        form.AddSpacer(0)
        self.file_note = wx.StaticText(self, label="")
        form.Add(self.file_note, 0)
        form.Add(wx.StaticText(self, label=LEXT21CopyIid), 0, wx.ALIGN_CENTER_VERTICAL)
        self.iid_ctrl = wx.TextCtrl(self, value="0x%08X" % suggested_iid, size=(110, -1))
        form.Add(self.iid_ctrl, 0)
        root.Add(form, 0, wx.EXPAND | wx.ALL, 10)

        root.Add(dialog_button_sizer(self, wx.OK | wx.CANCEL), 0, wx.EXPAND | wx.ALL, 8)
        self.SetSizer(root)
        self.Bind(wx.EVT_BUTTON, self._on_ok, id=wx.ID_OK)
        self._set_mode(self.mode)
        self.Fit()
        UITheme.apply_app_icon(self)

    def _set_mode(self, mode: str) -> None:
        self.mode = mode
        self._radios[mode].SetValue(True)
        self.iid_ctrl.Enable(mode in (COPY_VARIANT, COPY_COMPLEMENT))
        if not self._path_edited:
            path = copy_default_path(mode, self._stem, self._src_path, self._src_protected, self._plugins_dir)
            self.file_picker.SetPath(path)
        self._update_note()

    def _on_path_changed(self, _evt) -> None:
        self._path_edited = True
        self._update_note()

    def _update_note(self) -> None:
        path = self.file_picker.GetPath()
        self.file_note.SetLabel(LEXT21CopyFileExists if path and os.path.exists(path) else LEXT21CopyFileNew)

    def _on_ok(self, evt) -> None:
        path = self.file_picker.GetPath()
        problem = copy_path_problem(self.mode, path, self._src_path, self._is_protected)
        iid = None
        if problem is None and self.mode in (COPY_VARIANT, COPY_COMPLEMENT):
            try:
                iid = int(self.iid_ctrl.GetValue().strip(), 0)
            except ValueError:
                iid = -1
            if not 0 < iid <= 0xFFFFFFFF:
                problem = LEXT21CopyBadIid
            elif self._iid_in_use(iid):
                problem = LEXT21CopyIidInUse % iid
        if problem:
            wx.MessageBox(problem, self.GetTitle(), wx.OK | wx.ICON_WARNING, self)
            return
        self.path, self.iid = path, iid
        evt.Skip()


# ---------------------------------------------------------------------------
# Phase 3.3: Lazy Network Tile Picker Dialog (Zero Startup Cost)
# ---------------------------------------------------------------------------


class _LazyTileGrid(wx.VScrolledWindow):
    """Virtual scrollable grid that decodes only visible network tile thumbnails."""

    TILE_W = 104
    TILE_H = 108

    def __init__(self, parent, resolver, on_select, on_activate):
        super().__init__(parent, style=wx.BORDER_SUNKEN)
        self._resolver = resolver
        self._on_select = on_select
        self._on_activate = on_activate
        self._items = []
        self._cols = 5
        self._selected_idx = -1
        self._bitmaps = {}
        self._pending = set()
        self._generation = 0
        self._executor = ThreadPoolExecutor(max_workers=4, thread_name_prefix="t21-tile-thumb")

        self.SetBackgroundStyle(wx.BG_STYLE_PAINT)
        self.Bind(wx.EVT_PAINT, self._on_paint)
        self.Bind(wx.EVT_SIZE, self._on_size)
        self.Bind(wx.EVT_LEFT_DOWN, self._on_left_down)
        self.Bind(wx.EVT_LEFT_DCLICK, self._on_dclick)
        self.Bind(wx.EVT_WINDOW_DESTROY, self._on_destroy)

    def _on_destroy(self, evt) -> None:
        if evt.GetEventObject() is self:
            self._generation += 1
            self._executor.shutdown(wait=False, cancel_futures=True)
        evt.Skip()

    def set_items(self, items, initial_tile_id: Optional[int] = None) -> None:
        self._generation += 1
        self._pending.clear()
        self._items = list(items)
        self._selected_idx = -1
        if initial_tile_id is not None:
            for idx, item in enumerate(self._items):
                if item.tile_id == initial_tile_id:
                    self._selected_idx = idx
                    break
        self._recalc_layout()
        if self._selected_idx >= 0:
            self.ScrollToRow(self._selected_idx // max(1, self._cols))
        self.Refresh()

    def _recalc_layout(self) -> None:
        w = max(self.TILE_W, self.GetClientSize().width)
        self._cols = max(1, w // self.TILE_W)
        rows = (len(self._items) + self._cols - 1) // self._cols
        self.SetRowCount(rows)

    def OnGetRowHeight(self, _row: int) -> int:
        return self.TILE_H

    def _on_size(self, evt) -> None:
        self._recalc_layout()
        self.Refresh()
        evt.Skip()

    def _request_thumb(self, tile_id: int) -> None:
        if tile_id in self._bitmaps or tile_id in self._pending:
            return
        self._pending.add(tile_id)
        gen = self._generation

        def _worker():
            if gen != self._generation:
                return
            pil_img = self._resolver.get_tile_thumbnail_pil(tile_id, variation=0, size=64)
            if gen != self._generation:
                return
            wx.CallAfter(self._on_thumb_ready, gen, tile_id, pil_img)

        self._executor.submit(_worker)

    def _on_thumb_ready(self, gen: int, tile_id: int, pil_img) -> None:
        if not self or gen != self._generation:
            return
        self._pending.discard(tile_id)
        try:
            self._bitmaps[tile_id] = BitmapFromPIL(pil_img)
            if len(self._bitmaps) > 512:
                # Keep memory bounded
                self._bitmaps.pop(next(iter(self._bitmaps)))
            self.Refresh(False)
        except Exception:
            pass

    def _on_paint(self, _evt) -> None:
        dc = wx.AutoBufferedPaintDC(self)
        dc.SetBackground(wx.Brush(self.GetBackgroundColour()))
        dc.Clear()

        first_row = self.GetVisibleRowsBegin()
        last_row = min(self.GetRowCount(), self.GetVisibleRowsEnd() + 1)
        y_offset = 0

        for row in range(first_row, last_row):
            for col in range(self._cols):
                idx = row * self._cols + col
                if idx >= len(self._items):
                    break
                item = self._items[idx]
                x = col * self.TILE_W + 4
                y = y_offset + 4
                w = self.TILE_W - 8
                h = self.TILE_H - 8

                is_sel = idx == self._selected_idx
                bg = wx.Colour(52, 108, 176) if is_sel else wx.Colour(46, 50, 58)
                fg = wx.Colour(255, 255, 255)
                dc.SetBrush(wx.Brush(bg))
                dc.SetPen(wx.Pen(wx.Colour(110, 165, 235) if is_sel else wx.Colour(74, 78, 88), 1))
                dc.DrawRoundedRectangle(x, y, w, h, 4)

                bmp = self._bitmaps.get(item.tile_id)
                if bmp is not None:
                    dc.DrawBitmap(bmp, x + (w - 64) // 2, y + 6, True)
                else:
                    dc.SetBrush(wx.Brush(wx.Colour(62, 66, 74)))
                    dc.DrawRectangle(x + (w - 64) // 2, y + 6, 64, 64)
                    self._request_thumb(item.tile_id)

                dc.SetTextForeground(fg)
                lbl = f"0x{item.tile_id:08X}"
                dc.DrawText(lbl, x + 6, y + 73)
                sub = f"{item.kind.upper()}"
                if item.has_sc4path:
                    sub += " • Path"
                if item.t21_count:
                    sub += f" • {item.t21_count}"
                dc.SetTextForeground(wx.Colour(190, 200, 215))
                dc.DrawText(sub, x + 6, y + 86)

            y_offset += self.TILE_H

    def _hit_index(self, x: int, y: int) -> int:
        row = self.VirtualHitTest(y)
        if row == wx.NOT_FOUND:
            return -1
        col = x // self.TILE_W
        if col < 0 or col >= self._cols:
            return -1
        idx = row * self._cols + col
        return idx if 0 <= idx < len(self._items) else -1

    def _on_left_down(self, evt) -> None:
        idx = self._hit_index(evt.GetX(), evt.GetY())
        if idx >= 0:
            self._selected_idx = idx
            self.Refresh(False)
            if self._on_select is not None:
                self._on_select(self._items[idx])
        evt.Skip()

    def _on_dclick(self, evt) -> None:
        idx = self._hit_index(evt.GetX(), evt.GetY())
        if idx >= 0:
            self._selected_idx = idx
            if self._on_activate is not None:
                self._on_activate(self._items[idx])
        evt.Skip()


class NetworkTilePickerDlg(wx.Dialog):
    """Visual picker for network FSH / S3D tile IDs with lazy thumbnail decoding."""

    def __init__(self, parent, virtual_dat, initial_tile_id: Optional[int] = None):
        super().__init__(
            parent,
            wx.ID_ANY,
            "Network Tile Picker",
            size=(760, 560),
            style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER | wx.MAXIMIZE_BOX,
        )
        self.virtual_dat = virtual_dat
        self.selected_tile_id: Optional[int] = initial_tile_id
        self._resolver = virtual_dat.GetNetworkTileResolver()
        self._all_tiles = self._resolver.list_browseable_tiles()

        root = wx.BoxSizer(wx.VERTICAL)

        bar = wx.BoxSizer(wx.HORIZONTAL)
        self.search_ctrl = wx.SearchCtrl(self, size=(200, -1))
        self.search_ctrl.SetDescriptiveText("Hex prefix or .dat...")
        self.search_ctrl.Bind(wx.EVT_TEXT, lambda _e: self._apply_filters())
        bar.Add(self.search_ctrl, 1, wx.RIGHT, 6)

        self.kind_choice = wx.Choice(self, choices=["All Kinds", "FSH Tiles", "S3D Models"])
        self.kind_choice.SetSelection(0)
        self.kind_choice.Bind(wx.EVT_CHOICE, lambda _e: self._apply_filters())
        bar.Add(self.kind_choice, 0, wx.RIGHT, 6)

        self.path_cb = wx.CheckBox(self, label="Has SC4Path")
        self.path_cb.Bind(wx.EVT_CHECKBOX, lambda _e: self._apply_filters())
        bar.Add(self.path_cb, 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 6)

        self.t21_cb = wx.CheckBox(self, label="Has T21s")
        self.t21_cb.Bind(wx.EVT_CHECKBOX, lambda _e: self._apply_filters())
        bar.Add(self.t21_cb, 0, wx.ALIGN_CENTER_VERTICAL)

        root.Add(bar, 0, wx.EXPAND | wx.ALL, 8)

        self.grid = _LazyTileGrid(self, self._resolver, self._on_tile_selected, self._on_tile_activated)
        root.Add(self.grid, 1, wx.EXPAND | wx.LEFT | wx.RIGHT, 8)

        self.status_lbl = wx.StaticText(self, label="")
        root.Add(self.status_lbl, 0, wx.EXPAND | wx.ALL, 6)
        root.Add(dialog_button_sizer(self, wx.OK | wx.CANCEL), 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 8)

        self.SetSizer(root)
        self._apply_filters(initial_tile_id)
        UITheme.apply_app_icon(self)

    def _apply_filters(self, initial_tile_id: Optional[int] = None) -> None:
        query = self.search_ctrl.GetValue().strip().lower()
        kind_idx = self.kind_choice.GetSelection()
        need_path = self.path_cb.IsChecked()
        need_t21 = self.t21_cb.IsChecked()

        filtered = []
        for item in self._all_tiles:
            if kind_idx == 1 and item.kind != "fsh":
                continue
            if kind_idx == 2 and item.kind != "s3d":
                continue
            if need_path and not item.has_sc4path:
                continue
            if need_t21 and item.t21_count == 0:
                continue
            if query:
                hex_str = f"0x{item.tile_id:08x}"
                if query not in hex_str and query not in os.path.basename(item.source_file).lower():
                    continue
            filtered.append(item)

        self.grid.set_items(filtered, initial_tile_id=initial_tile_id)
        self.status_lbl.SetLabel(f"Showing {len(filtered)} of {len(self._all_tiles)} network tiles")

    def _on_tile_selected(self, item) -> None:
        self.selected_tile_id = item.tile_id
        self.status_lbl.SetLabel(
            f"Selected: 0x{item.tile_id:08X} | {item.kind.upper()} | "
            f"Vars: {item.variations} | T21s: {item.t21_count} | {os.path.basename(item.source_file)}"
        )

    def _on_tile_activated(self, item) -> None:
        self.selected_tile_id = item.tile_id
        self.EndModal(wx.ID_OK)
