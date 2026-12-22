"""Assign buildings and flora to a submenu, by editing their exemplars or by a patch cohort."""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from itertools import islice
from typing import Optional

import wx
import wx.lib.agw.ultimatelistctrl as ULC

from . import UITheme
from .SC4MenuScanner import CATEGORY_BUILDING, CATEGORY_FLORA, menu_entries, menu_members, menu_path
from .SC4SubmenuWidgets import CheckList, ParentMenuCombo, error_box, show_modal
from .TablerIcons import dialog_button, set_button_icon
from .translation import *  # noqa: F401,F403

_SEARCH_LIMIT = 200
MODE_EXEMPLAR = "exemplar"
MODE_PATCH = "patch"


@dataclass(frozen=True)
class PatchTarget:
    kind: str  # "building" or "flora"
    exemplar: object
    name: str

    @property
    def tgi(self):
        return tuple(self.exemplar.entry.tgi)


@dataclass(frozen=True)
class SubmenuAssignmentResult:
    targets: list  # to assign
    parent_id: int
    mode: str
    create_backups: bool = False
    removals: list = field(default_factory=list)


SubmenuPatchResult = SubmenuAssignmentResult


def _search_candidates(virtual_dat, query, limit=_SEARCH_LIMIT, mode=MODE_PATCH):
    """Flora can only be assigned by patch."""
    query = query.strip().lower()
    if not query:
        return []
    kinds = [(CATEGORY_BUILDING, "building")]
    if mode == MODE_PATCH:
        kinds.append((CATEGORY_FLORA, "flora"))
    found = (PatchTarget(kind, descriptor.exemplar, descriptor.name)
             for category, kind in kinds
             for descriptor in getattr(virtual_dat.categories.get(category), "descriptors", ())
             if query in descriptor.name.lower())
    return list(islice(found, limit))


class SubmenuAssignmentDialog(wx.Dialog):
    def __init__(self, parent, virtual_dat, seed_target=None, title=None, parent_id=None, mode=MODE_PATCH):
        self.mode = mode
        if mode not in (MODE_EXEMPLAR, MODE_PATCH):
            raise ValueError("Unknown submenu assignment mode: %s" % mode)
        direct = mode == MODE_EXEMPLAR
        default_title = LEXSubmenuExemplarBatchDialogTitle if direct else LEXSubmenuPatchDialogTitle
        wx.Dialog.__init__(self, parent, -1, title or default_title,
                           style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER)
        UITheme.apply_app_icon(self)
        self.virtual_dat = virtual_dat
        self._targets = {}  # tgi -> PatchTarget
        self._checked = set()
        self._order = []  # targets as listed
        self._loaded_parent_id = None
        self._last_parent_id = object()  # differs from every ID, None included
        self._auto_loaded_tgis = set()
        self._writable_cache = {}

        help_text = wx.StaticText(self, -1, LEXSubmenuExemplarBatchHelp if direct else LEXSubmenuPatchHelp)
        help_text.Wrap(800)
        search_row = wx.BoxSizer(wx.HORIZONTAL)
        self.searchCtrl = wx.SearchCtrl(self, -1, style=wx.TE_PROCESS_ENTER)
        self.searchCtrl.SetDescriptiveText(LEXSubmenuPatchSearchHint)
        self.searchCtrl.ShowCancelButton(True)
        search_row.Add(self.searchCtrl, 1, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 6)
        self.searchButton = wx.Button(self, -1, LEXSubmenuPatchSearch)
        set_button_icon(self.searchButton, "zoom-in")
        search_row.Add(self.searchButton, 0)
        self.selectAllButton = wx.Button(self, -1, LEXSubmenuPatchSelectAll)
        search_row.Add(self.selectAllButton, 0, wx.LEFT, 6)
        self.clearAllButton = wx.Button(self, -1, LEXSubmenuPatchClearAll)
        search_row.Add(self.clearAllButton, 0, wx.LEFT, 6)

        self.list = CheckList(self, (
            (LEXSubmenuPatchColSelected, 76), (LEXSubmenuPatchColKind, 90), (LEXSubmenuPatchColName, 230),
            (LEXSubmenuAssignmentColPackage, 230), (LEXSubmenuPatchColStatus, 150)))
        self.list.SetMinSize((820, 260))

        parent_row = wx.BoxSizer(wx.HORIZONTAL)
        parent_row.Add(wx.StaticText(self, label=LEXNewSubmenuParentLabel), 0,
                       wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 6)
        self.parentCombo = ParentMenuCombo(self, virtual_dat, selected=parent_id)
        parent_row.Add(self.parentCombo, 1, wx.EXPAND)
        self.parentInfo = wx.StaticText(self, -1, "", style=wx.ST_ELLIPSIZE_END)
        self.backupCheck = None
        if direct:
            self.backupCheck = wx.CheckBox(self, -1, LEXSubmenuExemplarCreateBackups)
            self.backupCheck.SetValue(True)

        buttons = wx.StdDialogButtonSizer()
        ok_button = dialog_button(self, wx.ID_OK)
        ok_button.SetLabel(LEXSubmenuExemplarUpdateButton if direct else LEXSubmenuPatchCreateButton)
        ok_button.SetDefault()
        buttons.AddButton(ok_button)
        buttons.AddButton(dialog_button(self, wx.ID_CANCEL))
        buttons.Realize()

        root = wx.BoxSizer(wx.VERTICAL)
        root.Add(help_text, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.TOP, 8)
        root.Add(search_row, 0, wx.EXPAND | wx.ALL, 8)
        root.Add(self.list, 1, wx.EXPAND | wx.LEFT | wx.RIGHT, 8)
        root.Add(parent_row, 0, wx.EXPAND | wx.ALL, 8)
        root.Add(self.parentInfo, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 8)
        if self.backupCheck is not None:
            root.Add(self.backupCheck, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 8)
        root.Add(buttons, 0, wx.EXPAND | wx.ALL, 8)
        self.SetSizerAndFit(root)
        self.SetMinSize((860, 500))
        self.CentreOnParent()

        ok_button.Bind(wx.EVT_BUTTON, self._on_ok)
        self.searchButton.Bind(wx.EVT_BUTTON, self._on_search)
        self.searchCtrl.Bind(wx.EVT_TEXT_ENTER, self._on_search)
        self.selectAllButton.Bind(wx.EVT_BUTTON, lambda _: self._set_all_checked(True))
        self.clearAllButton.Bind(wx.EVT_BUTTON, lambda _: self._set_all_checked(False))
        self.parentCombo.Bind(wx.EVT_COMBOBOX, self._on_parent_changed)
        self.parentCombo.Bind(wx.EVT_TEXT, self._on_parent_changed)
        self.list.Bind(ULC.EVT_LIST_ITEM_CHECKED, self._on_item_checked)

        if seed_target is not None:
            self._add_target(seed_target, checked=True)
        self._on_parent_changed(None)

    def _current_member_sources(self):
        """{tgi: {"exemplar", "patch"}} of the chosen menu's current members."""
        parent_id = self.parentCombo.GetMenuId()
        sources = {}
        if parent_id is not None:
            for member in menu_members(self.virtual_dat).get(parent_id, ()):
                sources.setdefault(member.tgi, set()).add(member.via)
        return sources

    def _is_writable(self, path):
        if not path:
            return False
        if path not in self._writable_cache:
            self._writable_cache[path] = os.path.isfile(path) and os.access(path, os.W_OK)
        return self._writable_cache[path]

    def _load_existing_exemplar_members(self, parent_id):
        """Exemplar mode lists the buildings already in the menu, checked, so they can be removed."""
        if self.mode != MODE_EXEMPLAR or parent_id == self._loaded_parent_id:
            return
        for tgi in self._auto_loaded_tgis:
            self._targets.pop(tgi, None)
            self._checked.discard(tgi)
        self._auto_loaded_tgis.clear()
        self._loaded_parent_id = parent_id
        if parent_id is None:
            return
        for member in menu_members(self.virtual_dat).get(parent_id, ()):
            exemplar = getattr(getattr(member, "descriptor", None), "exemplar", None)
            if member.via != "exemplar" or member.kind != "building" or exemplar is None:
                continue
            target = PatchTarget(member.kind, exemplar, member.name)
            if target.tgi not in self._targets:
                self._add_target(target, checked=True)
                self._auto_loaded_tgis.add(target.tgi)
                if len(self._auto_loaded_tgis) >= _SEARCH_LIMIT:
                    break

    def _on_parent_changed(self, event):
        parent_id = self.parentCombo.GetMenuId()
        if parent_id != self._last_parent_id:
            self._last_parent_id = parent_id
            self._load_existing_exemplar_members(parent_id)
            if parent_id is None:
                self.parentInfo.SetLabel(LEXNewSubmenuInvalidParent)
            else:
                entries = menu_entries(self.virtual_dat)
                count = len(menu_members(self.virtual_dat).get(parent_id, ()))
                self.parentInfo.SetLabel(LEXSubmenuPatchParentInfo % (menu_path(entries, parent_id), count))
            self._refresh()
        if event is not None:
            event.Skip()

    def _add_target(self, target, checked=False):
        self._targets[target.tgi] = target
        if checked:
            self._checked.add(target.tgi)

    def _on_search(self, event):
        query = self.searchCtrl.GetValue().strip()
        found = _search_candidates(self.virtual_dat, query, mode=self.mode)
        existing = self._current_member_sources() if self.mode == MODE_EXEMPLAR else {}
        for target in found:
            if target.tgi not in self._targets:
                self._add_target(target, checked="exemplar" in existing.get(target.tgi, ()))
        self._refresh()
        if query and not found:
            self.parentInfo.SetLabel(LEXSubmenuPatchNoMatches % query)
        event.Skip()

    def _status(self, target, sources):
        if self.mode == MODE_EXEMPLAR and not self._is_writable(target.exemplar.entry.fileName):
            return LEXSubmenuStatusCannotModify
        if "exemplar" in sources:
            return LEXSubmenuStatusAssignedBoth if "patch" in sources else LEXSubmenuStatusAssignedExemplar
        return LEXSubmenuStatusAssignedPatch if "patch" in sources else ""

    def _refresh(self):
        existing = self._current_member_sources()
        self.list.Freeze()
        try:
            self.list.DeleteAllItems()
            self._order = sorted(self._targets.values(), key=lambda t: (t.kind, t.name.lower()))
            for index, target in enumerate(self._order):
                self.list.InsertItem(index, "")
                texts = (target.kind.title(), target.name,
                         os.path.basename(target.exemplar.entry.fileName or ""),
                         self._status(target, existing.get(target.tgi, set())))
                for column, text in enumerate(texts, 1):
                    self.list.SetStringItem(index, column, text)
                self.list.CheckItem(index, target.tgi in self._checked)
        finally:
            self.list.Thaw()

    def _set_all_checked(self, checked):
        if checked:
            self._checked.update(target.tgi for target in self._order)
        else:
            self._checked.clear()
        self.list.Freeze()
        try:
            for index, target in enumerate(self._order):
                self.list.CheckItem(index, target.tgi in self._checked)
        finally:
            self.list.Thaw()

    def _on_item_checked(self, event):
        index = event.GetIndex()
        if 0 <= index < len(self._order):
            tgi = self._order[index].tgi
            if self.list.IsItemChecked(index):
                self._checked.add(tgi)
            else:
                self._checked.discard(tgi)
        event.Skip()

    def _on_ok(self, event):
        parent_id = self.parentCombo.GetMenuId()
        if parent_id is None:
            error_box(self, LEXNewSubmenuInvalidParent, self.GetTitle())
            return
        existing = self._current_member_sources()
        selected = [t for t in self._targets.values() if t.tgi in self._checked]
        removals = []
        if self.mode == MODE_EXEMPLAR:
            direct = {tgi for tgi, sources in existing.items() if "exemplar" in sources}
            pending = [t for t in selected if t.tgi not in direct]
            removals = [t for t in self._targets.values() if t.tgi not in self._checked and t.tgi in direct]
            if not pending and not removals:
                wx.MessageBox(LEXSubmenuExemplarNothingToUpdate if self._targets else LEXSubmenuPatchNoTargets,
                              LEXSubmenuExemplarBatchDialogTitle, wx.OK | wx.ICON_INFORMATION, self)
                return
        else:
            pending = [t for t in selected if t.tgi not in existing]
            if not selected:
                error_box(self, LEXSubmenuPatchNoTargets, LEXSubmenuPatchDialogTitle)
                return
            if not pending:
                wx.MessageBox(LEXSubmenuPatchAllPresent, LEXSubmenuPatchDialogTitle,
                              wx.OK | wx.ICON_INFORMATION, self)
                return
        backups = bool(self.backupCheck and self.backupCheck.GetValue())
        self._result = SubmenuAssignmentResult(pending, parent_id, self.mode, backups, removals)
        self.EndModal(wx.ID_OK)

    def GetResult(self) -> Optional[SubmenuAssignmentResult]:
        return getattr(self, "_result", None)


SubmenuPatchDialog = SubmenuAssignmentDialog


def open_submenu_assignment_dialog(parent, virtual_dat, seed_target=None, title=None, parent_id=None,
                                   mode=MODE_PATCH):
    dialog = SubmenuAssignmentDialog(parent, virtual_dat, seed_target=seed_target, title=title,
                                     parent_id=parent_id, mode=mode)
    return show_modal(dialog, parent, dialog.GetResult)


def open_submenu_patch_dialog(parent, virtual_dat, seed_target=None, title=None, parent_id=None):
    return open_submenu_assignment_dialog(parent, virtual_dat, seed_target, title, parent_id, MODE_PATCH)
