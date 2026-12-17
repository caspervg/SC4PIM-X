---
title: Feature Index
---

# Feature Index

This page lists every window, dialog, and control in SC4PIM-X. Each row links to the page that
explains it.

## Main Window

| Feature | How to open it | Page |
|---|---|---|
| Category Tree, search, expand and collapse | Main window, top-left | [The Main Window](../getting-started/main-window) |
| Resource List, filter, sorting, columns | Main window, top-right | [The Main Window](../getting-started/main-window) |
| 3D and texture preview, zoom, rotation, state | Main window, bottom-left | [The Main Window](../getting-started/main-window) |
| Create an exemplar from a model | Drag a model onto a category in the tree | [Making a Growable Lot](../lots/growable-lots) |
| Configuration dialog, folders, GID | **File → Configuration…** | [Startup Configuration](../getting-started/startup-configuration) |
| Language, Appearance, Confirm before quitting, Quit | **File** menu | [Startup Configuration](../getting-started/startup-configuration) |
| About SC4PIM-X | **Help → About SC4PIM-X…** | [Startup Configuration](../getting-started/startup-configuration) |

## Property Editor

| Feature | How to open it | Page |
|---|---|---|
| Property table, columns, colour codes | Double-click an item in the Resource List | [Editing Exemplar Properties](../lots/editing-properties) |
| Parent Cohort, Inherited properties, Related LTEXTs, Family properties | Rows at the top of the property table | [Editing Exemplar Properties](../lots/editing-properties) |
| Number, boolean, named option, and hex editors | Double-click a property row | [Editing Exemplar Properties](../lots/editing-properties) |
| Table editor for fixed arrays and variable lists | Double-click the property row | [Editing Exemplar Properties](../lots/editing-properties) |
| Demand pair editor (`0x27812834`, `0x27812840`, `0x27812841`) | Double-click the property row | [Editing Exemplar Properties](../lots/editing-properties) |
| Vector editor (pollution and effect pairs) | Double-click the property row | [Editing Exemplar Properties](../lots/editing-properties) |
| Curve editor for Float32 x/y pairs | Double-click the property row | [Editing Exemplar Properties](../lots/editing-properties) |
| OccupantGroups picker (`0xAA1DD396`) | Double-click the property row | [Editing Exemplar Properties](../lots/editing-properties) |
| Building Submenus picker (`0xAA1DD399`) | Right-click, or double-click the row | [Submenu Manager](../tools/submenus) |
| LTEXT editor (saves at once) | Double-click a row in Related LTEXTs | [Editing Exemplar Properties](../lots/editing-properties) |
| Add item name, add description, convert to LTEXT, per-language entries | Right-click the property table | [Editing Exemplar Properties](../lots/editing-properties) |
| Copy, paste, add, delete properties | Right-click, or `Ctrl+C` / `Ctrl+V` / `Delete` / `Insert` | [Editing Exemplar Properties](../lots/editing-properties) |
| Save and Compress on save | Bottom of the Property Page | [Editing Exemplar Properties](../lots/editing-properties) |
| Recompute properties as a category, filling degree | Right-click the property table | [Making a Growable Lot](../lots/growable-lots) |
| Recompute growth stage | Right-click a growable lot | [Making a Growable Lot](../lots/growable-lots) |
| Turn into a reward | Right-click a building | [Making a Ploppable Lot](../lots/ploppable-lots) |
| Tileset selector, CAM stage selector | Right-click a building in an industry category | [Editing Exemplar Properties](../lots/editing-properties) |
| Open lots that use this building or prop | Right-click the property table | [The Main Window](../getting-started/main-window) |

## Lot Creation and Conversion

| Feature | How to open it | Page |
|---|---|---|
| Lot creation dialog (width, depth, stage) | Right-click a building | [Making a Growable Lot](../lots/growable-lots), [Making a Ploppable Lot](../lots/ploppable-lots) |
| Plop lot category choice | Right-click a ploppable building | [Making a Ploppable Lot](../lots/ploppable-lots) |
| Convert lot and building wizard (category, output, review) | Right-click the property table | [Convert a Lot and Building](../lots/convert-lot-and-building) |
| New independent copy, or override package | Step 2 of the conversion wizard | [Convert a Lot and Building](../lots/convert-lot-and-building) |
| Choose lot, or choose family member | Shown when a building has more than one lot | [Convert a Lot and Building](../lots/convert-lot-and-building) |

## Lot Editor (LE-X)

| Feature | How to open it | Page |
|---|---|---|
| Open the Lot Editor | Right-click a lot, then **Lot editor** | [Lot Editor Overview](../lot-editor/overview) |
| Panes, pane swap, catalog side | Pane action bar | [Lot Editor Overview](../lot-editor/overview) |
| Toolbar groups and status bar | Top of the Lot Editor | [Lot Editor Overview](../lot-editor/overview) |
| Edit modes, display modes, family cycle | Keys `B` `P` `F` `T` `V` `E` `W` `L`, `G`, `N` | [Keyboard Shortcuts and Controls](../lot-editor/shortcuts) |
| Selection, move, height, rotate, mirror, align, snap grid | Toolbar, mouse, and keys | [Lot Editor Overview](../lot-editor/overview) |
| Undo and redo | `Ctrl+Z` / `Ctrl+Y` | [Lot Editor Overview](../lot-editor/overview) |
| Asset Catalog scopes, filters, sort, view modes, thumbnail size | Left pane | [Asset Catalog, Groups and Click-to-Plop](../lot-editor/catalog-and-plopping) |
| Favorites and named groups | Right-click an asset | [Asset Catalog, Groups and Click-to-Plop](../lot-editor/catalog-and-plopping) |
| Hover card (states, family members, timing, spawn chance) | Hover an asset | [Asset Catalog, Groups and Click-to-Plop](../lot-editor/catalog-and-plopping) |
| Click-to-Plop mode | Toggle button, or right-click an asset | [Asset Catalog, Groups and Click-to-Plop](../lot-editor/catalog-and-plopping) |
| Inspector, lot summary, family variations, warnings | Right pane | [Lot Properties and Transit](../lot-editor/lot-properties-and-transit) |
| Lot Properties dialog (size, corners, foundation, retaining wall, elevation) | Toolbar, **Lot Properties** | [Lot Properties and Transit](../lot-editor/lot-properties-and-transit) |
| Transit tiles and transit inspector | Transit mode (`E`) | [Lot Properties and Transit](../lot-editor/lot-properties-and-transit) |
| SC4Path picker | Transit panel, **Pick…** | [Lot Properties and Transit](../lot-editor/lot-properties-and-transit) |
| Transit Switch editor (rows, cost, capacity, raw hex) | Right-click a building, or double-click `0xE90E25A1` | [Lot Properties and Transit](../lot-editor/lot-properties-and-transit) |
| Transit switch preset wizard | Right-click a building, **Apply Transit Preset…** | [Lot Properties and Transit](../lot-editor/lot-properties-and-transit) |
| Temporal preview bar (lighting profile, day, month, time, play, loop) | Bar above the viewport | [Layers, Lighting and City Context](../lot-editor/preview-and-context) |
| Layers menu, show all / hide all, night lighting, shadows, FPS counter | Toolbar, **Layers** | [Layers, Lighting and City Context](../lot-editor/preview-and-context) |
| 2D overlay colours and opacity | **Layers → 2D overlay colors** | [Layers, Lighting and City Context](../lot-editor/preview-and-context) |
| City context settings, visibility, x-ray lens, regenerate, reset | Toolbar, **City context** or `Shift+B` | [Layers, Lighting and City Context](../lot-editor/preview-and-context) |
| Lot icon preview and update | Toolbar, **Lot icon** | [Icon Maker and Templates](../tools/icon-maker) |

## Submenu Tools

| Feature | How to open it | Page |
|---|---|---|
| Browse Submenu Tree | **Submenus → Browse Submenu Tree…** | [Submenu Manager](../tools/submenus) |
| Create New Submenu | **Submenus → Create New Submenu…** | [Submenu Manager](../tools/submenus) |
| Edit Building Exemplars (with backups) | **Submenus → Assign to Submenu → Edit Building Exemplars…** | [Submenu Manager](../tools/submenus) |
| Create Batch Submenu Patch (patch cohort) | **Submenus → Assign to Submenu → Create Batch Submenu Patch…** | [Submenu Manager](../tools/submenus) |
| Change submenu icon | Right-click a submenu in the tree | [Submenu Manager](../tools/submenus) |
| Remove from Submenu, Copy Button ID, Open Exemplar | Right-click an item in the tree | [Submenu Manager](../tools/submenus) |

## Dependency Scanner and Icons

| Feature | How to open it | Page |
|---|---|---|
| Dependencies listing, status filters, package identification | Right-click a lot, **Dependencies listing** | [Dependency Scanner](../tools/dependencies) |
| Update catalog, copy to clipboard | Buttons in the Dependencies dialog | [Dependency Scanner](../tools/dependencies) |
| Icon maker (picture to four states) | Right-click a ploppable lot, **Change Icon** | [Icon Maker and Templates](../tools/icon-maker) |
| Icon template editor (styles, presets, layers, text) | **Template…** in New Submenu, or the Icon maker | [Icon Maker and Templates](../tools/icon-maker) |

## Network Lots (T21)

| Feature | How to open it | Page |
|---|---|---|
| T21 list, columns, status, scope filter | Category tree, **Network Lots (T21)** | [Network Lots (T21) Overview](../t21/overview) |
| Column value filters | Right-click a column header of the Resource List | [Network Lots (T21) Overview](../t21/overview#column-filters) |
| T21 Editor, T21 toolbar, rotation and flip preview | Right-click the property table of a T21, **Visual T21 Editor** | [The T21 Editor](../t21/t21-editor) |
| Neighbourhood panel, layouts, Reroll | T21 Editor, right side | [The T21 Editor](../t21/t21-editor#neighbourhood-panel) |
| Placement pattern panel | T21 Editor, right side | [The T21 Editor](../t21/t21-editor#placement-pattern-panel) |
| Sidewalk texture under a tile | **Sidewalks** on the T21 toolbar | [How the Game Places T21s](../t21/game-rules#sidewalks) |
| T21 summary, errors and warnings | T21 Editor, inspector | [The T21 Editor](../t21/t21-editor#t21-summary) |
| T21 Network Lot Properties | **T21 Properties…** on the T21 toolbar or the property table menu | [T21 Properties](../t21/t21-properties) |
| T21s per Tile, pick odds, pattern cells, errors | **T21 → T21s per Tile…** | [T21s per Tile and the Tile Picker](../t21/tiles-and-picks) |
| Network Tile Picker | **Change Tile…**, **Add…**, **New T21…** | [T21s per Tile and the Tile Picker](../t21/tiles-and-picks#network-tile-picker) |
| New T21 | **T21 → New T21…** | [New, Copy, Override and Remove](../t21/new-and-copy#new-t21) |
| Copy T21: override, variant, remove, complement | **Copy T21…** on the property table menu or in T21s per Tile | [New, Copy, Override and Remove](../t21/new-and-copy#copy-a-t21) |

## Settings and Files

| Feature | Where it is | Page |
|---|---|---|
| `config.toml` sections and keys | Per-user data folder | [Settings File](./settings-file) |
| User override files (`new_properties.xml`, language, backgrounds) | Per-user data folder | [Settings File](./settings-file) |
| Log file and log level | `[Logging]` | [Settings File](./settings-file), [Troubleshooting](./troubleshooting) |
| Errors and limits | — | [Troubleshooting](./troubleshooting) |
| Terms used in this guide | — | [Glossary](./glossary) |
