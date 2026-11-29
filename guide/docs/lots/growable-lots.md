---
title: Making a Growable Lot
---

# Making a Growable Lot

## Step 1: Create the Building Exemplar

1. Select **Models** in the **Category Tree**.
2. Find the `.SC4Model` in the **Resource List**.
3. Drag the model onto a growable category (*R$*, *R$$*, *R$$$*, *CS$*, *CS$$*, *CS$$$*, *CO$$*, *CO$$$*, *I-A*, *I-D*, *I-M*, or *I-HT*).
4. Enter the **Filling Degree** (between `0.1` and `1.0`). Use `0.5` for average shapes, `0.3` for narrow towers, and `0.7` to `0.8` for solid blocks.
5. Click **OK** to generate the `.SC4Desc` file.

SC4PIM-X calculates occupants, pollution, utility demand, worth, and flammability from the model volume multiplied by the Filling Degree.

## Step 2: Recompute Properties (Optional)

To change the Filling Degree or rebalance an existing building:

1. Open the building's Property Page.
2. Right-click the property table and select **Recompute properties as…**.

<img src="/SC4PIM-X/img/manual/recompute-preview.png" alt="Preview Recomputed Properties dialog" className="manual-screenshot" />

3. Change **Filling degree** to update the preview values.
4. Select or clear checkboxes for individual properties.
5. Click **Apply selected** or **Apply all**.
6. Click **Save** on the Property Page.

## Step 3: Create the `.SC4Lot` File

1. Right-click inside the building's Property Page.
2. Select **Create a growable lot using this building**.
3. Set the lot **Width**, **Depth**, and **Growth Stage**.
4. Save the new `.SC4Lot` file.
5. Right-click the lot's Property Page and select **Lot editor** to decorate the lot.

:::note
Every tile on a growable lot must have a **Base Texture**. The building exemplar must also include at least one Tileset in `OccupantGroups`.
:::
