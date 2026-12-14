"""T21 dialogs: T21s per tile, Copy T21, and the network tile picker."""

from __future__ import annotations

import logging
import os
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from typing import Callable, Dict, List, Optional, Tuple

import wx

from . import UITheme
from .SC4LETools import BitmapFromPIL
from .SC4NetworkRules import tile_piece_names
from .SC4T21Data import T21Desc, TileConflictReport, analyze_tile_conflicts, pattern_claims
from .TablerIcons import dialog_button_sizer
from .translation import *  # noqa: F401,F403

logger = logging.getLogger(__name__)

TILE_FILTER_ALL, TILE_FILTER_ERRORS, TILE_FILTER_SHARED = range(3)


@dataclass
class TileRow:
    tile_id: int
    report: TileConflictReport
    search_text: str

    @property
    def t21s(self) -> List[T21Desc]:
        return self.report.active + self.report.shadowed

    @property
    def max_odds(self) -> int:
        return self.report.max_odds

    @property
    def errors(self) -> int:
        return self.report.problem_count


def build_tile_rows(virtual_dat) -> List[TileRow]:
    """One row per network tile ID that has T21s, shadowed copies included."""
    index = getattr(virtual_dat, "t21TileIndex", {}) or {}
    shadowed: Dict[int, List[T21Desc]] = {}
    for d in getattr(virtual_dat, "t21ShadowedDescriptors", ()):
        for tid in d.tile_ids:
            shadowed.setdefault(tid, []).append(d)
    rows = []
    for tid in sorted(set(index) | set(shadowed)):
        active = list(index.get(tid, ()))
        report = analyze_tile_conflicts(active, shadowed_list=shadowed.get(tid, ()))
        t21s = report.active + report.shadowed
        text = " ".join(["0x%08x" % tid] + [f"{d.name} {os.path.basename(d.fileName)}" for d in t21s]).lower()
        rows.append(TileRow(tid, report, text))
    return rows


def filter_tile_rows(rows: List[TileRow], query: str, mode: int) -> List[TileRow]:
    query = query.strip().lower()
    out = []
    for row in rows:
        if mode == TILE_FILTER_ERRORS and not row.errors:
            continue
        if mode == TILE_FILTER_SHARED and row.max_odds < 2:
            continue
        if query and query not in row.search_text:
            continue
        out.append(row)
    return out


class _PatternPanel(wx.Panel):
    """Pattern cells of the T21s of one tile over one full period: the number is how many include the cell."""

    def __init__(self, parent):
        super().__init__(parent, size=(216, 216))
        self._grid: List[List[List[T21Desc]]] = [[[]]]
        self._marked: Optional[T21Desc] = None
        self.SetBackgroundStyle(wx.BG_STYLE_PAINT)
        self.Bind(wx.EVT_PAINT, self._on_paint)
        self.Bind(wx.EVT_MOTION, self._on_motion)

    def set_grid(self, grid, marked: Optional[T21Desc] = None) -> None:
        self._grid = grid or [[[]]]
        self._marked = marked
        self.Refresh()

    def _cell(self):
        w, h = self.GetClientSize()
        n = len(self._grid)
        return n, max(6, (min(w, h) - 4) // n)

    def _on_paint(self, _evt) -> None:
        dc = wx.AutoBufferedPaintDC(self)
        dc.SetBackground(wx.Brush(self.GetBackgroundColour()))
        dc.Clear()
        n, size = self._cell()
        for z in range(n):
            for x in range(n):
                descs = self._grid[z][x]
                count = len(descs)
                fill = (110, 115, 125) if count == 0 else (46, 158, 96) if count == 1 else (52, 108, 176)
                dc.SetBrush(wx.Brush(wx.Colour(*fill)))
                dc.SetPen(wx.Pen(wx.Colour(35, 38, 44), 1))
                x0, y0 = 2 + x * size, 2 + z * size
                dc.DrawRectangle(x0, y0, size - 1, size - 1)
                if self._marked is not None and self._marked in descs and size >= 10:
                    dc.SetBrush(wx.TRANSPARENT_BRUSH)
                    dc.SetPen(wx.Pen(wx.Colour(255, 255, 255), 2))
                    dc.DrawRectangle(x0 + 3, y0 + 3, size - 7, size - 7)
                if size >= 16:
                    txt = str(count)
                    tw, th = dc.GetTextExtent(txt)
                    dc.SetTextForeground(wx.Colour(255, 255, 255))
                    dc.DrawText(txt, x0 + (size - tw) // 2, y0 + (size - th) // 2)

    def _on_motion(self, evt) -> None:
        n, size = self._cell()
        x, z = (evt.GetX() - 2) // size, (evt.GetY() - 2) // size
        if 0 <= x < n and 0 <= z < n:
            descs = self._grid[z][x]
            names = "\n".join("- " + d.name for d in descs[:12])
            self.SetToolTip(LEXT21PatternCellTip % (x, z, len(descs)) + ("\n" + names if names else ""))


class _TileList(wx.ListCtrl):
    def __init__(self, parent):
        super().__init__(parent, style=wx.LC_REPORT | wx.LC_VIRTUAL | wx.LC_SINGLE_SEL)
        self.rows: List[TileRow] = []
        for col, (label, width) in enumerate(
            ((LEXT21ColTileId, 100), (LEXT21ColT21s, 50), (LEXT21ColPicked, 70), (LEXT21ColErrors, 55))
        ):
            self.InsertColumn(col, label, width=width)

    def set_rows(self, rows: List[TileRow]) -> None:
        self.rows = rows
        self.SetItemCount(len(rows))
        self.Refresh()

    def OnGetItemText(self, item, col):
        row = self.rows[item]
        if col == 0:
            return "0x%08X" % row.tile_id
        if col == 1:
            return str(len(row.t21s))
        if col == 2:
            return LEXT21OneOf % row.max_odds if row.max_odds else "-"
        return str(row.errors) if row.errors else ""


class ConflictInspectorDlg(wx.Dialog):
    """T21s per network tile: the odds that the game picks each one, and the ones that never appear."""

    def __init__(
        self,
        parent,
        virtual_dat,
        *,
        initial_tile_id: Optional[int] = None,
        on_open_t21: Optional[Callable[[T21Desc], None]] = None,
        on_copy: Optional[Callable[[T21Desc], object]] = None,
    ):
        super().__init__(parent, wx.ID_ANY, LEXT21TilesTitle, size=(980, 600),
                         style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER | wx.MAXIMIZE_BOX)
        self.virtual_dat = virtual_dat
        self._on_open_t21 = on_open_t21
        self._on_copy = on_copy
        self._rows: List[TileRow] = []
        self._descs: List[T21Desc] = []
        self._odds: Dict[T21Desc, int] = {}
        self._problems: Dict[T21Desc, List[str]] = {}

        root = wx.BoxSizer(wx.VERTICAL)
        top = wx.BoxSizer(wx.HORIZONTAL)
        self.search = wx.SearchCtrl(self, size=(260, -1))
        self.search.SetDescriptiveText(LEXT21TilesSearchHint)
        self.search.Bind(wx.EVT_TEXT, lambda _e: self._apply_filter())
        top.Add(self.search, 0, wx.RIGHT, 8)
        self.filter_choice = wx.Choice(self, choices=list(LEXT21TilesFilters))
        self.filter_choice.SetSelection(TILE_FILTER_ALL)
        self.filter_choice.Bind(wx.EVT_CHOICE, lambda _e: self._apply_filter())
        top.Add(self.filter_choice, 0, wx.RIGHT, 8)
        self.summary_lbl = wx.StaticText(self)
        top.Add(self.summary_lbl, 1, wx.ALIGN_CENTER_VERTICAL)
        root.Add(top, 0, wx.EXPAND | wx.ALL, 8)

        # Splitters, so that the user can drag the size of each area.
        self.body_split = wx.SplitterWindow(self, style=wx.SP_LIVE_UPDATE | wx.SP_3DSASH)
        self.body_split.SetMinimumPaneSize(120)
        self.tile_list = _TileList(self.body_split)
        self.tile_list.Bind(wx.EVT_LIST_ITEM_SELECTED, lambda _e: self._load_tile())

        self.right_split = wx.SplitterWindow(self.body_split, style=wx.SP_LIVE_UPDATE | wx.SP_3DSASH)
        self.right_split.SetMinimumPaneSize(80)
        self.right_split.SetSashGravity(1.0)
        self.t21_list = wx.ListCtrl(self.right_split, style=wx.LC_REPORT | wx.LC_SINGLE_SEL)
        for col, (label, width) in enumerate(
            ((LEXT21ColName, 220), (LEXT21ColPicked, 70), (LEXT21ColStatus, 110), (LEXT21ColErrors, 200),
             (LEXT21ColFile, 160))
        ):
            self.t21_list.InsertColumn(col, label, width=width)
        self.t21_list.Bind(wx.EVT_LIST_ITEM_ACTIVATED, self._on_open)
        self.t21_list.Bind(wx.EVT_LIST_ITEM_SELECTED, lambda _e: self._refresh_pattern())
        self.t21_list.Bind(wx.EVT_LIST_ITEM_DESELECTED, lambda _e: self._refresh_pattern())

        pat_panel = wx.Panel(self.right_split)
        pat_box = wx.StaticBoxSizer(wx.HORIZONTAL, pat_panel, LEXT21PatternBox)
        self.pattern = _PatternPanel(pat_box.GetStaticBox())
        pat_box.Add(self.pattern, 0, wx.ALL, 4)
        help_lbl = wx.StaticText(pat_box.GetStaticBox(), label=LEXT21PatternHelp)
        help_lbl.Wrap(300)
        pat_box.Add(help_lbl, 1, wx.ALL, 6)
        pat_sizer = wx.BoxSizer(wx.VERTICAL)
        pat_sizer.Add(pat_box, 1, wx.EXPAND | wx.TOP, 8)
        pat_panel.SetSizer(pat_sizer)

        self.right_split.SplitHorizontally(self.t21_list, pat_panel, -pat_panel.GetBestSize().height)
        self.body_split.SplitVertically(self.tile_list, self.right_split, 300)
        root.Add(self.body_split, 1, wx.EXPAND | wx.LEFT | wx.RIGHT, 8)

        actions = wx.BoxSizer(wx.HORIZONTAL)
        self.open_btn = wx.Button(self, label=LEXT21OpenInEditor)
        self.open_btn.Bind(wx.EVT_BUTTON, self._on_open)
        actions.Add(self.open_btn, 0, wx.RIGHT, 6)
        self.copy_btn = wx.Button(self, label=LEXT21CopyMenuItem)
        self.copy_btn.Bind(wx.EVT_BUTTON, self._on_copy_clicked)
        actions.Add(self.copy_btn, 0)
        actions.AddStretchSpacer(1)
        close_btn = wx.Button(self, wx.ID_CLOSE)
        close_btn.Bind(wx.EVT_BUTTON, lambda _e: self.EndModal(wx.ID_CLOSE))
        actions.Add(close_btn, 0)
        root.Add(actions, 0, wx.EXPAND | wx.ALL, 8)
        self.SetSizer(root)
        self.SetEscapeId(wx.ID_CLOSE)

        self._reload(initial_tile_id)
        UITheme.apply_app_icon(self)

    def _reload(self, select_tile_id: Optional[int] = None) -> None:
        with wx.BusyCursor():
            self._rows = build_tile_rows(self.virtual_dat)
        errors = sum(r.errors for r in self._rows)
        self.summary_lbl.SetLabel(LEXT21TilesSummary % (len(self._rows), errors))
        self._apply_filter(select_tile_id)

    def _selected_row(self) -> Optional[TileRow]:
        idx = self.tile_list.GetFirstSelected()
        return self.tile_list.rows[idx] if 0 <= idx < len(self.tile_list.rows) else None

    def _selected_tile_id(self) -> Optional[int]:
        row = self._selected_row()
        return row.tile_id if row else None

    def _apply_filter(self, select_tile_id: Optional[int] = None) -> None:
        if select_tile_id is None:
            select_tile_id = self._selected_tile_id()
        rows = filter_tile_rows(self._rows, self.search.GetValue(), self.filter_choice.GetSelection())
        self.tile_list.set_rows(rows)
        ids = [r.tile_id for r in rows]
        if rows:
            idx = ids.index(select_tile_id) if select_tile_id in ids else 0
            self.tile_list.Select(idx)
            self.tile_list.Focus(idx)
            self.tile_list.EnsureVisible(idx)
        self._load_tile()

    def _load_tile(self) -> None:
        self.t21_list.DeleteAllItems()
        row = self._selected_row()
        self._descs = row.t21s if row else []
        self._odds, self._problems = (row.report.odds, row.report.problems) if row else ({}, {})
        for desc in self._descs:
            i = self.t21_list.InsertItem(self.t21_list.GetItemCount(), desc.name)
            n = self._odds.get(desc)
            self.t21_list.SetItem(i, 1, LEXT21OneOf % n if n else LEXT21Never)
            self.t21_list.SetItem(i, 2, desc.status_badge())
            self.t21_list.SetItem(i, 3, ", ".join(self._problems.get(desc, ())))
            self.t21_list.SetItem(i, 4, os.path.basename(desc.fileName))
            if desc in self._problems:
                self.t21_list.SetItemTextColour(i, wx.Colour(220, 65, 65))
        if self._descs:
            self.t21_list.Select(0)
        self._refresh_pattern()

    def _selected_t21(self) -> Optional[T21Desc]:
        idx = self.t21_list.GetFirstSelected()
        return self._descs[idx] if 0 <= idx < len(self._descs) else None

    def _refresh_pattern(self) -> None:
        self.pattern.set_grid(pattern_claims(self._descs), self._selected_t21())
        has = self._selected_t21() is not None
        self.open_btn.Enable(has and self._on_open_t21 is not None)
        self.copy_btn.Enable(has and self._on_copy is not None)

    def _on_open(self, _evt) -> None:
        desc = self._selected_t21()
        if desc is not None and self._on_open_t21 is not None:
            self._on_open_t21(desc)

    def _on_copy_clicked(self, _evt) -> None:
        desc = self._selected_t21()
        if desc is not None and self._on_copy is not None and self._on_copy(desc) is not None:
            self._reload(self._selected_tile_id())


COPY_OVERRIDE = "override"
COPY_VARIANT = "variant"
COPY_REMOVE = "remove"
COPY_COMPLEMENT = "complement"
COPY_NEW = "new"  # not a copy: a T21 without lot objects for one tile
NEW_ID_MODES = (COPY_VARIANT, COPY_COMPLEMENT, COPY_NEW)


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
        COPY_NEW: f"{stem}.dat",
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


def copy_iid_problem(text: str, in_use: Callable[[int], bool]) -> Tuple[Optional[int], Optional[str]]:
    """(IID, None) for a free IID in *text*, else (None, the message for the user)."""
    try:
        iid = int(text.strip(), 0)
    except ValueError:
        iid = -1
    if not 0 < iid <= 0xFFFFFFFF:
        return None, LEXT21CopyBadIid
    if in_use(iid):
        return None, LEXT21CopyIidInUse % iid
    return iid, None


class CopyT21Dlg(wx.Dialog):
    """Copy a T21: an override with the same ID, a new T21 with a new ID, or an empty override."""

    def __init__(self, parent, *, name: str, src_path: str, src_protected: bool, plugins_dir: str,
                 stem: str, suggested_iid: int, iid_in_use: Callable[[int], bool],
                 is_protected: Callable[[str], bool], modes=(COPY_OVERRIDE, COPY_VARIANT, COPY_REMOVE)):
        title = LEXT21NewTitle if COPY_NEW in modes else LEXT21CopyTitle % name
        super().__init__(parent, wx.ID_ANY, title, style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER)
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
        self.name = name

        labels = {
            COPY_OVERRIDE: (LEXT21CopyOverride, LEXT21CopyOverrideHelp),
            COPY_VARIANT: (LEXT21CopyVariant, LEXT21CopyVariantHelp),
            COPY_REMOVE: (LEXT21CopyRemove, LEXT21CopyRemoveHelp),
            COPY_COMPLEMENT: (LEXT21CopyComplement, LEXT21CopyComplementHelp),
            COPY_NEW: (LEXT21NewT21, LEXT21NewT21Help),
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
        self.name_ctrl = None
        if COPY_NEW in self._modes:
            form.Add(wx.StaticText(self, label=LEXT21NameLabel), 0, wx.ALIGN_CENTER_VERTICAL)
            self.name_ctrl = wx.TextCtrl(self, value=name)
            form.Add(self.name_ctrl, 1, wx.EXPAND)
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
        self.iid_ctrl.Enable(mode in NEW_ID_MODES)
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
        name = self.name_ctrl.GetValue().strip() if self.name_ctrl is not None else self.name
        if problem is None and not name:
            problem = LEXT21NewNoName
        if problem is None and self.mode in NEW_ID_MODES:
            iid, problem = copy_iid_problem(self.iid_ctrl.GetValue(), self._iid_in_use)
        if problem:
            wx.MessageBox(problem, self.GetTitle(), wx.OK | wx.ICON_WARNING, self)
            return
        self.path, self.iid, self.name = path, iid, name
        evt.Skip()


# ---------------------------------------------------------------------------
# Network tile picker: thumbnails are decoded when they scroll into view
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
            logger.debug("Thumbnail of tile 0x%08X failed", tile_id, exc_info=True)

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


PICKER_KINDS = (None, "fsh", "s3d")


def filter_browse_tiles(items, query: str, kind: Optional[str], need_path: bool, need_t21: bool,
                        names: Callable[[], Dict[int, List[str]]]) -> list:
    """The picker tiles that pass the filters. *names* is called only for a text search, because it reads RUL0."""
    query = query.strip().lower()
    out = []
    for item in items:
        if kind is not None and item.kind != kind:
            continue
        if need_path and not item.has_sc4path:
            continue
        if need_t21 and item.t21_count == 0:
            continue
        if query and query not in f"0x{item.tile_id:08x}" \
                and query not in os.path.basename(item.source_file).lower() \
                and not any(query in n.lower() for n in names().get(item.tile_id, ())):
            continue
        out.append(item)
    return out


class NetworkTilePickerDlg(wx.Dialog):
    """Visual picker for network FSH / S3D tile IDs with lazy thumbnail decoding."""

    def __init__(self, parent, virtual_dat, initial_tile_id: Optional[int] = None):
        super().__init__(
            parent,
            wx.ID_ANY,
            LEXT21TilePickerTitle,
            size=(760, 560),
            style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER | wx.MAXIMIZE_BOX,
        )
        self.virtual_dat = virtual_dat
        self.selected_tile_id: Optional[int] = initial_tile_id
        self._resolver = virtual_dat.GetNetworkTileResolver()
        self._all_tiles = self._resolver.list_browseable_tiles()
        self._piece_names = None

        root = wx.BoxSizer(wx.VERTICAL)

        bar = wx.BoxSizer(wx.HORIZONTAL)
        self.search_ctrl = wx.SearchCtrl(self, size=(200, -1))
        self.search_ctrl.SetDescriptiveText(LEXT21PickerSearchHint)
        self.search_ctrl.Bind(wx.EVT_TEXT, lambda _e: self._apply_filters())
        bar.Add(self.search_ctrl, 1, wx.RIGHT, 6)

        self.kind_choice = wx.Choice(self, choices=list(LEXT21PickerKinds))
        self.kind_choice.SetSelection(0)
        self.kind_choice.Bind(wx.EVT_CHOICE, lambda _e: self._apply_filters())
        bar.Add(self.kind_choice, 0, wx.RIGHT, 6)

        self.path_cb = wx.CheckBox(self, label=LEXT21PickerHasPath)
        self.path_cb.Bind(wx.EVT_CHECKBOX, lambda _e: self._apply_filters())
        bar.Add(self.path_cb, 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 6)

        self.t21_cb = wx.CheckBox(self, label=LEXT21PickerHasT21s)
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
        filtered = filter_browse_tiles(
            self._all_tiles, self.search_ctrl.GetValue(), PICKER_KINDS[self.kind_choice.GetSelection()],
            self.path_cb.IsChecked(), self.t21_cb.IsChecked(), self._names,
        )
        self.grid.set_items(filtered, initial_tile_id=initial_tile_id)
        self.status_lbl.SetLabel(LEXT21PickerCount % (len(filtered), len(self._all_tiles)))

    def _names(self):
        """Tile ID -> names of the puzzle pieces that lay it. Read on the first search."""
        if self._piece_names is None:
            with wx.BusyCursor():
                self._piece_names = tile_piece_names(self.virtual_dat)
        return self._piece_names

    def _on_tile_selected(self, item) -> None:
        self.selected_tile_id = item.tile_id
        names = ", ".join(self._names().get(item.tile_id, ())[:3]) or "-"
        self.status_lbl.SetLabel(LEXT21PickerSelected % (
            item.tile_id, names, item.kind.upper(), item.variations, item.t21_count, os.path.basename(item.source_file)
        ))

    def _on_tile_activated(self, item) -> None:
        self.selected_tile_id = item.tile_id
        self.EndModal(wx.ID_OK)
