---
title: T21s per Tile and the Tile Picker
---

# T21s per Tile and the Tile Picker

A network tile often has many T21s. **T21s per Tile** shows, for each tile ID, all its T21s, the
chance that the game picks each of them, and the T21s with errors. The **Network Tile Picker**
finds a network tile by its picture.

## T21s per Tile

Click **T21 → T21s per Tile…** in the main window. In the T21 Editor, click **Picked: 1 of n** or
**Errors (n)** on the T21 toolbar. The dialog then opens at the tile under preview.

<img src="/SC4PIM-X/img/manual/t21s-per-tile.png" alt="T21s per Tile for the Maxis straight road 0x00004B00, with 74 T21s" className="manual-screenshot" />

To change the size of an area, drag the bar between the areas.

### Controls

| Control | What it does |
|---|---|
| Search field | Shows only the tiles whose tile ID, T21 name or file name contains the text |
| Filter | **All tiles**, **Tiles with errors**, or **Tiles where the game picks at random** (tiles where two or more T21s can match the same tile) |
| Summary | The number of tile IDs in the list, and the number of T21s with errors |
| Tile list | One row per tile ID: **Tile ID**, **T21s** (the number of T21s), **Picked** (the worst chance of one T21 on this tile), **Errors** (the number of T21s with errors) |
| T21 list | The T21s of the selected tile: **Name**, **Picked**, **Status**, **Errors**, **File**. A T21 with errors shows in red. |
| **Pattern cells** | The pattern of all T21s of the tile. See below. |
| **Open in T21 Editor** | Closes T21s per Tile and opens the selected T21 in the [T21 Editor](./t21-editor). Double-click a T21 to do the same. |
| **Copy T21…** | Opens [Copy T21](./new-and-copy#copy-a-t21) for the selected T21 |

Click a column header of the tile list or the T21 list to sort the list by that column. Click
the same header again to sort in the other direction. The selected tile or T21 stays selected.
When you sort the T21 list by **Picked**, the T21s marked `never` come last.

### The Picked Column

`1 of n` is the largest number of T21s that can match one tile together with this T21. On such a
tile, the game picks this T21 with a chance of 1 in n. On other tiles the chance can be better.

`never` means that the T21 has an error, and the game never places it.

The value counts every combination of pattern cell, zone, wealth, rotation, flip and slope. Two
T21s that never match the same tile do not compete. For example, the T21s of the straight road
`0x00004B00` have 1 of 13 at most, but the tile has 74 T21s. Most of them are for other zones,
wealths or pattern cells.

Overlap is not an error. Maxis uses it on purpose for variety.

### Pattern Cells

The grid shows the city cells of one full repeat of all patterns of the tile. For 4x4 patterns,
this is a 4x4 grid. When a 3x3 and a 4x4 pattern are on the same tile, the grid is 12x12. A T21
with errors is not in the grid, because the game never places it.

- The number in a cell is the number of T21s whose pattern includes the cell.
- Grey: no T21. Green: one T21. Blue: two or more T21s.
- A white border marks the cells of the selected T21.

The count includes only the pattern. Zone, wealth, rotation and flip can still keep a T21 off a
cell. Hold the pointer over a cell to see its coordinates and the count.

In the screenshot, the selected T21 `Prop_RoadEvenAll$MH-Niceflora2` uses the four diagonal
cells. 36 T21s share these cells. The other cells have 1, 2 or 37 T21s.

### Errors

A T21 has an error when the game never places it, or when it crashes the game:

| Error | Cause | Fix |
|---|---|---|
| `tile ID 0 removes the T21 from the game` | One of the tile IDs (`0xC9A5A1BE`) is 0. The game does not load the T21. | Open **T21 Properties** and click **OK**. The dialog removes tile ID 0. |
| `pattern size 0 causes the game to crash` | Pattern size (`0xCA81B8D4`) is 0. The game divides by it. | Set **Repeats every** to a size from 1x1 to 4x4 |
| `pattern size larger than 4 does not work` | Pattern size (`0xCA81B8D4`) is larger than 4. The pattern has only four rows. | Set **Repeats every** to a size from 1x1 to 4x4 |
| `a file that loads later has the same TGI` | Another file has a T21 with the same type, group and instance. The game uses only the copy that loads last. | Remove one copy, or give this T21 a new instance ID |
| `zone list is empty` | No zone is selected | Select one or more zones |
| `wealth list is empty` | No wealth is selected | Select one or more wealths |
| `no rotation is permitted` | All four rotation bits are off | Select one or more rotations |
| `pattern is empty` | No pattern cell is on in the grid | Turn on one or more cells |
| `slope range is empty` | Min slope is larger than max slope | Set min to a value below max |

The error `a file that loads later has the same TGI` is correct for an override: the original
T21 then shows it on purpose. The game loads the base-game files first, then the plugins in
alphabetical order. A file whose name starts with `zzz` loads after most other plugins.

## Network Tile Picker

The **Network Tile Picker** shows all network tiles of the loaded files as pictures. It opens
from **Change Tile…** in the T21 Editor, and from **Add…** and **Change…** in
[T21 Properties](./t21-properties).

<img src="/SC4PIM-X/img/manual/t21-tile-picker.png" alt="The Network Tile Picker with the Maxis rail and road tiles" className="manual-screenshot manual-screenshot--medium" />

| Control | What it does |
|---|---|
| Search field | Shows only tiles whose tile ID, puzzle piece name or `.dat` file name contains the text. The first search reads the piece names, which can take a few seconds. |
| Kind | **All tiles**, **Flat textures (FSH)** or **3D models (S3D)** |
| **Has SC4Path** | Shows only tiles with a path file |
| **Has T21s** | Shows only tiles that have one or more T21s |

Each tile card shows the picture, the tile ID, the kind, `Path` when the tile has an SC4Path, and
the number of T21s.

Click a tile to see its details in the status line: the tile ID, the puzzle pieces that put it in
the city, the kind, the texture variations, the number of T21s, and the file. Double-click a
tile, or click **OK**, to select it.

The picker shows each tile once. The zoom levels and texture variations of a tile have their
own instance IDs, but T21s always use the base ID.
