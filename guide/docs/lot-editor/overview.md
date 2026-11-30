---
title: Lot Editor (LE-X) Overview
---

# Lot Editor (LE-X) Overview

The Lot Editor builds and edits a `.SC4Lot`. Open it from a lot's Property Page: right-click the
property table and select **Lot editor**.

<img src="/SC4PIM-X/img/manual/lot-editor-workbench.png" alt="The Lot Editor with the Asset Catalog, the 3D and 2D views, and the Inspector" className="manual-screenshot" />

## Workspace Panes

LE-X has three resizable panes:

1. **Asset Catalog**: Lists base textures, overlay textures, props, effects, flora, families,
   icons, and SC4Paths. See [Asset Catalog, Groups and Click-to-Plop](./catalog-and-plopping).
2. **2D / 3D Viewport**: Shows the 3D isometric view and the 2D top-down editing view. Press `A`
   to cycle between 3D only, 2D only, and split view.
3. **Inspector**: Shows the lot summary, or the position, height, and facing of the selected
   object. See [Lot Properties and Transit](./lot-properties-and-transit).

## Change Pane Layout

<img src="/SC4PIM-X/img/manual/le-pane-bar.png" alt="The pane action bar with the 3D controls, the layout buttons, and the 2D controls" className="manual-screenshot" />

Use the two centre buttons of the pane action bar:

- **Swap 2D and 3D views**: Moves the 2D view to the other half of the viewport.
- **Move asset catalog to left / right side**: Moves the Asset Catalog and the Inspector to the
  opposite sides.

Each pane action bar also has rotate, zoom, and fit-view buttons for its own pane. SC4PIM-X saves
the layout settings in `config.toml`.

## Toolbar Groups

<img src="/SC4PIM-X/img/manual/le-toolbar.png" alt="The LE-X toolbar" className="manual-screenshot" />

The toolbar has six groups. The key letter is in each tooltip.

| Group | Buttons |
|---|---|
| Objects | Building (`B`), Props (`P`), Flora (`F`) |
| Textures | Base Texture (`T`), Overlay Texture (`V`) |
| Transit and constraints | Transit (`E`), Water constraint (`W`), Land constraint (`L`) |
| Edit and transform | Duplicate (`D`), Delete (`Del`), Snap grid (`S`), Align left/right/top/bottom/centre, Rotate left/right (`Home`/`End`), Mirror (`M`) |
| View | Pan (`H`), Cycle view mode (`A`), Zoom out (`-`), Zoom in (`+`), Fit view (`C`) |
| Lot and file | Lot icon preview, Lot Properties, Layers, City Context (`Shift+B`), Undo (`Ctrl+Z`), Redo (`Ctrl+Y`), Save |

:::note
Selecting Props, Base Texture, Overlay Texture, or Flora mode sets the Asset Catalog filter to the
matching category.
:::

The lot name, its Instance ID, and the lot size appear at the left end of the toolbar.

## Select and Move Objects

1. Select an edit mode on the toolbar.
2. Click an object in the 2D view to select it. Hold `Ctrl` to add or remove items. Drag a box to
   select several objects at once.
3. Use these keys to move the selection:

| Key | Action |
|---|---|
| Arrow keys | Move the object by 0.1 tile in the 2D grid |
| `Ctrl+Up` / `Ctrl+Down` | Change the object height by one unit |
| `Shift` with an arrow key | Move by 10 times the step |
| `Home` / `End` | Rotate the object |
| `Shift+Home` / `Shift+End` | Group-rotate props or flora around their shared centre |
| `M` | Mirror a base or overlay texture |
| `S` | Turn the snap grid on or off. `Ctrl+Click` the Snap button to set the grid size. |

The align buttons need two or more selected props or flora. Hold `Shift` to align to the largest
prop instead of the selection bounds.

## Display Modes

Press `G` to cycle what the 2D view draws:

| Mode | Draws |
|---|---|
| Full | All object types |
| LE-like | Textures, building, props, and flora. Transit objects are hidden. |
| Transit Enable | Textures and transit objects only |
| Water land constraints | Textures and water or land tiles only |

Press `N` to cycle the family members of the selected family.

## Status Bar

The status bar shows the display mode, the current edit mode, the object under the pointer, and
the TGI of the hovered resource. In Click-to-Plop mode it shows the asset, the facing, and the
placement keys.

## Save the Lot

Click **Save** on the toolbar. LE-X writes the lot through the open Property Page of that lot. The
same rules apply there: see [Editing Exemplar Properties](../lots/editing-properties).
