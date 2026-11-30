---
title: Making a Ploppable Lot
---

# Making a Ploppable Lot

A ploppable lot appears in a game menu. The player places it by hand. The building exemplar
defines the cost, the effect, and the menu entry.

## Step 1: Create the Building Exemplar

1. Select **BAT Models** in the Category Tree.
2. Drag the `.SC4Model` onto a ploppable category: *Landmarks*, *Parks*, *Civic*, *Utilities*,
   or *Transit*.
3. Enter a name for the new exemplar.
4. Open the new `.SC4Desc` Property Page and check these values:

| Property | What it controls |
|---|---|
| Plop Cost | The price the player pays. |
| Monthly Cost | The running cost. Some categories produce zero. |
| Effect | The effect on nearby zones. Use the pair editor to add each type/amount pair. |
| `OccupantGroups` (`0xAA1DD396`) | The game menu, the building type, and the reward group. |
| Item order | The position in the menu. SC4PIM-X uses the values in `config.toml`. |

## Step 2: Create the `.SC4Lot` File

1. Right-click inside the building's Property Page.
2. Select **Create a plopable lot using this building**.
3. Set the lot **Width** and **Depth**. The dialog starts at the minimum size for the model.
4. Click **OK**. Save the new `.SC4Lot` file.
5. Right-click the lot's Property Page and select **Lot editor** to decorate the lot and create
   the menu icon.

SC4PIM-X names new lot files from the lot type, the size, and the exemplar name. A plop lot is
named `PLOP_<width>x<depth>_<name>.SC4Lot`.

## Step 3: Add the Menu Icon

A menu icon is a 176 × 44 pixel image with four states: disabled, normal, hovered, and pressed.

1. Open the Lot Editor for the lot.
2. Click **Lot icon** on the toolbar to preview the icon from the current lot view.
3. Click **Update lot icon** to save it, or use **Change Icon** on the lot's Property Page to
   build an icon from a picture or a template.

See [Icon Maker and Templates](../tools/icon-maker).

## Convert Between Ploppable and Growable

Use the conversion wizard for a full check before you write a file:

1. Open the lot's Property Page, or the building's Property Page.
2. Right-click the property table and select **Convert lot and building as…**.
3. Choose the target category, the output mode, and the name.

See [Convert a Lot and Building](./convert-lot-and-building).

The short path on a ploppable lot is **Create an similar growable lot from this plopable**. SC4PIM-X
then asks for a growable category. It keeps the model, the filling degree, and the lot size. It
removes transit-switch rows, because a growable transit-enabled lot cannot redevelop correctly.

## Mark a Building as a Reward

1. Open the building's Property Page.
2. Right-click the property table and select **Turn into a reward**.

SC4PIM-X adds the reward group to `OccupantGroups` and adds the city exemplar reference. This
makes the building appear as a reward in the game.
