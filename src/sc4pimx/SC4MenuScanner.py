"""Submenu model: the curated option list of new_properties.xml merged with submenu buttons found in plugins.

Only exemplars the loader has already parsed (`.exemplar`) are scanned; parsing every binary one would be too slow.
"""
from __future__ import annotations

from dataclasses import dataclass, field, replace
from typing import Optional

from .SC4Constants import EXEMPLAR_TYPE as BUILDING_EXEMPLAR_TYPE
from .SC4Constants import PROP_EXEMPLAR_NAME, PROP_EXEMPLAR_TYPE
from .textutil import read_ltext

EXEMPLAR_PATCH_GROUP = 0xB03697D1
PNG_ICON_TYPE = 0x856DDBAC
SUBMENU_BUTTON_GROUP = 0x2A3858E4
SUBMENU_BUTTON_KIND = 0x28  # Exemplar Type value of a submenu button

PROP_EXEMPLAR_PATCH_TARGETS = 0x0062E78A
PROP_ITEM_ICON = 0x8A2602B8
PROP_ITEM_ORDER = 0x8A2602B9
PROP_ITEM_BUTTON_ID = 0x8A2602BB
PROP_ITEM_SUBMENU_PARENT_ID = 0x8A2602CA
PROP_USER_VISIBLE_NAME_KEY = 0x8A416A99
PROP_BUILDING_SUBMENUS = 0xAA1DD399

CATEGORY_BUILDING = 210746197
CATEGORY_FLORA = 1830116951

# Markers of new_properties.xml for the game toolbar a curated submenu hangs off, in display order.
ROOT_LABELS = {"SubMenuROOT" + key: label for key, label in (
    ("RCI", "RCI"), ("Highway", "Highway"), ("Rail", "Rail"), ("MiscTransit", "Misc Transit"),
    ("WaterTransit", "Water Transit"), ("PowerUtility", "Power Utility"), ("CivicPolice", "Civic Police"),
    ("CivicEducation", "Civic Education"), ("CivicHealth", "Civic Health"), ("Landmarks", "Landmarks"),
    ("Park", "Parks"))}

SOURCE_BUILTIN = "builtin"
SOURCE_SCANNED = "scanned"
VIA_EXEMPLAR = "exemplar"
VIA_PATCH = "patch"
KIND_MENU = "menu"
KIND_ROOT = "root"
KIND_ORPHAN = "orphan"


@dataclass(frozen=True)
class MenuEntry:
    value: int  # button ID
    label: str
    parent_id: Optional[int]
    item_order: int
    root_group: Optional[str]
    source: str
    tgi: Optional[tuple] = None
    file_name: Optional[str] = None
    icon_id: Optional[int] = None

    @property
    def hex(self) -> str:
        return "0x%08X" % self.value


@dataclass(frozen=True)
class MenuMember:
    kind: str  # "building" or "flora"
    name: str
    tgi: tuple
    via: str  # VIA_EXEMPLAR (the item's own property) or VIA_PATCH (a patch cohort)
    descriptor: object = None


@dataclass
class MenuTreeNode:
    key: str
    label: str
    kind: str
    entry: Optional[MenuEntry] = None
    children: list = field(default_factory=list)

    @property
    def value(self) -> Optional[int]:
        return self.entry.value if self.entry is not None else None


def _cache(virtual_dat) -> dict:
    cache = getattr(virtual_dat, "_submenu_cache", None)
    if cache is None:
        cache = {}
        try:
            virtual_dat._submenu_cache = cache
        except AttributeError:
            pass
    return cache


def invalidate_menu_cache(virtual_dat) -> None:
    """Call after writing a submenu button or patch."""
    try:
        virtual_dat._submenu_cache = {}
    except AttributeError:
        pass


def _resolve_name(virtual_dat, exemplar):
    key = exemplar.GetProp(PROP_USER_VISIBLE_NAME_KEY)
    if key and tuple(key) != (0, 0, 0):
        text = read_ltext(virtual_dat.getEntry(key[0], key[1], key[2]))
        if text is not None:
            return text
    name = exemplar.GetProp(PROP_EXEMPLAR_NAME)
    return name[0] if name else None


def scan_menus(virtual_dat, force=False):
    """{button_id: MenuEntry} of the submenu buttons in the plugins, cached on virtual_dat."""
    cache = _cache(virtual_dat)
    if not force and cache.get("scanned") is not None:
        return cache["scanned"]
    menus = {}
    for entry in virtual_dat.allEntries:
        if entry.tgi[0] != BUILDING_EXEMPLAR_TYPE or entry.tgi[1] != SUBMENU_BUTTON_GROUP:
            continue
        exemplar = getattr(entry, "exemplar", None)
        if exemplar is None:
            continue
        kind = exemplar.GetProp(PROP_EXEMPLAR_TYPE)
        if not kind or kind[0] != SUBMENU_BUTTON_KIND:
            continue
        parent = exemplar.GetProp(PROP_ITEM_SUBMENU_PARENT_ID)
        if not parent:
            continue
        icon = exemplar.GetProp(PROP_ITEM_ICON)
        button_id = exemplar.GetProp(PROP_ITEM_BUTTON_ID) or icon
        value = int(button_id[0]) if button_id else entry.tgi[2]
        order = exemplar.GetProp(PROP_ITEM_ORDER)
        menus[value] = MenuEntry(
            value, _resolve_name(virtual_dat, exemplar) or "0x%08X" % value, int(parent[0]),
            int(order[0]) if order else 0, None, SOURCE_SCANNED, tuple(entry.tgi),
            getattr(entry, "fileName", None), int(icon[0]) if icon else None,
        )
    cache["scanned"] = menus
    cache.pop("entries", None)
    return menus


def builtin_menus(virtual_dat):
    """{button_id: MenuEntry} of the submenus new_properties.xml documents."""
    definition = virtual_dat.properties.get(PROP_BUILDING_SUBMENUS)
    options = getattr(definition, "Options", None) or {}
    groups = dict(getattr(definition, "OptionGroups", None) or {})
    entries = {}
    for value, label in dict(options).items():
        try:
            value = int(value)
        except (TypeError, ValueError):
            continue
        entries[value] = MenuEntry(value, label, None, 0, groups.get(value) or None, SOURCE_BUILTIN)
    return entries


def menu_entries(virtual_dat, force=False):
    """Curated and scanned menus; curated labels win, parent/order/TGI come from the scan."""
    cache = _cache(virtual_dat)
    if not force and cache.get("entries") is not None:
        return cache["entries"]
    entries = builtin_menus(virtual_dat)
    for value, menu in scan_menus(virtual_dat, force=force).items():
        known = entries.get(value)
        if known is not None:
            menu = replace(menu, label=known.label, root_group=known.root_group, source=known.source)
        entries[value] = menu
    cache["entries"] = entries
    return entries


def menu_options(virtual_dat, force=False):
    return {value: entry.label for value, entry in menu_entries(virtual_dat, force=force).items()}


def menu_members(virtual_dat, force=False):
    """{button_id: [MenuMember]} of every building/flora assigned to a submenu, cached."""
    cache = _cache(virtual_dat)
    if not force and cache.get("members") is not None:
        return cache["members"]
    members, by_tgi, seen = {}, {}, set()

    def add(values, kind, name, tgi, via, descriptor):
        for value in values:
            try:
                value = int(value) & 0xFFFFFFFF
            except (TypeError, ValueError):
                continue
            if (value, tgi) not in seen:
                seen.add((value, tgi))
                members.setdefault(value, []).append(MenuMember(kind, name, tgi, via, descriptor))

    categories = getattr(virtual_dat, "categories", None) or {}
    for category_id, kind, prop_id in (
        (CATEGORY_BUILDING, "building", PROP_BUILDING_SUBMENUS),
        (CATEGORY_FLORA, "flora", PROP_ITEM_SUBMENU_PARENT_ID),
    ):
        for descriptor in getattr(categories.get(category_id), "descriptors", None) or ():
            exemplar = getattr(descriptor, "exemplar", None)
            entry = getattr(exemplar, "entry", None)
            if entry is None:
                continue
            tgi = tuple(entry.tgi)
            if tgi in by_tgi:
                continue
            by_tgi[tgi] = (kind, descriptor)
            values = exemplar.GetProp(prop_id)
            if values:
                add(values, kind, str(descriptor.name), tgi, VIA_EXEMPLAR, descriptor)

    for entry in getattr(virtual_dat, "cohorts", None) or ():
        tgi = tuple(getattr(entry, "tgi", None) or ())
        if len(tgi) < 2 or int(tgi[1]) & 0xFFFFFFFF != EXEMPLAR_PATCH_GROUP:
            continue
        exemplar = getattr(entry, "exemplar", None)
        if exemplar is None:
            continue
        targets = exemplar.GetProp(PROP_EXEMPLAR_PATCH_TARGETS)
        if not targets or len(targets) < 2:
            continue
        values = exemplar.GetProp(PROP_BUILDING_SUBMENUS) or exemplar.GetProp(PROP_ITEM_SUBMENU_PARENT_ID)
        if not values:
            continue
        # targets is a flat list of (group, instance) pairs
        for group, instance in zip(targets[::2], targets[1::2]):
            target = (BUILDING_EXEMPLAR_TYPE, int(group) & 0xFFFFFFFF, int(instance) & 0xFFFFFFFF)
            kind, descriptor = by_tgi.get(target, ("building", None))
            name = str(descriptor.name) if descriptor is not None else "0x%08X-0x%08X" % target[1:]
            add(values, kind, name, target, VIA_PATCH, descriptor)

    for bucket in members.values():
        bucket.sort(key=lambda m: (m.kind, m.name.lower()))
    cache["members"] = members
    return members


def _png_icon_index(virtual_dat):
    """{instance: entry}; a menu icon is addressed by instance alone, its group being up to the pack's author."""
    cache = _cache(virtual_dat)
    index = cache.get("png_icons")
    if index is None:
        index = cache["png_icons"] = {}
        for entry in getattr(virtual_dat, "allEntries", None) or ():
            if entry.tgi[0] == PNG_ICON_TYPE:
                index.setdefault(entry.tgi[2], entry)
    return index


def menu_icon_entry(virtual_dat, entry):
    icon_id = entry.icon_id if entry.icon_id is not None else entry.value
    if entry.tgi is not None:
        exact = virtual_dat.getEntry(PNG_ICON_TYPE, entry.tgi[1], icon_id)
        if exact is not None:
            return exact
    return _png_icon_index(virtual_dat).get(icon_id)


def menu_icon_png(virtual_dat, entry):
    """PNG bytes of the menu's icon, or None."""
    icon = menu_icon_entry(virtual_dat, entry)
    if icon is None:
        return None
    try:
        if getattr(icon, "content", None) is None:
            icon.rawContent = None  # forces read_file to load it again
            icon.read_file(None, True, True)
        content = getattr(icon, "content", None)
        return bytes(content) if content else None
    except Exception:
        return None


def root_label(group: Optional[str]) -> str:
    if not group:
        return ""
    return ROOT_LABELS.get(group, group.replace("SubMenuROOT", "") or group)


def build_menu_tree(entries, ungrouped_label="Ungrouped", orphan_label="Game menu %s"):
    """Root MenuTreeNodes: toolbar groups, then unknown game-button parents, then ungrouped menus."""
    children = {value: [] for value in entries}
    groups, orphans, ungrouped = {}, {}, []
    for value, entry in entries.items():
        parent = entry.parent_id
        if parent is not None and parent != value and parent in entries:
            children[parent].append(value)
        elif entry.root_group:
            groups.setdefault(entry.root_group, []).append(value)
        elif parent:
            orphans.setdefault(int(parent) & 0xFFFFFFFF, []).append(value)
        else:
            ungrouped.append(value)

    def build(values, seen):
        nodes = []
        for value in sorted(values, key=lambda v: (entries[v].item_order, entries[v].label.lower(), v)):
            node = MenuTreeNode("menu:0x%08X" % value, entries[value].label, KIND_MENU, entries[value])
            if value not in seen:  # parent cycles stop here
                node.children = build(children[value], seen | {value})
            nodes.append(node)
        return nodes

    def bucket(key, label, kind, values):
        return MenuTreeNode(key, label, kind, children=build(values, frozenset()))

    ordered = [g for g in ROOT_LABELS if g in groups] + sorted(g for g in groups if g not in ROOT_LABELS)
    roots = [bucket("root:%s" % g, root_label(g), KIND_ROOT, groups[g]) for g in ordered]
    roots += [bucket("orphan:0x%08X" % p, orphan_label % ("0x%08X" % p), KIND_ORPHAN, orphans[p])
              for p in sorted(orphans)]
    if ungrouped:
        roots.append(bucket("root:", ungrouped_label, KIND_ROOT, ungrouped))
    return roots


def menu_path(entries, value, separator=" > "):
    """Ancestry such as "Parks > Plazas > Fountains"."""
    parts, seen, current = [], set(), value
    while current in entries and current not in seen:
        seen.add(current)
        parts.append(entries[current].label)
        current = entries[current].parent_id
    if not parts:
        return "0x%08X" % (int(value) & 0xFFFFFFFF)
    if len(parts) == 1 and entries[value].root_group:
        group = root_label(entries[value].root_group)
        if group and group != parts[0]:
            parts.append(group)
    return separator.join(reversed(parts))
