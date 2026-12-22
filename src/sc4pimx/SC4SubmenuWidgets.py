"""wx pieces shared by the submenu dialogs and the ID pickers."""
from __future__ import annotations

from typing import NamedTuple, Optional

import wx
import wx.lib.agw.ultimatelistctrl as ULC

from .SC4MenuScanner import menu_entries, menu_path
from .TablerIcons import dialog_button, set_button_icon
from .translation import *  # noqa: F401,F403


def parse_menu_id(raw: str) -> Optional[int]:
    """A button ID out of "0x1234ABCD" or "0x1234ABCD  Some Label"."""
    words = (raw or "").split()
    if not words or not words[0].lower().startswith("0x"):
        return None
    try:
        value = int(words[0], 16)
    except ValueError:
        return None
    return value if value <= 0xFFFFFFFF else None


def parse_hex_id(token):
    """A whole "0x..." token as a Uint32, else None."""
    if not token.lower().startswith("0x") or len(token) <= 2:
        return None
    try:
        value = int(token[2:], 16)
    except ValueError:
        return None
    return value if 0 <= value <= 0xFFFFFFFF else None


def error_box(window, message, title):
    wx.MessageBox(message, title, wx.OK | wx.ICON_ERROR, window)


def centre_on_top_level(dialog, parent):
    top = wx.GetTopLevelParent(parent)
    if top is None:
        dialog.CentreOnParent()
        return
    position, size, own = top.GetScreenPosition(), top.GetSize(), dialog.GetSize()
    dialog.SetPosition((position.x + max(0, (size.width - own.width) // 2),
                        position.y + max(0, (size.height - own.height) // 2)))


def show_modal(dialog, parent, result):
    """result() on OK, else None; the dialog is destroyed either way."""
    try:
        centre_on_top_level(dialog, parent)
        return result() if dialog.ShowModal() == wx.ID_OK else None
    finally:
        dialog.Destroy()


def monospace_font(base_font):
    try:
        available = set(wx.FontEnumerator.GetFacenames())
    except Exception:
        available = set()
    face = next((name for name in ("Consolas", "Cascadia Mono", "Courier New") if name in available), "")
    return wx.Font(base_font.GetPointSize(), wx.FONTFAMILY_TELETYPE, wx.FONTSTYLE_NORMAL, wx.FONTWEIGHT_NORMAL,
                   faceName=face)


class ParentMenuCombo(wx.ComboBox):
    """Every known submenu ordered by path; editable, so an unscanned button ID can be typed."""

    def __init__(self, parent, virtual_dat, selected: Optional[int] = None, **kwargs):
        wx.ComboBox.__init__(self, parent, -1, style=wx.CB_DROPDOWN, **kwargs)
        self.virtual_dat = virtual_dat
        self.Reload(selected=selected)

    def Reload(self, selected: Optional[int] = None, force: bool = False) -> None:
        if selected is None:
            selected = self.GetMenuId()
        entries = menu_entries(self.virtual_dat, force=force)
        rows = sorted(((menu_path(entries, value), value) for value in entries), key=lambda row: row[0].lower())
        self.Freeze()
        try:
            self.Clear()
            for path, value in rows:
                self.Append("0x%08X  %s" % (value, path), value)
        finally:
            self.Thaw()
        if not self.SetMenuId(selected) and self.GetCount():
            self.SetSelection(0)

    def SetMenuId(self, value: Optional[int]) -> bool:
        if value is None:
            return False
        for index in range(self.GetCount()):
            if self.GetClientData(index) == value:
                self.SetSelection(index)
                return True
        self.SetValue("0x%08X" % (int(value) & 0xFFFFFFFF))
        return True

    def GetMenuId(self) -> Optional[int]:
        raw = self.GetValue().strip()
        selection = self.GetSelection()
        if selection != wx.NOT_FOUND and self.GetString(selection) == raw:
            return int(self.GetClientData(selection))
        return parse_menu_id(raw)


class CheckList(ULC.UltimateListCtrl):
    """Report list whose rows start with a checkbox; columns is ((heading, width), ...)."""

    def __init__(self, parent, columns):
        ULC.UltimateListCtrl.__init__(
            self, parent, -1,
            agwStyle=ULC.ULC_REPORT | ULC.ULC_HRULES | ULC.ULC_SHOW_TOOLTIPS | ULC.ULC_SINGLE_SEL)
        for index, (heading, width) in enumerate(columns):
            self.InsertColumn(index, heading, width=width)

    def InsertItem(self, index, label):
        info = ULC.UltimateListItem()
        info._itemId = index
        info._mask = ULC.ULC_MASK_TEXT | ULC.ULC_MASK_KIND
        info._text = label
        info._kind = 1
        self._mainWin.InsertItem(info)
        return index

    def CheckItem(self, index, checked, send_event=False):
        item = self._mainWin.GetItem(ULC.CreateListItem(index, 0), 0)
        self._mainWin.CheckItem(item, checked, send_event)


class _PickerList(CheckList):
    """Column 1 is monospaced and the last column fills the width."""

    def __init__(self, parent, columns):
        super().__init__(parent, columns)
        self._mono = monospace_font(self.GetFont())
        self.Bind(wx.EVT_SIZE, self._on_size)

    def _cell(self, index, column, mask):
        info = ULC.UltimateListItem()
        info._itemId = index
        info._col = column
        info._mask = mask
        return info

    def SetItem(self, index, column, label):
        info = self._cell(index, column, ULC.ULC_MASK_TEXT)
        info._text = label or ""
        if column == 1:
            info.SetFont(self._mono)
            info._mask |= ULC.ULC_MASK_FONT
        self._mainWin.SetItem(info)
        return True

    def SetItemTextColour(self, index, colour):
        for column in range(self.GetColumnCount()):
            info = self._cell(index, column, ULC.ULC_MASK_FONTCOLOUR)
            info.SetTextColour(colour)
            self._mainWin.SetItem(info)

    def _on_size(self, event):
        event.Skip()
        wx.CallAfter(self.AutoFillLastColumn)

    def AutoFillLastColumn(self):
        count = self.GetColumnCount()
        if count < 2:
            return
        remaining = self.GetClientSize().width - sum(map(self.GetColumnWidth, range(count - 1))) - 4
        if remaining > 80:
            self.SetColumnWidth(count - 1, remaining)


class PickerItem(NamedTuple):
    value: int
    group: str
    label: str
    selected: bool
    unknown: bool
    text: str  # lower case, what the search box matches

    @property
    def hex(self):
        return "0x%08X" % self.value


class PickerDialog(wx.Dialog):
    """Searchable, filterable checklist of IDs with manual hex entry.

    A subclass calls build() and defines _item_for(value) and _in_filter(mode, item); modes 0..2 are
    all, selected and unknown. _texts is (hint, add button, manual label, invalid message, count, title).
    """

    force_include = frozenset()
    ok_label = None

    def __init__(self, parent, title):
        wx.Dialog.__init__(self, parent, -1, title, style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER)

    def build(self, current, known, candidates, preserve_unlisted, allow_manual, filters, columns, width,
              sort_column, texts):
        current = set(map(int, current or ()))
        if candidates is None:
            values = set(map(int, known)) | current | self.force_include
            self._preserved = set()
        else:
            values = set(map(int, candidates)) | self.force_include
            self._preserved = current - values if preserve_unlisted else set()
        self._all_values = sorted(values)
        self._selected = current & values | self.force_include
        self._visible = []
        self._refreshing = False
        self._sort_col, self._sort_ascending = sort_column, True
        self.allow_manual = allow_manual
        self._texts = texts
        hint, add_label, manual_label, _, _, _ = texts

        self.search = wx.SearchCtrl(self, -1, style=wx.TE_PROCESS_ENTER)
        self.filterChoice = wx.Choice(self, -1, choices=filters)
        self.filterChoice.SetSelection(0)
        top = wx.BoxSizer(wx.HORIZONTAL)
        top.Add(self.search, 1, wx.RIGHT | wx.EXPAND, 6)
        top.Add(self.filterChoice, 0, wx.RIGHT, 6)
        sizer = wx.BoxSizer(wx.VERTICAL)
        self._add_header(sizer, top)
        self.list = _PickerList(self, columns)
        self.list.SetMinSize((width, 320))
        self.countText = wx.StaticText(self, -1, "")
        self.okButton = dialog_button(self, wx.ID_OK)
        self.okButton.SetDefault()
        if self.ok_label:
            self.okButton.SetLabel(self.ok_label)
        cancel = dialog_button(self, wx.ID_CANCEL)

        sizer.Add(top, 0, wx.EXPAND | wx.ALL, 8)
        sizer.Add(self.list, 1, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 8)
        sizer.Add(self.countText, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 8)
        if allow_manual:
            self.hexText = wx.TextCtrl(self, -1, "", style=wx.TE_PROCESS_ENTER)
            if hasattr(self.hexText, "SetHint"):
                self.hexText.SetHint(hint)
            self.addButton = wx.Button(self, -1, add_label)
            set_button_icon(self.addButton, "plus")
            row = wx.BoxSizer(wx.HORIZONTAL)
            row.Add(wx.StaticText(self, -1, manual_label), 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 6)
            row.Add(self.hexText, 1, wx.RIGHT | wx.EXPAND, 6)
            row.Add(self.addButton, 0)
            sizer.Add(row, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 8)
            self.addButton.Bind(wx.EVT_BUTTON, self._on_add_hex)
            self.hexText.Bind(wx.EVT_TEXT_ENTER, self._on_add_hex)
            self._add_manual(sizer)
        buttons = wx.StdDialogButtonSizer()
        buttons.AddButton(self.okButton)
        buttons.AddButton(cancel)
        buttons.Realize()
        sizer.Add(buttons, 0, wx.EXPAND | wx.ALL, 8)
        self.SetSizerAndFit(sizer)

        self.search.Bind(wx.EVT_TEXT, self._on_filter)
        self.filterChoice.Bind(wx.EVT_CHOICE, self._on_filter)
        self.list.Bind(ULC.EVT_LIST_COL_CLICK, self._on_column_click)
        self.list.Bind(ULC.EVT_LIST_ITEM_CHECKED, self._on_table_checked)
        self._refresh()

    def _add_header(self, sizer, top):
        pass

    def _add_manual(self, sizer):
        pass

    def _sort_key(self, item):
        if self._sort_col == 0:
            return item.value not in self._selected, item.value
        if self._sort_col == 1:
            return item.value
        return (item.group if self._sort_col == 2 else item.label).lower(), item.value

    def _refresh(self):
        needle = self.search.GetValue().strip().lower()
        compact = needle.replace("0x", "")
        mode = self.filterChoice.GetSelection()

        def passes(item):
            if mode == 1:
                kept = item.selected
            elif mode == 2:
                kept = item.unknown
            else:
                kept = self._in_filter(mode, item)
            return kept and (not needle or needle in item.text or compact in item.hex[2:].lower())

        self._visible = sorted(filter(passes, map(self._item_for, self._all_values)),
                               key=self._sort_key, reverse=not self._sort_ascending)
        self._refreshing = True
        try:
            self.list.DeleteAllItems()
            for index, item in enumerate(self._visible):
                self.list.InsertItem(index, "")
                for column, text in enumerate((item.hex, item.group, item.label), 1):
                    self.list.SetItem(index, column, text)
                self.list.CheckItem(index, item.value in self._selected)
                if item.unknown:
                    self.list.SetItemTextColour(index, wx.Colour(140, 80, 0))
        finally:
            self._refreshing = False
        self._update_count()

    def _update_count(self):
        self.countText.SetLabel(self._texts[4] % (
            len(self._selected | self._preserved), len(self._visible), len(self._all_values)))

    def _include(self, values):
        self._all_values = sorted(set(self._all_values).union(values))

    def _on_filter(self, event):
        self._refresh()
        event.Skip()

    def _on_column_click(self, event):
        column = event.GetColumn()
        self._sort_ascending = not self._sort_ascending if column == self._sort_col else True
        self._sort_col = column
        self._refresh()
        event.Skip()

    def _on_table_checked(self, event):
        if not self._refreshing:
            self._on_table_check(event.GetIndex(), self.list.IsItemChecked(event.GetIndex()))
        event.Skip()

    def _on_table_check(self, index, checked):
        if 0 <= index < len(self._visible):
            value = self._visible[index].value
            if checked:
                self._selected.add(value)
            elif value in self.force_include:
                self.list.CheckItem(index, True)
                return
            else:
                self._selected.discard(value)
        if self._sort_col == 0 or self.filterChoice.GetSelection() == 1:
            self._refresh()
        else:
            self._update_count()

    def _on_add_hex(self, event):
        raw = self.hexText.GetValue().strip()
        if not raw:
            return
        value = parse_hex_id(raw)
        if value is None:
            error_box(self, self._texts[3], self._texts[5])
            return
        self._include([value])
        self._selected.add(value)
        self.hexText.SetValue("")
        self._refresh()
        event.Skip()
