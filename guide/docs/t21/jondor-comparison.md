---
title: Comparison with Jondor's T21 Editor
---

# Comparison with Jondor's T21 Editor

Jondor's T21 Editor is the classic tool for T21s. It is a Java program, first released as a NAM
Team beta, and now kept at [memo33/jondor-t21-editor](https://github.com/memo33/jondor-t21-editor).
Many existing T21 mods were made with it.

This page tells what is the same and what is different in SC4PIM-X. Both tools write the same
properties, so a T21 made in one tool opens in the other.

## What Is the Same

| Function | Jondor's T21 Editor | SC4PIM-X |
|---|---|---|
| Name, instance ID, Exemplar ID (`0x00000021`) kept the same as the instance ID | Yes | Yes |
| Network tile ID | One field | A list. See below. |
| Min and max slope | Yes | Yes, in [T21 Properties](./t21-properties#slope) |
| Pattern grid with buttons, and pattern size | Yes | Yes, with presets |
| Zones, wealths, flips, rotations | Check boxes | Check boxes, with zone groups |
| Prop and flora rows: type, ID, position, facing | Table | Lot Editor tools |
| More than one prop ID in one row (the game picks one at random) | Yes | Yes |
| Network texture behind the props | Yes, 128x128 texture | Yes, full texture or 3D model |
| Reads prop exemplars and models from the game and plugins | Yes | Yes |
| Empty T21 to cancel another T21 | **Cancellation Entry** | **Remove it from the game**. See below. |

## What Is Different

### Files

Jondor's editor opens one `.dat` file at a time and edits the T21s in it. SC4PIM-X loads the
base-game files and all plugin folders together. It therefore knows every T21 of a tile, which copy
of a T21 the game uses, and where each copy is.

### View of the Props

Jondor's editor draws a 2D plan of the tile with bounding boxes and, when available, the model
vertices. SC4PIM-X shows a 2D and a 3D view with the real models and textures, as in the
[Lot Editor](../lot-editor/overview). You can preview the tile:

- in each rotation and flip, as the game places it,
- with each texture variation,
- with the SC4Path lanes on top.

### Game Simulation

Jondor's editor edits the rules, but it does not show their effect. SC4PIM-X adds:

- the **Neighbourhood** panel, which shows the tiles around the T21 and the T21 that the game
  picks on each tile, for a road, an avenue, a 4x4 block or a puzzle piece,
- the reasons when the T21 does not appear on a tile,
- the chance of the T21 in the random pick (**Picked: 1 of n**),
- [T21s per Tile](./tiles-and-picks), with the overlap of all patterns and the T21s with errors,
- warnings for props that show wrong on rotated or flipped tiles.

### More Than One Tile ID

Jondor's editor edits one network tile ID per T21. SC4PIM-X edits a list of tile IDs, and
previews the T21 on each tile of the list.

### Pattern Size

Jondor's editor accepts any pattern size, and its guide recommends 3 or 4. SC4PIM-X accepts 1 to
4, and shows an error for size 0, which crashes the game.

### Copies of Maxis T21s

In Jondor's editor, you copy a T21 to a new file and set the instance ID by hand. SC4PIM-X makes
the copy in one step, with the correct ID and file name for an override, a variant, a removal or
a complement. See [New, Copy, Override and Remove](./new-and-copy).

### Cancel a T21

The two tools cancel a T21 in different ways, and the game treats the results differently:

| | Jondor's **Cancellation Entry** | SC4PIM-X **Remove it from the game** |
|---|---|---|
| Content | Exemplar Type, Name and instance ID only | All rules of the original, no props or flora |
| Effect in the game | The T21 has no tile ID, so the game does not load it. It no longer takes part in the random pick. | The empty T21 takes part in the random pick. Where the game picks it, the tile shows no props. |
| Other T21s of the tile | Appear more often | Appear as often as before |

To get the result of a Jondor cancellation in SC4PIM-X, make a **Remove** copy. Then delete the
property Network tile IDs (`0xC9A5A1BE`) from the copy in the property table, and save.

### Prop Row Details

Jondor's editor shows every field of a prop row in a table: LOD, flag, object number, and the
coordinates in metres or as raw hex values. SC4PIM-X edits the props with the tools of the Lot
Editor, and shows the coordinates in metres.

## When to Use Which Tool

- Use SC4PIM-X to see where the game places a T21, to change Maxis T21s, and to find T21s that
  never appear.
- Jondor's editor is still useful for direct access to the raw fields of a prop row.
