---
title: Network Lots (T21) Overview
---

# Network Lots (T21) Overview

A T21 is an exemplar that puts props and flora on a network tile. The name comes from the
exemplar type: Exemplar Type (`0x00000010`) = `0x21`. The game uses T21s for street trees, lamp
posts, traffic lights, bus stop signs, road signs, bridge parts, and the light rail
catenary.

SC4PIM-X lists every T21 of the loaded files, shows which T21 the game picks on each tile, and
edits a T21 in a visual editor. It shows the result on the real network tile, with the
neighbouring tiles and zones.

<img src="/SC4PIM-X/img/manual/t21-editor.png" alt="The T21 Editor with a Maxis street-tree T21 on a straight road, with high-wealth commercial zones on both sides" className="manual-screenshot" />

## What a T21 Does in the Game

A T21 has two parts:

1. **Rules.** The rules say on which tiles the T21 can appear: the network tile ID, the tile
   rotation and flip, the zones and the wealth next to the tile, the terrain slope, and a
   placement pattern that repeats across the city.
2. **Lot objects.** Props and flora, as on a normal lot. Each object has a position in the 16 m
   by 16 m tile, a height, and a facing.

When the game builds or changes a network tile, it collects all T21s whose rules match that
tile. It picks one of them at random, with equal chance, and places its props and flora. One
tile gets at most one T21. See [How the Game Places T21s](./game-rules) for every rule.

Some facts that surprise modders:

- **The game does not check a T21 again by itself.** It checks a tile only when the network
  tile, the cells next to it, or a lot next to it changes. A new or changed T21 does not change
  the roads of a saved city until the game builds the tile again.
- **The pattern follows the city grid.** It does not follow the road. A pattern that puts a tree
  on every fourth tile of a north–south road gives a diagonal line on a block of parallel roads.
- **Overlap is normal.** The Maxis straight road tile `0x00004B00` has 74 T21s. On one tile, up
  to 13 of them match together, and the game picks one of the 13.
- **Only props and flora are placed.** The game ignores textures, buildings and other lot
  object types in a T21.

## Where T21s Appear in SC4PIM-X

| Place | What it shows |
|---|---|
| Category tree, **Network Lots (T21)** | All T21s of the loaded files |
| **T21** menu → **New T21…** | Create a T21 for a network tile. See [New, Copy, Override and Remove](./new-and-copy). |
| **T21** menu → **T21s per Tile…** | Every tile ID with its T21s, the pick odds and the errors. See [T21s per Tile and the Tile Picker](./tiles-and-picks). |
| Double-click a T21 in the list | The [T21 Editor](./t21-editor) with that T21 |
| Right-click the property table of a T21 | **Visual T21 Editor**, **T21 Properties…**, **Copy T21…** |
| [T21 Editor](./t21-editor) | The tile, the props, the neighbouring tiles and the pattern |
| [T21 Properties](./t21-properties) | All placement rules in one dialog |

## The T21 List

Select **Network Lots (T21)** in the category tree. The Resource List then shows one row per
T21, with the main rules in columns. The list has few columns, so that it scrolls fast with the
thousands of T21s of the NAM. [T21 Properties](./t21-properties) shows all the rules of a T21.

<img src="/SC4PIM-X/img/manual/t21-main-list.png" alt="The main window with the Network Lots (T21) category and the T21 columns" className="manual-screenshot" />

| Column | Content |
|---|---|
| **Name** | Exemplar Name (`0x00000020`) |
| **Tile ID** | The first network tile ID of the T21. `(+2)` after it means that the T21 has 2 more tile IDs. |
| **Zones** | The zones next to the tile. `All` means all 16 zone values. |
| **Wealth** | The wealth next to the tile. `All` means none, `$`, `$$` and `$$$`. |
| **Status** | Where the T21 comes from. See the status table below. |
| **File** | The name of the package that holds the T21. The filter text field also finds the folders of the package. |

The zone codes are `None`, `R-L`, `R-M`, `R-H` (residential low, medium, high density), `C-L`,
`C-M`, `C-H` (commercial), `Ag` (agriculture), `I-M`, `I-H` (industry medium and high density),
`Military`, `Airport`, `Seaport`, `Spaceport`, `Landfill` and `Plopped` (plopped buildings).

Each T21 has a status that tells where it comes from. The **Status** column of the list and of
[T21s per Tile](./tiles-and-picks) shows it, and the filter text field of the list finds it. The
status has one of these values:

| Status | Meaning |
|---|---|
| **Base** | The T21 is in a base-game file, and no plugin replaces it |
| **Base (Overridden)** | The T21 is in a base-game file, but a plugin has a T21 with the same TGI. The game uses the plugin copy. |
| **Plugin** | The T21 is in a plugin, with its own TGI |
| **Override** | The T21 is in a plugin and replaces a T21 with the same TGI from an earlier file |
| **Shadowed** | A file that loads later has a T21 with the same TGI. The game never uses this copy. |

### Scope Filter

The choice box left of the filter text field selects which T21s the list shows:

- **All**: every T21.
- **Base Game Only**: T21s from the SimCity 4 base-game files.
- **Plugins Only**: T21s from your plugin folders.
- **Overrides Only**: T21s that replace another T21, and T21s that another T21 replaces.
- **Errors Only**: T21s that never appear in the game, or that crash it. See
  [Errors](./tiles-and-picks#errors).

### Column Filters

Right-click a column header to filter by its values. A list of the values in that column opens,
with the number of T21s for each value.

<img src="/SC4PIM-X/img/manual/t21-column-filter.png" alt="The value filter of the Zones column" className="manual-screenshot manual-screenshot--narrow" />

1. Clear the values that you do not want to see. The list changes at once.
2. Click **All** or **None** to select or clear every value.
3. Click outside the list to close it.

A T21 stays in the list when **one or more** of its values is selected. For example, select
only `Ag` in the **Zones** column to see every T21 that can appear next to farms. A T21 with
`All` zones stays in the list, because `Ag` is one of its zones. In the same way, the
**Tile ID** filter lists each tile ID of a T21 with more tile IDs.

A filtered column header shows ` *` after its name. Filters of more columns apply together.
The filters reset when you open another category. A column with more than 60 different values,
such as **Name**, has no value filter. Use the filter text field for that column.

## Pages in This Section

- [How the Game Places T21s](./game-rules): Every rule that decides where a T21 appears,
  and how the props are turned and mirrored.
- [The T21 Editor](./t21-editor): Edit the props, preview the tile in each rotation, and
  show the neighbouring tiles.
- [T21 Properties](./t21-properties): The placement rules in one dialog.
- [T21s per Tile and the Tile Picker](./tiles-and-picks): The pick odds per tile, the
  errors, and the network tile browser.
- [New, Copy, Override and Remove](./new-and-copy): Make T21s and change Maxis T21s without
  changing the game files.
- [T21 Recipes](./recipes): Step-by-step tasks.
- [Comparison with Jondor's T21 Editor](./jondor-comparison): What is the same and what is
  different.
