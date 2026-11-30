---
title: Making a Growable Lot
---

# Making a Growable Lot

A growable lot develops in the game over time. The building exemplar defines the purpose, the
wealth or industry type, and the values for each stage.

## Step 1: Create the Building Exemplar

1. Select **BAT Models** in the Category Tree.
2. Find the `.SC4Model` in the Resource List.
3. Drag the model onto a growable category: *R$*, *R$$*, *R$$$*, *CS$*, *CS$$*, *CS$$$*,
   *CO$$*, *CO$$$*, *I-A*, *I-D*, *I-M*, or *I-HT*.
4. Enter a name for the new exemplar.
5. Enter the **Filling degree**. The value must be 0 or higher. The dialog starts at `0.5`.
6. Click **OK**. SC4PIM-X writes a `.SC4Desc` file.

SC4PIM-X uses the category rules in `new_properties.xml`. It calculates the volume from the
model size multiplied by the filling degree, then fills occupants, pollution, utility demand,
worth, flammability, and stage values.

Use these guide values for the filling degree:

| Shape | Filling degree |
|---|---|
| Average building | 0.5 |
| Narrow tower | 0.3 |
| Solid block | 0.7 to 0.8 |

## Step 2: Recompute Properties (Optional)

Use this dialog to change the filling degree or to rebalance an existing building.

1. Open the building's Property Page.
2. Right-click the property table and select **Recompute properties as…**. The menu shows the
   current category.
3. Enter a new **Filling degree** and press Enter. The table updates.
4. Review the rows. Each row shows the property, the current value, and the recomputed value.

<img src="/SC4PIM-X/img/manual/recompute-preview.png" alt="Preview Recomputed Properties dialog" className="manual-screenshot" />

| Status | Meaning |
|---|---|
| Add | The property does not exist yet. |
| Update | The recomputed value differs from the current value. |
| Remove | The category rules produce no value for this property. |
| Unchanged | The value stays the same. |

5. Select or clear the checkboxes. Use **Select all** or **Select none**. Use **Show unchanged**
   to hide rows that do not change.
6. Click **Apply selected** or **Apply all**.
7. Click **Save** on the Property Page.

## Step 3: Create the `.SC4Lot` File

1. Right-click inside the building's Property Page.
2. Select **Create a growable lot using this building**.
3. Set the lot **Width** and **Depth**. The dialog starts at the minimum size for the model.
4. Set the **Stage**. The dialog suggests a stage for the lot size and the building purpose.
5. Click **OK**. Save the new `.SC4Lot` file.
6. Right-click the lot's Property Page and select **Lot editor** to decorate the lot.

## Step 4: Check the Growth Stage

If you change the lot size after creation, recompute the stage:

1. Open the lot's Property Page.
2. Right-click the property table and select **Recompute stage for this growable lot**.
3. Select the stage and confirm. SC4PIM-X updates the stage property and the zoning property.

## What The Game Uses

- SC4PIM-X writes one lot object for each tile. Each object carries a base texture ID taken from the
  `STAGEvsDENSITY` table in `new_properties.xml`, for the purpose and wealth of the category. A plop lot
  uses the `None` row. You can change a tile, or set no base texture, in the Lot Editor.
- The category definition writes the four Maxis tileset values in `OccupantGroups` (`0x2000` to `0x2003`).
  A building only grows when its tileset is active in the Building Style Control panel.
- The stage you set here is the maximum stage for the lot. The game grows the lot only when the city
  reaches that stage. Maxis uses eight stages for residential and commercial, and three for industrial.
  Mods can add more.
- The stage suggestion is the building capacity divided by the tile count, compared with the ratio table.
  Example: an R$ building with a capacity of 50 on a 1x1 lot gives stage 6.

Sources: [Growth Stage](https://wiki.sc4evermore.com/growth-stage),
[Tileset](https://wiki.sc4evermore.com/tileset), and
[Building Style Control](https://wiki.sc4evermore.com/building-style-control) on the SC4 Encyclopaedia.
