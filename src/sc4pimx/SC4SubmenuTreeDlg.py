"""Modeless view of the whole submenu hierarchy, with the actions that belong to a place in it."""
from __future__ import annotations

import io
import typing
from functools import wraps

import wx
from PIL import Image

from . import UITheme
from .SC4IconMakerDlg import _pil_to_bitmap
from .SC4MenuScanner import (
    KIND_MENU,
    KIND_ORPHAN,
    KIND_ROOT,
    SOURCE_BUILTIN,
    VIA_PATCH,
    build_menu_tree,
    invalidate_menu_cache,
    menu_entries,
    menu_icon_png,
    menu_members,
    menu_path,
)
from .SC4SubmenuWidgets import centre_on_top_level, monospace_font
from .TablerIcons import icon_bitmap, icon_button, set_button_icon
from .translation import *  # noqa: F401,F403

_ICON = 16
_TREE_EVENTS = (wx.EVT_TREE_SEL_CHANGED, wx.EVT_TREE_ITEM_ACTIVATED, wx.EVT_TREE_ITEM_RIGHT_CLICK)


class SubmenuTreeActions:
    """What the host frame lets the tree do; an action left None is disabled."""

    def __init__(
        self,
        new_submenu: typing.Optional[typing.Callable[[typing.Optional[int]], None]] = None,
        edit_exemplars: typing.Optional[typing.Callable[[typing.Optional[int]], None]] = None,
        create_patch: typing.Optional[typing.Callable[[typing.Optional[int]], None]] = None,
        open_descriptor: typing.Optional[typing.Callable[[object], None]] = None,
        open_menu: typing.Optional[typing.Callable[[tuple], None]] = None,
        change_icon: typing.Optional[typing.Callable[[object], bool]] = None,
        remove_member: typing.Optional[typing.Callable[[int, object], bool]] = None,
    ):
        self.new_submenu = new_submenu
        self.edit_exemplars = edit_exemplars
        self.create_patch = create_patch
        self.open_descriptor = open_descriptor
        self.open_menu = open_menu
        self.change_icon = change_icon
        self.remove_member = remove_member


def _action(method):
    """Event handler that rescans when the method returns true."""
    @wraps(method)
    def handler(self, event):
        if method(self):
            self.Reload(force=True)
        if hasattr(event, "Skip"):
            event.Skip()
    return handler


def _assignment(member):
    return LEXSubmenuStatusAssignedPatch if member.via == VIA_PATCH else LEXSubmenuStatusAssignedExemplar


class SubmenuTreeDialog(wx.Dialog):
    def __init__(self, parent, virtual_dat, actions: typing.Optional[SubmenuTreeActions] = None, title=None):
        wx.Dialog.__init__(self, parent, -1, title or LEXSubmenuTreeTitle,
                           style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER)
        self.virtual_dat = virtual_dat
        UITheme.apply_app_icon(self)
        self.actions = actions or SubmenuTreeActions()
        self._entries = {}
        self._members = {}
        # Deleting items fires selection events, also on a tree whose C++ side is going away.
        self._closing = False
        self._rebuilding = False

        top = wx.BoxSizer(wx.HORIZONTAL)
        self.search = wx.SearchCtrl(self, -1, style=wx.TE_PROCESS_ENTER)
        self.search.SetDescriptiveText(LEXSubmenuTreeSearchHint)
        self.search.ShowCancelButton(True)
        top.Add(self.search, 1, wx.EXPAND | wx.RIGHT, 6)
        self.showItems = wx.CheckBox(self, -1, LEXSubmenuTreeShowItems)
        self.showItems.SetValue(True)
        top.Add(self.showItems, 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 6)
        self.bExpand = icon_button(self, "fold-down", LEXSubmenuTreeExpandAll)
        top.Add(self.bExpand, 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 2)
        self.bCollapse = icon_button(self, "fold-up", LEXSubmenuTreeCollapseAll)
        top.Add(self.bCollapse, 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 6)
        self.refreshButton = wx.Button(self, -1, LEXSubmenuTreeRefresh)
        set_button_icon(self.refreshButton, "rotate-clockwise-2")
        top.Add(self.refreshButton, 0, wx.ALIGN_CENTER_VERTICAL)

        self.tree = wx.TreeCtrl(
            self, -1, style=wx.TR_HAS_BUTTONS | wx.TR_HIDE_ROOT | wx.TR_LINES_AT_ROOT | wx.TR_ROW_LINES)
        self.tree.SetMinSize((520, 380))
        self.details = wx.StaticText(self, -1, LEXSubmenuTreeDetailNone, style=wx.ST_ELLIPSIZE_END)
        self.details.SetFont(monospace_font(self.details.GetFont()))
        self.countText = wx.StaticText(self, -1, "")

        actions_row = wx.WrapSizer(wx.HORIZONTAL, wx.REMOVE_LEADING_SPACES)
        self._action_buttons = []
        for name, label, icon, handler in (
            ("newButton", LEXSubmenuTreeNewChild, "plus", self._on_new_submenu),
            ("exemplarButton", LEXSubmenuPostCreateExemplar, "pencil", self._on_edit_exemplars),
            ("patchButton", LEXSubmenuPostCreatePatch, "list", self._on_create_patch),
            ("iconButton", LEXSubmenuIconMenuItem, "photo", self._on_change_icon),
            ("openButton", LEXSubmenuTreeOpenItem, "folder-open", self._on_open_item),
            ("removeButton", LEXSubmenuTreeRemoveItem, "trash", self._on_remove_member),
            ("copyButton", LEXSubmenuTreeCopyId, "copy", self._on_copy_id),
        ):
            button = wx.Button(self, -1, label)
            set_button_icon(button, icon)
            button.Bind(wx.EVT_BUTTON, handler)
            setattr(self, name, button)
            self._action_buttons.append((button, label, handler))
            actions_row.Add(button, 0, wx.RIGHT | wx.BOTTOM, 6)
        footer = wx.BoxSizer(wx.HORIZONTAL)
        footer.AddStretchSpacer(1)
        close = wx.Button(self, wx.ID_CLOSE, LEXSubmenuTreeClose)
        footer.Add(close, 0)

        sizer = wx.BoxSizer(wx.VERTICAL)
        sizer.Add(top, 0, wx.EXPAND | wx.ALL, 8)
        sizer.Add(self.tree, 1, wx.EXPAND | wx.LEFT | wx.RIGHT, 8)
        sizer.Add(self.countText, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.TOP, 8)
        sizer.Add(self.details, 0, wx.EXPAND | wx.ALL, 8)
        sizer.Add(actions_row, 0, wx.EXPAND | wx.LEFT | wx.RIGHT, 8)
        sizer.Add(footer, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 8)
        self.SetSizerAndFit(sizer)
        self.SetMinSize((680, 560))

        self.search.Bind(wx.EVT_TEXT, self._on_filter)
        self.search.Bind(wx.EVT_SEARCHCTRL_CANCEL_BTN, self._on_search_cancel)
        self.showItems.Bind(wx.EVT_CHECKBOX, self._on_filter)
        self.bExpand.Bind(wx.EVT_BUTTON, lambda _: self.tree.ExpandAll())
        self.bCollapse.Bind(wx.EVT_BUTTON, self._on_collapse_all)
        self.refreshButton.Bind(wx.EVT_BUTTON, self._on_refresh)
        for event_type, handler in zip(_TREE_EVENTS, (self._on_selection, self._on_activated, self._on_right_click)):
            self.tree.Bind(event_type, handler)
        close.Bind(wx.EVT_BUTTON, lambda _: self.Close())
        self.Bind(wx.EVT_CLOSE, self._on_close)
        self.Bind(wx.EVT_WINDOW_DESTROY, self._on_destroy)
        self.Reload()

    def _on_close(self, event):
        self._deactivate_tree_events()
        event.Skip()

    def _on_destroy(self, event):
        if event.GetEventObject() is self:
            self._deactivate_tree_events()
        event.Skip()

    def _deactivate_tree_events(self):
        if self._closing:
            return
        self._closing = True
        tree = getattr(self, "tree", None)
        if tree is None:
            return
        try:
            for event_type in _TREE_EVENTS:
                tree.Unbind(event_type)
        except RuntimeError:
            pass

    def Reload(self, force: bool = False) -> None:
        """Rebuild model and tree; force rescans the plugins."""
        busy = wx.BusyCursor()
        try:
            if force:
                invalidate_menu_cache(self.virtual_dat)
            self._entries = menu_entries(self.virtual_dat, force=force)
            self._members = menu_members(self.virtual_dat, force=force)
            self._load_icons()
        finally:
            del busy
        self._rebuild()

    def _load_icons(self):
        images = wx.ImageList(_ICON, _ICON)
        self._icon_root, self._icon_menu, self._icon_building, self._icon_flora = (
            images.Add(icon_bitmap(name, _ICON))
            for name in ("folder-open", "list", "building-community", "trees"))
        self._menu_icons = {}
        for value, entry in self._entries.items():
            png = menu_icon_png(self.virtual_dat, entry) if entry.tgi else None
            if not png:
                continue
            try:
                with Image.open(io.BytesIO(png)) as source:
                    # The first of the four 44 px button states.
                    cell = source.convert("RGB").crop((0, 0, min(44, source.width), min(44, source.height)))
                    thumb = cell.resize((_ICON, _ICON), Image.LANCZOS)
            except Exception:
                continue
            self._menu_icons[value] = images.Add(_pil_to_bitmap(thumb))
        self.tree.AssignImageList(images)

    def _matches(self, text: str) -> bool:
        needle = self.search.GetValue().strip().lower()
        return not needle or needle.replace("0x", "") in text.lower().replace("0x", "")

    def _menu_label(self, entry) -> str:
        count = len(self._members.get(entry.value, ()))
        label = "%s  %s" % (entry.hex, entry.label)
        return label + "  (%d)" % count if count else label

    def _member_label(self, member) -> str:
        kind = LEXSubmenuTreeKindFlora if member.kind == "flora" else LEXSubmenuTreeKindBuilding
        return "%s  [%s, %s]" % (member.name, kind, _assignment(member))

    def _children(self, item):
        child, cookie = self.tree.GetFirstChild(item)
        while child.IsOk():
            yield child
            child, cookie = self.tree.GetNextChild(item, cookie)

    def _rebuild(self) -> None:
        show_items = self.showItems.GetValue()
        searching = bool(self.search.GetValue().strip())
        roots = build_menu_tree(self._entries, ungrouped_label=LEXSubmenuTreeUngrouped,
                                orphan_label=LEXSubmenuTreeOrphan)
        self._rebuilding = True
        self.tree.Freeze()
        try:
            self.tree.DeleteAllItems()
            root_id = self.tree.AddRoot("")
            self._menu_count = self._item_count = 0
            for node in roots:
                self._add_node(root_id, node, show_items)
            if not self.tree.GetChildrenCount(root_id, False):
                self.tree.AppendItem(root_id, LEXSubmenuTreeEmpty)
            if searching:
                self.tree.ExpandAll()
            else:
                for child in self._children(root_id):
                    self.tree.Expand(child)
        finally:
            try:
                self.tree.Thaw()
            finally:
                self._rebuilding = False
        if self._closing:
            return
        self.countText.SetLabel(LEXSubmenuTreeCount % (self._menu_count, self._item_count))
        self._update_details(None)

    def _add_node(self, parent_id, node, show_items):
        """Insert the subtree unless the filter excludes all of it; true when inserted."""
        menu = node.kind == KIND_MENU
        if menu:
            entry = node.entry
            label = self._menu_label(entry)
            self_match = self._matches("%s %s" % (entry.hex, entry.label))
            image = self._menu_icons.get(entry.value, self._icon_menu)
        else:
            label = node.label
            self_match = self._matches(node.label)
            image = self._icon_root
        members = []
        if show_items and menu:
            members = [m for m in self._members.get(node.entry.value, ()) if self_match or self._matches(m.name)]
        item = self.tree.AppendItem(parent_id, label, image)
        self.tree.SetItemData(item, (node.kind, node.entry))
        if menu:
            self._menu_count += 1
        elif node.kind in (KIND_ROOT, KIND_ORPHAN):
            self.tree.SetItemBold(item, True)
        kept = sum([self._add_node(item, child, show_items) for child in node.children])
        for member in members:
            image = self._icon_flora if member.kind == "flora" else self._icon_building
            self.tree.SetItemData(self.tree.AppendItem(item, self._member_label(member), image), ("member", member))
            self._item_count += 1
        if kept or members or self_match:
            return True
        self.tree.Delete(item)
        if menu:
            self._menu_count -= 1
        return False

    def _selected_data(self):
        """(kind, payload) of the selection, or (None, None)."""
        if self._closing or self._rebuilding:
            return None, None
        # The C++ control can be gone without this dialog having closed (owner torn down).
        try:
            item = self.tree.GetSelection()
            data = self.tree.GetItemData(item) if item.IsOk() else None
        except RuntimeError:
            return None, None
        return data or (None, None)

    def _selected_menu_id(self) -> typing.Optional[int]:
        """The selected menu, or the menu of the selected item."""
        if self._closing or self._rebuilding:
            return None
        try:
            item = self.tree.GetSelection()
            while item.IsOk():
                data = self.tree.GetItemData(item)
                if data and data[0] == KIND_MENU:
                    return data[1].value
                item = self.tree.GetItemParent(item)
        except RuntimeError:
            pass
        return None

    def _on_selection(self, event):
        if not (self._closing or self._rebuilding):
            kind, payload = self._selected_data()
            self._update_details((kind, payload) if kind else None)
        event.Skip()

    def _update_details(self, selection) -> None:
        kind, payload = selection or (None, None)
        if kind == KIND_MENU:
            source = (LEXSubmenuTreeSourceBuiltin if payload.source == SOURCE_BUILTIN
                      else payload.file_name or LEXSubmenuTreeSourceScanned)
            text = LEXSubmenuTreeDetailMenu % (
                menu_path(self._entries, payload.value), payload.hex,
                "0x%08X" % payload.parent_id if payload.parent_id else "-",
                payload.item_order, len(self._members.get(payload.value, ())), source)
        elif kind == "member":
            text = LEXSubmenuTreeDetailItem % (payload.name, "0x%08X, 0x%08X, 0x%08X" % payload.tgi,
                                               _assignment(payload))
        else:
            text = payload.label if payload is not None else LEXSubmenuTreeDetailNone
        self.details.SetLabel(text)
        has_menu_id = self._selected_menu_id() is not None
        self.newButton.Enable(self.actions.new_submenu is not None)
        self.exemplarButton.Enable(self.actions.edit_exemplars is not None and has_menu_id)
        self.patchButton.Enable(self.actions.create_patch is not None and has_menu_id)
        self.iconButton.Enable(self._icon_editable() is not None)
        self.openButton.Enable(self._openable() is not None)
        self.removeButton.Enable(self._removable_member() is not None)
        self.copyButton.Enable(kind == KIND_MENU)

    def _removable_member(self):
        if self.actions.remove_member is None:
            return None
        kind, payload = self._selected_data()
        menu_id = self._selected_menu_id()
        return (menu_id, payload) if kind == "member" and menu_id is not None else None

    def _icon_editable(self):
        """The selected menu when its icon lives in a plugin file."""
        if self.actions.change_icon is None:
            return None
        kind, payload = self._selected_data()
        return payload if kind == KIND_MENU and payload.tgi else None

    def _openable(self):
        """What "Open Exemplar" acts on; curated menus not found on disk have none."""
        kind, payload = self._selected_data()
        if (kind == "member" and payload.descriptor is not None and self.actions.open_descriptor
                or kind == KIND_MENU and payload.tgi and self.actions.open_menu):
            return kind, payload
        return None

    def _on_filter(self, event):
        self._rebuild()
        event.Skip()

    def _on_search_cancel(self, event):
        self.search.SetValue("")
        self._on_filter(event)

    def _on_collapse_all(self, event):
        root_id = self.tree.GetRootItem()
        if root_id.IsOk():
            for child in self._children(root_id):
                self.tree.CollapseAllChildren(child)
        event.Skip()

    def _on_refresh(self, event):
        self.Reload(force=True)
        event.Skip()

    def _on_activated(self, event):
        if self._selected_data()[0] == "member":
            self._on_open_item(event)
        else:
            item = event.GetItem()
            if item.IsOk():
                self.tree.Toggle(item)
        event.Skip()

    def _on_right_click(self, event):
        self.tree.SelectItem(event.GetItem())
        menu = wx.Menu()
        for button, label, handler in self._action_buttons:
            item = menu.Append(wx.ID_ANY, label)
            item.Enable(button.IsEnabled())
            self.Bind(wx.EVT_MENU, handler, id=item.GetId())
        self.PopupMenu(menu)
        menu.Destroy()

    @_action
    def _on_new_submenu(self):
        if self.actions.new_submenu is not None:
            self.actions.new_submenu(self._selected_menu_id())
            return True

    def _call_on_menu(self, callback):
        menu_id = self._selected_menu_id()
        if callback is not None and menu_id is not None:
            callback(menu_id)
            return True

    @_action
    def _on_edit_exemplars(self):
        return self._call_on_menu(self.actions.edit_exemplars)

    @_action
    def _on_create_patch(self):
        return self._call_on_menu(self.actions.create_patch)

    @_action
    def _on_change_icon(self):
        menu = self._icon_editable()
        return menu is not None and self.actions.change_icon(menu)

    @_action
    def _on_open_item(self):
        target = self._openable()
        if target is not None:
            kind, payload = target
            if kind == "member":
                self.actions.open_descriptor(payload.descriptor)
            else:
                self.actions.open_menu(payload.tgi)

    @_action
    def _on_remove_member(self):
        target = self._removable_member()
        return target is not None and self.actions.remove_member(*target)

    @_action
    def _on_copy_id(self):
        kind, payload = self._selected_data()
        if kind == KIND_MENU and wx.TheClipboard.Open():
            try:
                wx.TheClipboard.SetData(wx.TextDataObject(payload.hex))
            finally:
                wx.TheClipboard.Close()


def open_submenu_tree(parent, virtual_dat, actions: typing.Optional[SubmenuTreeActions] = None):
    """Show the tree, reusing the window already open on parent."""
    existing = getattr(parent, "_submenu_tree_dialog", None)
    if existing:
        try:
            existing.Reload(force=True)
            existing.Raise()
            return existing
        except RuntimeError:  # the C++ side is gone
            pass
    dialog = SubmenuTreeDialog(parent, virtual_dat, actions=actions)
    try:
        parent._submenu_tree_dialog = dialog
    except AttributeError:
        pass

    def forget(event):
        # Runs before the dialog's own close handler, so deactivate here too.
        dialog._deactivate_tree_events()
        try:
            if getattr(parent, "_submenu_tree_dialog", None) is dialog:
                parent._submenu_tree_dialog = None
        except AttributeError:
            pass
        event.Skip()
        dialog.Destroy()

    dialog.Bind(wx.EVT_CLOSE, forget)
    centre_on_top_level(dialog, parent)
    dialog.Show()
    return dialog
