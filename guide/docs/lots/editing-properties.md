---
title: Editing Exemplar Properties
---

# Editing Exemplar Properties

Double-click any item in the **Resource List** to open its Property Page. Each open item keeps
its own tab. The Save button turns on when you change a value.

<img src="/SC4PIM-X/img/manual/main-property-page.png" alt="Resource List and an open Property Page" className="manual-screenshot" />

## Property Table

The table shows one row per property:

| Column | Content |
|---|---|
| Name | The property name from `new_properties.xml`. |
| Name Value | The property ID in hexadecimal. |
| Data type | The value type, for example Uint32, Float32, or Boolean. |
| Rep | The property repetition number. |
| Value | The current value. |

The table also shows these sections at the top:

- **File name** and **TGI**.
- **Parent Cohort**. Use the right-click menu to change it or reset it.
- **Family properties**, when the exemplar belongs to a family.
- **Inherited properties**, from the parent cohort.
- **Related LTEXTs**, for the name and description entries.

Colours in the table:

| Colour | Meaning |
|---|---|
| Gold | Metadata rows (file name, TGI, parent cohort). |
| Red | A reference that does not resolve, for example a missing icon, LTEXT, or family. |
| Blue | Family section. |
| Grey | Inherited properties. |
| Green | Related LTEXT entries. |

## Edit a Value

1. Double-click a row to edit it.
2. SC4PIM-X opens the editor for that property type.

| Property shape | Editor |
|---|---|
| Single number | Number entry with the range check for the data type. |
| Boolean | Checkbox: **Enabled (True)**. |
| Named options | Dropdown with the names from `new_properties.xml`, plus a raw value box. |
| Fixed array | Table editor with one labelled row per value. TGI triples show Type, Group, and Instance. |
| Variable-length list | Table editor with Add, Edit, Delete, Up, and Down. |
| Demand pairs (`0x27812834` Capacity Satisfied, `0x27812840` Demand Satisfied, `0x27812841` Demand Created) | Pair editor. Each pair is a demand ID and an amount. The demand names come from `new_properties.xml`. |
| Pollution vector and effect pairs | Vector editor with one field per value. |
| Float32 x/y pairs | Curve editor with a plotted curve and a point editor. |
| Filling degree (`0x27812811`) | Recompute preview dialog. |
| `OccupantGroups` (`0xAA1DD396`) | OccupantGroups picker. |
| `Building Submenus` (`0xAA1DD399`) | Building Submenus picker. |
| Transit Switch Point (`0xE90E25A1`) | Transit Switch editor. See [Lot Properties and Transit](../lot-editor/lot-properties-and-transit). |

The OccupantGroups and Building Submenus pickers filter by name, show the known labels, and
accept a hand-typed hexadecimal ID.

A Float32 property that holds x/y pairs opens the curve editor. It plots the points and lets you add,
edit, or remove a point.

<img src="/SC4PIM-X/img/manual/curve-editor.png" alt="Curve editor for a Float32 x/y property" className="manual-screenshot manual-screenshot--medium" />

Two shortcuts use the same picker with a limited set of values:

- **Tileset selector**: shows only the tileset groups. Use it on a building in an industry category.
- **CAM Stage**: shows only the CAM stage groups.

<img src="/SC4PIM-X/img/manual/occupant-groups.png" alt="The OccupantGroups dialog" className="manual-screenshot manual-screenshot--medium" />

<img src="/SC4PIM-X/img/manual/building-submenus-picker.png" alt="The Building Submenus picker" className="manual-screenshot manual-screenshot--medium" />

## Copy, Paste, Add, and Delete Properties

Use the right-click menu or these keys:

| Key | Action |
|---|---|
| `Ctrl+C` | Copy the selected rows. |
| `Ctrl+V` | Paste the copied rows into the open exemplar. |
| `Delete` | Delete the selected rows. |
| `Insert` | Add a property. Choose it from the property list. |

These menu items appear when `bAdvancedUser = true` in `config.toml`.

## Text and LTEXT

Use the right-click menu for name and description text:

- **Add Item Name** and **Add Item Description**: create a plain text property.
- **Convert Item name/Exemplar name to LTEXT – multilingual**: replace the text property with an
  LTEXT reference.
- **Add User Visible Name Key LTEXTs** and **Add Item Description Key LTEXTs**: add entries for
  one language from the submenu.
- Double-click a row in **Related LTEXTs** to edit that text.

:::warning
An edited LTEXT is saved at once. The Property Page Save button does not control it.
:::

## Save Changes

1. Click **Save** at the bottom of the Property Page.
2. Use **Compress on save** to QFS-compress this exemplar. Other entries in the same package do
   not change. The box shows the real result: a small entry can stay uncompressed.

SC4PIM-X cannot write these game files: `simcity_1.dat` to `simcity_5.dat`, `ep1.dat`,
`sounds.dat`, `intro.dat`, and `loteditor.dat`. Save your work to your own package.

When you save a `.SC4Lot` file that holds one lot, SC4PIM-X names the file from the lot name and
the Instance ID, and removes the old file.

## Checks Before Release

1. Add an item name and description as LTEXT.
2. Rebuild Occupant Size (`0x27812810`) from the model if the model size changed.
3. Check the dependencies of the lot. See [Dependency Scanner](../tools/dependencies).
4. Open the lot in the Lot Editor and check the icon.
