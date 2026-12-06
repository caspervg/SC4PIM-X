---
title: T21 Recipes
---

# T21 Recipes

These recipes use the Maxis T21s of the straight road tile `0x00004B00`. The same steps apply to
plugin T21s and other tiles.

## Change the Props of a Maxis T21

Example: replace the planters of `Prop_RoadEvenAll$MH-Niceflora2` with trees. This T21 puts
planters and street lights on straight roads next to medium- and high-wealth commercial zones.

1. Select **Network Lots (T21)** in the category tree.
2. Type `Niceflora2` in the filter field, and double-click the T21.
3. Right-click the property table and click **Copy T21…**.
4. Select **Change it: a copy with the same ID**. Keep the suggested file
   `zzz_Prop_RoadEvenAll$MH-Niceflora2_Override.dat`. Click **OK**.
5. Right-click the property table of the copy and click **Visual T21 Editor**.
6. Select the planters and delete them. Add trees from the **Library**.
7. Click **R0** to **R3** and **Flipped**. Make sure that the trees stay off the lanes in each
   view. Turn on **SC4Path** to see the lanes.
8. Click **Save**.

In the game, the new props appear on road tiles that the game builds after the change. See
[Test a T21 in the Game](#test-a-t21-in-the-game).

## Take the Props of a Maxis T21 out of the Game

1. Open **Copy T21…** for the T21, as in the recipe above.
2. Select **Remove it from the game: an empty copy with the same ID**. Click **OK**.

The game can still pick the empty T21. On these tiles, the road shows no props. Other T21s that
match the same tile still appear. See
[Remove It from the Game](./new-and-copy#remove-it-from-the-game).

## Add Variety to a Road

1. Open **Copy T21…** for a Maxis street-tree T21.
2. Select **Add a new T21: a copy with a new ID**. Click **OK**.
3. Open the copy in the T21 Editor. Replace the trees with a different tree type. Click **Save**.
4. Look at **Picked: 1 of n**. The value is one higher than for the original, because the two
   T21s now compete on the same tiles.
5. Turn on **Show the neighbouring tiles** and select **Straight run**. Click **Reroll** some
   times. Both T21s appear along the road at random.

## Put Props on Alternate Tiles

Example: trees on every fourth tile, and street lights on the three tiles between.

1. Make a new T21 for the road tile, or copy one. See [New T21](./new-and-copy#new-t21).
2. Open the T21 in the T21 Editor. In **Placement pattern**, set **Repeats every:** to `4x4` and
   click **Diagonal**.
3. Add the trees. Click **Save**.
4. Click **New T21 for the Other Cells…** on the T21 toolbar. Click **OK**.
5. In the new T21, delete the trees and add the street lights. Click **Save**.
6. Turn on **Show the neighbouring tiles** and select **Block 4x4**. The tiles where the game
   picks one of your two T21s show the trees on the diagonal and the lights on the other cells.

Other T21s of the tile still compete on each tile. To have only your two T21s, remove or change
the other T21s of the tile with overrides.

## Limit a T21 to Rich Commercial Streets

1. Open the T21 and click **T21 Properties…**.
2. Click **No zones**. Select **Commercial** → **Medium** and **High**.
3. In **Wealth next to the tile**, select only **$$** and **$$$**.
4. Click **OK** and **Save**.
5. In the T21 Editor, turn on **Show the neighbouring tiles**. Set **West/North:** to `C-High`
   and `$$$`. The panel shows `this T21: 1 of n`.
6. Set both sides to `R-Low` and `$`. The panel shows `this T21 not placed:` and the reasons.

Remember that the wealth comes from buildings. A new commercial street gets this T21 only after
`$$` or `$$$` buildings grow next to it.

## Find T21s for a Zone

To find all T21s that can appear next to farms:

1. Select **Network Lots (T21)** in the category tree.
2. Right-click the **Zones** column header.
3. Click **None** in the filter. Then select `Ag`.

The list shows each T21 with `Ag` in its zones, also the T21s with `All` zones.

## Check Plugins for Broken T21s

1. Click **T21 → T21s per Tile…**.
2. Set the filter to **Tiles with errors**.
3. Select a tile. The T21s with errors show in red, with the reason in **Errors**.
4. Select a T21 and click **Open in T21 Editor** to fix it.

In the main window, the scope filter **Errors Only** gives the same T21s as one list.

## Test a T21 in the Game

The game picks a T21 for a tile when it builds the tile, and checks the tile again only when the
area changes. See [When the Game Checks a Tile](./game-rules#when-the-game-checks-a-tile).

1. Close SimCity 4 before you save the `.dat` file. The game reads the plugins only at start.
2. Start the game and load a city.
3. Build a new road. Do not test on an existing road, because its tiles keep their props.
4. Zone the cells along the road to the zones of the T21.
5. Wait until buildings grow, if the T21 needs a wealth other than none.
6. Look at the road in all four rotations of the camera.

When the T21 does not appear, open the tile in the T21 Editor with the same zone, wealth and
rotation. The neighbourhood panel shows the reason.
