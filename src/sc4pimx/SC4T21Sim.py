"""Which T21 the game puts on each network cell of a small world (cSC4NetworkLotManager). x is east, z south."""
from __future__ import annotations

import random
from dataclasses import dataclass, field
from typing import Dict, Optional, Sequence, Tuple

from .SC4DataFunctions import TEXTURE_FLAG_MIRROR, texture_coords_for_flag
from .SC4NetworkRules import AVENUE, BASE_STRAIGHT, NET_INDEX, PlacedCell
from .SC4T21Data import ZONES, cell_candidates, lot_to_world, network_wealth, network_zone, world_to_lot

Cell = Tuple[int, int]

# Texture variation per zone * 3 + (wealth - 1, or 0 without wealth).
VARIATION = (0, 0, 0, 1, 2, 3, 4, 5, 6, 4, 5, 6, 1, 2, 3, 4, 5, 6, 4, 5, 6, 7, 7, 7,
             1, 1, 2, 1, 1, 2, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 7, 7, 7, 1, 1, 1)
# Sidewalk paving under a flat tile per zone * 4 + wealth (game table at 0x100a20490): 1 worn, 2 plain,
# 3 high wealth, 4 dirt. FSH instance UNDER_TEXTURE_BASE + n * UNDER_TEXTURE_STEP.
UNDER_TEXTURE = (
    (0, 1, 2, 3) + (2, 1, 2, 3) * 6 + (4,) * 4 + (2, 1, 2, 2) * 2 + (2, 1, 2, 3) * 4 + (4,) * 4 + (2, 1, 2, 3))
UNDER_TEXTURE_BASE = 0x08000000
UNDER_TEXTURE_STEP = 0x00100000
UNDER_DIRT = 4
RAIL = NET_INDEX['rail']
EDGES = ((-1, 0), (0, -1), (1, 0), (0, 1))  # W, N, E, S
DIAGONALS = ((-1, -1), (-1, 1), (1, -1), (1, 1))


def run_majority(values: Sequence[int], size: int) -> int:
    """Most common value in 1..size-1 (0 never wins, ties go lower)."""
    counts = [0] * size
    for value in values:
        counts[value] += 1
    counts[0] = 0
    return counts.index(max(counts))


def variation_for(zone: int, wealth: int) -> int:
    return VARIATION[(zone & 15) * 3 + (wealth - 1 if wealth else 0)]


def under_texture_for(zone: int, wealth: int, rail_only: bool = False) -> int:
    """Sidewalk FSH instance or 0; a rail tile without road gets dirt next to any zone."""
    if rail_only:
        n = UNDER_DIRT if zone else 0
    else:
        n = UNDER_TEXTURE[(zone & 15) * 4 + (wealth & 3)]
    return UNDER_TEXTURE_BASE + n * UNDER_TEXTURE_STEP if n else 0


def view_to_view(px: float, pz: float, from_rot: int, dx: int, dz: int, to_rot: int) -> Tuple[float, float]:
    """A point of the view frame of the tile at world offset (dx, dz) in the edited tile's view frame."""
    wx, wz = lot_to_world(px, pz, from_rot, False)
    return world_to_lot(wx + 16 * dx, wz + 16 * dz, to_rot, False)


_QUAD = ((0, 16), (0, 0), (16, 0), (16, 16))


def cell_texture_flag(view_rot: int, flipped: bool, to_rot: int) -> int:
    """DrawQuad flag that redraws in to_rot a tile drawn in its own view with flag 0 or mirror."""
    own = texture_coords_for_flag(TEXTURE_FLAG_MIRROR if flipped else 0)
    uv_at = {tuple(round(v) for v in view_to_view(x, z, view_rot, 0, 0, to_rot)): uv for (x, z), uv in zip(_QUAD, own)}
    wanted = [uv_at[corner] for corner in _QUAD]
    return next(flag for r in range(4) for flag in (r, TEXTURE_FLAG_MIRROR | r)
                if texture_coords_for_flag(flag) == wanted)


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
    # (zone, wealth). Wealth 0 means no lot, except in the wealthless zones.
    zones: Dict[Cell, Tuple[int, int]] = field(default_factory=dict)
    seed: int = 0
    anchor: Optional[Cell] = None  # piece cell at local (0, 0)

    def shift(self, dx: int, dz: int) -> None:
        self.network = {(x + dx, z + dz): c for (x, z), c in self.network.items()}
        self.zones = {(x + dx, z + dz): v for (x, z), v in self.zones.items()}

    def place(self, cells: Sequence[PlacedCell]) -> None:
        for c in cells:
            self.zones.pop((c.x, c.z), None)
            self.network[c.x, c.z] = SimCell(c.tile_id, c.rotation, c.flipped, tuple(c.nets))

    def paint_zone(self, cell: Cell, zone: int, wealth: int) -> None:
        if cell in self.network:
            return
        if zone:
            self.zones[cell] = (zone, wealth)
        else:
            self.zones.pop(cell, None)

    def _cell_zone_wealth(self, x: int, z: int) -> Tuple[int, int]:
        def around(offsets):
            return [self.zones.get((x + dx, z + dz), (0, 0)) for dx, dz in offsets]

        edges, diagonals = around(EDGES), around(DIAGONALS)

        def lots(cells):
            return [wealth for zone, wealth in cells if wealth or ZONES[zone & 15].wealthless]

        zone = network_zone(0, [zone for zone, _ in edges], [zone for zone, _ in diagonals])
        return zone, network_wealth(lots(edges), lots(diagonals))

    def resolve(self, virtual_dat, live=None) -> Dict[Cell, CellResult]:
        """*live*: (entry, T21Config) of the edited T21, used instead of its indexed copy unless it is shadowed."""
        if live is not None and virtual_dat.getEntry(*live[0].tgi) is not live[0]:
            live = None
        found = {c: self._cell_zone_wealth(*c) for c in self.network}
        # Avenues take the most common zone and wealth of their connected run.
        seen = set()
        for start, cell in self.network.items():
            if start in seen or AVENUE not in cell.nets:
                continue
            run, stack = [], [start]
            seen.add(start)
            while stack:
                x, z = at = stack.pop()
                run.append(at)
                for dx, dz in EDGES:
                    near = (x + dx, z + dz)
                    if near not in seen and AVENUE in getattr(self.network.get(near), 'nets', ()):
                        seen.add(near)
                        stack.append(near)
            common = (run_majority([found[c][0] for c in run], 16), run_majority([found[c][1] for c in run], 4))
            found.update(dict.fromkeys(run, common))

        results = {}
        ox, oz = self.origin
        for (x, z), cell in self.network.items():
            zone, wealth = found[x, z]
            candidates = []
            if cell.tile_id is not None:
                args = (ox + x, oz + z, zone, wealth, cell.rotation, cell.flipped)
                candidates = cell_candidates(virtual_dat, cell.tile_id, *args)
                if live is not None:
                    candidates = [d for d in candidates if d.tgi != tuple(live[0].tgi)]
                    if cell.tile_id in live[1].tile_ids and live[1].applies_at(*args):
                        candidates.append(live[1])
            pick = random.Random(hash((self.seed, x, z))).choice(candidates) if candidates else None
            results[x, z] = CellResult(zone, wealth, variation_for(zone, wealth), candidates, pick)
        return results


LAYOUTS = ('single', 'run', 'avenue', 'block', 'piece')
AVENUE_STRAIGHT = 0x04006100
BASE_STRAIGHTS = frozenset(BASE_STRAIGHT.values())


def default_layout(tile: int) -> str:
    return 'avenue' if tile == AVENUE_STRAIGHT else 'run' if tile in BASE_STRAIGHTS else 'single'


def _lot_dir(lx: float, lz: float, rot: int, flipped: bool) -> Cell:
    """Unit cell step from the tile centre towards lot point (lx, lz)."""
    wx, wz = lot_to_world(lx, lz, rot, flipped)
    return round((wx - 8) / 8), round((wz - 8) / 8)


def build_world(layout: str, tile: int, rot: int, flipped: bool, side_a: Tuple[int, int], side_b: Tuple[int, int],
                piece_cells: Sequence[PlacedCell] = (), anchor: Optional[Cell] = None) -> Optional[SimWorld]:
    """Network around the edited tile at (0, 0), zoned side_a west/north and side_b east/south. A piece is centred
    on *anchor* if that cell lays *tile*, else on its first cell of *tile*; None without such a cell."""
    world = SimWorld()
    ax, az = _lot_dir(8, 16, rot, flipped)  # straight tiles run along lot z
    # Avenue halves pair across the median at the lot x = 0 edge.
    mx, mz = _lot_dir(0, 8, rot, flipped)
    if layout == 'piece':
        cells = [c for c in piece_cells if c.tile_id == tile]
        at = next((c for c in cells if (c.x, c.z) == anchor), cells[0] if cells else None)
        if at is None:
            return None
        world.anchor = (at.x, at.z)
        world.place([PlacedCell(c.x - at.x, c.z - at.z, c.tile_id, c.rotation, c.flipped, c.nets, c.from_piece)
                     for c in piece_cells])
    elif layout == 'block':
        avenue = tile == AVENUE_STRAIGHT  # two avenues side by side
        for a in range(4):
            for k in range(4):
                world.network[ax * a + mx * k, az * a + mz * k] = SimCell(
                    tile, (rot + 2 * (k % 2 if avenue else 0)) & 3, flipped, (AVENUE,) if avenue else ())
    else:
        run = [(ax * i, az * i) for i in range(-2, 3)] if layout in ('run', 'avenue') else [(0, 0)]
        nets = (AVENUE,) if layout == 'avenue' else ()
        for c in run:
            world.network[c] = SimCell(tile, rot, flipped, nets)
        if layout == 'avenue':
            for x, z in run:  # the other half is the same tile turned round
                world.network[x + mx, z + mz] = SimCell(tile, (rot + 2) & 3, flipped, nets)
    axis = 0 if ax == 0 else 1
    spans = list(zip(*world.network))
    middle = min(spans[axis]) + max(spans[axis])
    for x in range(min(spans[0]) - 2, max(spans[0]) + 3):
        for z in range(min(spans[1]) - 2, max(spans[1]) + 3):
            world.paint_zone((x, z), *(side_a if 2 * (x, z)[axis] < middle else side_b))
    return world
