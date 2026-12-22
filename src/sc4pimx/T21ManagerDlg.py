from __future__ import annotations

import logging
import os
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from typing import Callable, List, Optional

import wx

from . import UITheme
from .SC4LETools import BitmapFromPIL
from .SC4NetworkRules import tile_piece_names
from .SC4T21Data import (COPY_COMPLEMENT, COPY_NEW, COPY_OVERRIDE, COPY_REMOVE, COPY_VARIANT, NEW_ID_MODES,
                         SAME_ID_MODES, T21Desc, TileConflictReport, analyze_tile_conflicts, parse_id, pattern_claims)
from .SC4T21Labels import problem_text, status_label
from .TablerIcons import dialog_button_sizer
from .translation import *  # noqa: F401,F403

logger = logging.getLogger(__name__)

TILE_FILTER_ALL, TILE_FILTER_ERRORS, TILE_FILTER_SHARED = range(3)
_NOTHING = object()
# The pattern cells and tile cards are dark in both themes.
ERROR_TEXT = (220, 65, 65)
WHITE = (255, 255, 255)
CELL_NO_T21, CELL_ONE_T21, CELL_MORE_T21S, CELL_BORDER = (110, 115, 125), (46, 158, 96), (52, 108, 176), (35, 38, 44)
CARD, CARD_SELECTED, CARD_BORDER, CARD_BORDER_SELECTED = (46, 50, 58), (52, 108, 176), (74, 78, 88), (110, 165, 235)
CARD_SUBTEXT, THUMB_PLACEHOLDER = (190, 200, 215), (62, 66, 74)
# The game ignores files with other extensions.
GAME_FILE_EXTENSIONS = (".dat", ".sc4desc", ".sc4lot", ".sc4model")
_DIALOG_STYLE = wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER


def control(cls, parent, event=None, handler=None, tip=None, **kwargs):
    """A new widget with its handler bound and its tooltip set."""
    widget = cls(parent, **kwargs)
    if handler is not None:
        widget.Bind(event, handler)
    if tip is not None:
        widget.SetToolTip(tip)
    return widget


@dataclass
class TileRow:
    tile_id: int
    t21s: List[T21Desc]
    report: TileConflictReport
    search_text: str

    @property
    def max_odds(self):
        return self.report.max_odds

    @property
    def errors(self):
        return self.report.problem_count


def build_tile_rows(virtual_dat) -> List[TileRow]:
    """One row per network tile ID with T21s, shadowed copies included, by tile ID."""
    index = getattr(virtual_dat, "t21TileIndex", None) or {}
    shadowed = defaultdict(list)
    for desc in getattr(virtual_dat, "t21ShadowedDescriptors", ()):
        for tile in desc.tile_ids:
            shadowed[tile].append(desc)
    rows = []
    for tile in sorted(set(index) | set(shadowed)):
        report = analyze_tile_conflicts(list(index.get(tile, ())), tile_id=tile, shadowed_list=shadowed.get(tile, ()))
        t21s = report.active + report.shadowed
        text = " ".join(["0x%08x" % tile, *(f"{d.name} {os.path.basename(d.fileName)}" for d in t21s)]).lower()
        rows.append(TileRow(tile, t21s, report, text))
    return rows


def t21s_with_errors(rows: List[TileRow]) -> int:
    """Distinct T21s: one with several tile IDs is in several rows."""
    return len({desc for row in rows for desc in row.report.problems})


def filter_tile_rows(rows: List[TileRow], query: str, mode: int) -> List[TileRow]:
    query = query.strip().lower()
    return [row for row in rows
            if not (mode == TILE_FILTER_ERRORS and not row.errors)
            and not (mode == TILE_FILTER_SHARED and row.max_odds < 2)
            and query in row.search_text]


class _PatternPanel(wx.Panel):
    """Cells of the combined pattern period of a tile; each shows how many T21s include it."""

    def __init__(self, parent):
        super().__init__(parent, size=(216, 216))
        self._grid = [[[]]]  # [z][x] -> T21s
        self._marked = None
        self.SetBackgroundStyle(wx.BG_STYLE_PAINT)
        self.Bind(wx.EVT_PAINT, self._on_paint)
        self.Bind(wx.EVT_MOTION, self._on_motion)

    def set_grid(self, grid, marked=None):
        self._grid = grid or [[[]]]
        self._marked = marked
        self.Refresh()

    def _cell(self):
        n = len(self._grid)
        return n, max(6, (min(self.GetClientSize()) - 4) // n)

    def _on_paint(self, _evt):
        dc = wx.AutoBufferedPaintDC(self)
        dc.SetBackground(wx.Brush(self.GetBackgroundColour()))
        dc.Clear()
        n, size = self._cell()
        for z in range(n):
            for x in range(n):
                descs = self._grid[z][x]
                count = len(descs)
                fill = CELL_NO_T21 if count == 0 else CELL_ONE_T21 if count == 1 else CELL_MORE_T21S
                dc.SetBrush(wx.Brush(wx.Colour(*fill)))
                dc.SetPen(wx.Pen(wx.Colour(*CELL_BORDER), 1))
                left, top = 2 + x * size, 2 + z * size
                dc.DrawRectangle(left, top, size - 1, size - 1)
                if self._marked is not None and self._marked in descs and size >= 10:
                    dc.SetBrush(wx.TRANSPARENT_BRUSH)
                    dc.SetPen(wx.Pen(wx.Colour(*WHITE), 2))
                    dc.DrawRectangle(left + 3, top + 3, size - 7, size - 7)
                if size >= 16:
                    text = str(count)
                    width, height = dc.GetTextExtent(text)
                    dc.SetTextForeground(wx.Colour(*WHITE))
                    dc.DrawText(text, left + (size - width) // 2, top + (size - height) // 2)

    def _on_motion(self, evt):
        n, size = self._cell()
        x, z = (evt.GetX() - 2) // size, (evt.GetY() - 2) // size
        if 0 <= x < n and 0 <= z < n:
            descs = self._grid[z][x]
            names = "".join("\n- " + d.name for d in descs[:12])
            self.SetToolTip(LEXT21PatternCellTip % (x, z, len(descs)) + names)


# Per tile list column: Tile ID, T21s, Picked, Errors.
TILE_SORT_KEYS = (lambda r: r.tile_id, lambda r: len(r.t21s), lambda r: r.max_odds, lambda r: r.errors)
# Per T21 list column: Name, Picked ("never" last), Status, Errors, File; odds and problems are those of the tile.
T21_SORT_KEYS = (
    lambda d, odds, problems: (d.name or "").casefold(),
    lambda d, odds, problems: odds.get(d) or float("inf"),
    lambda d, odds, problems: status_label(d).casefold(),
    lambda d, odds, problems: len(problems.get(d, ())),
    lambda d, odds, problems: os.path.basename(d.fileName).casefold(),
)


class ColumnSort:
    """Sort column and direction of a list; a second click on the column reverses it."""

    def __init__(self):
        self.col = None
        self.ascending = True

    def click(self, col):
        self.ascending = not self.ascending if col == self.col else True
        self.col = col

    def show(self, ctrl):
        if self.col is not None and hasattr(ctrl, "ShowSortIndicator"):
            ctrl.ShowSortIndicator(self.col, self.ascending)


class _TileList(wx.ListCtrl):
    def __init__(self, parent):
        super().__init__(parent, style=wx.LC_REPORT | wx.LC_VIRTUAL | wx.LC_SINGLE_SEL)
        self.rows = []
        self.sort = ColumnSort()
        for col, (label, width) in enumerate(
                ((LEXT21ColTileId, 100), (LEXT21ColT21s, 50), (LEXT21ColPicked, 70), (LEXT21ColErrors, 55))):
            self.InsertColumn(col, label, width=width)

    def set_rows(self, rows):
        if self.sort.col is not None:
            rows = sorted(rows, key=TILE_SORT_KEYS[self.sort.col], reverse=not self.sort.ascending)
        self.rows = rows
        self.SetItemCount(len(rows))
        self.sort.show(self)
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
    """T21s per network tile, with the odds of each and the ones that never appear."""

    def __init__(self, parent, virtual_dat, *, initial_tile_id: Optional[int] = None,
                 on_open_t21: Optional[Callable[[T21Desc], None]] = None,
                 on_copy: Optional[Callable[[T21Desc], object]] = None):
        super().__init__(parent, wx.ID_ANY, LEXT21TilesTitle, size=(980, 600), style=_DIALOG_STYLE | wx.MAXIMIZE_BOX)
        self.virtual_dat = virtual_dat
        self._on_open_t21 = on_open_t21
        self._on_copy = on_copy
        self._open_after = None
        self._rows = []
        self._descs = []
        self._odds, self._problems = {}, {}
        # What the right side shows: on MSW, Select() also sends the selection event, so a load can come twice.
        self._shown_row = self._shown_pattern = _NOTHING

        root = wx.BoxSizer(wx.VERTICAL)
        top = wx.BoxSizer(wx.HORIZONTAL)
        self.search = control(wx.SearchCtrl, self, wx.EVT_TEXT, lambda _e: self._apply_filter(), size=(260, -1))
        self.search.SetDescriptiveText(LEXT21TilesSearchHint)
        top.Add(self.search, 0, wx.RIGHT, 8)
        self.filter_choice = control(wx.Choice, self, wx.EVT_CHOICE, lambda _e: self._apply_filter(),
                                     choices=list(LEXT21TilesFilters))
        self.filter_choice.SetSelection(TILE_FILTER_ALL)
        top.Add(self.filter_choice, 0, wx.RIGHT, 8)
        self.summary_lbl = wx.StaticText(self)
        top.Add(self.summary_lbl, 1, wx.ALIGN_CENTER_VERTICAL)
        root.Add(top, 0, wx.EXPAND | wx.ALL, 8)

        split_style = wx.SP_LIVE_UPDATE | wx.SP_3DSASH
        self.body_split = wx.SplitterWindow(self, style=split_style)
        self.body_split.SetMinimumPaneSize(120)
        self.tile_list = control(_TileList, self.body_split, wx.EVT_LIST_ITEM_SELECTED, lambda _e: self._load_tile())
        self.tile_list.Bind(wx.EVT_LIST_COL_CLICK, self._on_tile_col_click)

        self.right_split = wx.SplitterWindow(self.body_split, style=split_style)
        self.right_split.SetMinimumPaneSize(80)
        self.right_split.SetSashGravity(1.0)
        self.t21_list = wx.ListCtrl(self.right_split, style=wx.LC_REPORT | wx.LC_SINGLE_SEL)
        for col, (label, width) in enumerate(((LEXT21ColName, 220), (LEXT21ColPicked, 70), (LEXT21ColStatus, 110),
                                              (LEXT21ColErrors, 200), (LEXT21ColFile, 160))):
            self.t21_list.InsertColumn(col, label, width=width)
        self.t21_sort = ColumnSort()
        self.t21_list.Bind(wx.EVT_LIST_COL_CLICK, self._on_t21_col_click)
        self.t21_list.Bind(wx.EVT_LIST_ITEM_ACTIVATED, self._on_open)
        for event in (wx.EVT_LIST_ITEM_SELECTED, wx.EVT_LIST_ITEM_DESELECTED):
            self.t21_list.Bind(event, lambda _e: self._refresh_pattern())

        panel = wx.Panel(self.right_split)
        box = wx.StaticBoxSizer(wx.HORIZONTAL, panel, LEXT21PatternBox)
        self.pattern = _PatternPanel(box.GetStaticBox())
        box.Add(self.pattern, 0, wx.ALL, 4)
        help_lbl = wx.StaticText(box.GetStaticBox(), label=LEXT21PatternHelp)
        help_lbl.Wrap(300)
        box.Add(help_lbl, 1, wx.ALL, 6)
        sizer = wx.BoxSizer(wx.VERTICAL)
        sizer.Add(box, 1, wx.EXPAND | wx.TOP, 8)
        panel.SetSizer(sizer)

        self.right_split.SplitHorizontally(self.t21_list, panel, -panel.GetBestSize().height)
        self.body_split.SplitVertically(self.tile_list, self.right_split, 300)
        root.Add(self.body_split, 1, wx.EXPAND | wx.LEFT | wx.RIGHT, 8)

        actions = wx.BoxSizer(wx.HORIZONTAL)
        self.open_btn = control(wx.Button, self, wx.EVT_BUTTON, self._on_open, label=LEXT21OpenInEditor)
        actions.Add(self.open_btn, 0, wx.RIGHT, 6)
        self.copy_btn = control(wx.Button, self, wx.EVT_BUTTON, self._on_copy_clicked, label=LEXT21CopyMenuItem)
        actions.Add(self.copy_btn)
        actions.AddStretchSpacer(1)
        actions.Add(control(wx.Button, self, wx.EVT_BUTTON, lambda _e: self.EndModal(wx.ID_CLOSE), id=wx.ID_CLOSE))
        root.Add(actions, 0, wx.EXPAND | wx.ALL, 8)
        self.SetSizer(root)
        self.SetEscapeId(wx.ID_CLOSE)

        self._reload(initial_tile_id)
        UITheme.apply_app_icon(self)

    def _reload(self, select_tile_id=None):
        with wx.BusyCursor():
            self._rows = build_tile_rows(self.virtual_dat)
        self.summary_lbl.SetLabel(LEXT21TilesSummary % (len(self._rows), t21s_with_errors(self._rows)))
        self._apply_filter(select_tile_id)

    def _selected_row(self):
        idx = self.tile_list.GetFirstSelected()
        return self.tile_list.rows[idx] if 0 <= idx < len(self.tile_list.rows) else None

    def _selected_tile_id(self):
        row = self._selected_row()
        return None if row is None else row.tile_id

    def _apply_filter(self, select_tile_id=None):
        if select_tile_id is None:
            select_tile_id = self._selected_tile_id()
        self.tile_list.set_rows(
            filter_tile_rows(self._rows, self.search.GetValue(), self.filter_choice.GetSelection()))
        ids = [row.tile_id for row in self.tile_list.rows]
        if ids:
            idx = ids.index(select_tile_id) if select_tile_id in ids else 0
            self.tile_list.Select(idx)
            self.tile_list.Focus(idx)
            self.tile_list.EnsureVisible(idx)
        self._load_tile()

    def _load_tile(self):
        row = self._selected_row()
        if row is self._shown_row:
            return
        self._shown_row = row
        self._descs = list(row.t21s) if row else []
        self._odds, self._problems = (row.report.odds, row.report.problems) if row else ({}, {})
        self._fill_t21_list(None)

    def _on_tile_col_click(self, evt):
        if evt.GetColumn() >= 0:
            self.tile_list.sort.click(evt.GetColumn())
            self._apply_filter()

    def _on_t21_col_click(self, evt):
        if evt.GetColumn() >= 0:
            self.t21_sort.click(evt.GetColumn())
            self._fill_t21_list(self._selected_t21())

    def _fill_t21_list(self, select):
        if self.t21_sort.col is not None:
            key = T21_SORT_KEYS[self.t21_sort.col]
            self._descs.sort(key=lambda d: key(d, self._odds, self._problems), reverse=not self.t21_sort.ascending)
        self.t21_list.DeleteAllItems()
        for desc in self._descs:
            i = self.t21_list.InsertItem(self.t21_list.GetItemCount(), desc.name)
            odds = self._odds.get(desc)
            cells = (LEXT21OneOf % odds if odds else LEXT21Never, status_label(desc),
                     ", ".join(problem_text(p) for p in self._problems.get(desc, ())), os.path.basename(desc.fileName))
            for col, text in enumerate(cells, 1):
                self.t21_list.SetItem(i, col, text)
            if desc in self._problems:
                self.t21_list.SetItemTextColour(i, wx.Colour(*ERROR_TEXT))
        self.t21_sort.show(self.t21_list)
        if self._descs:
            idx = self._descs.index(select) if select in self._descs else 0
            self.t21_list.Select(idx)
            self.t21_list.EnsureVisible(idx)
        self._refresh_pattern()

    def _selected_t21(self):
        idx = self.t21_list.GetFirstSelected()
        return self._descs[idx] if 0 <= idx < len(self._descs) else None

    def _refresh_pattern(self):
        selected = self._selected_t21()
        shown = self._shown_pattern
        if shown is not _NOTHING and shown[0] is self._shown_row and shown[1] is selected:
            return
        self._shown_pattern = (self._shown_row, selected)
        self.pattern.set_grid(pattern_claims(self._descs), selected)
        self.open_btn.Enable(selected is not None and self._on_open_t21 is not None)
        self.copy_btn.Enable(selected is not None and self._on_copy is not None)

    def _on_open(self, _evt):
        # Opened after the close: while modal, this dialog keeps the main window and the editor from taking input.
        desc = self._selected_t21()
        if desc is not None and self._on_open_t21 is not None:
            self._open_after = desc
            self.EndModal(wx.ID_OPEN)

    def ShowModal(self) -> int:
        self._open_after = None
        result = super().ShowModal()
        desc, self._open_after = self._open_after, None
        if desc is not None and self._on_open_t21 is not None:
            self._on_open_t21(desc)
        return result

    def _on_copy_clicked(self, _evt):
        desc = self._selected_t21()
        if desc is not None and self._on_copy is not None and self._on_copy(desc) is not None:
            self._reload(self._selected_tile_id())


def copy_default_path(mode: str, stem: str, src_path: str, src_protected: bool, plugins_dir: str) -> str:
    """Next to the source, or in plugins_dir for a protected or missing source."""
    folder = os.path.dirname(src_path) if src_path and not src_protected else plugins_dir
    name = {COPY_OVERRIDE: f"zzz_{stem}_Override", COPY_REMOVE: f"zzz_Remove_{stem}", COPY_VARIANT: f"{stem}_Variant",
            COPY_COMPLEMENT: f"{stem}_OtherCells", COPY_NEW: stem}[mode]
    return os.path.join(folder or "", name + ".dat")


def copy_path_problem(mode: str, path: str, src_path: str, is_protected: Callable[[str], bool],
                      is_loaded: Optional[Callable[[str], bool]] = None) -> Optional[str]:
    """Why *path* cannot take the copy, or None."""
    if not path.strip():
        return LEXT21CopyNoFile
    if os.path.splitext(path)[1].lower() not in GAME_FILE_EXTENSIONS:
        return LEXT21CopyNotGameFile
    if is_loaded is not None and not is_loaded(path):
        return LEXT21CopyNotLoaded
    if is_protected(path):
        return LEXT21CopyProtectedFile
    if (mode in SAME_ID_MODES and src_path
            and os.path.normcase(os.path.abspath(path)) == os.path.normcase(os.path.abspath(src_path))):
        return LEXT21CopySameFile
    return None


class CopyT21Dlg(wx.Dialog):
    """After OK: mode, path, iid (None for a mode that keeps the source ID), name and wins."""

    def __init__(self, parent, *, name: str, src_path: str, src_protected: bool, plugins_dir: str,
                 stem_of: Callable[[str], str], suggested_iid: int, iid_in_use: Callable[[int], bool],
                 is_protected: Callable[[str], bool], modes=(COPY_OVERRIDE, COPY_VARIANT, COPY_REMOVE),
                 load_key: Optional[Callable[[str], Optional[tuple]]] = None, winner_path: str = "",
                 src_iid: Optional[int] = None):
        """load_key: load order of a file, None if the app does not load it. winner_path: file that gives the source
        ID now. src_iid: ID that a same-ID copy keeps."""
        title = LEXT21NewTitle if COPY_NEW in modes else LEXT21CopyTitle % name
        super().__init__(parent, wx.ID_ANY, title, style=_DIALOG_STYLE)
        self._src_path, self._src_protected, self._plugins_dir = src_path, src_protected, plugins_dir
        self._stem_of, self._iid_in_use, self._is_protected = stem_of, iid_in_use, is_protected
        self._load_key, self._winner_path, self._src_iid = load_key, winner_path, src_iid
        self._modes = list(modes)
        # The typed new ID, kept while a same-ID mode shows the source ID.
        self._new_iid_text = "0x%08X" % suggested_iid
        self._path_edited = False
        self.mode = self._modes[0]
        self.path = ""
        self.iid = None
        self.name = name
        self.wins = True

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
            self._radios[mode] = control(wx.RadioButton, self, wx.EVT_RADIOBUTTON,
                                         lambda _e, mode=mode: self._set_mode(mode), label=label,
                                         style=wx.RB_GROUP if i == 0 else 0)
            root.Add(self._radios[mode], 0, wx.LEFT | wx.RIGHT | wx.TOP, 10)
            hint = wx.StaticText(self, label=help_text)
            hint.SetForegroundColour(wx.SystemSettings.GetColour(wx.SYS_COLOUR_GRAYTEXT))
            hint.Wrap(460)
            root.Add(hint, 0, wx.LEFT | wx.RIGHT, 30)
        if len(self._modes) == 1:
            self._radios[self.mode].Hide()

        form = wx.FlexGridSizer(cols=2, vgap=6, hgap=8)
        form.AddGrowableCol(1, 1)

        def row(label, widget, *flags):
            form.Add(wx.StaticText(self, label=label), 0, wx.ALIGN_CENTER_VERTICAL)
            form.Add(widget, *flags)

        self.name_ctrl = None
        if COPY_NEW in self._modes:
            self.name_ctrl = control(wx.TextCtrl, self, wx.EVT_TEXT, lambda _e: self._set_default_path(), value=name)
            row(LEXT21NameLabel, self.name_ctrl, 1, wx.EXPAND)
        self.file_picker = control(
            wx.FilePickerCtrl, self, wx.EVT_FILEPICKER_CHANGED, self._on_path_changed, message=LEXT21CopyFile,
            wildcard="SC4 DAT files (*.dat)|*.dat", style=wx.FLP_SAVE | wx.FLP_USE_TEXTCTRL, size=(420, -1))
        row(LEXT21CopyFile, self.file_picker, 1, wx.EXPAND)
        form.AddSpacer(0)
        self.file_note = wx.StaticText(self, label="")
        form.Add(self.file_note)
        self.iid_ctrl = wx.TextCtrl(self, value=self._new_iid_text, size=(110, -1))
        row(LEXT21CopyIid, self.iid_ctrl)
        root.Add(form, 0, wx.EXPAND | wx.ALL, 10)

        root.Add(dialog_button_sizer(self, wx.OK | wx.CANCEL), 0, wx.EXPAND | wx.ALL, 8)
        self.SetSizer(root)
        self.Bind(wx.EVT_BUTTON, self._on_ok, id=wx.ID_OK)
        self._set_mode(self.mode)
        self.Fit()
        UITheme.apply_app_icon(self)

    def _set_mode(self, mode):
        if self.iid_ctrl.IsEnabled():
            self._new_iid_text = self.iid_ctrl.GetValue()
        self.mode = mode
        self._radios[mode].SetValue(True)
        new_id = mode in NEW_ID_MODES
        keep = not new_id and self._src_iid is not None
        self.iid_ctrl.SetValue("0x%08X" % self._src_iid if keep else self._new_iid_text)
        self.iid_ctrl.Enable(new_id)
        self._set_default_path()

    def _typed_name(self):
        return self.name_ctrl.GetValue().strip() if self.name_ctrl is not None else self.name

    def _set_default_path(self):
        if not self._path_edited:
            self.file_picker.SetPath(copy_default_path(self.mode, self._stem_of(self._typed_name()), self._src_path,
                                                       self._src_protected, self._plugins_dir))
        self._update_note()

    def _on_path_changed(self, _evt):
        self._path_edited = True
        self._update_note()

    def _target_wins(self, path):
        """False if a same-ID copy in *path* loads before the T21 that the game uses now."""
        if self.mode not in SAME_ID_MODES or self._load_key is None or not self._winner_path:
            return True
        winner = self._load_key(self._winner_path)
        key = self._load_key(path)
        return winner is None or (key is not None and key > winner)

    def _update_note(self):
        path = self.file_picker.GetPath()
        if path and not self._target_wins(path):
            note = LEXT21CopyLoadsFirst
        else:
            note = LEXT21CopyFileExists if path and os.path.exists(path) else LEXT21CopyFileNew
        self.file_note.SetLabel(note)
        self.Layout()

    def _on_ok(self, evt):
        path = self.file_picker.GetPath()
        is_loaded = None if self._load_key is None else (lambda p: self._load_key(p) is not None)
        problem = copy_path_problem(self.mode, path, self._src_path, self._is_protected, is_loaded)
        iid = None
        name = self._typed_name()
        if problem is None and not name:
            problem = LEXT21NewNoName
        if problem is None and self.mode in NEW_ID_MODES:
            iid = parse_id(self.iid_ctrl.GetValue())
            if iid is None:
                problem = LEXT21CopyBadIid
            elif self._iid_in_use(iid):
                problem = LEXT21CopyIidInUse % iid
        if problem:
            wx.MessageBox(problem, self.GetTitle(), wx.OK | wx.ICON_WARNING, self)
            return
        self.path, self.iid, self.name = path, iid, name
        self.wins = self._target_wins(path)
        evt.Skip()


class _LazyTileGrid(wx.VScrolledWindow):
    """Virtual grid of network tiles; thumbnails are decoded on worker threads when they scroll into view."""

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
        self._generation = 0  # results of an older generation are dropped
        self._executor = ThreadPoolExecutor(max_workers=4, thread_name_prefix="t21-tile-thumb")
        self.SetBackgroundStyle(wx.BG_STYLE_PAINT)
        for event, handler in ((wx.EVT_PAINT, self._on_paint), (wx.EVT_SIZE, self._on_size),
                               (wx.EVT_LEFT_DOWN, self._on_left_down), (wx.EVT_LEFT_DCLICK, self._on_dclick),
                               (wx.EVT_WINDOW_DESTROY, self._on_destroy)):
            self.Bind(event, handler)

    def _on_destroy(self, evt):
        if evt.GetEventObject() is self:
            self._generation += 1
            self._executor.shutdown(wait=False, cancel_futures=True)
        evt.Skip()

    def set_items(self, items, initial_tile_id=None):
        self._generation += 1
        self._pending.clear()
        self._items = list(items)
        self._selected_idx = -1
        if initial_tile_id is not None:
            self._selected_idx = next((i for i, item in enumerate(self._items) if item.tile_id == initial_tile_id), -1)
        self._recalc_layout()
        if self._selected_idx >= 0:
            self.ScrollToRow(self._selected_idx // max(1, self._cols))
        self.Refresh()

    def _recalc_layout(self):
        self._cols = max(1, max(self.TILE_W, self.GetClientSize().width) // self.TILE_W)
        self.SetRowCount((len(self._items) + self._cols - 1) // self._cols)

    def OnGetRowHeight(self, _row):
        return self.TILE_H

    def _on_size(self, evt):
        self._recalc_layout()
        self.Refresh()
        evt.Skip()

    def _request_thumb(self, tile_id):
        if tile_id in self._bitmaps or tile_id in self._pending:
            return
        self._pending.add(tile_id)
        generation = self._generation

        def work():
            if generation != self._generation:
                return
            try:
                image = self._resolver.get_tile_thumbnail_pil(tile_id, variation=0, size=64)
            except Exception:
                logger.warning("No thumbnail for network tile 0x%08X", tile_id, exc_info=True)
                image = None
            if generation == self._generation:
                wx.CallAfter(self._on_thumb_ready, generation, tile_id, image)

        self._executor.submit(work)

    def _on_thumb_ready(self, gen, tile_id, pil_img):
        if not self or gen != self._generation:
            return
        self._pending.discard(tile_id)
        try:
            bitmap = None if pil_img is None else BitmapFromPIL(pil_img)
        except Exception:
            logger.warning("No thumbnail for network tile 0x%08X", tile_id, exc_info=True)
            bitmap = None
        self._bitmaps[tile_id] = bitmap  # None keeps the placeholder and is not requested again
        if len(self._bitmaps) > 512:
            self._bitmaps.pop(next(iter(self._bitmaps)))
        self.Refresh(False)

    def _on_paint(self, _evt):
        dc = wx.AutoBufferedPaintDC(self)
        dc.SetBackground(wx.Brush(self.GetBackgroundColour()))
        dc.Clear()
        first = self.GetVisibleRowsBegin()
        last = min(self.GetRowCount(), self.GetVisibleRowsEnd() + 1)
        width, height = self.TILE_W - 8, self.TILE_H - 8
        for idx in range(first * self._cols, min(last * self._cols, len(self._items))):
            row, col = divmod(idx, self._cols)
            item = self._items[idx]
            x, y = col * self.TILE_W + 4, (row - first) * self.TILE_H + 4
            selected = idx == self._selected_idx
            dc.SetBrush(wx.Brush(wx.Colour(*(CARD_SELECTED if selected else CARD))))
            dc.SetPen(wx.Pen(wx.Colour(*(CARD_BORDER_SELECTED if selected else CARD_BORDER)), 1))
            dc.DrawRoundedRectangle(x, y, width, height, 4)
            bitmap = self._bitmaps.get(item.tile_id)
            left = x + (width - 64) // 2
            if bitmap is not None:
                dc.DrawBitmap(bitmap, left, y + 6, True)
            else:
                dc.SetBrush(wx.Brush(wx.Colour(*THUMB_PLACEHOLDER)))
                dc.DrawRectangle(left, y + 6, 64, 64)
                self._request_thumb(item.tile_id)
            dc.SetTextForeground(wx.Colour(*WHITE))
            dc.DrawText(f"0x{item.tile_id:08X}", x + 6, y + 73)
            text = item.kind.upper()
            if item.has_sc4path:
                text += " • Path"
            if item.t21_count:
                text += f" • {item.t21_count}"
            dc.SetTextForeground(wx.Colour(*CARD_SUBTEXT))
            dc.DrawText(text, x + 6, y + 86)

    def _hit_index(self, x, y):
        row = self.VirtualHitTest(y)
        col = x // self.TILE_W
        if row == wx.NOT_FOUND or not 0 <= col < self._cols:
            return -1
        idx = row * self._cols + col
        return idx if 0 <= idx < len(self._items) else -1

    def _on_left_down(self, evt):
        idx = self._hit_index(evt.GetX(), evt.GetY())
        if idx >= 0:
            self._selected_idx = idx
            self.Refresh(False)
            if self._on_select is not None:
                self._on_select(self._items[idx])
        evt.Skip()

    def _on_dclick(self, evt):
        idx = self._hit_index(evt.GetX(), evt.GetY())
        if idx >= 0:
            self._selected_idx = idx
            if self._on_activate is not None:
                self._on_activate(self._items[idx])
        evt.Skip()


class NetworkTilePickerDlg(wx.Dialog):
    """Picker of a network FSH or S3D tile ID; selected_tile_id is None while no visible tile is selected."""

    def __init__(self, parent, virtual_dat, initial_tile_id: Optional[int] = None):
        super().__init__(parent, wx.ID_ANY, LEXT21TilePickerTitle, size=(760, 560),
                         style=_DIALOG_STYLE | wx.MAXIMIZE_BOX)
        self.virtual_dat = virtual_dat
        self.selected_tile_id = initial_tile_id
        self._resolver = virtual_dat.GetNetworkTileResolver()
        self._all_tiles = self._resolver.list_browseable_tiles()
        self._piece_names = None

        def refilter(_evt):
            self._apply_filters()

        root = wx.BoxSizer(wx.VERTICAL)
        bar = wx.BoxSizer(wx.HORIZONTAL)
        self.search_ctrl = control(wx.SearchCtrl, self, wx.EVT_TEXT, refilter, size=(200, -1))
        self.search_ctrl.SetDescriptiveText(LEXT21PickerSearchHint)
        bar.Add(self.search_ctrl, 1, wx.RIGHT, 6)
        self.kind_choice = control(wx.Choice, self, wx.EVT_CHOICE, refilter, choices=list(LEXT21PickerKinds))
        self.kind_choice.SetSelection(0)
        bar.Add(self.kind_choice, 0, wx.RIGHT, 6)
        self.path_cb = control(wx.CheckBox, self, wx.EVT_CHECKBOX, refilter, label=LEXT21PickerHasPath)
        bar.Add(self.path_cb, 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 6)
        self.t21_cb = control(wx.CheckBox, self, wx.EVT_CHECKBOX, refilter, label=LEXT21PickerHasT21s)
        bar.Add(self.t21_cb, 0, wx.ALIGN_CENTER_VERTICAL)
        root.Add(bar, 0, wx.EXPAND | wx.ALL, 8)

        self.grid = _LazyTileGrid(self, self._resolver, self._on_tile_selected, self._on_tile_activated)
        root.Add(self.grid, 1, wx.EXPAND | wx.LEFT | wx.RIGHT, 8)
        self.status_lbl = wx.StaticText(self, label="")
        root.Add(self.status_lbl, 0, wx.EXPAND | wx.ALL, 6)
        root.Add(dialog_button_sizer(self, wx.OK | wx.CANCEL), 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 8)
        self.SetSizer(root)
        self._apply_filters()
        UITheme.apply_app_icon(self)

    def _apply_filters(self):
        query = self.search_ctrl.GetValue().strip().lower()
        kind = {1: "fsh", 2: "s3d"}.get(self.kind_choice.GetSelection())
        need_path, need_t21 = self.path_cb.IsChecked(), self.t21_cb.IsChecked()

        def shown(item):
            if (kind and item.kind != kind) or (need_path and not item.has_sc4path) or (
                    need_t21 and item.t21_count == 0):
                return False
            return (not query or query in f"0x{item.tile_id:08x}"
                    or query in os.path.basename(item.source_file).lower()
                    or any(query in name.lower() for name in self._names().get(item.tile_id, ())))

        tiles = [item for item in self._all_tiles if shown(item)]
        self.grid.set_items(tiles, initial_tile_id=self.selected_tile_id)
        if self.selected_tile_id not in {item.tile_id for item in tiles}:
            self.selected_tile_id = None  # OK must not return a hidden tile
        self._sync_ok()
        self.status_lbl.SetLabel(LEXT21PickerCount % (len(tiles), len(self._all_tiles)))

    def _sync_ok(self):
        ok = self.FindWindow(wx.ID_OK)
        if ok is not None:
            ok.Enable(self.selected_tile_id is not None)

    def _names(self):
        """Tile ID -> names of the puzzle pieces that lay it, read on first use."""
        if self._piece_names is None:
            with wx.BusyCursor():
                self._piece_names = tile_piece_names(self.virtual_dat)
        return self._piece_names

    def _on_tile_selected(self, item):
        self.selected_tile_id = item.tile_id
        self._sync_ok()
        names = ", ".join(self._names().get(item.tile_id, ())[:3]) or "-"
        self.status_lbl.SetLabel(LEXT21PickerSelected % (
            item.tile_id, names, item.kind.upper(), item.variations, item.t21_count,
            os.path.basename(item.source_file)))

    def _on_tile_activated(self, item):
        self.selected_tile_id = item.tile_id
        self.EndModal(wx.ID_OK)


def pick_network_tile(parent, virtual_dat, initial: Optional[int] = None) -> Optional[int]:
    """The tile ID picked in the dialog, or None on cancel."""
    dlg = NetworkTilePickerDlg(parent, virtual_dat, initial_tile_id=initial)
    try:
        return dlg.selected_tile_id if dlg.ShowModal() == wx.ID_OK else None
    finally:
        dlg.Destroy()
