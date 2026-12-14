"""T21 simulator: which T21 the game puts on each network cell of a small world, and where.

World cells: x east, z south. Tile placement follows cSC4NetworkLotManager
(GetPositionForLotConfigurationObject, UpdateRoadStyle, UpdateAvenueStyle).
"""

from __future__ import annotations

import random
from dataclasses import dataclass, field, replace
from typing import Dict, List, Optional, Sequence, Tuple

from .LotTextures import texture_coords_for_flag
from .NetworkTileResolver import RAIL_TILE_EXEMPLAR_GROUP
from .SC4NetworkRules import AVENUE, BASE_STRAIGHT, NET_INDEX, PlacedCell
from .SC4T21Data import (
    FLIP_FLIPPED_ONLY,
    WEALTH_NAMES,
    ZONE_NAMES,
    cell_candidates,
    network_wealth,
    network_zone,
    normalize_pattern_size,
    pattern_cell_active,
)

Cell = Tuple[int, int]

# Texture variation per zone * 3 + (wealth - 1, or 0 when no wealth).
VARIATION = (
    0, 0, 0, 1, 2, 3, 4, 5, 6, 4, 5, 6, 1, 2, 3, 4, 5, 6, 4, 5, 6, 7, 7, 7,
    1, 1, 2, 1, 1, 2, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 7, 7, 7, 1, 1, 1,
)
# Sidewalk paving that the game draws under a flat tile, per zone * 4 + wealth (0x100a20490).
# 1: worn, 2: plain, 3: high wealth, 4: dirt. The FSH instance is 0x08000000 + n * 0x00100000.
UNDER_TEXTURE = (
    (0, 1, 2, 3) + (2, 1, 2, 3) * 6 + (4,) * 4 + (2, 1, 2, 2) * 2 + (2, 1, 2, 3) * 4 + (4,) * 4 + (2, 1, 2, 3)
)
RAIL = NET_INDEX["rail"]
EDGES = ((-1, 0), (0, -1), (1, 0), (0, 1))  # W, N, E, S
DIAGONALS = ((-1, -1), (-1, 1), (1, -1), (1, 1))


def run_majority(values: Sequence[int], size: int) -> int:
    """Most common value 1..size-1 of an avenue run; 0 never wins, ties go lower."""
    counts = [0] * size
    for v in values:
        counts[v] += 1
    best = top = 0
    for v in range(1, size):
        if counts[v] > top:
            best, top = v, counts[v]
    return best


def variation_for(zone: int, wealth: int) -> int:
    return VARIATION[(zone & 15) * 3 + (wealth - 1 if wealth else 0)]


def under_texture_for(zone: int, wealth: int, rail_only: bool = False) -> int:
    """FSH instance of the sidewalk texture under a flat tile, or 0 for none.
    A rail tile without road gets dirt next to any zone."""
    if rail_only:
        return 0x08400000 if zone else 0
    n = UNDER_TEXTURE[(zone & 15) * 4 + (wealth & 3)]
    return 0x08000000 + n * 0x00100000 if n else 0


_ROAD_NETS = {NET_INDEX[n] for n in ("road", "highway", "street")}


def is_rail_only(nets: Sequence[int], tile_group: Optional[int]) -> bool:
    """True for a rail tile without road. Without RUL0 networks, the group of the tile exemplar decides."""
    if nets:
        return RAIL in nets and not set(nets) & _ROAD_NETS
    return tile_group == RAIL_TILE_EXEMPLAR_GROUP


# Residential green, commercial blue, industrial yellow. Other zones are grey.
ZONE_COLOURS = {1: (0.3, 0.8, 0.3), 2: (0.3, 0.8, 0.3), 3: (0.3, 0.8, 0.3), 4: (0.3, 0.5, 0.95),
                5: (0.3, 0.5, 0.95), 6: (0.3, 0.5, 0.95), 7: (0.85, 0.75, 0.3), 8: (0.9, 0.8, 0.2), 9: (0.9, 0.8, 0.2)}


def zone_colour(zone: int) -> Tuple[float, float, float]:
    return ZONE_COLOURS.get(zone, (0.6, 0.6, 0.6))


def lot_to_world(ox: float, oz: float, rot: int, flipped: bool) -> Tuple[float, float]:
    """T21 lot coordinates -> metres inside the tile (x east, z south)."""
    x, z = ((16 - ox, 16 - oz), (oz, 16 - ox), (ox, oz), (16 - oz, ox))[rot & 3]
    return (16 - x, z) if flipped else (x, z)


def world_to_lot(x: float, z: float, rot: int, flipped: bool) -> Tuple[float, float]:
    if flipped:
        x = 16 - x
    return ((16 - x, 16 - z), (16 - z, x), (x, z), (z, 16 - x))[rot & 3]


def view_rotation(rot: int, flipped: bool) -> int:
    """Rotation of the unflipped lot frame the editor shows a (rot, flipped) tile in:
    a flipped tile at R is the mirrored lot frame at -R."""
    return (-rot if flipped else rot) & 3


def view_to_view(px: float, pz: float, from_rot: int, dx: int, dz: int, to_rot: int) -> Tuple[float, float]:
    """Point of a tile's view frame (from_rot) at world offset (dx, dz) -> the edited tile's view frame."""
    wx, wz = lot_to_world(px, pz, from_rot, False)
    return world_to_lot(wx + 16 * dx, wz + 16 * dz, to_rot, False)


_QUAD = ((0, 16), (0, 0), (16, 0), (16, 16))


def cell_texture_flag(view_rot: int, flipped: bool, to_rot: int) -> int:
    """DrawQuad flag for a tile shown in its own view frame with flag 0 / mirror, redrawn in to_rot."""
    own = texture_coords_for_flag(0x80000000 if flipped else 0)
    uv_at = {tuple(round(v) for v in view_to_view(x, z, view_rot, 0, 0, to_rot)): uv for (x, z), uv in zip(_QUAD, own)}
    want = [uv_at[c] for c in _QUAD]
    return next(f for r in range(4) for f in (r, 0x80000000 | r) if texture_coords_for_flag(f) == want)


def why_not(cfg, x: int, z: int, zone: int, wealth: int, rotation: int, flipped: bool) -> List[str]:
    out = []
    if not pattern_cell_active(cfg.pattern, cfg.pattern_size, x, z):
        out.append("pattern off at (%d, %d)" % (x, z))
    if zone not in cfg.zones:
        out.append("zone %s not listed" % ZONE_NAMES.get(zone, zone))
    if wealth not in cfg.wealths:
        out.append("wealth %s not listed" % WEALTH_NAMES.get(wealth, wealth))
    if not cfg.matches_scenario(rotation=rotation):
        out.append("rotation %d masked" % rotation)
    if not cfg.matches_scenario(flipped=flipped):
        out.append("flipped" if flipped else "unflipped")
    if not cfg.matches_scenario(slope=0.0):
        out.append("needs slope %g-%g" % (cfg.min_slope, cfg.max_slope))
    return out


@dataclass
class SimCell:
    tile_id: Optional[int]
    rotation: int = 0
    flipped: bool = False
    nets: Tuple[int, ...] = ()


@dataclass
class CellResult:
    zone: int
    wealth: int
    variation: int
    candidates: list
    pick: object


@dataclass
class SimWorld:
    origin: Cell = (0, 0)  # world cell of local (0, 0): patterns use absolute x % n, z % n
    network: Dict[Cell, SimCell] = field(default_factory=dict)
    # (zone, wealth). Wealth 0 means no lot, except in the other zones and civic, which are lots without wealth.
    zones: Dict[Cell, Tuple[int, int]] = field(default_factory=dict)
    seed: int = 0
    anchor: Optional[Cell] = None  # piece cell at local (0, 0)

    def shift(self, dx: int, dz: int) -> None:
        """Move every cell by (dx, dz), so another cell becomes local (0, 0)."""
        self.network = {(x + dx, z + dz): c for (x, z), c in self.network.items()}
        self.zones = {(x + dx, z + dz): v for (x, z), v in self.zones.items()}

    def place(self, cells: Sequence[PlacedCell]) -> None:
        for c in cells:
            self.zones.pop((c.x, c.z), None)
            self.network[(c.x, c.z)] = SimCell(c.tile_id, c.rotation, c.flipped, tuple(c.nets))

    def paint_zone(self, cell: Cell, zone: int, wealth: int) -> None:
        if cell in self.network:
            return
        if zone:
            self.zones[cell] = (zone, wealth)
        else:
            self.zones.pop(cell, None)

    def _cell_zone_wealth(self, x: int, z: int) -> Tuple[int, int]:
        def zone_at(dx, dz):
            return self.zones.get((x + dx, z + dz), (0, 0))[0]

        def lots(offsets):
            cells = (self.zones.get((x + dx, z + dz), (0, 0)) for dx, dz in offsets)
            return [w for zone, w in cells if w or zone >= 10]

        zone = network_zone(0, [zone_at(*d) for d in EDGES], [zone_at(*d) for d in DIAGONALS])
        return zone, network_wealth(lots(EDGES), lots(DIAGONALS))

    def resolve(self, virtual_dat, live=None) -> Dict[Cell, CellResult]:
        """*live*: (tgi, T21Config) of the T21 being edited, used instead of its indexed copy."""
        zw = {c: self._cell_zone_wealth(*c) for c in self.network}
        # Avenues take the most common zone and wealth of their whole connected run.
        seen = set()
        for start, cell in self.network.items():
            if start in seen or AVENUE not in cell.nets:
                continue
            run, stack = [], [start]
            seen.add(start)
            while stack:
                c = stack.pop()
                run.append(c)
                for dx, dz in EDGES:
                    n = (c[0] + dx, c[1] + dz)
                    if n not in seen and AVENUE in getattr(self.network.get(n), "nets", ()):
                        seen.add(n)
                        stack.append(n)
            zone = run_majority([zw[c][0] for c in run], 16)
            wealth = run_majority([zw[c][1] for c in run], 4)
            for c in run:
                zw[c] = (zone, wealth)

        out = {}
        ox, oz = self.origin
        for (x, z), cell in self.network.items():
            zone, wealth = zw[(x, z)]
            cands = []
            if cell.tile_id is not None:
                args = (ox + x, oz + z, zone, wealth, cell.rotation, cell.flipped)
                cands = cell_candidates(virtual_dat, cell.tile_id, *args)
                if live is not None:
                    cands = [d for d in cands if d.tgi != live[0]]
                    if cell.tile_id in live[1].tile_ids and live[1].applies_at(*args):
                        cands.append(live[1])
            pick = random.Random(hash((self.seed, x, z))).choice(cands) if cands else None
            out[(x, z)] = CellResult(zone, wealth, variation_for(zone, wealth), cands, pick)
        return out


LAYOUTS = ("single", "run", "avenue", "block", "piece")
AVENUE_STRAIGHT = 0x04006100
BASE_STRAIGHTS = frozenset(BASE_STRAIGHT.values())


def default_layout(tile: int) -> str:
    return "avenue" if tile == AVENUE_STRAIGHT else "run" if tile in BASE_STRAIGHTS else "single"


def _lot_dir(lx: float, lz: float, rot: int, flipped: bool) -> Cell:
    """World direction from the tile centre towards lot point (lx, lz), as a unit cell step."""
    wx, wz = lot_to_world(lx, lz, rot, flipped)
    return (round((wx - 8) / 8), round((wz - 8) / 8))


def build_world(layout: str, tile: int, rot: int, flipped: bool, side_a: Tuple[int, int], side_b: Tuple[int, int],
                piece_cells: Sequence[PlacedCell] = (), anchor: Optional[Cell] = None) -> Optional[SimWorld]:
    """Network laid out around the edited tile at (0, 0), zoned side_a west/north and side_b east/south.
    A piece is centred on its *anchor* cell if that cell lays *tile*, else on its first cell of *tile*.
    None when a piece has no cell of *tile*."""
    world = SimWorld()
    along = _lot_dir(8, 16, rot, flipped)  # straight tiles run along lot z
    # Avenue halves pair up across the median: the lot x = 0 edge. The sidewalk with the Sim path is at lot x = 16.
    median = _lot_dir(0, 8, rot, flipped)
    if layout == "piece":
        cells = [c for c in piece_cells if c.tile_id == tile]
        at = next((c for c in cells if (c.x, c.z) == anchor), cells[0] if cells else None)
        if at is None:
            return None
        world.anchor = (at.x, at.z)
        world.place([PlacedCell(c.x - at.x, c.z - at.z, c.tile_id, c.rotation, c.flipped, c.nets, c.from_piece)
                     for c in piece_cells])
    elif layout == "block":
        # An avenue tile gives two avenues side by side.
        avenue = tile == AVENUE_STRAIGHT
        for a in range(4):
            for k in range(4):
                c = (along[0] * a + median[0] * k, along[1] * a + median[1] * k)
                world.network[c] = SimCell(tile, (rot + 2 * (k % 2 if avenue else 0)) & 3, flipped,
                                           (AVENUE,) if avenue else ())
    else:
        run = [(along[0] * i, along[1] * i) for i in range(-2, 3)] if layout in ("run", "avenue") else [(0, 0)]
        nets = (AVENUE,) if layout == "avenue" else ()
        for c in run:
            world.network[c] = SimCell(tile, rot, flipped, nets)
        if layout == "avenue":
            # The other half is the same tile turned round.
            for x, z in run:
                world.network[(x + median[0], z + median[1])] = SimCell(tile, (rot + 2) & 3, flipped, nets)
    axis = 0 if along[0] == 0 else 1
    lo = min(c[axis] for c in world.network)
    hi = max(c[axis] for c in world.network)
    xs = [c[0] for c in world.network]
    zs = [c[1] for c in world.network]
    for x in range(min(xs) - 2, max(xs) + 3):
        for z in range(min(zs) - 2, max(zs) + 3):
            world.paint_zone((x, z), *(side_a if 2 * (x, z)[axis] < lo + hi else side_b))
    return world


@dataclass
class T21SimState:
    """The edited tile and the world that the T21 Editor simulates around it.

    moved_to() gives the same world seen from a neighbour cell. A piece editor can use it to step
    through the cells of one puzzle piece and keep one world."""

    tile_id: Optional[int] = None  # None: the first tile ID of the T21
    rotation: int = 0
    flipped: bool = False
    on: bool = False
    layout: str = "single"
    sides: List[Tuple[int, int]] = field(default_factory=lambda: [(1, 1), (1, 1)])  # (zone, wealth) per side
    origin: List[int] = field(default_factory=lambda: [0, 0])
    seed: int = 0
    piece: Optional[Tuple[int, int]] = None  # (RUL0 rule ID, rotation)
    anchor: Optional[Tuple[Tuple[int, int], Cell]] = None  # (piece, piece cell) that the edited tile sits on
    # (tile, rotation, flip, piece anchor, offset): the world of another editor, moved so this tile is at (0, 0)
    base: Optional[tuple] = None

    @classmethod
    def for_t21(cls, cfg) -> "T21SimState":
        """The first allowed rotation and flip, the first pattern cell, and zoned, wealthy sides.
        Maxis T21s list "None" first, so the sides skip it."""
        n = normalize_pattern_size(cfg.pattern_size)
        zones, wealths = cfg.zones, cfg.wealths
        side = (next((z for z in zones if z), zones[0] if zones else 1),
                next((w for w in wealths if w), wealths[0] if wealths else 1))
        return cls(
            rotation=next((r for r in range(4) if (cfg.rotations >> r) & 1), 0),
            flipped=cfg.flips == FLIP_FLIPPED_ONLY,
            layout=default_layout(cfg.tile_ids[0] if cfg.tile_ids else 0),
            sides=[side, side],
            origin=next(([x, z] for z in range(n) for x in range(n) if pattern_cell_active(cfg.pattern, n, x, z)),
                        [0, 0]),
        )

    def world_base(self, tile_id: int) -> tuple:
        """(tile, rotation, flip, piece anchor, offset) to build the world from. *tile_id* is the tile on view."""
        if self.base is not None:
            return self.base
        anchor = self.anchor
        return (tile_id, self.rotation, self.flipped,
                anchor[1] if anchor and anchor[0] == self.piece else None, (0, 0))

    def moved_to(self, cell, tile_id: int) -> "T21SimState":
        """This world seen from its neighbour *cell* (a sim cell with dx, dz, tile, rotation and flipped)."""
        base = self.world_base(tile_id)
        return replace(
            self, tile_id=cell.tile, rotation=cell.rotation, flipped=cell.flipped, on=True, anchor=None,
            sides=list(self.sides),
            # Pattern sizes are 1 to 4, so every pattern repeats within 12 cells.
            origin=[(o + d) % 12 for o, d in zip(self.origin, (cell.dx, cell.dz))],
            base=base[:4] + ((base[4][0] + cell.dx, base[4][1] + cell.dz),),
        )
