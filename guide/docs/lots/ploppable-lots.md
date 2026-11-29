---
title: Making a Ploppable Lot
---

# Making a Ploppable Lot

Ploppable lots appear in the game menus so players can place them manually.

## Step 1: Create the Building Exemplar

1. Select **Models** in the **Category Tree**.
2. Drag the `.SC4Model` onto a ploppable category (*Landmarks*, *Parks*, *Civic*, *Utilities*, or *Transit*).
3. Open the new `.SC4Desc` Property Page and verify Plop Cost, Monthly Cost, Effect values, and `OccupantGroups`.

## Step 2: Create the `.SC4Lot` File

1. Right-click inside the building's Property Page.
2. Select **Create a ploppable lot using this building**.
3. Set the lot **Width** and **Depth**.
4. Save the `.SC4Lot` file.
5. Right-click the lot's Property Page and select **Lot editor** to edit the lot and generate a menu icon.

## Convert Ploppable and Growable Lots

- To convert a ploppable lot to a growable lot, right-click the lot's Property Page and select the conversion command.
- To assign a ploppable building to a Submenus DLL menu, right-click its Property Page and select **Edit Building Submenus** or use the [Submenu Manager](../tools/submenus).
