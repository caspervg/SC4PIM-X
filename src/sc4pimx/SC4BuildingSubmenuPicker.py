"""Picker for Building Submenus (property 0xAA1DD399, Uint32 submenu button IDs)."""
from __future__ import annotations

import typing

import wx

from .SC4MenuScanner import invalidate_menu_cache, menu_entries, root_label
from .SC4SubmenuWidgets import PickerDialog, PickerItem, show_modal
from .TablerIcons import set_button_icon
from .translation import *  # noqa: F401,F403


def _submenu_root(entries, value):
    """The toolbar a submenu ultimately hangs off."""
    seen, top = set(), None
    while value in entries and value not in seen:
        seen.add(value)
        top = entries[value]
        if top.root_group:
            return root_label(top.root_group)
        value = top.parent_id
    if top is not None and top.parent_id:  # a game button no menu entry describes
        return LEXSubmenuTreeOrphan % ("0x%08X" % (int(top.parent_id) & 0xFFFFFFFF))
    return LEXBuildingSubmenuNoRoot


class BuildingSubmenuPickerDialog(PickerDialog):
    def __init__(self, parent: wx.Window, virtual_dat, current_submenus: typing.Iterable[int],
                 candidates: typing.Iterable[int] | None = None, title: typing.Optional[str] = None,
                 preserve_unlisted: bool = True, allow_manual: bool = True):
        super().__init__(parent, title or LEXBuildingSubmenuPickerTitle)
        self.virtual_dat = virtual_dat
        self.ok_label = LEXBuildingSubmenuApplyToExemplar
        self._load_entries(force=False)
        self.build(
            current_submenus, self.options, candidates, preserve_unlisted, allow_manual,
            [LEXBuildingSubmenuFilterAll, LEXBuildingSubmenuFilterSelected, LEXBuildingSubmenuFilterUnknown,
             LEXBuildingSubmenuFilterRCI, LEXBuildingSubmenuFilterTransit, LEXBuildingSubmenuFilterRail,
             LEXBuildingSubmenuFilterUtilities, LEXBuildingSubmenuFilterCivic, LEXBuildingSubmenuFilterParks,
             LEXBuildingSubmenuFilterLandmarks],
            ((LEXBuildingSubmenuColSelected, 76), (LEXBuildingSubmenuColHex, 120),
             (LEXBuildingSubmenuColRoot, 150), (LEXBuildingSubmenuColLabel, 360)), 640, 1,
            (LEXBuildingSubmenuHexHint, LEXBuildingSubmenuAddHex, LEXBuildingSubmenuManualHex,
             LEXBuildingSubmenuInvalidHex, LEXBuildingSubmenuCount, LEXBuildingSubmenuPickerTitle))

    def _load_entries(self, force):
        self.entries = menu_entries(self.virtual_dat, force=force)
        self.options = {value: entry.label for value, entry in self.entries.items()}

    def _add_header(self, sizer, top):
        help_text = wx.StaticText(self, -1, LEXBuildingSubmenuDirectHelp)
        help_text.Wrap(640)
        sizer.Add(help_text, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.TOP, 8)
        self.refreshButton = wx.Button(self, -1, LEXBuildingSubmenuRefresh)
        set_button_icon(self.refreshButton, "rotate-clockwise-2")
        self.refreshButton.Bind(wx.EVT_BUTTON, self._on_refresh)
        top.Add(self.refreshButton, 0, wx.EXPAND)

    def _on_refresh(self, event):
        invalidate_menu_cache(self.virtual_dat)
        self._load_entries(force=True)
        self._include(self.options)
        self._refresh()
        event.Skip()

    def _item_for(self, value):
        entry = self.entries.get(value)
        label = entry.label if entry is not None else LEXBuildingSubmenuUnknown % ("0x%08X" % value)
        root = _submenu_root(self.entries, value)
        return PickerItem(value, root, label, value in self._selected, value not in self.options,
                          ("0x%08X %s %s" % (value, root, label)).lower())

    def _in_filter(self, mode, item):
        root = item.group.lower()
        if mode == 3:
            return root == "rci"
        if mode == 4:
            return "transit" in root or root == "rail"
        if mode == 6:
            return "utility" in root
        if mode == 7:
            return root.startswith("civic")
        exact = {5: "rail", 8: "parks", 9: "landmarks"}.get(mode)
        return exact is None or root == exact

    def GetBuildingSubmenus(self) -> list[int]:
        return sorted(self._preserved | self._selected)


def pick_building_submenus(parent: wx.Window, virtual_dat, current_submenus: typing.Iterable[int],
                           candidates: typing.Iterable[int] | None = None, title: typing.Optional[str] = None,
                           preserve_unlisted: bool = True, allow_manual: bool = True) -> list[int] | None:
    dialog = BuildingSubmenuPickerDialog(parent, virtual_dat, current_submenus, candidates=candidates,
                                         title=title, preserve_unlisted=preserve_unlisted,
                                         allow_manual=allow_manual)
    return show_modal(dialog, parent, dialog.GetBuildingSubmenus)
