---
title: How the Game Places T21s
---

# How the Game Places T21s

This page explains the rules that the game uses to put a T21 on a network tile. The
[T21 Editor](./t21-editor) and [T21s per Tile](./tiles-and-picks) use the same rules.

## The Test for One Tile

For each network tile in the city, the game makes a list of the T21s that have the tile ID of
that tile. Then it removes each T21 that fails one of these tests:

| Test | Property | The T21 stays when |
|---|---|---|
| Pattern | Network Placement Pattern (`0x49D55951`), size (`0xCA81B8D4`) | The pattern cell for the city cell of the tile is on. See [The Placement Pattern](#the-placement-pattern). |
| Zone | Zone types (`0x88EDC793`) | The zone of the tile is in the list. See [Zone of a Tile](#zone-of-a-tile). |
| Wealth | Wealth types (`0x88EDC795`) | The wealth of the tile is in the list. See [Wealth of a Tile](#wealth-of-a-tile). |
| Rotation | Rotations (`0xEC3BD470`) | The bit for the rotation of the tile is on |
| Flip | Flips (`0xCC3E4755`) | `0`: any tile. `1`: flipped tiles only. `2`: unflipped tiles only. |
| Slope | Min and max slope (`0xAA120972`, `0xAA120973`) | The slope of the tile is between the two values |

The game picks **one** T21 from the T21s that stay. Each T21 has the same chance. When no T21
stays, the tile has no props.

A tile ID is the instance ID of the network texture or model, for example `0x00004B00` for the
Maxis straight road. A T21 can have more than one tile ID. It then applies to each of them with
the same rules.

### Defaults of a Missing Property

When a T21 does not have a property, the game uses this value:

| Property | Value when it is missing |
|---|---|
| Pattern size | `4` |
| Rotations | `0x0F` (all four rotations) |
| Flips | `0` (any tile) |
| Min and max slope | `0` and `64` |
| Zone types, Wealth types | An empty list. The T21 never appears. |

## The Placement Pattern

The pattern is a grid of 1x1 to 4x4 cells. The grid repeats across the whole city, from the
north-west corner of the city. For a tile at city cell (x, z), the game reads:

- row `z mod size`: one byte of the pattern property,
- column `x mod size`: one bit of that byte. Bit 0 (`0x01`) is the west column.

The pattern does **not** turn with the road. It follows the city grid. Some results of this
rule:

- A pattern with one cell on in a 4x4 grid puts the T21 on every fourth tile of a straight
  road. The same pattern puts the T21 on one tile of each 4x4 block of city cells.
- The Maxis street-tree T21s for tile `0x00004B00` use a diagonal pattern
  (`0x01, 0x02, 0x04, 0x08`). On a straight road, the trees are on every fourth tile. On parallel
  roads, the trees make diagonal lines across the blocks.
- Two T21s with opposite patterns (for example `0x01, 0x02, 0x04, 0x08` and the inverted
  pattern) never compete on the same tile. Use this to place different props on alternate
  tiles. See [New, Copy, Override and Remove](./new-and-copy#complement).
- A 3x3 pattern and a 4x4 pattern repeat together only every 12 cells.

A pattern size of `0` crashes the game. The game divides by this value. SC4PIM-X shows an error
for this size, and asks to set it to `4` when you save. A size larger than `4` does not work
correctly, because the pattern has only four bytes. SC4PIM-X shows an error for this size, and
keeps it until you change the size.

## Zone of a Tile

The zone of a network tile comes from the cells next to it:

1. The game looks at the four cells that share an edge with the tile: west, north, east and
   south.
2. It takes the zone with the highest rank from the list below. When two cells have zones of the
   same rank, the first cell in the order west, north, east, south wins.
3. When the result is `None`, `Ag` or `Landfill`, the game also looks at the four diagonal cells.
   A diagonal cell with a higher rank then wins.

| Rank | Zones |
|---|---|
| 1 (highest) | I-H |
| 2 | I-M |
| 3 | C-H |
| 4 | R-L, C-M |
| 5 | C-L |
| 6 | R-H |
| 7 | R-M |
| 8 | Ag |
| 9 | Military, Airport, Seaport, Spaceport, Plopped |
| 10 | Landfill |
| 11 (lowest) | None |

The zone is the zoning of the cell. The cell does not need a building. Plopped (`0x0F`) is the
zone value of plopped buildings, for example parks, schools and landmarks.

Examples:

- A road between R-M on the west and C-L on the east has the zone C-L.
- A road between farms on one side and R-L on the other side has the zone R-L.
- A road with only a park next to it has the zone Plopped.

## Wealth of a Tile

The wealth comes from the **buildings** on the lots next to the tile, not from the zoning:

1. The game looks at the lots on the four cells that share an edge with the tile.
2. When none of these cells has a lot, it looks at the four diagonal cells.
3. It counts the wealth of each lot: none, `$`, `$$` or `$$$`. A lot without wealth, for
   example a park, counts as none.
4. The most common wealth wins. When two wealths have the same count, the higher wealth wins.
   A wealth must have a count that is equal to or larger than the count of lots without wealth.

Results of this rule:

- A road next to zoned cells without buildings has the wealth none. A T21 that has only `$$`
  and `$$$` does not appear until the buildings grow.
- When a building grows or changes wealth, the game checks the tiles around that lot again.
  The T21 on a tile can then change.

## Avenues

Avenue tiles do not use their own zone and wealth. The game finds the connected run of avenue
tiles, counts the zone and the wealth of each tile in the run, and uses the most common zone and
wealth for all tiles of the run. Cells with the zone `None` and the wealth none do not count.
When two values have the same count, the lower value in the list wins.

An avenue with one C-H lot along a long empty stretch therefore gets C-H T21s along the whole
run.

## When the Game Checks a Tile

The game does not check all tiles all the time. It checks a tile when:

- a network tile is built, changed or removed on that cell,
- the cells next to it change, for example when you zone or dezone them,
- a lot next to it changes state, for example when a building grows or is demolished.

When the game checks a tile that already has a T21, it keeps that T21 if the T21 still passes
all tests. It picks again only when the current T21 fails a test. It then removes the old props
and flora and places the props of the new pick.

Effects for modders:

- **A new T21 does not appear on existing roads at once.** The roads keep their current T21
  until it fails a test. Build the road again, or change the zoning next to it, to see the new
  T21.
- **A changed T21 does not change props that are already in the city.** The game saves the props
  with the city. It places the new props only when it builds the tile again.
- **The saved city stores the Exemplar ID (`0x00000021`) of the T21 on each tile.** When you
  remove a T21 from your plugins, the game drops the link from these tiles at load time.

## Lot Objects

A T21 holds lot objects in the LotConfigPropertyLotObject properties (`0x88EDC900` and up), as a
normal lot. The game places only two object types:

| Type | Value | What the game does |
|---|---|---|
| Prop | `0x01` | Places a street prop. A row with more than one prop ID, or a prop family, gives a random prop from the list. |
| Flora | `0x04` | Places flora. A flora family gives a random member. |

The game ignores other types, such as buildings and textures.

### Position, Height and Facing

The object coordinates are in the 16 m by 16 m tile, in the frame of the T21. The game turns
this frame with the tile rotation:

- In rotation 0, an object at lot position (x, z) goes to (16 − x, 16 − z) in the city cell.
- In rotation 2, the lot frame and the city cell are the same.
- In rotation 1, it goes to (z, 16 − x). In rotation 3, it goes to (16 − z, x).
- The facing of the object turns with the tile: facing + tile rotation.

The object height (y) is added to the height of the network at the object position. A prop on a
road on a slope or on a bridge therefore follows the road surface.

On a **flipped** tile, the game mirrors the position east–west and changes the facing to match.
It also marks the prop as mirrored. Some prop types need extra data to show correctly on a
flipped tile. SC4PIM-X shows a warning for these props:

- **RKT0 prop ignores tile rotation in-game.** An RKT0 prop does not turn with the tile.
- **RKT4 prop on flipped tile requires matching RKT4xm.** An RKT4 prop needs an RKT4xm model to
  show the mirrored state.

See [T21 Editor: T21 Summary](./t21-editor#t21-summary) for the warnings.

## Road Texture Variation

The zone and the wealth of a tile also select the texture variation of some network tiles, for
example the sidewalk style of a road. The [T21 Editor](./t21-editor) uses the same zone and
wealth to select the variation for its preview.

## Sidewalks

The game draws a sidewalk texture under each flat network tile. The road texture has transparent
edges, and the sidewalk shows through them. The zone and the wealth of the tile select the
sidewalk:

| Zone and wealth | Sidewalk texture |
|---|---|
| No zone | None |
| All zones except agriculture and landfill: `$` | `0x08100000`, worn paving |
| All zones except agriculture and landfill: no wealth or `$$` | `0x08200000`, plain paving |
| Residential, commercial, the other zones and plopped buildings: `$$$` | `0x08300000`, high-wealth paving |
| Industry: `$$$` | `0x08200000`, plain paving |
| Agriculture and landfill | `0x08400000`, dirt |

A rail tile without road, highway or street gets dirt next to every zone. A tile with a 3D model
has no sidewalk texture.

Turn on **Sidewalks** on the T21 toolbar to see the sidewalk in the [T21 Editor](./t21-editor).
The editor shows it only when the neighbouring tiles are on, because only they give the tile a
zone.
