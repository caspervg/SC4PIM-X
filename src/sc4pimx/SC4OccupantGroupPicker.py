"""Picker for OccupantGroups (property 0xAA1DD396, Uint32 IDs labelled by new_properties.xml)."""
from __future__ import annotations

from typing import Iterable, Optional

import wx

from .SC4SubmenuWidgets import PickerDialog, PickerItem, error_box, monospace_font, parse_hex_id, show_modal
from .translation import *  # noqa: F401,F403

PROP_OCCUPANT_GROUPS = 0xAA1DD396


class OccupantGroupPickerDialog(PickerDialog):
    def __init__(self, parent: wx.Window, virtual_dat, current_ogs: Iterable[int],
                 candidates: Optional[Iterable[int]] = None, title: Optional[str] = None,
                 preserve_unlisted: bool = True, force_include: Iterable[int] = (), allow_manual: bool = True):
        super().__init__(parent, title or LEXOccupantGroupPickerTitle)
        self.virtual_dat = virtual_dat
        self.options = getattr(virtual_dat.properties[PROP_OCCUPANT_GROUPS], "Options", {})
        self.force_include = set(map(int, force_include))
        self.build(
            current_ogs, self.options, candidates, preserve_unlisted, allow_manual,
            [LEXOccupantGroupFilterAll, LEXOccupantGroupFilterSelected, LEXOccupantGroupFilterUnknown,
             LEXOccupantGroupFilterCAM, LEXOccupantGroupFilterBTE, LEXOccupantGroupFilterBuilding,
             LEXOccupantGroupFilterTransit, LEXOccupantGroupFilterStage, LEXOccupantGroupFilterReward],
            ((LEXOccupantGroupColSelected, 76), (LEXOccupantGroupColHex, 120), (LEXOccupantGroupColGroup, 130),
             (LEXOccupantGroupColLabel, 360)), 620, 0,
            (LEXOccupantGroupHexHint, LEXOccupantGroupAddHex, LEXOccupantGroupManualHex,
             LEXOccupantGroupInvalidHex, LEXOccupantGroupCount, LEXOccupantGroupPickerTitle))

    def _add_manual(self, sizer):
        self.rawText = wx.TextCtrl(self, -1, "", style=wx.TE_MULTILINE)
        self.rawText.SetFont(monospace_font(self.GetFont()))
        self.rawText.SetMinSize((-1, 48))
        sizer.Add(wx.StaticText(self, -1, LEXOccupantGroupRawLabel), 0, wx.LEFT | wx.RIGHT, 8)
        sizer.Add(self.rawText, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 8)
        self.rawText.Bind(wx.EVT_KILL_FOCUS, self._on_raw_focus)
        self.okButton.Bind(wx.EVT_BUTTON, self._on_ok)

    def _item_for(self, value):
        label = self.options.get(value, LEXOccupantGroupUnknown % ("0x%08X" % value))
        prefix = label.split(":", 1)[0].strip() if ":" in label else ""
        return PickerItem(value, prefix or LEXOccupantGroupNoPrefix, label, value in self._selected,
                          value not in self.options, ("0x%08X %s" % (value, label)).lower())

    def _in_filter(self, mode, item):
        if mode == 5:
            return item.group.lower() == "building"
        word = {3: "cam", 4: "bte", 6: "transit", 7: "stage", 8: "reward"}.get(mode, "")
        return word in item.label.lower()

    def _refresh(self):
        super()._refresh()
        if self.allow_manual:
            self.rawText.ChangeValue(",".join("0x%08X" % v for v in sorted(self._selected | self._preserved)))

    def _apply_raw(self):
        """Take the selection from the comma-separated text; False, changing nothing, if malformed."""
        text = self.rawText.GetValue().strip()
        values = [parse_hex_id(token.strip()) for token in text.split(",")] if text else []
        if None in values:
            return False
        self._include(values)
        self._selected = (set(values) | self.force_include) - self._preserved
        return True

    def _on_raw_focus(self, event):
        event.Skip()
        if self._apply_raw():
            self._refresh()

    def _on_ok(self, event):
        if self._apply_raw():
            self.EndModal(wx.ID_OK)
        else:
            error_box(self, LEXOccupantGroupInvalidHex, LEXOccupantGroupPickerTitle)

    def GetOccupantGroups(self) -> list[int]:
        return sorted(self._preserved | self._selected | self.force_include)


def pick_occupant_groups(parent: wx.Window, virtual_dat, current_ogs: Iterable[int],
                         candidates: Optional[Iterable[int]] = None, title: Optional[str] = None,
                         preserve_unlisted: bool = True, force_include: Iterable[int] = (),
                         allow_manual: bool = True) -> Optional[list[int]]:
    dialog = OccupantGroupPickerDialog(parent, virtual_dat, current_ogs, candidates=candidates, title=title,
                                       preserve_unlisted=preserve_unlisted, force_include=force_include,
                                       allow_manual=allow_manual)
    return show_modal(dialog, parent, dialog.GetOccupantGroups)
