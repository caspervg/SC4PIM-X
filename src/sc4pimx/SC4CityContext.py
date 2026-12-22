"""Procedural neighbourhood around a lot for the 3D preview: layout, triangle meshes and lighting.

Layout runs on tiles of TILE_M metres with the lot at [0, lot_w) x [0, lot_d). Geometry is in metres in the
same frame (y up, ground at 0); meshes are recentred on the lot. The order of random draws defines the
output of a seed: bump CONTEXT_GENERATOR_VERSION when changing it.

Road flags (lot property 0x4A4A88F0) 1, 2, 4, 8 put a road along column tx=-1, row tz=-1, column tx=lot_w
and row tz=lot_d. Unflagged sides never get a bordering road.

Helpers taking `along_x` accept (along, across) coordinates: along is x when true, else z.
"""
from __future__ import annotations

import hashlib
import math
import random
from collections import Counter, defaultdict
from dataclasses import dataclass, replace
from itertools import chain, groupby
from operator import attrgetter
from typing import NamedTuple

import numpy

CONTEXT_GENERATOR_VERSION = 8
BAT_VERTICAL_SCALE = 1.33  # BAT convention for SC4's vertical squash; applied to meshes only, not flat ground
TREE_MATURITY_SCALE = 2.0
TILE_M = 16.0
ROADWAY_M = 10.0
SIDEWALK_M = 3.0  # each side of the roadway
PARKING_STALL_M = 2.7
PARKING_DEPTH_M = 5.2
PARKING_AISLE_M = 6.0

EDGE_XMIN, EDGE_ZMIN, EDGE_XMAX, EDGE_ZMAX = "xmin", "zmin", "xmax", "zmax"
ROAD_FLAG_EDGES = ((1, EDGE_XMIN), (2, EDGE_ZMIN), (4, EDGE_XMAX), (8, EDGE_ZMAX))
_OPPOSITE = {EDGE_XMIN: EDGE_XMAX, EDGE_XMAX: EDGE_XMIN, EDGE_ZMIN: EDGE_ZMAX, EDGE_ZMAX: EDGE_ZMIN}
_Z_EDGES = (EDGE_ZMIN, EDGE_ZMAX)
_LOW_EDGES = (EDGE_XMIN, EDGE_ZMIN)

STYLE_URBAN, STYLE_SUBURBAN, STYLE_INDUSTRIAL = "urban", "suburban", "industrial"
STYLE_CIVIC, STYLE_RURAL, STYLE_MIXED = "civic", "rural", "mixed"
ROAD_STREET, ROAD_AVENUE, ROAD_BIKE, ROAD_PEDESTRIAN = "street", "avenue", "bike", "pedestrian"
SEASON_SPRING, SEASON_SUMMER, SEASON_AUTUMN, SEASON_WINTER = "spring", "summer", "autumn", "winter"
LEVEL_LOW, LEVEL_MEDIUM, LEVEL_HIGH = "low", "medium", "high"
CONTEXT_LEVELS = (LEVEL_LOW, LEVEL_MEDIUM, LEVEL_HIGH)

MAX_BOXES = 2500
MAX_TREES = 1400
MAX_LIT_WINDOWS = 2400
MAX_DETAIL_BOXES = 3000
MAX_FACADE_QUADS = 6500
MAX_NIGHT_LIGHTS = 800
MAX_CONTEXT_VERTICES = 500_000

MAT_GROUND, MAT_ROAD, MAT_SIDEWALK, MAT_PARK, MAT_PLAZA = "ground", "road", "sidewalk", "park", "plaza"
MAT_PARKING, MAT_PARKING_AISLE, MAT_YARD = "parking", "parking_aisle", "yard"
MAT_WALL, MAT_ROOF, MAT_ROOF_PITCHED = "wall", "roof", "roof_pitched"
MAT_TRUNK, MAT_CANOPY, MAT_MARKING, MAT_CONTACT, MAT_CURB = "trunk", "canopy", "marking", "contact", "curb"
MAT_WINDOW, MAT_DOOR, MAT_STOREFRONT, MAT_AWNING = "window", "door", "storefront", "awning"
MAT_METAL, MAT_DARK_METAL, MAT_BRICK, MAT_HEDGE, MAT_FIELD = "metal", "dark_metal", "brick", "hedge", "field"
MAT_VEHICLE_RED, MAT_VEHICLE_BLUE, MAT_VEHICLE_NEUTRAL = "vehicle_red", "vehicle_blue", "vehicle_neutral"
MAT_LAMP, MAT_BENCH, MAT_WATER, MAT_HORIZON = "lamp", "bench", "water", "horizon"
MAT_BIKE_LANE, MAT_PEDESTRIAN, MAT_ISLAND, MAT_ACCESSIBLE = "bike_lane", "pedestrian", "island", "accessible"

# Ground stack, all below the lot's own textures at y=0.
_Y_GROUND = -0.10
_Y_PARCEL = -0.06
_Y_PARKING_AISLE = -0.055
_Y_CONTACT = -0.05
_Y_ROAD = -0.04
_Y_MARKING = -0.035
_Y_SIDEWALK = -0.02
_Y_BUILDING_BASE = -0.08

_PURPOSE_STYLES = {1: STYLE_SUBURBAN, 2: STYLE_URBAN, 3: STYLE_URBAN, 5: STYLE_RURAL,
                   6: STYLE_INDUSTRIAL, 7: STYLE_INDUSTRIAL, 8: STYLE_INDUSTRIAL}


def season_for_month(month):
    try:
        month = int(month)
    except (TypeError, ValueError):
        month = 7
    for season, months in ((SEASON_SPRING, (3, 4, 5)), (SEASON_AUTUMN, (9, 10, 11)), (SEASON_WINTER, (12, 1, 2))):
        if month in months:
            return season
    return SEASON_SUMMER


def _ints(values):
    for value in values:
        try:
            yield int(value)
        except (TypeError, ValueError):
            continue


def infer_context_style(purpose_types=None, building_purpose=None, *, civic=False, park=False):
    """purpose_types: lot property 0x88EDC796; building_purpose: building property 0x27812833."""
    if park or civic:
        return STYLE_CIVIC
    styles = {_PURPOSE_STYLES.get(value) for value in _ints(purpose_types or ())} - {None}
    if not styles:
        if not isinstance(building_purpose, (tuple, list, set)):
            building_purpose = (building_purpose,)
        table = {**_PURPOSE_STYLES, 4: STYLE_URBAN}
        styles = {table.get(value) for value in _ints(building_purpose)} - {None}
    return styles.pop() if len(styles) == 1 else STYLE_MIXED


def infer_context_levels(growth_stages=(), occupant_sizes=()):
    """(density, height) levels from growth stages and (w, height, d) occupant sizes in metres."""
    heights = []
    for size in occupant_sizes or ():
        try:
            if len(size) >= 2:
                heights.append(float(size[1]))
        except (TypeError, ValueError):
            continue
    stage = max(_ints(growth_stages or ()), default=4)
    tallest = max(heights, default=18.0)
    density = LEVEL_HIGH if stage >= 6 else LEVEL_LOW if stage <= 2 else LEVEL_MEDIUM
    if tallest >= 40.0 or stage >= 7:
        return density, LEVEL_HIGH
    return density, LEVEL_LOW if tallest <= 12.0 and stage <= 3 else LEVEL_MEDIUM


def road_edges_from_flags(flags):
    try:
        value = int(flags)
    except (TypeError, ValueError):
        return frozenset()
    return frozenset(edge for bit, edge in ROAD_FLAG_EDGES if value & bit)


def _digest(text):
    return int.from_bytes(hashlib.blake2b(text, digest_size=8).digest(), "little")


def default_context_seed(tgi, version=CONTEXT_GENERATOR_VERSION):
    t, g, i = (int(v) & 0xFFFFFFFF for v in tgi)
    return _digest(b"sc4pimx-city-context:%d:%d:%d:%d" % (int(version), t, g, i))


def variation_seed(base_seed, nonce):
    return _digest(b"sc4pimx-city-variation:%d:%d" % (int(base_seed), int(nonce)))


def context_seed(tgi, nonce=None):
    default = default_context_seed(tgi)
    return default if nonce is None else variation_seed(default, nonce)


class StylePreset(NamedTuple):
    block_pitch: tuple  # tiles between streets
    first_block: tuple  # tiles of block on an unflagged side
    parcel_max: int  # tiles
    parcel_min: int
    front_setback: tuple  # metres
    side_gap: tuple
    height: tuple  # wall metres
    corner_boost: float
    open_space: float  # probabilities
    parking: float
    tree_density: float
    street_tree_spacing: float  # metres
    pitched_roofs: float
    archetypes: tuple  # (name, weight)


def _weights(**weights):
    return tuple(weights.items())


STYLE_PRESETS = {
    STYLE_URBAN: StylePreset(
        (4, 6), (2, 3), 4, 1, (0.5, 2.0), (0.3, 1.0), (9.0, 34.0), 1.45, 0.10, 0.06, 0.55, 10.0, 0.05,
        _weights(row=4, slab=3, lshape=2, podium=3, stepped=2, courtyard=2)),
    STYLE_SUBURBAN: StylePreset(
        (5, 8), (2, 4), 3, 1, (3.5, 6.0), (2.0, 4.0), (3.5, 8.5), 1.15, 0.12, 0.03, 0.85, 8.0, 0.85,
        _weights(detached=6, row=2, lshape=2)),
    STYLE_INDUSTRIAL: StylePreset(
        (6, 9), (3, 5), 6, 2, (2.0, 6.0), (1.5, 4.0), (5.0, 13.0), 1.1, 0.05, 0.16, 0.25, 16.0, 0.30,
        _weights(shed=6, slab=3, lshape=1, stepped=1)),
    STYLE_CIVIC: StylePreset(
        (5, 8), (2, 4), 4, 1, (2.5, 5.0), (1.5, 3.0), (4.5, 13.0), 1.2, 0.28, 0.08, 0.75, 9.0, 0.45,
        _weights(detached=3, slab=3, lshape=2, courtyard=2, row=1)),
    STYLE_RURAL: StylePreset(
        (8, 12), (3, 6), 8, 2, (4.0, 8.0), (3.0, 6.0), (3.5, 7.5), 1.0, 0.38, 0.02, 0.55, 13.0, 0.9,
        _weights(detached=5, shed=3, lshape=1)),
    STYLE_MIXED: StylePreset(
        (5, 7), (2, 4), 4, 1, (1.5, 4.0), (1.0, 3.0), (5.0, 18.0), 1.3, 0.13, 0.07, 0.6, 10.0, 0.35,
        _weights(row=3, detached=2, slab=3, lshape=2, podium=1, stepped=1, courtyard=1)),
}


@dataclass(frozen=True)
class Rect:
    material: str
    x0: float
    z0: float
    x1: float
    z1: float
    y: float


@dataclass(frozen=True)
class Box:
    material: str
    x0: float
    z0: float
    x1: float
    z1: float
    y0: float
    y1: float
    tint: float = 1.0


@dataclass(frozen=True)
class Roof:
    """Gable roof; axis ('x' or 'z') is the direction of the ridge."""

    x0: float
    z0: float
    x1: float
    z1: float
    eave_y: float
    ridge_y: float
    axis: str
    tint: float = 1.0


@dataclass(frozen=True)
class Tree:
    x: float
    z: float
    base_y: float
    trunk_h: float
    canopy_h: float
    radius: float
    conifer: bool = False
    rotation: float = 0.0
    tint: float = 1.0


@dataclass(frozen=True)
class Quad:
    """Single-sided; points are four (x, y, z)."""

    material: str
    points: tuple
    tint: float = 1.0


@dataclass(frozen=True)
class ActorRoute:
    axis: str  # "h" runs along x, "v" along z
    start: int  # tiles, end exclusive
    end: int
    kind: str
    motor_lanes: tuple  # (cross coordinate in metres, direction)
    walk_lanes: tuple  # cross coordinates
    bike_lanes: tuple  # (cross coordinate, direction)
    stops: tuple  # tile coordinates along the route of its junctions


@dataclass(frozen=True)
class ContextScene:
    lot_w: int
    lot_d: int
    margin: int
    style: str
    seed: int
    version: int
    road_tiles: tuple
    rects: tuple
    boxes: tuple
    roofs: tuple
    trees: tuple
    detail_rects: tuple
    detail_boxes: tuple
    detail_quads: tuple
    road_profiles: tuple  # (axis, tile coordinate, road kind)
    actor_routes: tuple
    detail_level: str = LEVEL_HIGH
    vertical_scale: float = BAT_VERTICAL_SCALE
    season: str = SEASON_SUMMER


def _point(along_x, along, across):
    return (along, across) if along_x else (across, along)


def _rect(along_x, material, a0, c0, a1, c1, y):
    return Rect(material, a0, c0, a1, c1, y) if along_x else Rect(material, c0, a0, c1, a1, y)


def _box(along_x, material, a0, c0, a1, c1, y0, y1, tint=1.0):
    return Box(material, a0, c0, a1, c1, y0, y1, tint) if along_x else Box(material, c0, a0, c1, a1, y0, y1, tint)


def _outside(x, z, width, depth):
    """Chebyshev distance of a point from [0, width] x [0, depth]."""
    return max(0.0, -x, x - width, -z, z - depth)


def _row_major(tile):
    return tile[1], tile[0]


def _weighted_choice(rng, weighted):
    pick = rng.uniform(0.0, sum(weight for _, weight in weighted))
    for name, weight in weighted:
        pick -= weight
        if pick <= 0.0:
            return name
    return weighted[-1][0]


def _rect_decompose(cells):
    """Greedy (tx0, tz0, tx1, tz1) rectangles, top-left first, ends exclusive."""
    remaining = set(cells)
    while remaining:
        tx0, tz0 = min(remaining, key=_row_major)
        tx1, tz1 = tx0 + 1, tz0 + 1
        while (tx1, tz0) in remaining:
            tx1 += 1
        while all((tx, tz1) in remaining for tx in range(tx0, tx1)):
            tz1 += 1
        remaining.difference_update((tx, tz) for tz in range(tz0, tz1) for tx in range(tx0, tx1))
        yield tx0, tz0, tx1, tz1


def _split_parcel(rect, rng, preset):
    tx0, tz0, tx1, tz1 = rect
    w, d = tx1 - tx0, tz1 - tz0
    longest, smallest = max(w, d), preset.parcel_min
    if longest <= preset.parcel_max or longest < 2 * smallest:
        return [rect]
    offset = rng.randint(smallest, longest - smallest)
    if w >= d:
        halves = (tx0, tz0, tx0 + offset, tz1), (tx0 + offset, tz0, tx1, tz1)
    else:
        halves = (tx0, tz0, tx1, tz0 + offset), (tx0, tz0 + offset, tx1, tz1)
    return [parcel for half in halves for parcel in _split_parcel(half, rng, preset)]


def _front_slab(envelope, front, depth):
    """The part of (x0, z0, x1, z1) within `depth` metres of its front edge."""
    x0, z0, x1, z1 = envelope
    if front == EDGE_ZMIN:
        return x0, z0, x1, min(z1, z0 + depth)
    if front == EDGE_ZMAX:
        return x0, max(z0, z1 - depth), x1, z1
    if front == EDGE_XMIN:
        return x0, z0, min(x1, x0 + depth), z1
    return max(x0, x1 - depth), z0, x1, z1


def _clamp_span(rng, low, high, span):
    return span if span <= low else rng.uniform(low, min(high, span))


def _frontage_point(rect, front, inset):
    cx, cz = (rect.x0 + rect.x1) * 0.5, (rect.z0 + rect.z1) * 0.5
    points = {EDGE_ZMIN: (cx, rect.z0 + inset), EDGE_ZMAX: (cx, rect.z1 - inset), EDGE_XMIN: (rect.x0 + inset, cz)}
    return points.get(front, (rect.x1 - inset, cz))


def _strip(rect, front, width, material, y, reach=None):
    """`width` wide from the middle of the front side to the centre, or `reach` metres in if that is less."""
    runs_z = front in _Z_EDGES
    cx, cz = (rect.x0 + rect.x1) * 0.5, (rect.z0 + rect.z1) * 0.5
    across, middle, low, high = (cx, cz, rect.z0, rect.z1) if runs_z else (cz, cx, rect.x0, rect.x1)
    if front in _LOW_EDGES:
        start, end = low, middle if reach is None else min(middle, low + reach)
    else:
        start, end = middle if reach is None else max(middle, high - reach), high
    return _rect(not runs_z, material, start, across - width / 2, end, across + width / 2, y)


def _car(rng, x, z, along_x):
    """Underbody, body, hood, glasshouse, trunk and four wheels."""
    # length, width, roof height, half cabin length: compact, sedan (twice as likely), van
    sedan = (4.25, 1.82, 1.30, 1.04)
    length, width, roof, cabin = rng.choice(((3.72, 1.76, 1.24, 0.92), sedan, sedan, (4.72, 1.94, 1.62, 1.55)))
    paint = rng.choice((MAT_VEHICLE_RED, MAT_VEHICLE_BLUE, MAT_VEHICLE_NEUTRAL, MAT_VEHICLE_NEUTRAL))
    along, across = _point(along_x, x, z)
    a0, a1, c0, c1 = along - length / 2, along + length / 2, across - width / 2, across + width / 2
    parts = [
        _box(along_x, MAT_DARK_METAL, a0 + 0.15, c0 + 0.12, a1 - 0.15, c1 - 0.12, 0.08, 0.30, 0.72),
        _box(along_x, paint, a0, c0, a1, c1, 0.30, 0.68, rng.uniform(0.92, 1.08)),
        _box(along_x, paint, a0 + 0.18, c0 + 0.08, along - cabin, c1 - 0.08, 0.68, 0.82),
        _box(along_x, MAT_WINDOW, along - cabin, c0 + 0.16, along + cabin, c1 - 0.16, 0.68, roof, 0.72),
        _box(along_x, paint, along + cabin, c0 + 0.08, a1 - 0.12, c1 - 0.08, 0.68, 0.80),
    ]
    axle = length * 0.31
    parts += [_box(along_x, MAT_DARK_METAL, wheel - 0.34, side - 0.10, wheel + 0.34, side + 0.10, 0.02, 0.48)
              for wheel in (along - axle, along + axle) for side in (c0 - 0.03, c1 + 0.03)]
    return parts


def _facade_quad(along_x, plane, low, high, y0, y1, material, tint=1.0, reverse=False):
    points = ((low, y0, plane), (high, y0, plane), (high, y1, plane), (low, y1, plane))
    if not along_x:
        points = tuple((across, y, along) for along, y, across in points)
    return Quad(material, points[::-1] if reverse else points, tint)


def _footprint(item):
    return round(item.x0, 2), round(item.z0, 2), round(item.x1, 2), round(item.z1, 2)


class _Town:
    """Layout under construction. Tiles are (tx, tz)."""

    def __init__(self, lot_w, lot_d, margin, style, preset, detail, rng):
        self.lot_w, self.lot_d, self.margin = lot_w, lot_d, margin
        self.style, self.preset, self.detail, self.rng = style, preset, detail, rng
        self.x_range = range(-margin, lot_w + margin)
        self.z_range = range(-margin, lot_d + margin)
        self.roads = set()
        self.tiles = []  # roads in row-major order, set once classified
        self.kinds = {"h": {}, "v": {}}  # "h": tz of a row corridor -> road kind; "v": tx of a column
        self.rects, self.boxes, self.roofs, self.trees = [], [], [], []
        self.detail_rects, self.detail_boxes, self.detail_quads = [], [], []
        self.groups = []  # detail boxes forming one object, budgeted together
        self.open_spaces, self.bays, self.placements = [], [], []

    def free(self, tx, tz):
        return (tx in self.x_range and tz in self.z_range and (tx, tz) not in self.roads
                and not (0 <= tx < self.lot_w and 0 <= tz < self.lot_d))

    def pave(self, tile):
        if self.free(*tile):
            self.roads.add(tile)

    def carve(self, column, line, low=-1 << 30, high=1 << 30):
        span = self.z_range if column else self.x_range
        for t in range(max(low, span.start), min(high, span.stop - 1) + 1):
            self.pave((line, t) if column else (t, line))

    def carve_streets(self, road_edges):
        rng, pitch = self.rng, self.preset.block_pitch
        lines = []  # street columns, then street rows
        for size, low_edge, high_edge, span in ((self.lot_w, EDGE_XMIN, EDGE_XMAX, self.x_range),
                                                (self.lot_d, EDGE_ZMIN, EDGE_ZMAX, self.z_range)):
            found = [line for edge, line in ((low_edge, -1), (high_edge, size)) if edge in road_edges]
            for edge, border, sign, limit in ((low_edge, -1, -1, span.start), (high_edge, size, 1, span.stop - 1)):
                first = rng.randint(*pitch) if edge in road_edges else 1 + rng.randint(*self.preset.first_block)
                pos = border + sign * first
                while (limit - pos) * sign >= 3:
                    found.append(pos)
                    pos += sign * rng.randint(*pitch)
            lines.append(found)
        for column, found in zip((True, False), lines):
            for line in found:
                self.carve(column, line)
        # Beside a wide lot, more streets run from the grid edge to the first street (T junctions).
        for column, size, other in ((True, self.lot_w, self.lot_d), (False, self.lot_d, self.lot_w)):
            if size < pitch[0] + 2:
                continue
            crossing = lines[1 if column else 0]
            before = [line for line in crossing if line < 0]
            after = [line for line in crossing if line >= other]
            pos = rng.randint(2, max(2, pitch[0]))
            while pos <= size - 3:
                if before:
                    self.carve(column, pos, high=max(before) - 1)
                if after:
                    self.carve(column, pos, low=min(after) + 1)
                pos += rng.randint(*pitch)

    def classify_streets(self):
        rng, roads = self.rng, self.roads
        avenue_chance, bike_chance, walk_chance = {
            STYLE_URBAN: (0.82, 0.20, 0.09),
            STYLE_SUBURBAN: (0.34, 0.18, 0.05),
            STYLE_INDUSTRIAL: (0.70, 0.08, 0.02),
            STYLE_CIVIC: (0.55, 0.24, 0.15),
            STYLE_RURAL: (0.12, 0.04, 0.05),
        }.get(self.style, (0.60, 0.16, 0.08))
        lines = {
            "h": sorted({tz for tx, tz in roads if (tx - 1, tz) in roads or (tx + 1, tz) in roads}),
            "v": sorted({tx for tx, tz in roads if (tx, tz - 1) in roads or (tx, tz + 1) in roads}),
        }
        avenues = {}
        for axis, index in (("h", 1), ("v", 0)):
            length = Counter(tile[index] for tile in roads)
            candidates = [line for line in lines[axis] if length[line] >= 8]
            if candidates and rng.random() < avenue_chance:
                longest = max(length[line] for line in candidates)
                avenues[axis] = rng.choice([line for line in candidates if length[line] >= longest * 0.75])
        for axis, size in (("h", self.lot_d), ("v", self.lot_w)):
            for line in lines[axis]:
                if line == avenues.get(axis):
                    self.kinds[axis][line] = ROAD_AVENUE
                    continue
                roll = rng.random()
                # No promenade in place of a street bordering the lot.
                if line not in (-1, size) and roll < walk_chance:
                    self.kinds[axis][line] = ROAD_PEDESTRIAN
                else:
                    self.kinds[axis][line] = ROAD_BIKE if roll < walk_chance + bike_chance else ROAD_STREET
        for axis in "hv":
            if axis in avenues:
                self.widen(axis, avenues[axis])
        self.tiles = sorted(roads, key=_row_major)

    def widen(self, axis, line):
        column = axis == "v"
        bounds, span = (self.x_range, self.z_range) if column else (self.z_range, self.x_range)
        away = -1 if line < 0 else 1
        for pair in (line + away, line - away):
            if pair in bounds and any(self.free(*_point(column, pair, t)) for t in span):
                for t in span:
                    if _point(column, line, t) in self.roads:
                        self.pave(_point(column, pair, t))
                self.kinds[axis][pair] = ROAD_AVENUE
                return

    def street_tile(self, tx, tz):
        """North, south, west, east road neighbours, then the kind of the row and column corridor or None."""
        roads = self.roads
        n, s = (tx, tz - 1) in roads, (tx, tz + 1) in roads
        w, e = (tx - 1, tz) in roads, (tx + 1, tz) in roads
        return (n, s, w, e, self.kinds["h"].get(tz) if w or e else None,
                self.kinds["v"].get(tx) if n or s else None)

    def span(self, axis, line, kind, crossing=None):
        """(near, far, material) of a corridor's surface across one of its tiles."""
        if kind == ROAD_AVENUE:
            kinds = self.kinds[axis]
            return (0.0 if kinds.get(line - 1) == ROAD_AVENUE else 2.0,
                    TILE_M if kinds.get(line + 1) == ROAD_AVENUE else 14.0, MAT_ROAD)
        if kind == ROAD_PEDESTRIAN:
            width = 4.0 if crossing not in (None, ROAD_PEDESTRIAN) else 8.0
            return (TILE_M - width) * 0.5, (TILE_M + width) * 0.5, MAT_PEDESTRIAN
        return SIDEWALK_M, SIDEWALK_M + ROADWAY_M, MAT_ROAD

    def lay_ground(self):
        """Four rects framing, never covering, the lot."""
        x0 = z0 = -self.margin * TILE_M
        x1, z1 = self.x_range.stop * TILE_M, self.z_range.stop * TILE_M
        lot_x, lot_z = self.lot_w * TILE_M, self.lot_d * TILE_M
        for bounds in ((x0, z0, x1, 0.0), (x0, lot_z, x1, z1), (x0, 0.0, 0.0, lot_z), (lot_x, 0.0, x1, lot_z)):
            self.rects.append(Rect(MAT_GROUND, *bounds, _Y_GROUND))

    def lay_corridors(self):
        rects = self.rects
        for tx, tz in self.tiles:
            n, s, w, e, hkind, vkind = self.street_tile(tx, tz)
            x, z = tx * TILE_M, tz * TILE_M
            hz0, hz1, hmaterial = self.span("h", tz, hkind, vkind) if hkind else (8.0, 8.0, MAT_ROAD)
            vx0, vx1, vmaterial = self.span("v", tx, vkind, hkind) if vkind else (8.0, 8.0, MAT_ROAD)
            if hkind:
                y = _Y_ROAD + (0.006 if hmaterial == MAT_PEDESTRIAN else 0.0)
                rects.append(Rect(hmaterial, x + (0 if w else vx0), z + hz0, x + (TILE_M if e else vx1), z + hz1, y))
            if vkind:
                y = _Y_ROAD + (0.006 if vmaterial == MAT_PEDESTRIAN else 0.0)
                rects.append(Rect(vmaterial, x + vx0, z + (0 if n else hz0), x + vx1, z + (TILE_M if s else hz1), y))
            if hkind and vkind:
                # Sidewalks only in the four corners.
                for sx0, sx1 in ((0.0, vx0), (vx1, TILE_M)):
                    if sx1 <= sx0:
                        continue
                    if hz0 > 0.0:
                        rects.append(Rect(MAT_SIDEWALK, x + sx0, z, x + sx1, z + hz0, _Y_SIDEWALK))
                    if hz1 < TILE_M:
                        rects.append(Rect(MAT_SIDEWALK, x + sx0, z + hz1, x + sx1, z + TILE_M, _Y_SIDEWALK))
            elif hkind or vkind:
                along_x = bool(hkind)
                near, far = (hz0, hz1) if along_x else (vx0, vx1)
                along, across = _point(along_x, x, z)
                end = along + TILE_M
                if near > 0.0:
                    rects.append(_rect(along_x, MAT_SIDEWALK, along, across, end, across + near, _Y_SIDEWALK))
                if far < TILE_M:
                    rects.append(_rect(along_x, MAT_SIDEWALK, along, across + far, end, across + TILE_M, _Y_SIDEWALK))
                self.mark_street(along_x, hkind or vkind, tz if along_x else tx, along, across, near, far)

    def mark_street(self, along_x, kind, line, along, across, near, far):
        end = along + TILE_M

        def add(material, a0, c0, a1, c1, y=_Y_MARKING):
            self.detail_rects.append(_rect(along_x, material, a0, c0, a1, c1, y))

        for edge, inside in ((near, near > 0.0), (far, far < TILE_M)):
            if inside:
                add(MAT_CURB, along, across + edge - 0.12, end, across + edge + 0.12)
        if kind == ROAD_PEDESTRIAN:
            return
        if kind == ROAD_BIKE:
            for low, high in ((3.2, 4.65), (11.35, 12.8)):
                add(MAT_BIKE_LANE, along, across + low, end, across + high)
        c0, c1 = across + 7.9, across + 8.1
        if kind == ROAD_AVENUE:
            kinds = self.kinds["h" if along_x else "v"]
            median = {STYLE_SUBURBAN: MAT_HEDGE, STYLE_CIVIC: MAT_HEDGE, STYLE_URBAN: MAT_ISLAND,
                      STYLE_MIXED: MAT_ISLAND, STYLE_INDUSTRIAL: MAT_ISLAND}.get(self.style)
            lane = across + 8.0
            if kinds.get(line + 1) == ROAD_AVENUE:
                if median:
                    add(median, along, across + 15.4, end, across + 16.0, _Y_SIDEWALK)
                lane = across + (near + 15.4) * 0.5
            elif kinds.get(line - 1) == ROAD_AVENUE:
                if median:
                    add(median, along, across, end, across + 0.6, _Y_SIDEWALK)
                lane = across + (0.6 + far) * 0.5
            c0, c1 = lane - 0.1, lane + 0.1
        for start in (1.0, 9.0):
            add(MAT_MARKING, along + start, c0, along + start + 4.0, c1)

    def blocks(self):
        """Connected groups of free tiles, ordered by their first tile."""
        free = {(tx, tz) for tz in self.z_range for tx in self.x_range if self.free(tx, tz)}
        for start in sorted(free, key=_row_major):
            if start not in free:
                continue
            free.remove(start)
            cells = [start]
            for tx, tz in cells:  # grows while being walked
                for near in ((tx - 1, tz), (tx + 1, tz), (tx, tz - 1), (tx, tz + 1)):
                    if near in free:
                        free.remove(near)
                        cells.append(near)
            yield cells

    def fill_blocks(self):
        preset = self.preset
        for cells in self.blocks():
            rng = random.Random(self.rng.getrandbits(64))
            traits = (rng.uniform(0.85, 1.2), rng.uniform(*preset.front_setback),
                      _weighted_choice(rng, preset.archetypes))
            parcels = [parcel for rect in _rect_decompose(cells) for parcel in _split_parcel(rect, rng, preset)]
            for parcel in parcels:
                self.fill_parcel(parcel, rng, *traits)

    def fill_parcel(self, parcel, rng, height_factor, setback, favourite):
        preset, roads = self.preset, self.roads
        tx0, tz0, tx1, tz1 = parcel
        x0, z0, x1, z1 = (v * TILE_M for v in parcel)
        width, depth = tx1 - tx0, tz1 - tz0
        area = width * depth
        counts = {
            EDGE_ZMAX: sum((tx, tz1) in roads for tx in range(tx0, tx1)),
            EDGE_XMIN: sum((tx0 - 1, tz) in roads for tz in range(tz0, tz1)),
            EDGE_XMAX: sum((tx1, tz) in roads for tz in range(tz0, tz1)),
            EDGE_ZMIN: sum((tx, tz0 - 1) in roads for tx in range(tx0, tx1)),
        }
        sides = tuple(edge for edge, count in counts.items()
                      if count and count >= (width if edge in _Z_EDGES else depth) * 0.5)
        if not sides:  # landlocked: courtyard green
            self.rects.append(Rect(MAT_PARK, x0, z0, x1, z1, _Y_PARCEL))
            self.scatter(rng, x0, z0, x1, z1, max(1, area // 3), preset.tree_density)
            return
        front = max(sides, key=counts.get)
        distance = _outside((tx0 + tx1) * 0.5, (tz0 + tz1) * 0.5, self.lot_w, self.lot_d)
        falloff = min(1.0, max(0.0, (distance / self.margin - 0.4) / 0.6))
        open_chance = preset.open_space + falloff * 0.22
        roll = rng.random()
        surface = len(self.rects)  # every branch appends the parcel surface first
        if roll < min(0.8, open_chance):
            if area >= 2 and rng.random() < 0.35:
                self.plaza(rng, x0, z0, x1, z1)
            else:
                self.rects.append(Rect(MAT_PARK, x0, z0, x1, z1, _Y_PARCEL))
                self.scatter(rng, x0, z0, x1, z1, max(2, area), min(1.0, preset.tree_density + 0.2))
        elif roll < min(0.9, open_chance + preset.parking):
            self.parking(x0, z0, x1, z1, front)
        else:
            self.building(rng, (x0, z0, x1, z1), front, sides, falloff, height_factor, setback, favourite)
        self.open_spaces.append((self.rects[surface], front))

    def tree(self, rng, x, z, base_y, trunk, canopy, radius, conifer=False):
        scale = TREE_MATURITY_SCALE
        self.trees.append(Tree(x, z, base_y, trunk * scale, canopy * scale, radius * scale, conifer,
                               rng.uniform(0.0, math.tau), rng.uniform(0.92, 1.06)))

    def scatter(self, rng, x0, z0, x1, z1, count, density):
        if x1 - x0 <= 3.0 or z1 - z0 <= 3.0:
            return
        for _ in range(count):
            if rng.random() <= density:
                self.tree(rng, rng.uniform(x0 + 1.5, x1 - 1.5), rng.uniform(z0 + 1.5, z1 - 1.5), _Y_PARCEL,
                          rng.uniform(0.8, 1.6), rng.uniform(2.4, 4.2), rng.uniform(1.3, 2.2), rng.random() < 0.3)

    def plaza(self, rng, x0, z0, x1, z1):
        self.rects.append(Rect(MAT_PLAZA, x0, z0, x1, z1, _Y_PARCEL))
        run = x1 - x0 - 4.0
        count = max(2, int(run / 6.0))
        for i in range(count + 1):
            x = x0 + 2.0 + i * run / count
            for z in (z0 + 2.0, z1 - 2.0):
                self.tree(rng, x, z, _Y_PARCEL, 1.0, rng.uniform(2.2, 3.0), rng.uniform(1.2, 1.7))

    def parking(self, x0, z0, x1, z1, front):
        self.rects.append(Rect(MAT_PARKING, x0, z0, x1, z1, _Y_PARCEL))
        along_x = front in _Z_EDGES
        (edge0, edge1), (cross0, cross1) = _point(along_x, (x0, x1), (z0, z1))
        margin = 1.2
        count = min(40, int(max(0.0, edge1 - edge0 - 2 * margin) / PARKING_STALL_M))
        if count < 2 or cross1 - cross0 < PARKING_DEPTH_M + 2 * margin:
            return
        run = count * PARKING_STALL_M
        start = (edge0 + edge1 - run) * 0.5

        def mark(a0, c0, a1, c1):
            self.detail_rects.append(_rect(along_x, MAT_MARKING, a0, c0, a1, c1, _Y_MARKING))

        def row(curb, inner):
            low, high = sorted((curb, inner))
            for index in range(count + 1):
                position = start + index * PARKING_STALL_M
                mark(position - 0.06, low, position + 0.06, high)
            mark(start, inner - 0.06, start + run, inner + 0.06)
            middle = (curb + inner) * 0.5
            # (x, z, car heading along x): cars stand across the row.
            self.bays.extend((*_point(along_x, start + (i + 0.5) * PARKING_STALL_M, middle), not along_x)
                             for i in range(count))

        low_front = front in _LOW_EDGES
        sign = 1 if low_front else -1
        curb = cross0 + margin if low_front else cross1 - margin
        inner = curb + PARKING_DEPTH_M * sign
        row(curb, inner)
        if cross1 - cross0 >= 2 * margin + 2 * PARKING_DEPTH_M + PARKING_AISLE_M:
            rear = cross1 - margin if low_front else cross0 + margin
            rear_inner = rear - PARKING_DEPTH_M * sign
            row(rear, rear_inner)
            aisle0, aisle1 = sorted((inner, rear_inner))
        elif low_front:
            aisle0, aisle1 = inner, min(inner + PARKING_AISLE_M, cross1 - margin)
        else:
            aisle0, aisle1 = max(inner - PARKING_AISLE_M, cross0 + margin), inner
        self.rects.append(_rect(along_x, MAT_PARKING_AISLE, start, aisle0, start + run, aisle1, _Y_PARKING_AISLE))

    def building(self, rng, parcel, front, sides, falloff, height_factor, setback, favourite):
        preset = self.preset
        x0, z0, x1, z1 = parcel
        self.rects.append(Rect(MAT_YARD, x0, z0, x1, z1, _Y_PARCEL))
        side = rng.uniform(*preset.side_gap)
        rear = max(side, setback * rng.uniform(0.8, 1.6))
        margins = {**dict.fromkeys(_OPPOSITE, side), front: setback, _OPPOSITE[front]: rear}
        envelope = bx0, bz0, bx1, bz1 = (x0 + margins[EDGE_XMIN], z0 + margins[EDGE_ZMIN],
                                         x1 - margins[EDGE_XMAX], z1 - margins[EDGE_ZMAX])
        if bx1 - bx0 < 4.0 or bz1 - bz0 < 4.0:
            self.scatter(rng, x0, z0, x1, z1, 2, preset.tree_density)
            return
        corner = len(sides) >= 2
        height = rng.uniform(*preset.height) * height_factor * (1.0 - falloff * 0.35)
        if corner:
            height = min(height * preset.corner_boost, preset.height[1] * height_factor * preset.corner_boost)
        tint = rng.uniform(0.94, 1.04)
        archetype = favourite if rng.random() < 0.65 else _weighted_choice(rng, preset.archetypes)
        if corner and archetype in ("detached", "row", "slab") and min(bx1 - bx0, bz1 - bz0) >= 10.0:
            archetype = "lshape"
        first = len(self.boxes)
        mass = {"detached": self.detached, "row": self.row, "lshape": self.lshape, "courtyard": self.courtyard,
                "podium": self.podium, "stepped": self.stepped, "shed": self.shed}.get(archetype, self.slab)
        mass(rng, envelope, front, height, tint)
        if len(self.boxes) > first:
            self.placements.append((tuple(self.boxes[first:]), front, sides))

    def wall(self, x0, z0, x1, z1, top, tint, y0=_Y_BUILDING_BASE):
        self.boxes.append(Box(MAT_WALL, x0, z0, x1, z1, y0, top, tint))

    def gable(self, x0, z0, x1, z1, eave, ridge, tint):
        self.roofs.append(Roof(x0, z0, x1, z1, eave, ridge, "x" if x1 - x0 >= z1 - z0 else "z", tint))

    def house(self, rng, x0, z0, x1, z1, top, tint):
        """A wall block, when small maybe with a pitched roof."""
        self.wall(x0, z0, x1, z1, top, tint)
        narrow = min(x1 - x0, z1 - z0)
        if narrow <= 14.0 and rng.random() < self.preset.pitched_roofs:
            self.gable(x0, z0, x1, z1, top, top + narrow * rng.uniform(0.22, 0.34), tint)

    def detached(self, rng, envelope, front, height, tint):
        bx0, bz0, bx1, bz1 = envelope
        w = _clamp_span(rng, 7.0, 14.0, bx1 - bx0)
        d = _clamp_span(rng, 7.0, 12.0, bz1 - bz0)
        fx0, fz0, fx1, fz1 = _front_slab(envelope, front, d if front in _Z_EDGES else w)
        cx, cz = (fx0 + fx1) / 2.0, (fz0 + fz1) / 2.0
        self.house(rng, max(cx - w / 2.0, bx0), max(cz - d / 2.0, bz0), min(cx + w / 2.0, bx1),
                   min(cz + d / 2.0, bz1), min(height, 9.0), tint)
        if rng.random() < self.preset.tree_density:  # backyard tree
            rx0, rz0, rx1, rz1 = _front_slab(envelope, _OPPOSITE[front], 4.0)
            if rx1 - rx0 > 2.0 and rz1 - rz0 > 2.0:
                self.tree(rng, rng.uniform(rx0 + 1, rx1 - 1), rng.uniform(rz0 + 1, rz1 - 1), _Y_PARCEL,
                          rng.uniform(0.8, 1.4), rng.uniform(2.4, 3.8), rng.uniform(1.2, 2.0))

    def row(self, rng, envelope, front, height, tint):
        x0, z0, x1, z1 = _front_slab(envelope, front, rng.uniform(8.0, 12.0))
        along_x = front in _Z_EDGES
        (start, end), (c0, c1) = _point(along_x, (x0, x1), (z0, z1))
        length = end - start
        count = max(1, int(length / rng.uniform(7.0, 10.0)))
        for i in range(count):
            a0 = start + i * length / count
            a1 = start + ((i + 1) * length / count - (0.3 if i < count - 1 else 0.0))
            top = height * rng.uniform(0.85, 1.15)
            shade = tint * rng.uniform(0.97, 1.03)
            bounds = (a0, c0, a1, c1) if along_x else (c0, a0, c1, a1)
            self.house(rng, *bounds, top, shade)

    def slab(self, rng, envelope, front, height, tint):
        self.wall(*_front_slab(envelope, front, rng.uniform(10.0, 18.0)), height, tint)

    def lshape(self, rng, envelope, front, height, tint):
        bx0, bz0, bx1, bz1 = envelope
        wing = rng.uniform(6.0, 10.0)
        x0, z0, x1, z1 = _front_slab(envelope, front, wing)
        self.house(rng, x0, z0, x1, z1, height, tint)
        lower = height * rng.uniform(0.75, 0.95)
        if front in _Z_EDGES:
            z0, z1 = (z1, bz1) if front == EDGE_ZMIN else (bz0, z0)
            if z1 - z0 > 3.0:
                self.wall(bx0, z0, min(bx0 + wing, bx1), z1, lower, tint)
        else:
            x0, x1 = (x1, bx1) if front == EDGE_XMIN else (bx0, x0)
            if x1 - x0 > 3.0:
                self.wall(x0, bz0, x1, min(bz0 + wing, bz1), lower, tint)

    def courtyard(self, rng, envelope, front, height, tint):
        bx0, bz0, bx1, bz1 = envelope
        wing = rng.uniform(6.0, 9.0)
        if bx1 - bx0 < 2.5 * wing or bz1 - bz0 < 2.5 * wing:
            self.wall(*envelope, height, tint)
            return
        self.wall(bx0, bz0, bx1, bz0 + wing, height, tint)
        self.wall(bx0, bz1 - wing, bx1, bz1, height * rng.uniform(0.9, 1.05), tint)
        self.wall(bx0, bz0 + wing, bx0 + wing, bz1 - wing, height * 0.92, tint)
        self.wall(bx1 - wing, bz0 + wing, bx1, bz1 - wing, height * 0.92, tint)

    def podium(self, rng, envelope, front, height, tint):
        bx0, bz0, bx1, bz1 = envelope
        base = min(10.0, height * 0.35)
        self.wall(*envelope, base, tint)
        dx = (bx1 - bx0) * rng.uniform(0.18, 0.3)
        dz = (bz1 - bz0) * rng.uniform(0.18, 0.3)
        self.wall(bx0 + dx, bz0 + dz, bx1 - dx, bz1 - dz, height * rng.uniform(1.1, 1.4), tint * 1.02, base + 0.02)

    def stepped(self, rng, envelope, front, height, tint):
        x0, z0, x1, z1 = _front_slab(envelope, front, rng.uniform(10.0, 16.0))
        self.wall(x0, z0, x1, z1, height, tint)
        inset = min(x1 - x0, z1 - z0) * 0.22
        if inset > 1.5:
            self.wall(x0 + inset, z0 + inset, x1 - inset, z1 - inset, height * rng.uniform(1.25, 1.5), tint,
                      height + 0.02)

    def shed(self, rng, envelope, front, height, tint):
        bx0, bz0, bx1, bz1 = envelope
        top = min(height, rng.uniform(5.0, 9.0))
        self.wall(*envelope, top, tint)
        if rng.random() < self.preset.pitched_roofs:
            self.gable(*envelope, top, top + min(bx1 - bx0, bz1 - bz0) * 0.12, tint)

    def group(self, *parts):
        self.detail_boxes.extend(parts)
        self.groups.append(parts)

    def bollard(self, x, z):
        self.detail_boxes.append(Box(MAT_DARK_METAL, x - 0.10, z - 0.10, x + 0.10, z + 0.10, 0.0, 0.92, 0.88))

    def lamp(self, x, z):
        self.group(Box(MAT_DARK_METAL, x - 0.09, z - 0.09, x + 0.09, z + 0.09, 0.0, 4.2, 0.82),
                   Box(MAT_LAMP, x - 0.24, z - 0.24, x + 0.24, z + 0.24, 4.2 - 0.12, 4.2 + 0.28))

    def bench(self, x, z, along_x):
        along, across = _point(along_x, x, z)
        self.group(_box(along_x, MAT_BENCH, along - 1.0, across - 0.25, along + 1.0, across + 0.25, 0.42, 0.62),
                   _box(along_x, MAT_BENCH, along - 1.0, across + 0.18, along + 1.0, across + 0.30, 0.62, 1.15))

    def street_trees(self):
        rng, density = self.rng, self.preset.tree_density
        per_tile = max(1, int(TILE_M / max(6.0, self.preset.street_tree_spacing)))
        for tx, tz in self.tiles:
            n, s, w, e, _, _ = self.street_tile(tx, tz)
            along_x = w or e
            if along_x == (n or s):
                continue
            along, across = _point(along_x, tx * TILE_M, tz * TILE_M)
            for i in range(per_tile):
                if rng.random() > density:
                    continue
                offset = (i + 0.5) * TILE_M / per_tile + rng.uniform(-0.8, 0.8)
                height = rng.uniform(2.2, 3.4)
                radius = rng.uniform(1.0, 1.5)
                for side in (1.5, TILE_M - 1.5):
                    self.tree(rng, *_point(along_x, along + offset, across + side), _Y_SIDEWALK, 1.1, height, radius)

    def decorate_streets(self):
        rng, style = self.rng, self.style
        activity = {STYLE_URBAN: 0.55, STYLE_SUBURBAN: 0.28, STYLE_INDUSTRIAL: 0.38, STYLE_CIVIC: 0.42,
                    STYLE_RURAL: 0.12}.get(style, 0.38)
        dense = self.detail != LEVEL_LOW
        for tx, tz in self.tiles:
            distance = max(0, -tx, tx - self.lot_w + 1, -tz, tz - self.lot_d + 1)
            if distance > 11:
                continue
            n, s, w, e, hkind, vkind = self.street_tile(tx, tz)
            x, z = tx * TILE_M, tz * TILE_M
            if hkind and vkind:
                if distance <= 8:
                    if {hkind, vkind} == {ROAD_AVENUE, ROAD_PEDESTRIAN}:
                        self.raised_crossing(hkind == ROAD_PEDESTRIAN, x, z)
                    else:
                        self.junction(tx, tz, n, s, w, e, hkind, vkind)
                continue
            kind = hkind or vkind
            if not kind:
                continue
            along_x = bool(hkind)
            line = tz if along_x else tx
            kinds = self.kinds["h" if along_x else "v"]
            along, across = _point(along_x, x, z)
            if dense and kind == ROAD_STREET and rng.random() < activity * max(0.25, 1.0 - distance / 15.0):
                # x is drawn before z on both headings.
                if along_x:
                    self.group(*_car(rng, x + 8.0 + rng.uniform(-1.0, 1.0), z + rng.choice((4.0, 12.0)), True))
                else:
                    self.group(*_car(rng, x + rng.choice((4.0, 12.0)), z + 8.0 + rng.uniform(-1.0, 1.0), False))
            even = (tx + tz) % 2 == 0
            if dense and even and rng.random() < 0.72:
                if kind == ROAD_AVENUE and kinds.get(line + 1) == ROAD_AVENUE:
                    side = 1.25
                elif kind == ROAD_AVENUE and kinds.get(line - 1) == ROAD_AVENUE:
                    side = 14.75
                else:
                    side = rng.choice((1.25, 14.75))
                self.lamp(*_point(along_x, along + 8.0, across + side))
            if kind == ROAD_BIKE and even:
                for a in (along + 4.0, along + 12.0):
                    for side in (4.85, 11.15):
                        self.bollard(*_point(along_x, a, across + side))
            elif kind == ROAD_PEDESTRIAN and (tx + tz) % 3 == 0:
                self.bench(*_point(along_x, along + 8.0, across + 2.0), along_x)
            elif kind == ROAD_AVENUE and style in (STYLE_SUBURBAN, STYLE_CIVIC):
                if kinds.get(line + 1) == ROAD_AVENUE:  # planter on the paired seam
                    self.detail_boxes.append(_box(
                        along_x, MAT_HEDGE, along + 3.0, across + 15.55, along + 13.0, across + 16.45, 0.0, 0.72))

    def raised_crossing(self, along_x, x, z):
        """A promenade crossing an avenue, guarded by bollards."""
        along, across = _point(along_x, x, z)
        self.detail_rects.append(_rect(along_x, MAT_PEDESTRIAN, along + 1.0, across + 6.2, along + 15.0,
                                       across + 9.8, _Y_MARKING + 0.008))
        for a in (along + 1.8, along + 8.0, along + 14.2):
            for side in (5.9, 10.1):
                self.bollard(*_point(along_x, a, across + side))

    def junction(self, tx, tz, n, s, w, e, hkind, vkind):
        """Zebra bars, stop lines and two signals."""
        rows, columns = self.kinds["h"], self.kinds["v"]
        # The shared edge of a paired avenue is a seam, not an approach.
        if hkind == ROAD_AVENUE:
            n, s = n and rows.get(tz - 1) != ROAD_AVENUE, s and rows.get(tz + 1) != ROAD_AVENUE
        if vkind == ROAD_AVENUE:
            w, e = w and columns.get(tx - 1) != ROAD_AVENUE, e and columns.get(tx + 1) != ROAD_AVENUE
        x, z = tx * TILE_M, tz * TILE_M
        arms = []
        for along_x, axis, line, kind, near, far in ((False, "v", tx, vkind, n, s), (True, "h", tz, hkind, w, e)):
            low, high, _ = self.span(axis, line, kind if kind == ROAD_AVENUE else ROAD_STREET)
            arms.append((along_x, *_point(along_x, x, z), low, high, near, far))

        def add(along_x, a0, c0, a1, c1):
            self.detail_rects.append(_rect(along_x, MAT_MARKING, a0, c0, a1, c1, _Y_MARKING))

        for along_x, along, across, low, high, near, far in arms:
            position = low + 0.45
            while position + 0.5 <= high - 0.45:
                c0 = across + position
                if near:
                    add(along_x, along + 0.55, c0, along + 0.55 + 2.6, c0 + 0.5)
                if far:
                    add(along_x, along + TILE_M - 0.55 - 2.6, c0, along + TILE_M - 0.55, c0 + 0.5)
                position += 1.1
        for along_x, along, across, low, high, near, far in arms:
            c0, c1 = across + low + 0.35, across + high - 0.35
            if near:
                add(along_x, along + 0.18, c0, along + 0.18 + 0.24, c1)
            if far:
                add(along_x, along + TILE_M - 0.18 - 0.24, c0, along + TILE_M - 0.18, c1)
        for sx, sz in ((x + 2.25, z + 2.25), (x + 13.75, z + 13.75)):
            self.group(Box(MAT_DARK_METAL, sx - 0.11, sz - 0.11, sx + 0.11, sz + 0.11, 0.0, 3.5),
                       Box(MAT_DARK_METAL, sx - 0.25, sz - 0.18, sx + 0.25, sz + 0.18, 3.2, 4.0))

    def distance(self, x, z):
        """Tiles from the lot of a point in metres."""
        return _outside(x / TILE_M, z / TILE_M, self.lot_w, self.lot_d)

    def box_distance(self, box):
        return self.distance((box.x0 + box.x1) * 0.5, (box.z0 + box.z1) * 0.5)

    def quad_distance(self, quad):
        count = len(quad.points)
        return self.distance(sum(p[0] for p in quad.points) / count, sum(p[2] for p in quad.points) / count)

    def decorate_open_spaces(self):
        rng, style = self.rng, self.style
        fronts = dict(self.open_spaces)
        for rect in [r for r in self.rects if r.material in (MAT_PARK, MAT_PLAZA, MAT_YARD, MAT_PARKING)]:
            cx, cz = (rect.x0 + rect.x1) * 0.5, (rect.z0 + rect.z1) * 0.5
            w, d = rect.x1 - rect.x0, rect.z1 - rect.z0
            short = min(w, d)
            if self.distance(cx, cz) > 9 or short < 5.0:
                continue
            front = fronts.get(rect, EDGE_ZMIN)
            material = rect.material
            if material == MAT_PARKING:
                self.dress_parking(rect, front, max(w, d))
                continue
            if self.detail == LEVEL_HIGH and material in (MAT_PARK, MAT_PLAZA) and rng.random() < 0.55:
                self.bench(*_frontage_point(rect, front, min(2.0, short * 0.22)), front in _Z_EDGES)
            if style == STYLE_CIVIC and material == MAT_PLAZA and short >= 11.0 and rng.random() < 0.55:
                size = min(4.5, short * 0.28)  # fountain
                self.detail_rects.append(Rect(MAT_WATER, cx - size, cz - size, cx + size, cz + size, _Y_MARKING))
                self.detail_boxes.append(Box(MAT_BRICK, cx - 0.65, cz - 0.65, cx + 0.65, cz + 0.65, 0.0, 2.8))
                for px in (cx - size - 1.0, cx + size + 1.0):
                    self.detail_boxes.append(Box(MAT_HEDGE, px - 0.65, cz - 0.65, px + 0.65, cz + 0.65, 0.0, 0.8))
            elif style == STYLE_CIVIC and material == MAT_PARK:
                self.detail_rects.append(_strip(rect, front, min(1.8, short * 0.14), MAT_PLAZA, _Y_MARKING))
            elif style == STYLE_RURAL and material in (MAT_PARK, MAT_YARD) and short >= 12.0:
                count = min(8, max(3, int(short / 3.5)))  # crop strips
                along_x = w >= d
                (a0, a1), (c0, c1) = _point(along_x, (rect.x0, rect.x1), (rect.z0, rect.z1))
                step = (c1 - c0) / count
                for i in range(0, count, 2):
                    self.detail_rects.append(_rect(along_x, MAT_FIELD, a0 + 1.0, c0 + i * step, a1 - 1.0,
                                                   c0 + (i + 1) * step, _Y_MARKING))
                self.detail_rects.append(_strip(rect, front, 1.5, MAT_PLAZA, _Y_MARKING))
                if rng.random() < 0.45:
                    z0, z1 = ((rect.z1 - 0.9, rect.z1 - 0.5) if front != EDGE_ZMAX
                              else (rect.z0 + 0.5, rect.z0 + 0.9))
                    self.detail_boxes.append(Box(MAT_HEDGE, rect.x0 + 0.5, z0, rect.x1 - 0.5, z1, 0.0, 0.55, 0.9))
            elif style == STYLE_SUBURBAN and material == MAT_YARD and rng.random() < 0.35:
                rear = _OPPOSITE[front]  # rear hedge
                along_x = rear in _Z_EDGES
                (a0, a1), (c0, _) = _point(along_x, (rect.x0, rect.x1), (rect.z0, rect.z1))
                across = d if along_x else w
                low, high = (0.5, 1.0) if rear in _LOW_EDGES else (across - 1.0, across - 0.5)
                self.detail_boxes.append(_box(along_x, MAT_HEDGE, a0 + 0.5, c0 + low, a1 - 0.5, c0 + high, 0.0, 0.9,
                                              rng.uniform(0.9, 1.08)))
            elif style == STYLE_INDUSTRIAL and material == MAT_YARD and short >= 14.0 and rng.random() < 0.28:
                along_x = _OPPOSITE[front] in _Z_EDGES  # stacked containers
                half = min(8.0, (w if along_x else d) - 2.0) / 2
                along, across = _point(along_x, *_frontage_point(rect, front, short - 2.0))
                paint = rng.choice((MAT_VEHICLE_RED, MAT_VEHICLE_BLUE, MAT_METAL))
                self.detail_boxes.append(_box(along_x, paint, along - half, across - 1.2, along + half, across + 1.2,
                                              0.0, 2.5, 0.82))

    def dress_parking(self, rect, front, long_side):
        rng = self.rng
        bays = [b for b in self.bays if rect.x0 <= b[0] <= rect.x1 and rect.z0 <= b[1] <= rect.z1]
        if self.detail != LEVEL_LOW and rng.random() < 0.72:
            count = min(len(bays), min(5, max(1, int(long_side / 8.0))))
            for i in range(count):
                self.group(*_car(rng, *bays[min(len(bays) - 1, int((i + 0.5) * len(bays) / count))]))
        self.detail_rects.append(_strip(rect, front, 3.4, MAT_PARKING_AISLE, _Y_PARKING_AISLE,
                                        PARKING_DEPTH_M + 1.2))  # driveway
        if self.style == STYLE_CIVIC and bays:
            inset = {EDGE_ZMIN: lambda b: b[1] - rect.z0, EDGE_ZMAX: lambda b: rect.z1 - b[1],
                     EDGE_XMIN: lambda b: b[0] - rect.x0, EDGE_XMAX: lambda b: rect.x1 - b[0]}[front]
            x, z, _ = min(bays, key=inset)
            self.detail_rects.append(
                Rect(MAT_ACCESSIBLE, x - 0.48, z - 0.48, x + 0.48, z + 0.48, _Y_MARKING + 0.002))

    def decorate_buildings(self):
        style = self.style
        pitched = {_footprint(roof) for roof in self.roofs}
        chance = {STYLE_URBAN: 0.82, STYLE_SUBURBAN: 0.48, STYLE_INDUSTRIAL: 0.28, STYLE_CIVIC: 0.72,
                  STYLE_RURAL: 0.34}.get(style, 0.62)
        chance *= {LEVEL_LOW: 0.22, LEVEL_MEDIUM: 0.58, LEVEL_HIGH: 1.0}[self.detail]
        for group, front, road_sides in self.placements:
            bounds = {EDGE_ZMIN: min(b.z0 for b in group), EDGE_ZMAX: max(b.z1 for b in group),
                      EDGE_XMIN: min(b.x0 for b in group), EDGE_XMAX: max(b.x1 for b in group)}
            for box in group:
                if self.box_distance(box) > 10.5:
                    continue
                base = max(0.0, box.y0)
                if box.y1 - base < 2.8:
                    continue
                self.facades(box, group, front, road_sides, bounds, base, chance)
                if (self.detail != LEVEL_LOW and _footprint(box) not in pitched
                        and min(box.x1 - box.x0, box.z1 - box.z0) >= 5.0):
                    self.roof_fittings(box)

    def facades(self, box, group, front, road_sides, bounds, base, chance):
        rng, style, quads = self.rng, self.style, self.detail_quads
        floors = min(14, max(1, int((box.y1 - base - 0.8) / 3.1)))
        for edge in (EDGE_ZMIN, EDGE_ZMAX, EDGE_XMIN, EDGE_XMAX):
            along_x = edge in _Z_EDGES
            out = -1 if edge in _LOW_EDGES else 1
            (low, high), (near, far) = _point(along_x, (box.x0, box.x1), (box.z0, box.z1))
            side = near if out < 0 else far
            px, pz = _point(along_x, (low + high) * 0.5, side + 0.08 * out)
            if any(o is not box and o.x0 <= px <= o.x1 and o.z0 <= pz <= o.z1
                   and min(box.y1, o.y1) > max(box.y0, o.y0) for o in group):
                continue  # covered by a neighbouring mass
            plane, reverse = side + 0.04 * out, along_x == (out < 0)
            span = high - low
            columns = min(14, max(1, int(span / (3.0 if style == STYLE_URBAN else 3.8))))
            spacing = span / columns
            half = min(1.35, spacing * 0.48) / 2
            shop = (box.y0 <= 0.05 and style in (STYLE_URBAN, STYLE_MIXED, STYLE_CIVIC) and edge in road_sides
                    and span >= 8.0 and rng.random() < 0.58)
            for floor in range(1 if shop else 0, floors):
                bottom = base + 1.0 + floor * 3.1
                top = min(box.y1 - 0.38, bottom + (1.18 if style == STYLE_CIVIC else 1.02))
                if top <= bottom:
                    continue
                for column in range(columns):
                    if rng.random() <= chance:
                        centre = low + (column + 0.5) * spacing
                        quads.append(_facade_quad(along_x, plane, centre - half, centre + half, bottom, top,
                                                  MAT_WINDOW, rng.uniform(0.88, 1.05), reverse))
            if box.y0 <= 0.05 and edge == front and abs(side - bounds[edge]) < 1.0e-6:
                centre = low + span * rng.uniform(0.35, 0.65)
                quads.append(_facade_quad(along_x, plane, centre - 0.72, centre + 0.72, 0.05,
                                          min(2.55, box.y1 - 0.1), MAT_DOOR, reverse=reverse))
            if shop:
                quads.append(_facade_quad(along_x, plane, low + 0.8, high - 0.8, 0.35, min(2.85, box.y1 - 0.15),
                                          MAT_STOREFRONT, rng.uniform(0.9, 1.05), reverse))
                middle = (low + high) * 0.5
                lip = plane + (0.75 if plane > (near + far) * 0.5 else -0.75)
                awning = ((middle - 2.0, 2.75, plane), (middle + 2.0, 2.75, plane),
                          (middle + 2.0, 2.55, lip), (middle - 2.0, 2.55, lip))
                if not along_x:
                    awning = tuple((across, y, along) for along, y, across in awning)
                quads.append(Quad(MAT_AWNING, awning))

    def roof_fittings(self, box):
        rng, style, add = self.rng, self.style, self.detail_boxes.append
        w, d = box.x1 - box.x0, box.z1 - box.z0
        urban = style in (STYLE_URBAN, STYLE_CIVIC, STYLE_MIXED)
        if urban and rng.random() < 0.62:
            p, top = 0.24, box.y1 + 0.5  # parapet
            self.group(*(Box(MAT_BRICK, *bounds, box.y1, top, box.tint) for bounds in (
                (box.x0, box.z0, box.x1, box.z0 + p), (box.x0, box.z1 - p, box.x1, box.z1),
                (box.x0, box.z0 + p, box.x0 + p, box.z1 - p), (box.x1 - p, box.z0 + p, box.x1, box.z1 - p))))
        units = rng.randint(2, 4) if style == STYLE_INDUSTRIAL else 0
        if urban and box.y1 >= 7.0:
            units = rng.randint(1, 3)
        for _ in range(units):
            uw = min(rng.uniform(1.0, 2.4), w * 0.28)
            ud = min(rng.uniform(0.9, 2.0), d * 0.28)
            ux = rng.uniform(box.x0 + 0.8, max(box.x0 + 0.8, box.x1 - uw - 0.8))
            uz = rng.uniform(box.z0 + 0.8, max(box.z0 + 0.8, box.z1 - ud - 0.8))
            add(Box(MAT_METAL, ux, uz, ux + uw, uz + ud, box.y1 + 0.02, box.y1 + rng.uniform(0.65, 1.35),
                    rng.uniform(0.82, 1.05)))
        if style in (STYLE_SUBURBAN, STYLE_RURAL) and rng.random() < 0.45:
            cx = box.x0 + w * rng.uniform(0.22, 0.78)  # chimney
            cz = box.z0 + d * rng.uniform(0.22, 0.78)
            add(Box(MAT_BRICK, cx - 0.35, cz - 0.35, cx + 0.35, cz + 0.35, box.y1, box.y1 + 1.8, 0.82))
        if style == STYLE_INDUSTRIAL and rng.random() < 0.42:
            sx, sz = box.x0 + w * 0.72, box.z0 + d * 0.68  # stack
            add(Box(MAT_DARK_METAL, sx - 0.28, sz - 0.28, sx + 0.28, sz + 0.28, box.y1,
                    box.y1 + rng.uniform(3.0, 6.0), 0.8))

    def budget_boxes(self, limit):
        """Keep whole grouped objects nearest the lot first, then fill up with loose boxes."""
        grouped = {id(box) for group in self.groups for box in group}
        selected = []
        for group in sorted(self.groups, key=lambda g: min(map(self.box_distance, g))):
            if len(selected) + len(group) <= limit:
                selected.extend(group)
        loose = sorted((b for b in self.detail_boxes if id(b) not in grouped), key=self.box_distance)
        return selected + loose[:max(0, limit - len(selected))]

    def budget_quads(self, limit):
        priority = {MAT_DOOR: 0, MAT_STOREFRONT: 0, MAT_AWNING: 1, MAT_WINDOW: 2}
        return sorted(self.detail_quads,
                      key=lambda q: (priority.get(q.material, 1), self.quad_distance(q)))[:limit]


def _thin(items, limit):
    """Evenly spaced sample of at most `limit` items."""
    if len(items) <= limit:
        return items
    step = len(items) / float(limit)
    return [items[int(i * step)] for i in range(limit)]


def _merge_runs(rects, low, high, fixed0, fixed1):
    groups = defaultdict(list)
    key = attrgetter("material", "y", fixed0, fixed1)
    for rect in rects:
        groups[key(rect)].append(rect)
    merged = []
    for group in groups.values():
        group.sort(key=attrgetter(low))
        current = group[0]
        for rect in group[1:]:
            if abs(getattr(current, high) - getattr(rect, low)) < 1.0e-6:
                current = replace(current, **{high: getattr(rect, high)})
            else:
                merged.append(current)
                current = rect
        merged.append(current)
    return merged


def _actor_routes(road_tiles, road_profiles):
    tiles = set(road_tiles)
    lines = {"h": defaultdict(set), "v": defaultdict(set)}
    for tx, tz in tiles:
        lines["h"][tz].add(tx)
        lines["v"][tx].add(tz)
    kinds = {(axis, line): kind for axis, line, kind in road_profiles}
    routes = []
    for axis, line, kind in road_profiles:
        avenue = kind == ROAD_AVENUE
        if avenue and kinds.get((axis, line - 1)) == ROAD_AVENUE:
            continue  # served by its pair
        paired = avenue and kinds.get((axis, line + 1)) == ROAD_AVENUE
        along = lines[axis].get(line, set())
        if paired:
            along = along & lines[axis].get(line + 1, set())
        cross = line * TILE_M
        motor, walk, bike = (), (cross + 1.45, cross + 14.55), ()
        if paired:
            motor = ((cross + 5.4, -1.0), (cross + 11.2, -1.0), (cross + 20.8, 1.0), (cross + 26.6, 1.0))
            walk = (cross + 1.35, cross + 30.65)
        elif kind == ROAD_PEDESTRIAN:
            walk = (cross + 6.5, cross + 9.5)
        elif kind == ROAD_BIKE:
            bike = ((cross + 3.92, -1.0), (cross + 12.08, 1.0))
        else:
            motor = ((cross + 6.1, -1.0), (cross + 9.9, 1.0))
        for _, run in groupby(enumerate(sorted(along)), lambda pair: pair[1] - pair[0]):
            values = [value for _, value in run]
            if len(values) < 4:
                continue
            start, end = values[0], values[-1] + 1
            stops = tuple(other for other_axis, other, _ in road_profiles
                          if other_axis != axis and start <= other < end
                          and _point(axis == "h", other, line) in tiles)
            routes.append(ActorRoute(axis, start, end, kind, motor, walk, bike, stops))
    return tuple(routes)


def generate_city_context(lot_w, lot_d, road_edges, style, seed, season=SEASON_SUMMER, density=LEVEL_MEDIUM,
                          height=LEVEL_MEDIUM, detail=LEVEL_HIGH, vertical_scale=BAT_VERTICAL_SCALE):
    """Lot size in tiles, road_edges a set of EDGE_*; unknown options fall back to their defaults."""
    lot_w, lot_d = max(1, int(lot_w)), max(1, int(lot_d))
    road_edges = frozenset(road_edges or ())
    if style not in STYLE_PRESETS:
        style = STYLE_MIXED
    if season not in (SEASON_SPRING, SEASON_SUMMER, SEASON_AUTUMN, SEASON_WINTER):
        season = SEASON_SUMMER
    density = density if density in CONTEXT_LEVELS else LEVEL_MEDIUM
    height = height if height in CONTEXT_LEVELS else LEVEL_MEDIUM
    detail = detail if detail in CONTEXT_LEVELS else LEVEL_HIGH
    try:
        vertical_scale = min(2.0, max(0.5, float(vertical_scale)))
    except (TypeError, ValueError):
        vertical_scale = BAT_VERTICAL_SCALE
    sparseness = 1.0 - {LEVEL_LOW: 0.72, LEVEL_MEDIUM: 1.0, LEVEL_HIGH: 1.28}[density]
    height_factor = {LEVEL_LOW: 0.68, LEVEL_MEDIUM: 1.0, LEVEL_HIGH: 1.38}[height]
    pitch_factor = {LEVEL_LOW: 1.25, LEVEL_MEDIUM: 1.0, LEVEL_HIGH: 0.82}[density]
    preset = STYLE_PRESETS[style]
    preset = preset._replace(
        block_pitch=tuple(max(3, int(round(v * pitch_factor))) for v in preset.block_pitch),
        height=tuple(v * height_factor for v in preset.height),
        open_space=min(0.75, max(0.02, preset.open_space + sparseness * 0.28)),
        parking=min(0.35, max(0.01, preset.parking + sparseness * 0.08)),
        tree_density=min(1.0, max(0.05, preset.tree_density + sparseness * 0.18)),
    )
    margin = 18
    while margin > 12 and (lot_w + 2 * margin) * (lot_d + 2 * margin) > 20_000:
        margin -= 1

    town = _Town(lot_w, lot_d, margin, style, preset, detail, random.Random(seed))
    town.carve_streets(road_edges)
    town.classify_streets()
    road_profiles = tuple((axis, line, kind) for axis in "hv" for line, kind in sorted(town.kinds[axis].items()))
    town.lay_ground()
    town.lay_corridors()
    town.fill_blocks()
    town.street_trees()
    town.decorate_streets()
    town.decorate_open_spaces()
    trees = _thin(town.trees, MAX_TREES)
    boxes = _thin(town.boxes, MAX_BOXES)
    town.decorate_buildings()
    box_limit, quad_limit, tree_limit = {
        LEVEL_LOW: (600, 1000, 350),
        LEVEL_MEDIUM: (1600, 3500, 800),
        LEVEL_HIGH: (MAX_DETAIL_BOXES, MAX_FACADE_QUADS, MAX_TREES),
    }[detail]
    detail_boxes = town.detail_boxes
    if len(detail_boxes) > box_limit:
        detail_boxes = town.budget_boxes(box_limit)
    quads = town.detail_quads
    if len(quads) > quad_limit:
        quads = town.budget_quads(quad_limit)
    # Offset pads ground the masses without transparent shadows.
    town.rects.extend(Rect(MAT_CONTACT, b.x0 + 0.2, b.z0 + 0.2, b.x1 + 0.2, b.z1 + 0.2, _Y_CONTACT)
                      for b in boxes if b.y0 <= _Y_BUILDING_BASE + 0.001)
    detail_rects = _merge_runs(_merge_runs(town.detail_rects, "x0", "x1", "z0", "z1"), "z0", "z1", "x0", "x1")
    return ContextScene(
        lot_w, lot_d, margin, style, seed, CONTEXT_GENERATOR_VERSION, tuple(town.tiles), tuple(town.rects),
        tuple(boxes), tuple(town.roofs), tuple(_thin(trees, tree_limit)), tuple(detail_rects),
        tuple(detail_boxes), tuple(quads), road_profiles, _actor_routes(town.tiles, road_profiles),
        detail, vertical_scale, season)


def scene_stats(scene):
    return {
        "rects": len(scene.rects) + len(scene.detail_rects),
        "boxes": len(scene.boxes),
        "roofs": len(scene.roofs),
        "trees": len(scene.trees),
        "detail_boxes": len(scene.detail_boxes),
        "facade_quads": len(scene.detail_quads),
        "style": scene.style,
        "season": scene.season,
        "seed": scene.seed,
        "margin": scene.margin,
    }


# Opaque sRGB floats: translucency would need depth sorting.
_PALETTE = {
    MAT_GROUND: (0.75, 0.75, 0.74), MAT_ROAD: (0.47, 0.47, 0.48), MAT_SIDEWALK: (0.68, 0.675, 0.66),
    MAT_PARK: (0.60, 0.63, 0.58), MAT_PLAZA: (0.71, 0.705, 0.69), MAT_PARKING: (0.52, 0.52, 0.515),
    MAT_PARKING_AISLE: (0.475, 0.48, 0.485), MAT_YARD: (0.68, 0.69, 0.66), MAT_WALL: (0.86, 0.86, 0.85),
    MAT_ROOF: (0.68, 0.69, 0.70), MAT_ROOF_PITCHED: (0.65, 0.63, 0.62), MAT_TRUNK: (0.46, 0.43, 0.40),
    MAT_CANOPY: (0.56, 0.60, 0.54), MAT_MARKING: (0.76, 0.76, 0.75), MAT_CONTACT: (0.46, 0.46, 0.45),
    MAT_CURB: (0.62, 0.62, 0.61), MAT_WINDOW: (0.34, 0.43, 0.48), MAT_DOOR: (0.34, 0.31, 0.28),
    MAT_STOREFRONT: (0.39, 0.49, 0.53), MAT_AWNING: (0.63, 0.35, 0.30), MAT_METAL: (0.59, 0.62, 0.63),
    MAT_DARK_METAL: (0.25, 0.27, 0.28), MAT_BRICK: (0.61, 0.53, 0.48), MAT_HEDGE: (0.39, 0.49, 0.35),
    MAT_FIELD: (0.62, 0.65, 0.43), MAT_VEHICLE_RED: (0.57, 0.25, 0.23), MAT_VEHICLE_BLUE: (0.25, 0.37, 0.52),
    MAT_VEHICLE_NEUTRAL: (0.53, 0.54, 0.53), MAT_LAMP: (0.83, 0.78, 0.61), MAT_BENCH: (0.43, 0.34, 0.27),
    MAT_WATER: (0.39, 0.55, 0.61), MAT_HORIZON: (0.38, 0.41, 0.44), MAT_BIKE_LANE: (0.34, 0.53, 0.46),
    MAT_PEDESTRIAN: (0.69, 0.65, 0.57), MAT_ISLAND: (0.62, 0.61, 0.57), MAT_ACCESSIBLE: (0.30, 0.48, 0.66),
}
_STYLE_PALETTES = {
    STYLE_URBAN: {MAT_WALL: (0.87, 0.88, 0.89), MAT_ROOF: (0.66, 0.69, 0.72),
                  MAT_ROOF_PITCHED: (0.63, 0.65, 0.68), MAT_PLAZA: (0.75, 0.74, 0.72)},
    STYLE_SUBURBAN: {MAT_WALL: (0.90, 0.875, 0.82), MAT_ROOF: (0.69, 0.65, 0.61),
                     MAT_ROOF_PITCHED: (0.64, 0.57, 0.52), MAT_PARK: (0.58, 0.67, 0.53),
                     MAT_CANOPY: (0.51, 0.62, 0.47)},
    STYLE_INDUSTRIAL: {MAT_WALL: (0.81, 0.83, 0.84), MAT_ROOF: (0.61, 0.64, 0.66),
                       MAT_ROOF_PITCHED: (0.59, 0.61, 0.62), MAT_YARD: (0.67, 0.67, 0.64),
                       MAT_PARKING: (0.54, 0.55, 0.56)},
    STYLE_CIVIC: {MAT_WALL: (0.91, 0.90, 0.86), MAT_ROOF: (0.70, 0.72, 0.73), MAT_PLAZA: (0.79, 0.77, 0.72),
                  MAT_PARK: (0.57, 0.67, 0.53), MAT_CANOPY: (0.50, 0.61, 0.47)},
    STYLE_RURAL: {MAT_GROUND: (0.76, 0.76, 0.70), MAT_WALL: (0.89, 0.85, 0.78), MAT_ROOF: (0.66, 0.61, 0.56),
                  MAT_ROOF_PITCHED: (0.61, 0.53, 0.47), MAT_PARK: (0.57, 0.66, 0.51),
                  MAT_YARD: (0.67, 0.70, 0.60), MAT_CANOPY: (0.49, 0.60, 0.45)},
}
_SEASON_PALETTES = {
    SEASON_SPRING: {MAT_CANOPY: (0.55, 0.68, 0.48), MAT_PARK: (0.61, 0.69, 0.54), MAT_HEDGE: (0.48, 0.60, 0.41)},
    SEASON_AUTUMN: {MAT_CANOPY: (0.70, 0.49, 0.28), MAT_PARK: (0.63, 0.61, 0.44), MAT_HEDGE: (0.54, 0.48, 0.29),
                    MAT_FIELD: (0.69, 0.55, 0.31)},
    SEASON_WINTER: {MAT_GROUND: (0.78, 0.79, 0.78), MAT_ROOF: (0.76, 0.77, 0.77),
                    MAT_ROOF_PITCHED: (0.74, 0.75, 0.75), MAT_CANOPY: (0.48, 0.46, 0.43),
                    MAT_PARK: (0.61, 0.61, 0.56), MAT_YARD: (0.64, 0.64, 0.59), MAT_HEDGE: (0.42, 0.44, 0.38),
                    MAT_FIELD: (0.62, 0.60, 0.52)},
}
_GLOW = (1.0, 0.82, 0.48)
_TRI_ORDER = (0, 1, 2, 0, 2, 3)


def _palette(style, season):
    """Style and season colours, desaturated so the lot stays the colourful part."""
    merged = {**_PALETTE, **_STYLE_PALETTES.get(style, {}), **_SEASON_PALETTES.get(season, {})}
    return {material: tuple(grey + (channel - grey) * 0.4 for channel in colour)
            for material, colour in merged.items() for grey in (sum(colour) / 3.0,)}


@dataclass(frozen=True)
class ContextMesh:
    """Read-only lot-centred triangle lists; vertex columns are x, y, z, r, g, b, a, 0, 0.

    The detail batch is skipped at far zoom.
    """

    vertices: numpy.ndarray
    detail_vertices: numpy.ndarray
    normals: numpy.ndarray
    detail_normals: numpy.ndarray
    shadow_vertices: numpy.ndarray
    detail_shadow_vertices: numpy.ndarray
    night_vertices: numpy.ndarray

    @property
    def positions(self):
        return self.vertices[:, :3]

    @property
    def colors(self):
        return self.vertices[:, 3:7]

    @property
    def detail_positions(self):
        return self.detail_vertices[:, :3]

    @property
    def detail_colors(self):
        return self.detail_vertices[:, 3:7]

    @property
    def vertex_count(self):
        return len(self.vertices) + len(self.detail_vertices) + len(self.night_vertices)


@dataclass(frozen=True)
class AmbientMesh:
    vertices: numpy.ndarray
    normals: numpy.ndarray
    emissive_vertices: numpy.ndarray
    shadow_vertices: numpy.ndarray


def _soup(positions, colors, normals, cx, cz):
    """Float32 position, RGBA and normal arrays, recentred on (cx, cz)."""
    positions = numpy.array(positions, dtype=numpy.float64).reshape(-1, 3)
    positions[:, 0] -= cx
    positions[:, 2] -= cz
    return [positions.astype(numpy.float32), numpy.array(colors, dtype=numpy.float32).reshape(-1, 4),
            numpy.array(normals, dtype=numpy.float32).reshape(-1, 3)]


def _interleave(positions, colors):
    vertices = numpy.zeros((len(positions), 9), dtype=numpy.float32)
    vertices[:, :3] = positions
    vertices[:, 3:7] = colors
    vertices.setflags(write=False)
    return vertices


def _rect_arrays(rects, cx, cz, palette):
    corners = numpy.array([(r.x0, r.y, r.z0, r.x1, r.y, r.z0, r.x1, r.y, r.z1, r.x0, r.y, r.z1)
                           for r in rects]).reshape(-1, 4, 3)
    # Alpha is the context shader's screen-door fade participation: flat ground mostly stays.
    colors = numpy.repeat([palette[r.material] + (0.25,) for r in rects], 6, axis=0)
    return _soup(corners[:, _TRI_ORDER], colors, numpy.tile((0.0, 1.0, 0.0), (6 * len(rects), 1)), cx, cz)


# Corner i of a box takes x1 for bit 1, y1 for bit 2, z1 for bit 4 from (x0, x1, y0, y1, z0, z1).
_CORNERS = [(i & 1, 2 + (i >> 1 & 1), 4 + (i >> 2)) for i in range(8)]
_BOX_FACES = ((2, 3, 7, 6), (4, 5, 7, 6), (1, 0, 2, 3), (5, 1, 3, 7), (0, 4, 6, 2))
_BOX_NORMALS = ((0, 1, 0), (0, 0, 1), (0, 0, -1), (1, 0, 0), (-1, 0, 0))


def _box_arrays(boxes, cx, cz, palette, scale):
    """All top faces first, then each side."""
    bounds = numpy.array([(b.x0, b.x1, b.y0, b.y1, b.z0, b.z1) for b in boxes]).reshape(-1, 6)
    bounds[:, 2:4] *= scale
    faces = numpy.array(_BOX_FACES)[:, _TRI_ORDER]
    positions = bounds[:, _CORNERS][:, faces].transpose(1, 0, 2, 3)
    sides = numpy.array([tuple(c * b.tint for c in palette[b.material]) + (1.0,) for b in boxes]).reshape(-1, 4)
    # Flat wall tops read as roofs.
    tops = numpy.array([tuple(c * b.tint for c in palette[MAT_ROOF if b.material == MAT_WALL else b.material])
                        + (1.0,) for b in boxes]).reshape(-1, 4)
    colors = numpy.repeat(numpy.concatenate((tops, sides, sides, sides, sides)), 6, axis=0)
    return _soup(positions, colors, numpy.repeat(_BOX_NORMALS, 6 * len(boxes), axis=0), cx, cz)


def _face_normal(a, b, c, outward=None):
    abx, aby, abz = b[0] - a[0], b[1] - a[1], b[2] - a[2]
    acx, acy, acz = c[0] - a[0], c[1] - a[1], c[2] - a[2]
    nx, ny, nz = aby * acz - abz * acy, abz * acx - abx * acz, abx * acy - aby * acx
    length = math.sqrt(nx * nx + ny * ny + nz * nz)
    if length:
        nx, ny, nz = nx / length, ny / length, nz / length
    if outward is not None and nx * outward[0] + ny * outward[1] + nz * outward[2] < 0.0:
        return -nx, -ny, -nz
    return nx, ny, nz


def _face(soup, points, colour, outward=None):
    """Append a triangle, or a quad as two, with one normal turned towards `outward`."""
    positions, colors, normals = soup
    normal = _face_normal(points[0], points[1], points[2], outward)
    if len(points) == 4:
        a, b, c, d = points
        points = (a, b, c, a, c, d)
    positions.extend(points)
    colors.extend((colour,) * len(points))
    normals.extend((normal,) * len(points))


def _listed_soup(soup, cx, cz):
    """_soup of per-vertex tuple lists; fromiter converts them much faster than numpy.array."""
    return _soup(*(numpy.fromiter(chain.from_iterable(rows), numpy.float64, len(rows) * width).reshape(-1, width)
                   for rows, width in zip(soup, (3, 4, 3))), cx, cz)


def _quad_arrays(quads, cx, cz, palette, scale):
    soup = [], [], []
    for quad in quads:
        colour = tuple(min(1.0, c * quad.tint) for c in palette[quad.material]) + (1.0,)
        _face(soup, [(x, y * scale, z) for x, y, z in quad.points], colour)
    return _listed_soup(soup, cx, cz)


def _roof_arrays(roofs, cx, cz, palette, scale):
    soup = [], [], []
    for roof in roofs:
        colour = tuple(c * roof.tint for c in palette[MAT_ROOF_PITCHED]) + (1.0,)
        # The overhang stays below the 0.3 m gap between row houses.
        x0, z0, x1, z1 = roof.x0 - 0.25, roof.z0 - 0.25, roof.x1 + 0.25, roof.z1 + 0.25
        eave, ridge = roof.eave_y * scale, roof.ridge_y * scale
        along_x = roof.axis == "x"
        (a0, a1), (c0, c1) = _point(along_x, (x0, x1), (z0, z1))
        mid = (c0 + c1) / 2.0

        def at(along, y, across):
            return (along, y, across) if along_x else (across, y, along)

        for slope in (((a0, eave, c0), (a1, eave, c0), (a1, ridge, mid), (a0, ridge, mid)),
                      ((a0, ridge, mid), (a1, ridge, mid), (a1, eave, c1), (a0, eave, c1))):
            _face(soup, [at(*p) for p in slope], colour, (0.0, 1.0, 0.0))
        for end in (a0, a1):
            gable = [at(end, eave, c0), at(end, eave, c1), at(end, ridge, mid)]
            outward = (sum(p[0] for p in gable) / 3.0 - (x0 + x1) / 2.0, 0.0,
                       sum(p[2] for p in gable) / 3.0 - (z0 + z1) / 2.0)
            _face(soup, gable, colour, outward)
    return _listed_soup(soup, cx, cz)


def _tree_arrays(trees, cx, cz, palette, season, scale):
    """Tapered trunks with six-sided crowns, two-tier conifers, or bare winter branches."""
    soup = [], [], []
    trunk_colour = palette[MAT_TRUNK] + (1.0,)
    branch_colour = tuple(c * 0.92 for c in palette[MAT_TRUNK]) + (1.0,)
    for tree in trees:
        x, z, y = tree.x, tree.z, tree.base_y * scale
        trunk_h, canopy_h = tree.trunk_h * scale, tree.canopy_h * scale
        turn = tree.rotation

        def ring(radii, height):
            count = len(radii)
            return [(x + math.cos(turn + math.tau * i / count) * radius, height,
                     z + math.sin(turn + math.tau * i / count) * radius) for i, radius in enumerate(radii)]

        def outward(a, b, lift):
            return (a[0] + b[0]) / 2.0 - x, lift, (a[2] + b[2]) / 2.0 - z

        bottom, top = ring((0.20,) * 4, y), ring((0.13,) * 4, y + trunk_h)
        for i in range(4):
            a, b = bottom[i], bottom[(i + 1) % 4]
            _face(soup, (a, b, top[(i + 1) % 4], top[i]), trunk_colour, outward(a, b, 0.0))
        if season == SEASON_WINTER and not tree.conifer:
            for i in range(6):
                angle = turn + math.tau * i / 6.0
                cos, sin = math.cos(angle), math.sin(angle)
                dx, dz, low = -sin * 0.10, cos * 0.10, y + trunk_h * 0.72
                tip = (x + cos * tree.radius * 0.82, y + trunk_h + canopy_h * (0.48 + 0.07 * (i % 3)),
                       z + sin * tree.radius * 0.82)
                _face(soup, ((x + dx, low, z + dz), (x - dx, low, z - dz), tip), branch_colour, (cos, 0.2, sin))
            continue
        base_colour = (0.47, 0.55, 0.43) if tree.conifer else palette[MAT_CANOPY]
        colour = tuple(min(1.0, c * tree.tint) for c in base_colour) + (1.0,)
        shrink = 0.84 if season == SEASON_SPRING and not tree.conifer else 1.0
        radius = tree.radius * shrink
        base = y + trunk_h
        peak = base + canopy_h * shrink
        if tree.conifer:
            for ring_y, ring_r, apex_y in ((base + canopy_h * 0.05, radius, base + canopy_h * 0.72),
                                           (base + canopy_h * 0.36, radius * 0.72, peak)):
                points = ring((ring_r,) * 6, ring_y)
                for i in range(6):
                    a, b = points[i], points[(i + 1) % 6]
                    _face(soup, (a, b, (x, apex_y, z)), colour, outward(a, b, 0.25))
        else:
            points = ring((radius * 1.04, radius * 0.92) * 3, base + canopy_h * 0.48)
            lower = (x + math.cos(turn + 0.7) * radius * 0.08, base + canopy_h * 0.04,
                     z + math.sin(turn + 0.7) * radius * 0.08)
            upper = (x + math.cos(turn + 1.8) * radius * 0.06, peak, z + math.sin(turn + 1.8) * radius * 0.06)
            for i in range(6):
                a, b = points[i], points[(i + 1) % 6]
                side = outward(a, b, 0.3)
                _face(soup, (a, b, upper), colour, side)
                _face(soup, (b, a, lower), colour, side)
    return _listed_soup(soup, cx, cz)


def _window_arrays(scene, cx, cz):
    """Deterministic set of lit panes for night."""
    rng = random.Random(scene.seed ^ 0x57494E444F5753)
    chance = {STYLE_URBAN: 0.34, STYLE_SUBURBAN: 0.20, STYLE_INDUSTRIAL: 0.12, STYLE_CIVIC: 0.26,
              STYLE_RURAL: 0.12}.get(scene.style, 0.25)
    positions, colors = [], []
    panes = [q for q in scene.detail_quads if q.material in (MAT_WINDOW, MAT_STOREFRONT)]
    rng.shuffle(panes)
    for quad in panes:
        if rng.random() >= (0.65 if quad.material == MAT_STOREFRONT else chance):
            continue
        colour = rng.choice(((0.94, 0.80, 0.53, 1.0), (0.77, 0.84, 0.82, 1.0)))
        for index in _TRI_ORDER:
            x, y, z = quad.points[index]
            positions.append((x - cx, y * scene.vertical_scale, z - cz))
            colors.append(colour)
        if len(positions) // 6 >= MAX_LIT_WINDOWS:
            break
    return (numpy.array(positions, dtype=numpy.float32).reshape(-1, 3),
            numpy.array(colors, dtype=numpy.float32).reshape(-1, 4))


def _distance_fade(positions, colors, scene, palette):
    """Blend the outer board into the horizon colour."""
    if not len(positions):
        return colors
    dx = numpy.maximum(0.0, numpy.abs(positions[:, 0]) - scene.lot_w * TILE_M * 0.5)
    dz = numpy.maximum(0.0, numpy.abs(positions[:, 2]) - scene.lot_d * TILE_M * 0.5)
    distance = numpy.maximum(dx, dz) / max(1.0, scene.margin * TILE_M)
    amount = numpy.clip((distance - 0.52) / 0.48, 0.0, 1.0)
    amount = (amount * amount * (3.0 - 2.0 * amount))[:, None]
    faded = colors.copy()
    faded[:, :3] = faded[:, :3] * (1.0 - amount) + numpy.array(palette[MAT_HORIZON], dtype=numpy.float32) * amount
    return faded


def build_context_mesh(scene):
    cx, cz = scene.lot_w * TILE_M / 2.0, scene.lot_d * TILE_M / 2.0
    palette = _palette(scene.style, scene.season)
    scale = scene.vertical_scale
    flat = _rect_arrays(scene.rects, cx, cz, palette)
    marks = _rect_arrays(scene.detail_rects, cx, cz, palette)
    facades = _quad_arrays(scene.detail_quads, cx, cz, palette, scale)
    base = [numpy.concatenate(parts) for parts in zip(
        flat, _box_arrays(scene.boxes, cx, cz, palette, scale), _roof_arrays(scene.roofs, cx, cz, palette, scale))]
    detail = [numpy.concatenate(parts) for parts in zip(
        marks, facades, _box_arrays(scene.detail_boxes, cx, cz, palette, scale),
        _tree_arrays(scene.trees, cx, cz, palette, scene.season, scale))]
    lamps = [b for b in scene.detail_boxes if b.material == MAT_LAMP][:MAX_NIGHT_LIGHTS]
    night = [numpy.concatenate(parts) for parts in zip(
        _window_arrays(scene, cx, cz),
        _box_arrays(lamps, cx, cz, {**palette, MAT_LAMP: _GLOW}, scale))]
    for batch in (base, detail):
        batch[1] = _distance_fade(batch[0], batch[1], scene, palette)
    # Vertex budget: base first, then detail, then night.
    remaining = MAX_CONTEXT_VERTICES
    for batch in (base, detail, night):
        count = min(len(batch[0]), max(0, remaining))
        count -= count % 3
        batch[:] = [array[:count] for array in batch]
        remaining -= count
    (positions, colors, normals), (detail_positions, detail_colors, detail_normals) = base, detail
    normals.setflags(write=False)
    detail_normals.setflags(write=False)
    vertices = _interleave(positions, colors)
    detail_vertices = _interleave(detail_positions, detail_colors)
    # Flat surfaces receive shadows but cast none, so casters are views past them.
    return ContextMesh(vertices, detail_vertices, normals, detail_normals, vertices[len(flat[0]):],
                       detail_vertices[len(marks[0]) + len(facades[0]):], _interleave(*night))


def _cyclist(rng, x, z, along_x, direction):
    body = rng.choice((MAT_VEHICLE_RED, MAT_VEHICLE_BLUE, MAT_AWNING))
    along, across = _point(along_x, x, z)
    lean = x + 0.08 * direction
    return (
        *(_box(along_x, MAT_DARK_METAL, wheel - 0.08, across - 0.34, wheel + 0.08, across + 0.34, 0.18, 0.82)
          for wheel in (along - 0.65, along + 0.65)),
        _box(along_x, MAT_METAL, along - 0.62, across - 0.06, along + 0.62, across + 0.06, 0.48, 0.72),
        Box(body, lean - 0.20, z - 0.16, lean + 0.20, z + 0.16, 0.80, 1.48, rng.uniform(0.9, 1.08)),
        Box(MAT_WALL, lean - 0.17, z - 0.17, lean + 0.17, z + 0.17, 1.48, 1.83, 0.9),
    )


def build_context_ambient_mesh(scene, elapsed_seconds, traffic=LEVEL_MEDIUM, pedestrians=LEVEL_MEDIUM):
    """One animation frame of vehicles and people on the scene's routes; "off" disables a group."""
    car_count = {"off": 0, LEVEL_LOW: 8, LEVEL_MEDIUM: 18, LEVEL_HIGH: 34}.get(traffic, 18)
    walker_count = {"off": 0, LEVEL_LOW: 6, LEVEL_MEDIUM: 14, LEVEL_HIGH: 28}.get(pedestrians, 14)
    time = float(elapsed_seconds)
    rng = random.Random(scene.seed ^ 0x414D4249454E54)
    routes = scene.actor_routes
    motor = [(route, cross, direction) for route in routes for cross, direction in route.motor_lanes]
    walk = [(route, cross, None) for route in routes for cross in route.walk_lanes]
    bike = [(route, cross, direction) for route in routes for cross, direction in route.bike_lanes]
    boxes, glowing = [], []

    def actors(lanes, count, inset, lead, speed_of):
        """Spread `count` actors over the lanes and place each at this frame's time."""
        for index in range(count if lanes else 0):
            rank, lane = divmod(index, len(lanes))
            route, cross, direction = lanes[lane]
            if direction is None:
                direction = -1.0 if index % 2 else 1.0
            start = route.start * TILE_M + inset
            length = max(1.0, route.end * TILE_M - inset - start)
            share = (count - lane + len(lanes) - 1) // len(lanes)
            speed = speed_of(lane)
            position = start + ((rank + lead) / share * length + direction * time * speed) % length
            yield index, route, route.axis == "h", cross, direction, speed, position

    for index, route, along_x, cross, direction, speed, position in actors(
            motor, car_count, 2.5, 0.35, lambda lane: 7.2 + lane % 6 * 0.72):
        if route.stops and (time + index * 0.73) % 8.0 < 1.15:  # pause at a junction
            nearest = min((stop * TILE_M - direction * 3.0 for stop in route.stops),
                          key=lambda stop: abs(stop - position))
            if abs(nearest - position) < speed * 1.2:
                position = nearest
        boxes += _car(rng, *_point(along_x, position, cross), along_x)
        nose = position + 2.18 * direction
        headlight = _box(along_x, MAT_LAMP, nose - 0.08, cross - 0.55, nose + 0.08, cross + 0.55, 0.38, 0.58)
        boxes.append(headlight)
        glowing.append(headlight)
    for index, route, along_x, cross, _, _, position in actors(
            walk, walker_count, 1.0, 0.5, lambda lane: 1.05 + lane % 4 * 0.12):
        x, z = _point(along_x, position, cross)
        body = rng.choice((MAT_VEHICLE_RED, MAT_VEHICLE_BLUE, MAT_VEHICLE_NEUTRAL, MAT_AWNING))
        stride = 0.08 * math.sin(time * 7.0 + index)
        boxes += (
            Box(MAT_DARK_METAL, x - 0.16, z - 0.12, x - 0.01, z + 0.12, 0.0, 0.72 + stride),
            Box(MAT_DARK_METAL, x + 0.01, z - 0.12, x + 0.16, z + 0.12, 0.0, 0.72 - stride),
            Box(body, x - 0.24, z - 0.17, x + 0.24, z + 0.17, 0.70, 1.55, rng.uniform(0.9, 1.08)),
            Box(MAT_WALL, x - 0.20, z - 0.20, x + 0.20, z + 0.20, 1.55, 1.98, 0.9),
        )
    for _, route, along_x, cross, direction, _, position in actors(
            bike, min(len(bike) * 3, walker_count // 3), 1.5, 0.45, lambda lane: 4.2):
        boxes += _cyclist(rng, *_point(along_x, position, cross), along_x, direction)

    cx, cz = scene.lot_w * TILE_M / 2.0, scene.lot_d * TILE_M / 2.0
    palette = _palette(scene.style, scene.season)
    positions, colors, normals = _box_arrays(boxes, cx, cz, palette, scene.vertical_scale)
    vertices = _interleave(positions, colors)
    glow = _box_arrays(glowing, cx, cz, {**palette, MAT_LAMP: _GLOW}, scene.vertical_scale)
    emissive = _interleave(glow[0], glow[1])
    normals.setflags(write=False)
    return AmbientMesh(vertices, normals, emissive, vertices)


def light_context_vertices(vertices, normals, lighting_state, environment_profile=None):
    """A lit, read-only copy of the vertices; call when the lighting changes, not per frame."""
    if not len(vertices):
        return vertices
    state, profile = lighting_state, environment_profile
    mapped = state.get("use_environment_map")
    if mapped and profile is not None and profile.environment_pixels and profile.environment_width > 0 \
            and profile.environment_height > 0:
        width, height = profile.environment_width, profile.environment_height
        pixels = numpy.asarray(profile.environment_pixels, dtype=numpy.float32).reshape(height, width, 3)
        xs, ys = (numpy.clip((size * ((normals[:, axis] + 1.0) * 0.5)).astype(numpy.intp), 0, size - 1)
                  for axis, size in ((0, width), (2, height)))
        base = pixels[ys, xs] / 255.0
    elif mapped:
        colour = numpy.asarray(state.get("environment_color", (1.0, 1.0, 1.0)), dtype=numpy.float32)
        base = numpy.broadcast_to(colour, (len(vertices), 3))
    else:
        base = numpy.asarray(state["ambient_color"], dtype=numpy.float32)
        for source in ("sun", "sky"):
            direction = numpy.asarray(state[source + "_dir"], dtype=numpy.float32)
            direction = direction / max(float(numpy.linalg.norm(direction)), 1.0e-6)
            amount = numpy.maximum(normals @ direction, 0.0)[:, None]
            base = base + amount * numpy.asarray(state[source + "_color"], dtype=numpy.float32)
        base = numpy.clip(base, 0.0, 1.0)
    light = base + (1.0 - base) * (1.0 - float(state["terrain_shadow_amount"]))
    light *= numpy.asarray(state["global_color"], dtype=numpy.float32)
    lit = vertices.copy()
    lit[:, 3:6] = numpy.clip(lit[:, 3:6] * light, 0.0, 1.0)
    lit.setflags(write=False)
    return lit
