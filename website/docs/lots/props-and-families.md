---
title: Props, Flora & Families
---

# Props, Flora & Families

## Create Props and Flora

1. Drag a `.SC4Model` from **Models** onto **Prop** or **Flora** in the **Category Tree**.
2. Open the new `.SC4Desc` Property Page and set optional properties:
   - **Light (`0x27812810`)**: Enables night lighting if the model contains night textures.
   - **Orient to Slope (`0x27812820`)**: Tilts the prop to match terrain slope.
   - **Appearance Zooms Flag**: Sets which zoom levels render the prop.
   - **Prop Time of Day (`0x2781284F`)** and **Simulator Date Start / Duration**: Controls timed and seasonal visibility.

## Inspect a Prop Pack

- In the main window, select **Props** in the **Category Tree** and filter the **Resource List** by the pack filename.
- In **LE-X**, set the Asset Catalog to **Library → Props** and search by filename to view thumbnails for all props in the pack.

## Create and Use Families

A Family assigns a shared Family ID (`0x27812870`) to multiple buildings or props. SimCity 4 selects one random member from the family each time the lot appears in-game.

1. Open a building or prop Property Page.
2. Right-click the property table and select **Add to a family**.
3. In **LE-X**, set the Asset Catalog filter to **Families** to place the family on a lot.
4. Hover over a family card to preview all members. Select a placed family on the lot to switch preview variations in the **Inspector**.
