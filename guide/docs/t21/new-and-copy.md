---
title: New, Copy, Override and Remove
---

# New, Copy, Override and Remove

Do not change the base-game files. To change a Maxis T21, put a copy in your Plugins folder.
SC4PIM-X makes the copy for you, with the correct ID and file name for each purpose.

| You want to | Use | ID of the copy | Name of the default file |
|---|---|---|---|
| Make a T21 for a tile that has none, or one more T21 from scratch | **New T21** | New | `<name>.dat` |
| Change the props or rules of a T21 | **Change it** | Same | `zzz_<name>_Override.dat` |
| Add a second T21 next to the original | **Add a new T21** | New | `<name>_Variant.dat` |
| Take a T21 out of the game | **Remove it from the game** | Same | `zzz_Remove_<name>.dat` |
| Fill the pattern cells that the T21 leaves empty | **New T21 for the other pattern cells** | New | `<name>_OtherCells.dat` |

The ID is the instance ID of the T21. SC4PIM-X also sets the Exemplar ID property
(`0x00000021`) to the same value. The game uses this property to find the T21 of a saved tile.

## New T21

1. Click **T21 → New T21…**. The [Network Tile Picker](./tiles-and-picks#network-tile-picker)
   opens.
2. Select the network tile and click **OK**. The **New T21** dialog opens.
3. Type a **Name:**. The default name is `T21` and the tile ID.
4. In **Save in:**, select the `.dat` file. The default is a new file in your Plugins folder.
5. Keep the **Instance ID:** or type a different one. The ID must not be in use.
6. Click **OK**. The new T21 opens in the [T21 Editor](./t21-editor).
7. Add props and flora, then click **Save**.

<img src="/SC4PIM-X/img/manual/t21-new.png" alt="The New T21 dialog" className="manual-screenshot manual-screenshot--medium" />

A new T21 has no props. It has the rules that Maxis uses for most T21s: all pattern cells in a
4x4 grid, all rotations, flipped and unflipped tiles, all zones, all wealths, and slope 0 to 64.
Change the rules in [T21 Properties](./t21-properties).

When you double-click a neighbouring tile without a T21 in the T21 Editor, SC4PIM-X offers to
make a new T21 for that tile. The editor then shows the new T21 in the same neighbourhood.

## Copy a T21

Open the **Copy T21** dialog in one of these ways:

- Double-click a T21 in the list. Then right-click the property table and click **Copy T21…**.
- In [T21s per Tile](./tiles-and-picks), select a T21 and click **Copy T21…**.

<img src="/SC4PIM-X/img/manual/t21-copy.png" alt="The Copy T21 dialog for a Maxis T21" className="manual-screenshot manual-screenshot--medium" />

1. Select the kind of copy. The help text below each option tells what the game does.
2. Check **Save in:**. SC4PIM-X suggests a file for each kind of copy.
3. For a copy with a new ID, check the **Instance ID:**. A copy with the same ID shows the ID of the
   original, and you cannot change it.
4. Click **OK**. SC4PIM-X writes the copy to the file at once and opens it.

The label below **Save in:** shows `A new file is made.` or `The file exists. The T21 is added to
it.` SC4PIM-X does not accept a base-game file as the target. A copy with the same ID must go in a
different file than the original. The target must be a `.dat`, `.SC4Lot`, `.SC4Desc` or `.SC4Model`
file in a folder that SC4PIM-X loads.

When the original is in a base-game file, the default folder is your Plugins folder. Else the
default folder is the folder of the original.

### Change It (Override)

**Change it: a copy with the same ID** makes an override. The copy has the same type, group and
instance as the original. The game uses only the T21 that loads last, so the original no longer
applies.

- The file name starts with `zzz` so that the file loads after the original. If the file loads
  first, the label below **Save in:** tells you. The game then keeps the original, and the copy
  shows **Shadowed**.
- In the T21 list, the original shows **Base (Overridden)** or **Shadowed**, and the copy shows
  **Override**.
- Edit the props and the rules of the copy. The original stays as it is.
- Tiles in a saved city keep their old props until the game builds the tile again. See
  [When the Game Checks a Tile](./game-rules#when-the-game-checks-a-tile).

### Add a New T21 (Variant)

**Add a new T21: a copy with a new ID** makes a second T21 with the same props and rules. Its
name ends with ` (Variant)`. Both T21s stay in the game.

On a tile where both match, the game picks one of them at random. Change the props of the variant
to add variety. For example, a Maxis T21 with planters, and a variant with trees.

Each new T21 on a tile lowers the chance of each other T21 on that tile. Check the result in
**Picked: 1 of n**.

### Remove It from the Game

**Remove it from the game: an empty copy with the same ID** makes an override with only three
properties: Exemplar Type, Exemplar Name and Exemplar ID. Its name starts with `[Removed]`. This is
the same as the **Cancellation Entry** of Jondor's T21 Editor.

The copy has no network tile ID, so the game does not load it. Because the copy replaces the
original, the original T21 is no longer in the game:

- On a tile where the original was the only match, the tile now has no props.
- On a tile where the original competed with other T21s, the game picks among the other T21s.
  They appear more often.
- A saved city stores the ID of the T21 on each tile. At load, the game drops the link from the
  tiles that used the removed T21.

The copy is not in [T21s per Tile](./tiles-and-picks), because it has no tile. Find it in the T21
list by its name.

### Complement

**New T21 for the other pattern cells** makes a T21 with a new ID and the inverted pattern. Its
name ends with ` (Complement)`. It keeps the props and the other rules of the original. Change its
props after it opens.

Open this option with **New T21 for the Other Cells…** on the T21 toolbar of the T21 Editor. The
button shows only when the pattern size is 1 to 4 and the pattern has cells that are off.

The original and the complement never compete, because each tile is on exactly one of the two
patterns. Use a complement to alternate two prop layouts along a road. For example, a tree on
every fourth tile from the original, and lamp posts on the three tiles between.
