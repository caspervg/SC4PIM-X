"""Picker for the loaded SC4Path resources, with transport filter and thumbnails."""
from __future__ import annotations

import logging
import os
from typing import Callable, Iterable, Optional

import wx

from .paths import SC4PATH_THUMB_SIZE, sc4path_thumb_path
from .SC4PathReader import (TRANSPORT_LABELS, TRANSPORT_TYPES, SC4PathCatalogItem, list_sc4path_entries,
                            load_catalog_item)
from .SC4PathThumbs import THUMB_BACKGROUND, metadata_from_item, populate_sc4path_cache_worker, transport_color
from .TablerIcons import dialog_button, set_button_icon
from .translation import *

logger = logging.getLogger(__name__)

THUMB_SIZE = SC4PATH_THUMB_SIZE


class SC4PathImageBuilder:
    """Shows generated thumbnails on target.ShowBitmapPreview."""

    def __init__(self, target):
        self.target = target

    def Show(self, item: Optional[SC4PathCatalogItem]=None, bitmap: Optional[wx.Bitmap]=None,
             show: bool=True) -> bool:
        if item is None or bitmap is None or not show:
            return False
        self.target.ShowBitmapPreview(item, bitmap)
        return True

    def Destroy(self) -> None:
        self.target = None


def _load_disk_thumb(iid: int) -> Optional[wx.Bitmap]:
    path = sc4path_thumb_path(iid)
    if not path.exists():
        return None
    try:
        image = wx.Image(str(path), wx.BITMAP_TYPE_PNG)
        return image.ConvertToBitmap() if image.IsOk() else None
    except Exception:
        logger.debug("Failed to load thumbnail %s", path, exc_info=True)
        return None


class _ThumbProvider:
    """Decodes cached PNGs in small batches on the GUI thread; lives on the VirtualDat across picker opens."""

    BATCH_SIZE = 4  # one per CallAfter tick would cap near 50 a second

    def __init__(self):
        self.cache: dict[int, wx.Bitmap] = {}
        self._queue: list[int] = []  # popped from the end
        self._callbacks: dict[int, Callable] = {}
        self._draining = False

    def Get(self, iid, on_loaded=None, priority=False):
        if iid in self.cache:
            return self.cache[iid]
        if on_loaded is not None:
            self._callbacks[iid] = on_loaded
            if priority and iid in self._queue:
                self._queue.remove(iid)
            if iid not in self._queue:
                self._queue.append(iid)
            self._kick()
        return None

    def _kick(self):
        if not self._draining and self._queue:
            self._draining = True
            wx.CallAfter(self._drain)

    def RestrictTo(self, iids):
        """Move the pending ones of iids to the front of the line, in their order."""
        first = [iid for iid in dict.fromkeys(iids) if iid in self._callbacks]
        if first:
            self._queue = [iid for iid in self._queue if iid in self._callbacks and iid not in first]
            self._queue += first[::-1]
        self._kick()

    def _load(self, iid):
        if iid not in self.cache:
            bitmap = _load_disk_thumb(iid)
            if bitmap is not None:
                self.cache[iid] = bitmap

    def PreloadSync(self, iids):
        for iid in iids:
            if iid not in self.cache:
                self._load(iid)
                self._callbacks.pop(iid, None)
                if iid in self._queue:
                    self._queue.remove(iid)

    def _drain(self):
        for _ in range(self.BATCH_SIZE):
            if not self._queue:
                break
            iid = self._queue.pop()
            callback = self._callbacks.pop(iid, None)
            self._load(iid)
            if callback is not None and iid in self.cache:
                try:
                    callback(iid, self.cache[iid])
                except RuntimeError:  # the dialog is gone
                    pass
        if self._queue:
            wx.CallAfter(self._drain)
        else:
            self._draining = False


def _thumb_provider_for(virtual_dat):
    provider = getattr(virtual_dat, "_sc4path_thumb_provider", None)
    if provider is None:
        provider = _ThumbProvider()
        try:
            virtual_dat._sc4path_thumb_provider = provider
        except AttributeError:
            pass
    return provider


def _solid_bitmap(cross=False):
    """Placeholder thumbnail; with a cross for entries that failed to load."""
    width, height = THUMB_SIZE
    bitmap = wx.Bitmap(width, height)
    dc = wx.MemoryDC(bitmap)
    dc.SetBackground(wx.Brush(wx.Colour(*THUMB_BACKGROUND)))
    dc.Clear()
    if cross:
        dc.SetPen(wx.Pen(wx.Colour(200, 110, 60), 2))
        dc.DrawLine(8, 8, width - 8, height - 8)
        dc.DrawLine(8, height - 8, width - 8, 8)
    dc.SelectObject(wx.NullBitmap)
    return bitmap


class _TransportSwatch(wx.Panel):
    def __init__(self, parent, colour):
        wx.Panel.__init__(self, parent, -1, size=(26, 12))
        self.SetMinSize((26, 12))
        self._colour = wx.Colour(*colour)
        self.Bind(wx.EVT_PAINT, self._on_paint)

    def _on_paint(self, _event):
        dc = wx.PaintDC(self)
        dc.SetBackground(wx.Brush(self.GetParent().GetBackgroundColour()))
        dc.Clear()
        width, height = self.GetClientSize()
        y = max(1, height // 2)
        dc.SetPen(wx.Pen(self._colour, 4, wx.PENSTYLE_SOLID))
        dc.DrawLine(2, y, max(2, width - 2), y)


class _PathListCtrl(wx.ListCtrl):
    """Virtual list of rows (image index, column texts...)."""

    def __init__(self, parent):
        wx.ListCtrl.__init__(self, parent, -1, style=wx.LC_REPORT | wx.LC_VIRTUAL | wx.LC_SINGLE_SEL
                             | wx.LC_HRULES | wx.BORDER_SUNKEN)
        self._rows = []
        self.Bind(wx.EVT_SIZE, self._on_size)

    def _on_size(self, event):
        event.Skip()
        wx.CallAfter(self._auto_fill)

    def _auto_fill(self):
        last = self.GetColumnCount() - 1
        if last < 1:
            return
        remaining = self.GetClientSize().width - sum(map(self.GetColumnWidth, range(last))) - 4
        if remaining > 80:
            self.SetColumnWidth(last, remaining)

    def set_rows(self, rows):
        self._rows = rows
        self.SetItemCount(len(rows))
        if rows:
            self.RefreshItems(0, len(rows) - 1)

    def OnGetItemText(self, item, column):
        if 0 <= item < len(self._rows) and 0 < column < len(self._rows[item]):
            return self._rows[item][column]
        return ""

    def OnGetItemImage(self, item):
        return self._rows[item][0] if 0 <= item < len(self._rows) else -1

    def set_row_image(self, row, image_index):
        if 0 <= row < len(self._rows):
            self._rows[row] = (image_index, *self._rows[row][1:])


def _plural(count, noun):
    return "%d %s%s" % (count, noun, "" if count == 1 else "s")


class SC4PathPickerDialog(wx.Dialog):
    def __init__(self, parent: wx.Window, virtual_dat, current_iid: int=0, preselect_transports: Iterable[int]=(),
                 title: Optional[str]=None):
        wx.Dialog.__init__(self, parent, -1, title or LEXSC4PathPickerTitle,
                           style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER)
        self.virtual_dat = virtual_dat
        self.current_iid = int(current_iid) & 0xFFFFFFFF
        self._catalog = list_sc4path_entries(virtual_dat)
        self._metadata_table = getattr(virtual_dat, "sc4path_metadata", {}) or {}
        self._visible: list[SC4PathCatalogItem] = []
        self._selected_iid = self.current_iid
        self._result_iid: Optional[int] = None
        self._thumb_provider = _thumb_provider_for(virtual_dat)
        self._image_list = wx.ImageList(*THUMB_SIZE)
        self._placeholder_idx = self._image_list.Add(_solid_bitmap())
        self._missing_idx = self._image_list.Add(_solid_bitmap(cross=True))
        self._image_index_by_iid: dict[int, int] = {}
        self._row_by_iid: dict[int, int] = {}
        self._active_transports = set(map(int, preselect_transports)) or {value for value, _ in TRANSPORT_TYPES}
        middle = wx.ALIGN_CENTER_VERTICAL

        def button(label, icon, handler, **kwargs):
            control = wx.Button(self, -1, label, **kwargs)
            set_button_icon(control, icon)
            control.Bind(wx.EVT_BUTTON, handler)
            return control

        self.search = wx.SearchCtrl(self, -1, style=wx.TE_PROCESS_ENTER)
        if hasattr(self.search, "SetHint"):
            self.search.SetHint(LEXSC4PathPickerSearchHint)
        transport_row = wx.BoxSizer(wx.HORIZONTAL)
        transport_row.Add(wx.StaticText(self, -1, LEXSC4PathPickerTransport), 0, middle | wx.RIGHT, 6)
        filters = wx.FlexGridSizer(rows=0, cols=3, vgap=4, hgap=12)
        self.transportChecks: dict[int, wx.CheckBox] = {}
        for value, label in TRANSPORT_TYPES:
            cell = wx.BoxSizer(wx.HORIZONTAL)
            check = self.transportChecks[value] = wx.CheckBox(self, -1, label)
            check.SetValue(value in self._active_transports)
            check.Bind(wx.EVT_CHECKBOX, self._on_transport_filter)
            cell.Add(check, 0, middle | wx.RIGHT, 3)
            cell.Add(_TransportSwatch(self, transport_color(value)), 0, middle)
            filters.Add(cell, 0, middle)
        self.transportAllButton = button(LEXSC4PathPickerAll, "select-all", self._on_transport_all,
                                         style=wx.BU_EXACTFIT)
        self.transportNoneButton = button(LEXSC4PathPickerNone, "deselect", self._on_transport_none,
                                          style=wx.BU_EXACTFIT)
        both = wx.BoxSizer(wx.HORIZONTAL)
        both.Add(self.transportAllButton, 0, wx.RIGHT, 4)
        both.Add(self.transportNoneButton, 0)
        filters.Add(both, 0, middle)
        transport_row.Add(filters, 1, wx.EXPAND)

        self.list = _PathListCtrl(self)
        self.list.SetImageList(self._image_list, wx.IMAGE_LIST_SMALL)
        for column, (label, width) in enumerate((
                (LEXSC4PathPickerColPreview, THUMB_SIZE[0] + 16), (LEXSC4PathPickerColIID, 110),
                (LEXSC4PathPickerColTransport, 180), (LEXSC4PathPickerColFile, 220),
                (LEXSC4PathPickerColInformation, 380))):
            self.list.InsertColumn(column, label, width=width)
        self.list.SetMinSize((1040, 520))
        self.list.Bind(wx.EVT_LIST_ITEM_SELECTED, self._on_select)
        self.list.Bind(wx.EVT_LIST_ITEM_ACTIVATED, self._on_activate)
        self.list.Bind(wx.EVT_LIST_CACHE_HINT, self._on_cache_hint)
        self.list.Bind(wx.EVT_SCROLLWIN, self._on_scroll)
        self.list.Bind(wx.EVT_MOUSEWHEEL, self._on_scroll)
        self.countText = wx.StaticText(self, -1, "")

        self.hexText = wx.TextCtrl(self, -1, "", style=wx.TE_PROCESS_ENTER)
        if hasattr(self.hexText, "SetHint"):
            self.hexText.SetHint(LEXSC4PathPickerManualHint)
        self.useHexButton = button(LEXSC4PathPickerUseHex, "check", self._on_use_hex)
        manual_row = wx.BoxSizer(wx.HORIZONTAL)
        manual_row.Add(wx.StaticText(self, -1, LEXSC4PathPickerManualLabel), 0, middle | wx.RIGHT, 6)
        manual_row.Add(self.hexText, 1, wx.RIGHT | wx.EXPAND, 6)
        manual_row.Add(self.useHexButton, 0)

        self.clearButton = button(LEXSC4PathPickerClear, "route-off", self._on_clear)
        buttons = wx.StdDialogButtonSizer()
        self.okButton = dialog_button(self, wx.ID_OK)
        self.okButton.SetDefault()
        buttons.AddButton(self.okButton)
        buttons.AddButton(dialog_button(self, wx.ID_CANCEL))
        buttons.Realize()
        footer = wx.BoxSizer(wx.HORIZONTAL)
        footer.Add(self.clearButton, 0)
        footer.AddStretchSpacer(1)
        footer.Add(buttons, 0)

        sizer = wx.BoxSizer(wx.VERTICAL)
        sides = wx.EXPAND | wx.LEFT | wx.RIGHT
        sizer.Add(self.search, 0, wx.EXPAND | wx.ALL, 8)
        sizer.Add(transport_row, 0, sides | wx.BOTTOM, 8)
        sizer.Add(self.list, 1, sides, 8)
        sizer.Add(self.countText, 0, wx.EXPAND | wx.ALL, 8)
        sizer.Add(manual_row, 0, sides | wx.BOTTOM, 8)
        sizer.Add(footer, 0, wx.EXPAND | wx.ALL, 8)
        self.SetSizerAndFit(sizer)
        self.SetMinSize(self.GetSize())

        self.search.Bind(wx.EVT_TEXT, self._on_filter)
        self.search.Bind(wx.EVT_SEARCHCTRL_CANCEL_BTN, self._on_filter)
        self.hexText.Bind(wx.EVT_TEXT_ENTER, self._on_use_hex)
        self.Bind(wx.EVT_BUTTON, self._on_ok, self.okButton)
        self._refresh()

    def _metadata_for(self, item):
        metadata = self._metadata_table.get(item.iid)
        if metadata is None:  # not preloaded at startup
            metadata = self._metadata_table[item.iid] = metadata_from_item(load_catalog_item(item))
        return metadata

    def _passes_filters(self, item):
        wanted = self.search.GetValue().strip().lower().replace("0x", "")
        if wanted not in item.hex_iid.lower().replace("0x", "") or not self._active_transports:
            return False
        return not self._active_transports.isdisjoint(self._metadata_for(item).get("transports", ()))

    def _row(self, item):
        metadata = self._metadata_for(item)
        transports = ", ".join(TRANSPORT_LABELS.get(t, "T%d" % t) for t in sorted(metadata.get("transports", ())))
        count = int(metadata.get("warnings") or 0)
        warnings = metadata.get("warning_text") or (_plural(count, "warning") if count else "")
        information = "\n".join(["%s, %s" % (_plural(int(metadata.get("paths") or 0), "path"),
                                             _plural(int(metadata.get("stops") or 0), "stop point")),
                                 *str(warnings).splitlines()])
        image = self._image_index_by_iid.get(item.iid)
        if image is None:
            image = self._missing_idx if item.error else self._placeholder_idx
        return (image, item.hex_iid, transports or metadata.get("error", "") or "",
                os.path.basename(metadata.get("file_name", "") or item.file_name or ""), information)

    def _refresh(self):
        self._visible = [item for item in self._catalog if self._passes_filters(item)]
        first = self._visible[:max(self._page_size(), 12)]
        self._thumb_provider.PreloadSync([item.iid for item in first])
        self._row_by_iid = {item.iid: row for row, item in enumerate(self._visible)}
        self.list.Freeze()
        try:
            self.list.set_rows([self._row(item) for item in self._visible])
        finally:
            self.list.Thaw()
        target = self._row_by_iid.get(self._selected_iid)
        if target is not None:
            self.list.Select(target)
            self.list.EnsureVisible(target)
        self.countText.SetLabel(LEXSC4PathPickerCount % (len(self._visible), len(self._catalog)))
        self._prioritise_visible()

    def _page_size(self):
        try:
            return int(self.list.GetCountPerPage())
        except Exception:
            return 12

    def _visible_range(self, extra):
        try:
            top, count = int(self.list.GetTopItem()), int(self.list.GetCountPerPage())
        except Exception:
            top, count = 0, 12
        return max(0, top - extra), min(len(self._visible), top + max(count, 1) + extra)

    def _request_rows(self, start, end, priority):
        for row in reversed(range(max(0, start), min(len(self._visible), end))):
            item = self._visible[row]
            if item.error or item.iid in self._image_index_by_iid:
                continue
            cached = self._thumb_provider.Get(item.iid)
            if cached is None:
                self._thumb_provider.Get(item.iid, self._on_thumb_ready, priority=priority)
            else:
                self._on_thumb_ready(item.iid, cached)

    def _prioritise_visible(self):
        self._request_rows(*self._visible_range(6), priority=True)
        start, end = self._visible_range(4)
        self._thumb_provider.RestrictTo([item.iid for item in self._visible[start:end]
                                         if item.iid not in self._thumb_provider.cache])

    def _on_thumb_ready(self, iid, bitmap):
        if bitmap is None or not bitmap.IsOk():
            return
        index = self._image_index_by_iid.get(iid)
        if index is None:
            index = self._image_index_by_iid[iid] = self._image_list.Add(bitmap)
        else:
            try:
                self._image_list.Replace(index, bitmap)
            except Exception:
                pass
        row = self._row_by_iid.get(iid)
        if row is not None:
            try:
                self.list.set_row_image(row, index)
                self.list.RefreshItems(row, row)
            except RuntimeError:
                pass

    def _on_scroll(self, event):
        wx.CallAfter(self._prioritise_visible)  # after the scroll, when GetTopItem is current
        event.Skip()

    def _on_cache_hint(self, event):
        self._request_rows(event.GetCacheFrom() - 2, event.GetCacheTo() + 3, priority=False)
        event.Skip()

    def _on_filter(self, event):
        self._refresh()
        if hasattr(event, "Skip"):
            event.Skip()

    def _on_transport_filter(self, event):
        self._active_transports = {value for value, check in self.transportChecks.items() if check.GetValue()}
        self._refresh()
        event.Skip()

    def _check_all(self, event, value):
        for check in self.transportChecks.values():
            check.SetValue(value)
        self._on_transport_filter(event)

    def _on_transport_all(self, event):
        self._check_all(event, True)

    def _on_transport_none(self, event):
        self._check_all(event, False)

    def _on_select(self, event):
        index = event.GetIndex()
        if 0 <= index < len(self._visible):
            self._selected_iid = self._visible[index].iid
        event.Skip()

    def _on_activate(self, event):
        index = event.GetIndex()
        if 0 <= index < len(self._visible):
            self._selected_iid = self._result_iid = self._visible[index].iid
            self.EndModal(wx.ID_OK)
        event.Skip()

    def _on_use_hex(self, event):
        raw = self.hexText.GetValue().strip()
        if not raw:
            return
        try:
            value = int(raw, 16)
            if not 0 <= value <= 0xFFFFFFFF:
                raise ValueError
        except ValueError:
            wx.MessageBox(LEXSC4PathPickerInvalidHex, LEXSC4PathPickerTitle, wx.OK | wx.ICON_ERROR, self)
            return
        self._result_iid = value
        self.EndModal(wx.ID_OK)

    def _on_clear(self, event):
        self._result_iid = 0
        self.EndModal(wx.ID_OK)

    def _on_ok(self, event):
        self._result_iid = self._selected_iid
        event.Skip()

    def GetSelectedIID(self) -> Optional[int]:
        return self._result_iid


def pick_sc4path(parent, virtual_dat, current_iid=0, preselect_transports=(), title=None) -> Optional[int]:
    """Modal picker: the chosen IID, 0 to clear, None on cancel."""
    dialog = SC4PathPickerDialog(parent, virtual_dat, current_iid, preselect_transports, title)
    try:
        top = wx.GetTopLevelParent(parent)
        if top is None:
            dialog.CentreOnParent()
        else:
            position, outer, inner = top.GetScreenPosition(), top.GetSize(), dialog.GetSize()
            dialog.SetPosition((position.x + max(0, (outer.width - inner.width) // 2),
                                position.y + max(0, (outer.height - inner.height) // 2)))
        return dialog.GetSelectedIID() if dialog.ShowModal() == wx.ID_OK else None
    finally:
        dialog.Destroy()
