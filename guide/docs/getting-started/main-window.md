---
title: The Main Window
---

# The Main Window

The main window contains four panes. It shows the content of the folders you loaded in the
[Configuration dialog](./startup-configuration).

<img src="/SC4PIM-X/img/manual/main-window.png" alt="The main window with the four panes" className="manual-screenshot" />

| Pane | Location | Function |
|---|---|---|
| **Category Tree** | Top-left | Groups loaded Models, Props, Flora, Buildings, Lots, Textures, and Families. |
| **3D / Texture Preview** | Bottom-left | Shows the selected model, prop, or texture. |
| **Resource List** | Top-right | Lists items in the selected category. |
| **Property Editor** | Bottom-right | Shows open exemplar property tables in tabs. |

## Category Tree

<img src="/SC4PIM-X/img/manual/main-tree-and-preview.png" alt="Category Tree and 3D preview" className="manual-screenshot manual-screenshot--narrow" />

The tree groups the loaded content:

- **Resources**: BAT Models, Other Models, and Animations (ATC).
- **Descriptions**: one node per game category, for example Building, Prop, Flora, Foundation,
  or Transportation.
- **Families**: Named Families and Unnamed Families.

Use the tree:

1. Type text in **Find category…** to filter categories.
2. Use **Expand** and **Collapse** to open or close every category.
3. Select a category to fill the Resource List. Each category label shows its item count.

SC4PIM-X keeps the open nodes and saves them when you exit.

## Resource List

The list shows one row per item. Column names depend on the category:

| Category type | Columns |
|---|---|
| Descriptions (buildings, lots, props) | Name, TGI, File, Date |
| Models | Name, File. BAT Models also show thumbnails. |

Use the list:

1. Type text in the filter box to match a name, a file name, or an ID. The label beside the
   box shows how many items match.
2. Click a column header to sort. Click the same header again to reverse the order.
3. Double-click an item to open its Property Page in the bottom-right pane.

## 3D and Texture Preview

The preview shows the selected model or texture. Use the controls above it:

| Control | Options |
|---|---|
| **Zoom** | Best Fit, Zoom 1 to Zoom 5 |
| **Rotation** | South, East, North, West |
| **State** | Day, Night, and each model state |

Animated props (ATC) play in the preview. A missing model or a missing ATC shows an empty
preview.

## Property Editor

Each open item has its own tab. The tab shows the item icon and name.

- Select an item in the Resource List to show it in the current tab. If the current tab has
  unsaved changes or an open editor window, the item opens in a new tab.
- Hold `Ctrl` while you select an item to always open it in a new tab.
- Middle-click a tab to close it.
- Right-click a tab to open the tab menu: **Close Tab**, **Close Other Tabs**, **Close All Tabs**,
  or **Save All**.

See [Editing Exemplar Properties](../lots/editing-properties) for the property table, the value
editors, and the save rules.

## Keyboard Shortcuts

| Key | Action |
|---|---|
| `Ctrl+F` | Focus the Resource List filter box |
| `Ctrl+Shift+F` | Focus the Category Tree filter box |
| `Ctrl+S` | Save the active Property Editor tab |
| `Ctrl+W` | Close the active Property Editor tab |
| `Ctrl+Q` | Quit SC4PIM-X |

## Create an Exemplar by Drag and Drop

1. Select **BAT Models** in the Category Tree.
2. Drag a `.SC4Model` from the Resource List onto a target category in the tree, for example
   *R$*, *CS$$*, *Prop*, or *Flora*.
3. Enter a name. SC4PIM-X creates a new `.SC4Desc` file with your GID.

The target category decides the result. A building category fills building properties. Prop and
Flora categories create prop or flora descriptors.

## Context Menu Actions

Right-click inside an open Property Page. The menu shows only the actions that apply to that
item type.

| Item type | Actions |
|---|---|
| Building | Create a growable or ploppable lot, recompute properties, open lots that use this building, edit submenu membership, edit transit switches, apply a transit preset, convert to a reward. |
| Lot | Open the Lot Editor, open the building exemplar, list dependencies, convert between plop and grow, recompute the growth stage, change the icon. |
| Prop or Model | Rebuild `OccupantSize` from the model, convert the resource key type, open lots that use this prop. |
| Any item | Copy, paste, delete, or add a property; add an item name or description; convert text to LTEXT. |

:::note
Copy, paste, delete, and add appear in the menu only when `bAdvancedUser = true` in
`config.toml`, or when you select a property row. See [Settings File](../reference/settings-file).
:::

## Keyboard Shortcuts on a Property Page

| Key | Action |
|---|---|
| `Ctrl+C` | Copy the selected property rows. |
| `Ctrl+V` | Paste the copied rows into the open exemplar. |
| `Delete` | Delete the selected property rows. |
| `Insert` | Add a property. |
| `Ctrl+Shift+A` | Select all lot objects except the building (lots only). |
