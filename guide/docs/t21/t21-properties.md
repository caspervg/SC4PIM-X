---
title: T21 Properties
---

# T21 Properties

The **T21 Network Lot Properties** dialog shows all placement rules of a T21 in one window.
Use it in place of the property table, where the rules are raw numbers and byte lists.

<img src="/SC4PIM-X/img/manual/t21-properties.png" alt="The T21 Network Lot Properties dialog for a Maxis street-tree T21" className="manual-screenshot manual-screenshot--medium" />

## Open the Dialog

Do one of these steps:

- In the T21 Editor, click **T21 Properties…** on the T21 toolbar.
- Double-click a T21 in the list. Then right-click the property table and click
  **T21 Properties…**.

Click **OK** to write the rules to the T21. The T21 Editor, the T21 list and the summary show the
change at once. The T21 is saved to its file only when you click **Save**.

For a read-only T21, all controls are disabled, a line at the top tells why, and the dialog has
**Close** instead of **OK** and **Cancel**. For a base-game T21, click **Copy T21…** to make a copy
in your Plugins folder, and change the copy. A base-game T21 that a plugin file replaces has no
**Copy T21…** button: change the T21 that replaces it. See
[New, Copy, Override and Remove](./new-and-copy).

## Name and Network Tiles

| Control | What it does | Property |
|---|---|---|
| **Name:** | The name of the T21 in SC4PIM-X and in other tools. The game does not show it. | Exemplar Name (`0x00000020`) |
| Tile list | The network tile IDs where the T21 can appear | Network tile IDs (`0xC9A5A1BE`) |
| **Add…** | Opens the [Network Tile Picker](./tiles-and-picks#network-tile-picker) and adds the tile that you select | |
| **Change…** | Opens the picker and replaces the selected tile ID | |
| **Type IDs…** | Type or paste the tile IDs. Use hex (`0x00004B00`) or decimal, separated by commas, semicolons or spaces. The dialog does not accept tile ID `0`, because it removes the T21 from the game. To remove a T21, use [Remove It from the Game](./new-and-copy#remove-it-from-the-game). | |
| **Remove** | Removes the selected tile ID. A T21 must keep one tile ID. | |

Below the list, a thumbnail shows the selected tile. The label tells if the tile is a
**Flat texture (FSH)** or a **3D model (S3D)**, and if it has an SC4Path. **Not found in the loaded
files** means that no loaded file has this tile. **Preview variation:** selects the texture
variation of the thumbnail.

A tile is a 3D model when its tile exemplar has a model property (RKT). SC4PIM-X reads the tile
exemplars of all networks. For example, the NAM puts the RHW tiles in the Dirt Road group.

To make the dialog larger, drag its border. The tile list and the pattern grid grow with it.

Use more than one tile ID when the props fit more tiles, for example the same straight road in
different texture sets. Each tile ID gets the same props and rules.

## Tile Rotations

Select the rotations **0** to **3** in which the T21 can appear. The game never places the T21
on a tile in a rotation that is clear. Property: Rotations (`0xEC3BD470`), one bit per rotation.

Clear a rotation when the props do not fit the tile in that rotation. For example, a sign that
must face the traffic on a one-way road.

## Flipped Tiles

| Option | Property value | The T21 appears on |
|---|---|---|
| **Flipped and unflipped** | `0` | All tiles |
| **Flipped only** | `1` | Mirrored tiles only |
| **Unflipped only** | `2` | Tiles that are not mirrored |

Property: Flips (`0xCC3E4755`). Use **Unflipped only** together with a second T21 for
**Flipped only** when the props need a different layout on a mirrored tile.

## Placement Pattern

| Control | What it does |
|---|---|
| **Repeats every:** | The size of the grid, from `1x1` to `4x4`. Property `0xCA81B8D4`. |
| Grid | Click a cell to turn it on or off. The top row is north, the left column is west. Property `0x49D55951`, one byte per row. |
| **All** | Turns on all cells |
| **Checker** | Turns on every second cell, as on a chess board |
| **Diagonal** | Turns on the cells from the top-left to the bottom-right corner |
| **Invert** | Turns on the cells that are off, and turns off the cells that are on |
| **Clear** | Turns off all cells |

The tooltip of the grid shows the pattern bytes. See
[The Placement Pattern](./game-rules#the-placement-pattern) for how the grid repeats across the
city.

## Zones Next to the Tile

Select the zones next to the tile where the T21 can appear. Property: Zone types (`0x88EDC793`).

The zones are in groups: **Unzoned**, **Residential**, **Commercial**, **Industrial**, **Other
zones** and **Plopped buildings**. Click a group check box to select or clear all
zones of the group. A group check box with a dash shows that some zones of the group are
selected.

**All zones** selects all 16 zone values. **No zones** clears them all.

See [Zone of a Tile](./game-rules#zone-of-a-tile) for how the game finds the zone of a tile.

## Wealth Next to the Tile

Select **None**, **$**, **$$** and **$$$**. Property: Wealth types (`0x88EDC795`).

The wealth comes from the buildings next to the tile, not from the zoning. Keep **None**
selected if the T21 must also appear before the buildings grow. See
[Wealth of a Tile](./game-rules#wealth-of-a-tile).

## Slope

Select **Only on slopes between:** and set **Min:** and **Max:**. The T21 then appears only on
tiles with a slope in this range. Properties: `0xAA120972` and `0xAA120973`.

When the check box is clear, the dialog removes these properties. The game then uses `0` to
`64`, which includes all tiles.

## Checks on OK

When you click **OK**, the dialog checks the rules:

- A T21 without a tile ID is not accepted.
- When a rule keeps the T21 out of the game, for example no zones or an empty pattern, the
  dialog lists the reasons. Click **Yes** to keep the settings, or **No** to go back.
