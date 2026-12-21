---
title: The T21 Editor
---

# The T21 Editor

The T21 Editor is the Lot Editor (LE-X) with extra controls for T21s. It shows the props and
flora of the T21 on the real network tile. You can move, add and remove props as on a normal
lot, preview the tile in each rotation, and show the neighbouring tiles with the T21s that the
game picks on them.

<img src="/SC4PIM-X/img/manual/t21-editor.png" alt="The T21 Editor with Prop_RoadEvenAll$MH-Niceflora2 on a straight road between high-wealth commercial zones" className="manual-screenshot" />

## Open the Editor

Do one of these steps:

- Select **Network Lots (T21)** in the category tree. Double-click a T21 in the list.
- Right-click the property table of a T21 and click **Visual T21 Editor**.
- In [T21s per Tile](./tiles-and-picks), select a T21 and click **Open in T21 Editor**.
- In the T21 Editor, double-click a neighbouring tile. See
  [Open the T21 of a Neighbouring Tile](#open-the-t21-of-a-neighbouring-tile).
- Make a T21 with **T21 → New T21…**. The editor opens with the new T21.

The editor opens in its own window. The title bar shows **T21 Editor –** and the T21 name.

The line above the toolbar shows the T21 name, its status (for example **Base** or **Override**,
see [The T21 List](./overview#the-t21-list)) and its file. The T21 toolbar below it shows the tile
under preview, its rotation and its flip.

## Edit the Props

The prop and flora tools are the tools of the Lot Editor. See:

- [Lot Editor Overview](../lot-editor/overview) for the views, selection and the toolbar.
- [Catalog and Plopping](../lot-editor/catalog-and-plopping) to add props and flora.
- [Preview and Context](../lot-editor/preview-and-context) for the time of day and the
  lighting.

The **Assets** panel on the left shows the props and flora of the T21 under **Current lot**. Use
**Library** to find other props.

The editor shows the props in the frame of the tile under preview. When you move a prop in
rotation 1 or on a flipped tile, the editor converts the position back to the T21 frame. The
game then shows the prop at the same place in every rotation and flip of the tile.

Click the **Save** button (floppy disk) on the toolbar to save the T21 to its file.

A T21 in a base-game file, for example `SimCity_1.dat`, is read-only. A yellow line above the T21
toolbar then tells you so, and the editor does not move, add or remove its props. Click
**Make an Editable Copy…** on that line to copy the T21 to your Plugins folder. Select
**Change it** or **Add a new T21** (see [New, Copy, Override and Remove](./new-and-copy)). The
editor then shows the copy, in the same neighbourhood, and you can edit it.

You can edit a **Shadowed** T21 in a plugin file, for example the RHD and LHD versions of one T21.
It opens in its own tab, apart from the T21 that replaces it. The yellow line tells you that the
game does not use this copy while the other file loads later. A base-game T21 that a plugin file
replaces stays read-only.

## T21 Toolbar

<img src="/SC4PIM-X/img/manual/t21-editor-toolbar.png" alt="The T21 toolbar of the T21 Editor" className="manual-screenshot" />

| Control | What it does |
|---|---|
| **Tile:** | Selects the tile ID under preview. The list has all tile IDs of the T21. The T21 applies to each of them with the same rules. |
| **Change Tile…** | Opens the [Network Tile Picker](./tiles-and-picks#network-tile-picker). The tile that you select replaces the tile ID under preview in the T21. The other tile IDs stay. |
| **Preview as: R0 R1 R2 R3** | Shows the tile in rotation 0 to 3. A rotation that the T21 does not permit has a crossed-out label. The game never places the T21 in that rotation. |
| **Flipped** | Shows the tile flipped (mirrored). The game mirrors the props on a flipped tile. |
| **Variation:** | Selects the texture variation of the tile. The list has only the variations that the tile has. With the neighbouring tiles on, the zone and wealth select the variation, and the list is disabled. When the tile does not have that variation, the editor shows variation 0. |
| **SC4Path** | Shows the paths of the tile: cars, pedestrians and trains. Use the paths to keep props off the lanes. |
| **Sidewalks** | Shows the sidewalk texture that the game draws under a flat tile. The zone and the wealth next to the tile select it. Shows only when the neighbouring tiles are on. See [Sidewalks](./game-rules#sidewalks). |
| **T21 Properties…** | Opens [T21 Properties](./t21-properties). |
| **Picked: 1 of n** | The largest number of T21s that compete with this T21 on one tile. The game then picks this T21 with a chance of 1 in n. Click it to open [T21s per Tile](./tiles-and-picks) for this tile. |
| **Errors (n)** | Shows in place of **Picked** when the T21 has errors. The tooltip lists them. See [Errors](./tiles-and-picks#errors). |
| **New T21 for the Other Cells…** | Makes a second T21 with the inverted pattern. Shows only when the pattern size is 1 to 4 and the inverted pattern has cells. See [Complement](./new-and-copy#complement). |

### Rotations and Flips of a Tile

A network tile has a rotation (0 to 3) and a flip. The puzzle pieces and the drag tools of the
game select them. A straight road that runs north–south can use rotation 0 or 2. A road that runs
east–west can use rotation 1 or 3. The same tile can also be flipped.

Look at the tile in each permitted rotation and flip before you save. A prop that is correct in
R0 can be on the lanes in R1 when the tile is not symmetrical.

## Neighbourhood Panel

The right side of the editor has the **Neighbourhood** panel. It shows the tiles around the
edited tile, with the zones next to them and the T21 that the game picks on each tile.

<img src="/SC4PIM-X/img/manual/t21-editor-panel.png" alt="The Neighbourhood and Placement pattern panels" className="manual-screenshot manual-screenshot--narrow" />

| Control | What it does |
|---|---|
| **Show the neighbouring tiles** | Turns the neighbourhood on or off. |
| **Layout:** | The network around the edited tile. See the table below. |
| **Piece:** | The puzzle pieces that put the tile under preview in the city. Select one to show it. |
| **Turn** | Turns the puzzle piece by 90°. |
| **Next in Ring** | Shows the next piece in the rotation ring of the piece. In the game, Home and End select this piece. |
| **West/North:**, **East/South:** | The zone and the wealth of the lots on each side of the network. |
| **Origin:** | The city cell (x, z) of the edited tile. The pattern repeats every 1 to 4 cells, so the origin selects which pattern cell the tile is on. |
| **Reroll** | Picks again on each tile. The game picks at random among the T21s that match a tile. |

The lines below **Origin** show the result for the edited tile:

- the zone, the wealth and the texture variation of the tile,
- `this T21: 1 of n` when the game can pick this T21 here, or `this T21 not placed:` and the
  reasons,
- `placed on n of m cells`: on how many tiles of the layout the game picks this T21.

The zones show as coloured cells in the 2D view: green for residential, blue for commercial,
yellow for agriculture and industry, and grey for the other zones.

### Layouts

| Layout | What it shows | Use it to check |
|---|---|---|
| **Single tile** | Only the edited tile | The props on one tile |
| **Straight run** | Five tiles in a line, along the tile | Props that must line up from tile to tile, and patterns along a road |
| **Avenue (both halves)** | Five tiles of each half of an avenue | Avenue T21s. Both halves use the zone and wealth of the whole run. |
| **Block 4x4** | A 4x4 block of the same tile. An avenue tile shows two avenues side by side. | The full pattern. Each pattern cell is on one tile of the block. |
| **Puzzle piece** | The puzzle piece from **Piece:** | Intersections and other tiles that only a puzzle piece puts in the city |

When you turn on the neighbourhood for a tile that only a puzzle piece puts in the city, the
editor selects **Puzzle piece**. The text `No RUL0 piece puts tile 0x...` means that no puzzle
piece in the loaded files puts this tile.

In **Puzzle piece**, **R0** to **R3** and **Flipped** turn the piece so that the edited tile has
that rotation and flip. When no turn of the piece does that, the layout changes to
**Single tile**.

### Example: A T21 That Is Not Placed

The Maxis T21 `Prop_RoadEvenAll$MH-Niceflora2` puts planters and street lights on the straight
road `0x00004B00`. It has the zones C-M and C-H, and the wealths `$$` and `$$$`. Set both sides
to R-L `$`: the panel shows `this T21 not placed: zone R-L not listed; wealth $ not listed`.

<img src="/SC4PIM-X/img/manual/t21-editor-not-placed.png" alt="The same T21 next to low-wealth residential zones, where it is not placed" className="manual-screenshot" />

### Example: The Pattern on a Block

Select **Block 4x4**. The edited T21 has a diagonal pattern, so its props show on four tiles of
the 16. The other tiles show the T21s that the game picks there, for example other street-tree
T21s with the opposite diagonal.

<img src="/SC4PIM-X/img/manual/t21-editor-block.png" alt="The Block 4x4 layout with a diagonal pattern" className="manual-screenshot" />

### Open the T21 of a Neighbouring Tile

Double-click a neighbouring tile in the 2D view. The same editor and tab then show the T21 that
the game picks on that tile. The neighbourhood stays the same, centred on that tile. Thus you can
edit all T21s of one puzzle piece in one window.

- If the T21 has unsaved changes, SC4PIM-X asks if you want to save them first. Undo starts again
  for the next T21.
- If the T21 of the tile is already open in a tab, that tab opens in a new T21 Editor.
- If the T21 is in a base-game file, SC4PIM-X offers to make a copy with the same ID in your
  Plugins folder. Click **No** to see the T21 without changes.
- When no T21 appears on the tile, SC4PIM-X asks if you want to make a new T21 for it.

Hold **Ctrl** while you double-click to open the T21 in a new tab and T21 Editor.

## Placement Pattern Panel

The **Placement pattern** panel below the neighbourhood edits the pattern directly:

- **Repeats every:** sets the size of the grid, from `1x1` to `4x4`.
- Click a cell to turn it on or off. The T21 appears only on tiles whose city cell matches a
  cell that is on.
- **All**, **Checker**, **Diagonal**, **Invert** and **Clear** set the whole grid.

The change applies at once to the neighbourhood and the summary. The panel is disabled for a
read-only base-game T21.

**Undo** on the toolbar takes back a pattern change, **Change Tile…** and a change in
[T21 Properties](./t21-properties), as it takes back a change of the props. See [The Placement Pattern](./game-rules#the-placement-pattern) for
the rule.

## T21 Summary

The inspector below the panels shows the **T21 summary** when no prop is selected.

<img src="/SC4PIM-X/img/manual/t21-inspector-summary.png" alt="The T21 summary with a warning about an RKT4 prop" className="manual-screenshot manual-screenshot--narrow" />

It shows:

- the tile IDs, the pattern size and the pattern bytes,
- the permitted rotations and flips,
- the number of props and flora,
- each error, as `Error:` and the reason,
- each warning, as `Warning:` and the prop.

| Warning | Meaning |
|---|---|
| `RKT0 prop ignores tile rotation in-game` | An RKT0 prop does not turn with the tile. It looks the same in all four rotations of the tile. Use a prop with an RKT1 model for props that must turn with the road. |
| `RKT4 prop on flipped tile requires matching RKT4xm` | The T21 can appear on flipped tiles, and the prop has an RKT4 model without an RKT4xm model. The prop can show wrong on a flipped tile. Set **Flipped tiles** to **Unflipped only**, or use another prop. |

The Maxis T21s have many of these warnings. They are not errors.
