---
title: The Main Window
---

# The Main Window

The main window contains four panes.

| Pane | Location | Function |
|---|---|---|
| **Category Tree** | Top-left | Groups loaded Models, Props, Flora, Buildings, Lots, Textures, and Families. |
| **3D / Texture Preview** | Bottom-left | Shows the selected model, prop, or texture. Includes Zoom, Rotation, and State controls. |
| **Resource List** | Top-right | Lists items in the selected category with name and filename columns. |
| **Property Editor** | Bottom-right | Shows open exemplar property tables in tabs. |

## Search and Open Items

1. Type text in the **Category Tree** search box to find a category. Use the expand and collapse buttons beside it to open or close the tree.
2. Select a category to populate the **Resource List**.
3. Type text in the **Resource List** filter box to filter by item name or filename.
4. Double-click an item to open its Property Page in the bottom-right pane.

## Create Exemplars by Drag-and-Drop

1. Select **Models** in the **Category Tree**.
2. Drag a `.SC4Model` from the **Resource List** onto a target category in the **Category Tree** (for example, *R$*, *CS$$*, *Prop*, or *Flora*).

## Context Menu Actions

Right-click inside an open **Property Page** to access actions for that exemplar type:

- **Buildings**: Create growable or ploppable lots, recompute properties, open lots that use the building, edit Building Submenus, or edit Transit Switches.
- **Lots**: Open the **Lot Editor**, open the building exemplar, list **Dependencies**, convert between ploppable and growable, or recompute growth stage.
- **Props and Models**: Rebuild `OccupantSize` from the model, convert Resource Key Type (`RKT0`/`RKT1`/`RKT4`), or open lots that use the prop.
