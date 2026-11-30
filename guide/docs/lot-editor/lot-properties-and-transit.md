---
title: Lot Properties and Transit
---

# Lot Properties and Transit

This page covers the Lot Properties dialog, the Inspector, transit tiles, the SC4Path picker, and
the transit switch tools.

## Lot Properties

Click **Lot Properties** on the LE-X toolbar, or open it from a lot's Property Page.

<img src="/SC4PIM-X/img/manual/lot-properties.png" alt="Lot Properties dialog" className="manual-screenshot" />

| Section | What you set |
|---|---|
| **Size** | Width and Depth, from 1 to 31 tiles. |
| **Corners (road access)** | Which edges need a road: Front, Left, Right, Behind. |
| **Foundation** | The slope Threshold, the Lot Foundation, and the Retaining Wall. |
| **Elevation Change** | Lot Max and Lot Min slope limits. |
| **Growth Stage** | Shows the current stage of the lot. |

The Retaining Wall field shows the current value. If the value is not in a loaded package, the
field shows the raw ID. Use **Custom (edit raw value)…** to set another wall.

Click **OK** to apply the changes to the open lot.

:::note
SC4PIM-X stops a smaller lot when an object would fall outside it. Move or delete those objects
first. The dialog lists the affected counts by object type.
:::

## Inspector

<img src="/SC4PIM-X/img/manual/le-inspector.png" alt="The Inspector" className="manual-screenshot manual-screenshot--narrow" />

With no selection, the Inspector shows the **Lot summary**: the lot size and the number of
buildings, props, textures, flora, water or land tiles, and transit objects.

Select an object to edit it:

| Field | Content |
|---|---|
| Name, Type, ID, File | The asset reference. |
| Position, Height, Bounds | Where the object sits. |
| Rotation, Facing | The object direction (N, E, S, W). |
| Family variations | The member to preview for a placed family. |
| Warnings | A broken reference, for example an SC4Path with parser problems. |

Click **Apply** to write the change to the lot.

## Transit Tiles

1. Select **Transit mode (`E`)**.
2. Click tiles in the 2D view to place transit objects (type-7 lot objects).
3. Select a transit tile and edit it in the Inspector.

| Field | Content |
|---|---|
| Network type | Road, Rail, Highway, Street, Pipe, Powerline, Avenue, Subway, Light rail, Monorail, One-way road, Dirt road, Ground highway. |
| Facing | The tile orientation (N, E, S, W). |
| Direction preset | A named value such as North-south, East-west, a tee, or a 4-way intersection. |
| Edge directions | One two-digit value per edge: N, W, S, E. Each edge accepts `00`, `01`, `02`, `03`, `04`, or `FF`. |
| Direction hex | The packed 32-bit value. |
| Neighbour tile rules (`Rep14`) | The extra per-tile value. |
| SC4Path ID (`Rep16`) | The path this tile uses. Use **Pick…** to choose one, or **Clear**. |

The status line shows how many transit objects you selected. When nothing is selected, the panel
shows the placement defaults for new tiles.

## Pick an SC4Path

Open the picker from the transit panel (**Pick…**). It lists every SC4Path in the loaded files.

<img src="/SC4PIM-X/img/manual/sc4path-picker.png" alt="SC4Path picker" className="manual-screenshot" />

1. Filter by transport type or by an IID prefix.
2. Use the preview column to see the elevation change of each path.
3. Select a row, or type a hexadecimal IID and use **Use this IID**.
4. Click **OK**. The picker reports how many paths match the filter.

## Transit Switch Editor

A transit switch lets a Sim change travel type inside a building. Open the editor from a building's
Property Page: right-click the property table and select **Edit Transit Switches…**, or double-click
the Transit Switch Point property (`0xE90E25A1`).

<img src="/SC4PIM-X/img/manual/transit-switch-editor.png" alt="Transit Switch editor" className="manual-screenshot manual-screenshot--medium" />

| Field | Meaning |
|---|---|
| Direction flag | `0x81` Outside-to-Inside, or `0x82` Inside-to-Outside. |
| Edges allowed | North, East, South, West. At least one edge must be checked. |
| Travel from / Travel to | Walk, Drive Car, Ride Bus, Ride Train, Freight Truck, Freight Train, Ride Subway, Ride El Train, Ride Monorail. |
| Transit Switch Entry Cost (`0xE90E25A2`) | Seconds per tile. |
| Transit Switch Traffic Capacity (`0xE90E25A3`) | The traffic capacity. |

Use **Add row…**, **Edit row…**, **Duplicate row**, and **Delete row**. Turn on **Edit raw hex
bytes** to edit the whole byte array. A row with bytes outside the known values is marked as expert
data; edit it in the raw field.

Click **Apply preset…** to fill the rows from a preset.

## Transit Switch Preset Wizard

Open it from a building's Property Page with **Apply Transit Switch Preset…**.

<img src="/SC4PIM-X/img/manual/transit-preset-wizard.png" alt="Transit Switch Presets wizard" className="manual-screenshot manual-screenshot--medium" />

1. Select a base network under **Transportation**.
2. Select the lot orientation:
   - **Proximity**: the network is beside the lot. All edges are open.
   - **On-top, W–E through traffic**: through traffic runs west to east.
   - **On-top, N–S through traffic**: through traffic runs north to south.
3. Select the additional functions. You can force walk-to-subway switches, and you can override the
   traffic capacity with a fixed value.
4. Read the preview table. It shows what the wizard will write.
5. Click **Apply**.

The wizard writes only the transit properties. Your other values stay as they are. The exemplar needs
an Occupant Size before you can apply a preset.

:::note
Presets come from `assets/transit_switch_presets.toml`. If no preset exists for a combination, the
wizard reports it.
:::
