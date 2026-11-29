---
title: Lot Editor (LE-X) Overview
---

# Lot Editor (LE-X) Overview

To open **LE-X**, open a `.SC4Lot` Property Page, right-click the property table, and select **Lot editor**.

## Workspace Panes

<img src="/SC4PIM-X/img/manual/lot-editor-workbench.png" alt="The Lot Editor with the Asset Catalog, the 3D and 2D views, and the Inspector" className="manual-screenshot" />

LE-X has three resizable panes:

1. **Asset Catalog**: Lists textures, props, effects, flora, and prop families from the current lot or loaded Plugins.
2. **2D / 3D Viewport**: Shows the 3D isometric preview and 2D top-down editing view side by side.
3. **Inspector**: Shows `X`, `Y`, `Height`, compass facing (`N`/`E`/`S`/`W`), transit tile settings, and **Family Variations** for the selected object.

## Change Pane Layout

<img src="/SC4PIM-X/img/manual/le-pane-bar.png" alt="The pane action bar with the 3D controls, the layout buttons, and the 2D controls" className="manual-screenshot" />

Use the two buttons in the center of the viewport action bar (between the 3D and 2D controls):

- **Swap 2D and 3D views**: Swaps the left and right halves of the split viewport so the 2D view sits beside the left Asset Catalog.
- **Move asset catalog to left / right side**: Moves the Asset Catalog to the right side of the window and the Inspector to the left side.

SC4PIM-X saves both layout settings automatically.

## Toolbar Groups

<img src="/SC4PIM-X/img/manual/le-toolbar.png" alt="The LE-X toolbar" className="manual-screenshot" />

The top toolbar contains six groups separated by vertical lines:

1. **Objects**: Building (`B`), Props (`P`), Flora (`F`).
2. **Textures**: Base Texture (`T`), Overlay Texture (`V`).
3. **Transit and Constraints**: Transit (`E`), Water Constraint (`W`), Land Constraint (`L`).
4. **Edit and Transform**: Duplicate (`D`), Delete (`Del`), Snap Grid (`S`), Align (6 buttons), Rotate (`Home`/`End`), Mirror (`M`).
5. **View and Navigation**: Pan (`H`), Cycle View (`A`), Zoom Out (`-`), Zoom In (`+`), Fit View (`C`).
6. **Lot, Layers, and File**: Icon Preview, Lot Properties, Layers, City Context, Undo (`Ctrl+Z`), Redo (`Ctrl+Y`), Save.

:::note
Selecting **Props**, **Base Texture**, **Overlay Texture**, or **Flora** mode switches the Asset Catalog filter to the matching category automatically.
:::

## Inspector

<img src="/SC4PIM-X/img/manual/le-inspector.png" alt="The Inspector" className="manual-screenshot manual-screenshot--narrow" />

When no object is selected, the **Inspector** shows the **Lot summary**. This is the lot size and the number of props, effects, flora, textures, and transit tiles. Select an object to edit its position, height, and facing.
