"""Building-exemplar Transit Switch Point (TSEC) editor; the row data lives in TransitData."""
from __future__ import annotations

from typing import Callable, Iterable, Optional

import wx
import wx.lib.mixins.listctrl as listmix

from .TablerIcons import dialog_button, icon_button, set_button_icon
from .TransitData import (
    EDGE_BIT_EAST, EDGE_BIT_NORTH, EDGE_BIT_SOUTH, EDGE_BIT_WEST, PROP_TRANSIT_SWITCH_ENTRY_COST,
    PROP_TRANSIT_SWITCH_POINT, PROP_TRANSIT_SWITCH_TRAFFIC_CAPACITY, SWITCH_ART_LIST, SWITCH_TRAVEL_TYPES,
    SwitchRow, art_label, decode_switch_array, default_switch_row, edge_label, encode_switch_array,
    format_switch_bytes, parse_switch_bytes_text, row_hex, travel_label)
from .translation import *

_EDGES = ((EDGE_BIT_NORTH, LEXTransitSwitchEdgeNorth), (EDGE_BIT_EAST, LEXTransitSwitchEdgeEast),
          (EDGE_BIT_SOUTH, LEXTransitSwitchEdgeSouth), (EDGE_BIT_WEST, LEXTransitSwitchEdgeWest))
_ERROR_COLOUR = (160, 0, 0)


class AutoWidthListCtrl(wx.ListCtrl, listmix.ListCtrlAutoWidthMixin):
    def __init__(self, parent: wx.Window, **kwargs):
        wx.ListCtrl.__init__(self, parent, -1, style=wx.LC_REPORT | wx.LC_SINGLE_SEL, **kwargs)
        listmix.ListCtrlAutoWidthMixin.__init__(self)


def switch_list(parent, height):
    ctrl = AutoWidthListCtrl(parent)
    for column, (label, width) in enumerate((
            (LEXTransitSwitchColHex, 110), (LEXTransitSwitchColArt, 150), (LEXTransitSwitchColEdges, 150),
            (LEXTransitSwitchColFrom, 110), (LEXTransitSwitchColTo, 110))):
        ctrl.InsertColumn(column, label, width=width)
    ctrl.SetMinSize((680, height))
    return ctrl


def fill_switch_list(ctrl, rows, flag_expert=False):
    ctrl.DeleteAllItems()
    for index, row in enumerate(rows):
        art = art_label(row.art)
        if flag_expert and row.expert:
            art = "%s %s" % (art, LEXTransitSwitchExpertFlag)
        ctrl.InsertItem(index, row_hex(row))
        for column, text in enumerate((art, edge_label(row.edges), travel_label(row.frm), travel_label(row.to)), 1):
            ctrl.SetItem(index, column, text)
        if row.expert:
            ctrl.SetItemTextColour(index, wx.Colour(140, 80, 0))


class TSECRowDialog(wx.Dialog):
    """Edits one switch row; OK needs at least one edge."""

    def __init__(self, parent: wx.Window, row: Optional[SwitchRow] = None):
        wx.Dialog.__init__(self, parent, -1, LEXTransitSwitchRowTitle, style=wx.DEFAULT_DIALOG_STYLE)
        seed = default_switch_row() if row is None else row
        sides = wx.LEFT | wx.RIGHT

        def choice(table, value):
            ctrl = wx.Choice(self, -1, choices=[label for _, label in table])
            ctrl.SetSelection(next((i for i, (known, _) in enumerate(table) if known == value), 0))
            ctrl.Bind(wx.EVT_CHOICE, self._on_changed)
            return ctrl

        def check(bit, label):
            ctrl = wx.CheckBox(self, -1, label)
            ctrl.SetValue(bool(seed.edges & bit))
            ctrl.Bind(wx.EVT_CHECKBOX, self._on_changed)
            return ctrl

        self.artChoice = choice(SWITCH_ART_LIST, seed.art)
        self.fromChoice = choice(SWITCH_TRAVEL_TYPES, seed.frm)
        self.toChoice = choice(SWITCH_TRAVEL_TYPES, seed.to)
        self.cbNorth, self.cbEast, self.cbSouth, self.cbWest = [check(bit, label) for bit, label in _EDGES]
        self.previewText = wx.TextCtrl(self, -1, "", style=wx.TE_READONLY | wx.TE_CENTER)
        self.previewText.SetMinSize((180, -1))

        sizer = wx.BoxSizer(wx.VERTICAL)
        grid = wx.FlexGridSizer(0, 2, 4, 8)
        grid.AddGrowableCol(1, 1)
        for label, ctrl in ((LEXTransitSwitchArt, self.artChoice), (LEXTransitSwitchTravelFrom, self.fromChoice),
                            (LEXTransitSwitchTravelTo, self.toChoice)):
            grid.Add(wx.StaticText(self, -1, label), 0, wx.ALIGN_CENTER_VERTICAL)
            grid.Add(ctrl, 1, wx.EXPAND)
        sizer.Add(grid, 0, wx.EXPAND | wx.ALL, 8)

        sizer.Add(wx.StaticText(self, -1, LEXTransitSwitchEdgeMask), 0, sides | wx.TOP, 8)
        cross = wx.GridSizer(3, 3, 2, 2)
        for cell in (None, self.cbNorth, None, self.cbWest, None, self.cbEast, None, self.cbSouth, None):
            if cell is None:
                cross.Add((0, 0))
            else:
                cross.Add(cell, 0, wx.ALIGN_CENTER)
        sizer.Add(cross, 0, wx.ALIGN_CENTER | wx.ALL, 8)

        preview = wx.BoxSizer(wx.HORIZONTAL)
        preview.Add(wx.StaticText(self, -1, LEXTransitSwitchPreviewLabel), 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 6)
        preview.Add(self.previewText, 1, wx.EXPAND)
        sizer.Add(preview, 0, wx.EXPAND | wx.ALL, 8)

        self.errorText = wx.StaticText(self, -1, "")
        self.errorText.SetForegroundColour(wx.Colour(*_ERROR_COLOUR))
        sizer.Add(self.errorText, 0, wx.EXPAND | sides, 8)

        buttons = wx.StdDialogButtonSizer()
        self.okButton = dialog_button(self, wx.ID_OK)
        self.okButton.SetDefault()
        buttons.AddButton(self.okButton)
        buttons.AddButton(dialog_button(self, wx.ID_CANCEL))
        buttons.Realize()
        sizer.Add(buttons, 0, wx.EXPAND | wx.ALL, 8)
        self.SetSizerAndFit(sizer)
        self.okButton.Bind(wx.EVT_BUTTON, self._on_ok)
        self._refresh_preview()

    def _current_row(self) -> SwitchRow:
        art, frm, to = (table[max(0, ctrl.GetSelection())][0] for table, ctrl in (
            (SWITCH_ART_LIST, self.artChoice), (SWITCH_TRAVEL_TYPES, self.fromChoice),
            (SWITCH_TRAVEL_TYPES, self.toChoice)))
        checks = (self.cbNorth, self.cbEast, self.cbSouth, self.cbWest)
        return SwitchRow(art, sum(bit for (bit, _), box in zip(_EDGES, checks) if box.GetValue()), frm, to)

    def _refresh_preview(self) -> None:
        row = self._current_row()
        self.previewText.SetValue(row_hex(row))
        self.okButton.Enable(row.edges != 0)
        self.errorText.SetLabel("" if row.edges else LEXTransitSwitchNoEdgesError)

    def _on_changed(self, event: wx.Event) -> None:
        self._refresh_preview()
        event.Skip()

    def _on_ok(self, event: wx.Event) -> None:
        row = self._current_row()
        if not row.edges:
            self.errorText.SetLabel(LEXTransitSwitchNoEdgesError)
            return
        self.result = row
        event.Skip()

    def GetRow(self) -> SwitchRow:
        return getattr(self, "result", None) or self._current_row()


class TSECTablePanel(wx.Panel):
    """Switch rows with cost and capacity; set_state loads raw property values, the caller saves get_state."""

    def __init__(self, parent: wx.Window, on_apply_preset: Optional[Callable[[], None]] = None):
        wx.Panel.__init__(self, parent, -1)
        self._on_apply_preset = on_apply_preset
        self._rows: list[SwitchRow] = []
        self.list = switch_list(self, 220)

        def button(icon, label, handler):
            ctrl = icon_button(self, icon, label)
            ctrl.Bind(wx.EVT_BUTTON, handler)
            return ctrl

        self.addBtn = button("plus", LEXTransitSwitchAdd, self._on_add)
        self.editBtn = button("pencil", LEXTransitSwitchEdit, self._on_edit)
        self.dupBtn = button("copy", LEXTransitSwitchDuplicate, self._on_duplicate)
        self.delBtn = button("trash", LEXTransitSwitchDelete, self._on_delete)
        self.presetBtn = wx.Button(self, -1, LEXTransitSwitchApplyPreset)
        set_button_icon(self.presetBtn, "wand")

        self.costText = wx.TextCtrl(self, -1, "", style=wx.TE_PROCESS_ENTER)
        self.capacityText = wx.TextCtrl(self, -1, "", style=wx.TE_PROCESS_ENTER)
        self.rawCheck = wx.CheckBox(self, -1, LEXTransitSwitchRawHexEnable)
        self.rawText = wx.TextCtrl(self, -1, "", style=wx.TE_MULTILINE)
        self.rawText.SetMinSize((680, 70))
        self.rawErrorText = wx.StaticText(self, -1, "")
        self.rawErrorText.SetForegroundColour(wx.Colour(*_ERROR_COLOUR))

        sides = wx.LEFT | wx.RIGHT
        sizer = wx.BoxSizer(wx.VERTICAL)
        sizer.Add(self.list, 1, wx.EXPAND | wx.ALL, 6)
        buttons = wx.BoxSizer(wx.HORIZONTAL)
        for ctrl in (self.addBtn, self.editBtn, self.dupBtn, self.delBtn):
            buttons.Add(ctrl, 0, wx.RIGHT, 4)
        buttons.AddStretchSpacer(1)
        buttons.Add(self.presetBtn, 0)
        sizer.Add(buttons, 0, wx.EXPAND | sides | wx.BOTTOM, 6)
        for ctrl in (self.rawCheck, self.rawText, self.rawErrorText):
            sizer.Add(ctrl, 0, wx.EXPAND | sides | wx.TOP, 6)
        grid = wx.FlexGridSizer(0, 2, 4, 8)
        grid.AddGrowableCol(1, 1)
        for label, ctrl in ((LEXTransitSwitchCost, self.costText), (LEXTransitSwitchCapacity, self.capacityText)):
            grid.Add(wx.StaticText(self, -1, label), 0, wx.ALIGN_CENTER_VERTICAL)
            grid.Add(ctrl, 1, wx.EXPAND)
        sizer.Add(grid, 0, wx.EXPAND | wx.ALL, 6)
        self.SetSizerAndFit(sizer)

        self.presetBtn.Bind(wx.EVT_BUTTON, self._on_preset)
        self.rawCheck.Bind(wx.EVT_CHECKBOX, self._on_raw_toggle)
        self.rawText.Bind(wx.EVT_TEXT, self._on_raw_text)
        self.list.Bind(wx.EVT_LIST_ITEM_ACTIVATED, self._on_edit)
        self.list.Bind(wx.EVT_LIST_ITEM_SELECTED, self._on_selection_changed)
        self.list.Bind(wx.EVT_LIST_ITEM_DESELECTED, self._on_selection_changed)
        self._sync_raw_text()
        self._refresh_raw_controls()
        self._refresh_buttons()

    def set_state(self, switch_bytes: Iterable[int], cost: Optional[float], capacity: Optional[float]) -> None:
        self._rows = decode_switch_array(switch_bytes)
        self.costText.SetValue("" if cost is None else "%.7g" % float(cost))
        self.capacityText.SetValue("" if capacity is None else "%.7g" % float(capacity))
        self._fill_list()
        self._sync_raw_text()
        self._refresh_raw_controls()
        self._refresh_buttons()

    def get_state(self) -> tuple[list[SwitchRow], Optional[float], Optional[float]]:
        if not self.validate():
            raise ValueError(self.rawErrorText.GetLabel())

        def number(ctrl):
            try:
                return float(ctrl.GetValue().strip())
            except ValueError:
                return None

        return list(self._rows), number(self.costText), number(self.capacityText)

    def get_switch_bytes(self) -> list[int]:
        if self.rawCheck.GetValue():
            self._apply_raw_text()
        return encode_switch_array(self._rows)

    def validate(self) -> bool:
        return self._apply_raw_text(show_message=True) if self.rawCheck.GetValue() else True

    def _fill_list(self) -> None:
        fill_switch_list(self.list, self._rows, flag_expert=True)

    def _refresh_buttons(self) -> None:
        index = self.list.GetFirstSelected()
        free = not self.rawCheck.GetValue()
        self.addBtn.Enable(free)
        self.editBtn.Enable(free and index >= 0 and not self._rows[index].expert)
        self.dupBtn.Enable(free and index >= 0)
        self.delBtn.Enable(free and index >= 0)
        self.presetBtn.Enable(self._on_apply_preset is not None)
        self.list.Enable(free)

    def _sync_raw_text(self) -> None:
        self.rawText.ChangeValue(format_switch_bytes(encode_switch_array(self._rows)))
        self.rawErrorText.SetLabel("")

    def _refresh_raw_controls(self) -> None:
        raw = self.rawCheck.GetValue()
        self.rawText.Enable(raw)
        self.rawErrorText.Show(raw and bool(self.rawErrorText.GetLabel()))
        self.Layout()

    def _show_raw_error(self, message):
        self.rawErrorText.SetLabel(message)
        self.rawErrorText.Show(bool(message))
        self.Layout()

    def _apply_raw_text(self, show_message: bool = False) -> bool:
        try:
            parsed = parse_switch_bytes_text(self.rawText.GetValue())
        except ValueError as exc:
            self._show_raw_error(str(exc))
            if show_message:
                wx.MessageBox(str(exc), LEXTransitSwitchRawHexInvalidTitle, wx.OK | wx.ICON_ERROR, self)
            return False
        self._rows = decode_switch_array(parsed)
        self._fill_list()
        self._refresh_buttons()
        self._show_raw_error("")
        return True

    def _on_selection_changed(self, event: wx.Event) -> None:
        self._refresh_buttons()
        event.Skip()

    def _on_raw_toggle(self, event: wx.Event) -> None:
        if not self.rawCheck.GetValue() and not self._apply_raw_text(show_message=True):
            self.rawCheck.SetValue(True)
        else:
            self._sync_raw_text()
        self._refresh_raw_controls()
        self._refresh_buttons()
        event.Skip()

    def _on_raw_text(self, event: wx.Event) -> None:
        if self.rawCheck.GetValue():
            self._show_raw_error("")
        event.Skip()

    def _changed(self, index) -> None:
        self._fill_list()
        self._sync_raw_text()
        if 0 <= index < self.list.GetItemCount():
            self.list.Select(index)
            self.list.Focus(index)
        self._refresh_buttons()

    def _edit_row(self, index, row=None):
        """Run the row dialog, appending the result when index is None."""
        dialog = TSECRowDialog(self, row)
        try:
            if dialog.ShowModal() == wx.ID_OK:
                if index is None:
                    index = len(self._rows)
                    self._rows.append(dialog.GetRow())
                else:
                    self._rows[index] = dialog.GetRow()
                self._changed(index)
        finally:
            dialog.Destroy()

    def _on_add(self, _event: wx.Event) -> None:
        self._edit_row(None)

    def _on_edit(self, _event: wx.Event) -> None:
        index = self.list.GetFirstSelected()
        if index < 0:
            return
        if self._rows[index].expert:
            wx.MessageBox(LEXTransitSwitchExpertWarning, LEXTransitSwitchExpertFlag, wx.OK | wx.ICON_INFORMATION, self)
            return
        self._edit_row(index, self._rows[index])

    def _on_duplicate(self, _event: wx.Event) -> None:
        index = self.list.GetFirstSelected()
        if index >= 0:
            self._rows.insert(index + 1, SwitchRow(**vars(self._rows[index])))
            self._changed(index + 1)

    def _on_delete(self, _event: wx.Event) -> None:
        index = self.list.GetFirstSelected()
        if index >= 0:
            del self._rows[index]
            self._changed(min(index, len(self._rows) - 1))

    def _on_preset(self, _event: wx.Event) -> None:
        if self._on_apply_preset is not None:
            self._on_apply_preset()
