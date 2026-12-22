"""Type 21 (Network Lot) rules, pattern and conflict engine, and copy builders."""
from __future__ import annotations

import logging
import math
import os
import struct
from dataclasses import dataclass, field, fields
from typing import Dict, List, Optional, Sequence, Set, Tuple

from .SC4BaseGame import is_base_game_entry, is_protected_archive
from .SC4Constants import EXEMPLAR_TYPE as EXEMPLAR_TYPE_ID
from .SC4Constants import (PROP_EXEMPLAR_ID, PROP_EXEMPLAR_NAME, PROP_EXEMPLAR_TYPE, T21_CATEGORY_ID,
                           T21_EXEMPLAR_KIND, T21_GROUP_ID)
from .SC4DataFunctions import (LOT_CONFIG_PROPERTY_FIRST, LOT_CONFIG_PROPERTY_LAST, ToCoord, ToUnsigned)
from .SC4DatTools import CreateAProp, DatFile, SC4Entry, SC4Exemplar, allocate_free_iid, write_entries_atomic

logger = logging.getLogger(__name__)

EXEMPLAR_TYPE_T21 = T21_EXEMPLAR_KIND
PROP_LOT_CONFIG_VERSION = 0x88EDC789
PROP_NETWORK_TILE_ID = 0xC9A5A1BE
PROP_PATTERN = 0x49D55951
PROP_PATTERN_SIZE = 0xCA81B8D4
PROP_ROTATIONS = 0xEC3BD470
PROP_FLIPS = 0xCC3E4755
PROP_ZONES = 0x88EDC793
PROP_WEALTH = 0x88EDC795
PROP_NET_MIN_SLOPE = 0xAA120972
PROP_NET_MAX_SLOPE = 0xAA120973
# The properties that apply_t21_config writes.
T21_RULE_PROPS = (PROP_EXEMPLAR_NAME, PROP_NETWORK_TILE_ID, PROP_PATTERN, PROP_PATTERN_SIZE, PROP_ROTATIONS,
                  PROP_FLIPS, PROP_ZONES, PROP_WEALTH, PROP_NET_MIN_SLOPE, PROP_NET_MAX_SLOPE)
# Values of PROP_FLIPS, in the order of LEXT21FlipNames and LEXT21FlipShort.
FLIP_VALUES = FLIP_ANY, FLIP_FLIPPED_ONLY, FLIP_UNFLIPPED_ONLY = (0, 1, 2)
# What the game uses when the exemplar sets nothing; a missing zone or wealth list never matches.
DEFAULT_PATTERN = (0x0F, 0x0F, 0x0F, 0x0F)
DEFAULT_PATTERN_SIZE = 4
MAX_PATTERN_SIZE = 4
ALL_ROTATIONS = 0x0F
DEFAULT_MAX_SLOPE = 64.0
ALL_ZONES = tuple(range(16))
ALL_WEALTHS = tuple(range(4))

# Zone groups, in the order of LEXT21ZoneGroups.
ZONE_GROUP_NONE, ZONE_GROUP_R, ZONE_GROUP_C, ZONE_GROUP_I, ZONE_GROUP_OTHER, ZONE_GROUP_CIVIC = range(6)


@dataclass(frozen=True)
class Zone:
    code: int  # value of PROP_ZONES, index of LEXT21ZoneCodes and LEXT21ZoneLabels
    group: int
    colour: Tuple[float, float, float]  # of zoned cells in the T21 Editor
    checks_diagonals: bool = False  # when the edge cells give this zone, the diagonal cells also count

    @property
    def wealthless(self) -> bool:
        """A lot here has no wealth but still counts as a lot."""
        return self.group in (ZONE_GROUP_OTHER, ZONE_GROUP_CIVIC)


_GREEN, _BLUE, _AG = (0.3, 0.8, 0.3), (0.3, 0.5, 0.95), (0.85, 0.75, 0.3)
_YELLOW, _GREY = (0.9, 0.8, 0.2), (0.6, 0.6, 0.6)
# 7 is agriculture; 10-13 military, airport, seaport, spaceport; 14 landfill; 15 plopped buildings.
ZONES = tuple(Zone(code, group, colour, code in (0, 7, 14)) for code, (group, colour) in enumerate(
    [(ZONE_GROUP_NONE, _GREY)] + [(ZONE_GROUP_R, _GREEN)] * 3 + [(ZONE_GROUP_C, _BLUE)] * 3
    + [(ZONE_GROUP_I, _AG)] + [(ZONE_GROUP_I, _YELLOW)] * 2 + [(ZONE_GROUP_OTHER, _GREY)] * 5
    + [(ZONE_GROUP_CIVIC, _GREY)]))
ZONE_GROUPS = tuple(tuple(z.code for z in ZONES if z.group == g) for g in range(6))

# In rotation 2, the lot frame and the city cell are the same.
WORLD_FRAME_ROTATION = 2


def lot_to_world(ox: float, oz: float, rot: int, flipped: bool) -> Tuple[float, float]:
    """T21 lot coordinates -> metres inside the tile (x east, z south). A flip mirrors in the world frame."""
    x, z = ox, oz
    for _ in range((int(rot) - WORLD_FRAME_ROTATION) & 3):
        x, z = 16 - z, x
    return (16 - x, z) if flipped else (x, z)


def world_to_lot(x: float, z: float, rot: int, flipped: bool) -> Tuple[float, float]:
    if flipped:
        x = 16 - x
    for _ in range((int(rot) - WORLD_FRAME_ROTATION) & 3):
        x, z = z, 16 - x
    return x, z


def view_rotation(rot: int, flipped: bool) -> int:
    """Rotation of the unflipped lot frame that shows a tile: a flipped tile at R is the mirrored frame at -R."""
    return (-rot if flipped else rot) & 3


def t21_view_rotation(user_view_rot: int, tile_rot: int, flipped: bool = False) -> int:
    """LotEditorWin view rotation that shows the tile in the world frame, turned by the user."""
    return (int(user_view_rot) + WORLD_FRAME_ROTATION - view_rotation(int(tile_rot), flipped)) % 4


def flip_lot_object_values(values: Sequence[int]) -> List[int]:
    """A lot object row mirrored in the lot frame (orientation, X centre, X bounds). Self-inverse."""
    out = list(values)
    if len(out) >= 10:
        out[2] = (-int(out[2])) & 3
        centre, low, high = (ToCoord(out[i]) for i in (3, 6, 8))
        for i, x in ((3, centre), (6, high), (8, low)):
            out[i] = ToUnsigned(int(round((16.0 - x) * 65536)))
    return out


def normalize_pattern(raw_pattern: Optional[Sequence[int]]) -> Tuple[int, int, int, int]:
    values = [int(b) & 0xFF for b in (raw_pattern or ())[:4]]
    return tuple(values + [0] * (4 - len(values)))


def valid_pattern_size(size: int) -> bool:
    return 1 <= int(size) <= MAX_PATTERN_SIZE


def normalize_pattern_size(raw_size: Optional[Sequence[int] | int]) -> int:
    """Grid size 1..4 from a value or property value, default 4."""
    if isinstance(raw_size, (list, tuple)):
        raw_size = raw_size[0] if raw_size else None
    if raw_size is None or not valid_pattern_size(raw_size):
        return DEFAULT_PATTERN_SIZE
    return int(raw_size)


def pattern_cell_active(pattern: Sequence[int], grid_size: int, gx: int, gz: int) -> bool:
    """World cell (gx, gz) modulo the grid size: row gz, bit gx."""
    n = normalize_pattern_size(grid_size)
    row = int(gz) % n
    return bool(((int(pattern[row]) if row < len(pattern) else 0) >> (int(gx) % n)) & 1)


def set_pattern_cell(pattern: Sequence[int], grid_size: int, gx: int, gz: int,
                     active: bool) -> Tuple[int, int, int, int]:
    n = normalize_pattern_size(grid_size)
    rows = list(normalize_pattern(pattern))
    row, bit = int(gz) % n, 1 << (int(gx) % n)
    rows[row] = (rows[row] | bit if active else rows[row] & ~bit) & 0xFF
    return tuple(rows)


def invert_pattern(pattern: Sequence[int], grid_size: int = 4) -> Tuple[int, int, int, int]:
    """Invert the cells of the N×N grid and clear the rest."""
    n = normalize_pattern_size(grid_size)
    mask = (1 << n) - 1
    return tuple((b ^ mask) & mask if r < n else 0 for r, b in enumerate(normalize_pattern(pattern)))


def complement_pattern(cfg) -> Optional[Tuple[int, int, int, int]]:
    """Inverted pattern of *cfg*, or None when its size is invalid or it uses every cell."""
    if not valid_pattern_size(cfg.pattern_size):
        return None
    inverted = invert_pattern(cfg.pattern, cfg.pattern_size)
    return inverted if any(inverted) else None


_PRESET_CELLS = {'all': lambda x, z: True, 'checker': lambda x, z: (x + z) % 2 == 0,
                 'diagonal': lambda x, z: x == z, 'clear': lambda x, z: False}
PATTERN_PRESETS = ('all', 'checker', 'diagonal', 'invert', 'clear')


def pattern_preset(preset: str, pattern: Sequence[int], grid_size: int) -> Tuple[int, int, int, int]:
    n = normalize_pattern_size(grid_size)
    if preset == 'invert':
        return invert_pattern(pattern, n)
    cell = _PRESET_CELLS[preset]
    return tuple(sum(1 << x for x in range(n) if cell(x, z)) if z < n else 0 for z in range(4))


def allowed_rotations(mask: int) -> Tuple[int, ...]:
    return tuple(r for r in range(4) if (int(mask) >> r) & 1)


def flips_to_states(flip_value: int) -> Set[int]:
    """Physical states (0 unflipped, 1 flipped) that a PROP_FLIPS value permits."""
    return {FLIP_FLIPPED_ONLY: {1}, FLIP_UNFLIPPED_ONLY: {0}}.get(int(flip_value), {0, 1})


@dataclass(eq=False, slots=True)
class T21Config:
    """The applicability rules of a T21. Equality is identity, so a config can be a dict key."""

    name: str = ''
    has_name_prop: bool = True
    tile_ids: Tuple[int, ...] = (0,)
    pattern: Tuple[int, int, int, int] = DEFAULT_PATTERN
    has_pattern_prop: bool = True
    pattern_size: int = DEFAULT_PATTERN_SIZE
    has_pattern_size_prop: bool = False
    rotations: int = ALL_ROTATIONS
    flips: int = FLIP_ANY
    zones: Tuple[int, ...] = ()
    wealths: Tuple[int, ...] = ()
    min_slope: float = 0.0
    max_slope: float = DEFAULT_MAX_SLOPE
    slope_kind: str = 'none'  # "network" (slope properties present) | "none"

    @property
    def primary_tile_id(self) -> int:
        return self.tile_ids[0] if self.tile_ids else 0

    def failed_tests(self, *, zone: Optional[int] = None, wealth: Optional[int] = None,
                     rotation: Optional[int] = None, flipped: Optional[bool] = None,
                     slope: Optional[float] = None) -> List[Tuple[str, object]]:
        """(kind, value) of the failed rule tests; a test without a value is skipped."""
        out: List[Tuple[str, object]] = []
        if zone is not None and zone not in self.zones:
            out.append(('zone', zone))
        if wealth is not None and wealth not in self.wealths:
            out.append(('wealth', wealth))
        if rotation is not None and rotation % 4 not in allowed_rotations(self.rotations):
            out.append(('rotation', rotation))
        if flipped is not None and int(bool(flipped)) not in flips_to_states(self.flips):
            out.append(('flip', flipped))
        if slope is not None and not self.min_slope <= slope <= self.max_slope:
            out.append(('slope', slope))
        return out

    def why_not_at(self, x: int, z: int, zone: int, wealth: int, rotation: int, flipped: bool,
                   slope: float = 0.0) -> List[Tuple[str, object]]:
        """The game's tests (IsLotCompatible) that this T21 fails at world cell (x, z)."""
        out: List[Tuple[str, object]] = []
        if not pattern_cell_active(self.pattern, self.pattern_size, x, z):
            out.append(('pattern', (x, z)))
        return out + self.failed_tests(zone=zone, wealth=wealth, rotation=rotation, flipped=flipped, slope=slope)

    def applies_at(self, x: int, z: int, zone: int, wealth: int, rotation: int, flipped: bool,
                   slope: float = 0.0) -> bool:
        return not self.why_not_at(x, z, zone, wealth, rotation, flipped, slope)


def t21_display_name(exemplar, entry=None) -> str:
    if exemplar is not None:
        name = exemplar.GetProp(PROP_EXEMPLAR_NAME)
        if name and str(name[0]).strip():
            return str(name[0])
        if entry is None:
            entry = getattr(exemplar, 'entry', None)
    if entry is not None and getattr(entry, 'tgi', None):
        return 'T21 0x%08X' % entry.tgi[2]
    return 'Unnamed T21'


def parse_t21_config(exemplar) -> T21Config:
    """Rules of an exemplar, including those of its parent cohorts."""
    get = exemplar.GetProp
    name = get(PROP_EXEMPLAR_NAME)
    tiles = get(PROP_NETWORK_TILE_ID)
    pattern = get(PROP_PATTERN)
    size, rotations, flips = get(PROP_PATTERN_SIZE), get(PROP_ROTATIONS), get(PROP_FLIPS)
    low, high = get(PROP_NET_MIN_SLOPE), get(PROP_NET_MAX_SLOPE)
    return T21Config(
        name=str(name[0]) if name else '',
        has_name_prop=bool(name),
        tile_ids=tuple(int(v) & 0xFFFFFFFF for v in tiles) if tiles else (0,),
        # The game honours only a 4-byte pattern.
        pattern=tuple(int(b) & 0xFF for b in pattern) if pattern is not None and len(pattern) == 4
        else DEFAULT_PATTERN,
        has_pattern_prop=bool(pattern),
        # Kept also when invalid, so t21_problems can flag it and a save keeps it.
        pattern_size=int(size[0]) if size else DEFAULT_PATTERN_SIZE,
        has_pattern_size_prop=bool(size),
        rotations=int(rotations[0]) & ALL_ROTATIONS if rotations else ALL_ROTATIONS,
        flips=int(flips[0]) if flips else FLIP_ANY,
        zones=tuple(sorted({int(z) for z in get(PROP_ZONES) or () if int(z) in ALL_ZONES})),
        wealths=tuple(sorted({int(w) for w in get(PROP_WEALTH) or () if int(w) in ALL_WEALTHS})),
        min_slope=float(low[0]) if low else 0.0,
        max_slope=float(high[0]) if high else DEFAULT_MAX_SLOPE,
        slope_kind='network' if low or high else 'none',
    )


def edited_pattern_size(cfg: T21Config, shown: int) -> int:
    """The size to write when the grid shows *shown*; a size over 4 stays until the user changes the grid."""
    if cfg.pattern_size > MAX_PATTERN_SIZE and shown == normalize_pattern_size(cfg.pattern_size):
        return cfg.pattern_size
    return shown


def pattern_size_prop_needed(cfg: T21Config, size: int) -> bool:
    return size != DEFAULT_PATTERN_SIZE or cfg.has_pattern_size_prop


def _set_prop(exemplar, properties_def, prop_id: int, values: list) -> None:
    exemplar.AddTextProp(CreateAProp(properties_def[prop_id], values))


def _clear_prop(exemplar, prop_id: int, cleared: list, properties_def: dict) -> None:
    """Remove a property; if the parent cohort still supplies it, override it with *cleared* ("not set")."""
    exemplar.RemoveProp(prop_id)
    if exemplar.GetProp(prop_id) is not None:
        _set_prop(exemplar, properties_def, prop_id, cleared)


def apply_t21_config(exemplar, cfg: T21Config, properties_def: dict) -> None:
    name = cfg.name.strip()
    if name:
        _set_prop(exemplar, properties_def, PROP_EXEMPLAR_NAME, [name])
    elif not cfg.has_name_prop:
        _clear_prop(exemplar, PROP_EXEMPLAR_NAME, [''], properties_def)
    tiles = [int(t) & 0xFFFFFFFF for t in cfg.tile_ids] if cfg.tile_ids else [0]
    _set_prop(exemplar, properties_def, PROP_NETWORK_TILE_ID, tiles)
    _set_prop(exemplar, properties_def, PROP_PATTERN, list(normalize_pattern(cfg.pattern)))
    if not pattern_size_prop_needed(cfg, cfg.pattern_size):
        _clear_prop(exemplar, PROP_PATTERN_SIZE, [DEFAULT_PATTERN_SIZE], properties_def)
    elif PROP_PATTERN_SIZE in properties_def:
        _set_prop(exemplar, properties_def, PROP_PATTERN_SIZE, [int(cfg.pattern_size) & 0xFF])
    _set_prop(exemplar, properties_def, PROP_ROTATIONS, [int(cfg.rotations) & ALL_ROTATIONS])
    _set_prop(exemplar, properties_def, PROP_FLIPS, [int(cfg.flips) & 0xFF])
    for prop_id, values in ((PROP_ZONES, cfg.zones), (PROP_WEALTH, cfg.wealths)):
        if values:
            _set_prop(exemplar, properties_def, prop_id, [int(v) & 0xFF for v in values])
        else:
            _clear_prop(exemplar, prop_id, [], properties_def)
    for prop_id, value, cleared in ((PROP_NET_MIN_SLOPE, cfg.min_slope, 0.0),
                                    (PROP_NET_MAX_SLOPE, cfg.max_slope, DEFAULT_MAX_SLOPE)):
        if cfg.slope_kind == 'network':
            _set_prop(exemplar, properties_def, prop_id, [float(value)])
        else:
            _clear_prop(exemplar, prop_id, [cleared], properties_def)
    exemplar.modified = True


def parse_id(text: str) -> Optional[int]:
    """Hex or decimal ID from 1 to 0xFFFFFFFF, else None (a tile ID of 0 removes the T21 from the game)."""
    try:
        value = int(text.strip(), 0)
    except ValueError:
        return None
    return value if 0 < value <= 0xFFFFFFFF else None


def parse_tile_id_text(text: str) -> Tuple[Tuple[int, ...], List[str]]:
    """(unique IDs, refused tokens) of text separated by commas, semicolons or spaces."""
    ids: List[int] = []
    bad: List[str] = []
    for token in text.replace(';', ',').replace(',', ' ').split():
        value = parse_id(token)
        if value is None:
            bad.append(token)
        elif value not in ids:
            ids.append(value)
    return tuple(ids), bad


def replace_tile_id(tile_ids: Sequence[int], old: int, new: int) -> Tuple[int, ...]:
    """*new* takes the place of *old*, or goes first when *old* is absent."""
    out = [new if t == old else t for t in tile_ids] if old in tile_ids else [new, *tile_ids]
    return tuple(dict.fromkeys(out))


def format_tile_ids(tile_ids: Sequence[int]) -> str:
    if not tile_ids:
        return '0x00000000'
    first = '0x%08X' % (int(tile_ids[0]) & 0xFFFFFFFF)
    return f'{first} (+{len(tile_ids) - 1})' if len(tile_ids) > 1 else first


def _extract_prop_iids_and_count(exemplar) -> Tuple[Tuple[int, ...], int]:
    """(prop and flora IIDs, number of prop and flora lot objects)."""
    iids: Set[int] = set()
    count = 0
    for values in exemplar.GetPropRange(LOT_CONFIG_PROPERTY_FIRST, LOT_CONFIG_PROPERTY_LAST + 1).values():
        if values and values[0] in (1, 4):
            count += 1
            iids.update(int(iid) & 0xFFFFFFFF for iid in values[12:])
    return tuple(sorted(iids)), count


STATUS_BASE_OVERRIDDEN = 'base_overridden'
STATUS_BASE = 'base'
STATUS_SHADOWED = 'shadowed'
STATUS_OVERRIDE = 'override'
STATUS_PLUGIN = 'plugin'


def _load_exemplar(entry, virtual_dat) -> SC4Exemplar:
    entry.read_file(None, True, True)
    exemplar = SC4Exemplar(entry, virtual_dat)
    entry.rawContent = entry.content = None
    return exemplar


class T21Desc(T21Config):
    """The rules of a T21 entry (*name* is the display name) plus listing metadata, so that the exemplar can be
    freed after indexing and parsed again on demand."""

    __slots__ = ('entry', 'virtual_dat', 'prop_iids', 'prop_count', 'is_base_game', 'is_shadowed', 'is_override',
                 'cats', '_exemplar_ref')

    def __init__(self, entry: SC4Entry, virtual_dat=None, *, maxis_folder: Optional[str] = None,
                 is_shadowed: bool = False, release_exemplar: bool = False):
        T21Config.__init__(self, name=t21_display_name(None, entry), has_name_prop=False)
        self.entry = entry
        self.virtual_dat = virtual_dat or getattr(entry, 'virtual_dat', None)
        if maxis_folder is None:
            maxis_folder = getattr(self.virtual_dat, 'maxis_folder', None)
        self.is_base_game = is_base_game_entry(entry, maxis_folder)
        self.is_shadowed = bool(is_shadowed)
        self.is_override = False
        self.cats = []
        self._exemplar_ref = None
        self.prop_iids = ()
        self.prop_count = 0
        exemplar = getattr(entry, 'exemplar', None)
        if exemplar is None:
            return
        self.refresh_from_exemplar(exemplar)
        if release_exemplar and not getattr(exemplar, 'modified', False):
            exemplar.free()
            try:
                del entry.exemplar
            except AttributeError:
                pass
        else:
            self._exemplar_ref = exemplar

    @property
    def tgi(self) -> Tuple[int, int, int]:
        return tuple(self.entry.tgi)

    @property
    def fileName(self) -> str:
        return getattr(self.entry, 'fileName', '') or ''

    @property
    def exemplar(self) -> SC4Exemplar:
        existing = getattr(self.entry, 'exemplar', None)
        if existing is None:
            if self._exemplar_ref is not None and getattr(self._exemplar_ref, 'entry', None) is not None:
                existing = self._exemplar_ref
            else:
                existing = _load_exemplar(self.entry, self.virtual_dat)
            self.entry.exemplar = existing
        self._exemplar_ref = existing
        return existing

    @exemplar.setter
    def exemplar(self, value) -> None:
        self._exemplar_ref = value
        if value is not None:
            self.entry.exemplar = value

    def refresh_from_exemplar(self, exemplar: SC4Exemplar) -> None:
        cfg = parse_t21_config(exemplar)
        for f in fields(T21Config):
            setattr(self, f.name, getattr(cfg, f.name))
        if not cfg.name.strip():
            self.name = t21_display_name(exemplar, self.entry)
        self.prop_iids, self.prop_count = _extract_prop_iids_and_count(exemplar)
        if self.virtual_dat is not None and not self.is_shadowed:
            self.is_override = len(self.virtual_dat.providerFiles(self.entry.tgi)) > 1

    def to_config(self) -> T21Config:
        """A copy of the rules with the exemplar's name rather than the display name."""
        cfg = T21Config(**{f.name: getattr(self, f.name) for f in fields(T21Config)})
        if not self.has_name_prop:
            cfg.name = ''
        return cfg

    @property
    def status(self) -> str:
        if self.is_base_game:
            return STATUS_BASE_OVERRIDDEN if self.is_shadowed else STATUS_BASE
        if self.is_shadowed:
            return STATUS_SHADOWED
        return STATUS_OVERRIDE if self.is_override else STATUS_PLUGIN


# Rank of each zone in the game's network cell reduction; the lowest wins.
NETWORK_ZONE_PRIORITY = (18, 4, 7, 6, 5, 4, 3, 8, 2, 1, 16, 16, 16, 16, 17, 16)


def network_zone(own: int, edges: Sequence[int], diagonals: Sequence[int] = ()) -> int:
    """Zone a network cell matches T21s with; *edges* in W, N, E, S order."""
    if own:
        return own
    rank = NETWORK_ZONE_PRIORITY.__getitem__
    best = min([0, *edges], key=rank)
    return min([best, *diagonals], key=rank) if ZONES[best].checks_diagonals else best


def network_wealth(edge_lots: Sequence[int], diagonal_lots: Sequence[int] = ()) -> int:
    """Most common wealth of the neighbouring lots, diagonals only without edge lots. It must reach the count of
    wealthless lots; ties go higher."""
    counts = [0, 0, 0, 0]
    for wealth in edge_lots or diagonal_lots:
        counts[wealth if 0 < wealth <= 3 else 0] += 1
    best = 0
    for wealth in (1, 2, 3):
        if counts[wealth] and counts[wealth] >= counts[best]:
            best = wealth
    return best


def cell_candidates(virtual_dat, piece_id: int, x: int, z: int, zone: int, wealth: int, rotation: int,
                    flipped: bool, slope: float = 0.0) -> List[T21Desc]:
    """The T21s of which the game picks one at random for this cell."""
    return [d for d in virtual_dat.FindT21sByTileId(piece_id)
            if not d.is_shadowed and d.applies_at(x, z, zone, wealth, rotation, flipped, slope)]


@dataclass
class TileConflictReport:
    """Odds and broken T21s of one tile; overlap alone is no problem, the game picks at random."""

    tile_id: int
    active: List[T21Desc] = field(default_factory=list)
    shadowed: List[T21Desc] = field(default_factory=list)
    odds: Dict[T21Desc, int] = field(default_factory=dict)
    problems: Dict[T21Desc, List[str]] = field(default_factory=dict)

    @property
    def problem_count(self) -> int:
        return len(self.problems)

    @property
    def max_odds(self) -> int:
        return max(self.odds.values(), default=0)


PROBLEM_TILE_ZERO = 'tile_zero'
PROBLEM_SIZE_ZERO = 'size_zero'
PROBLEM_SIZE_LARGE = 'size_large'
PROBLEM_SHADOWED = 'shadowed'
PROBLEM_NO_ZONES = 'no_zones'
PROBLEM_NO_WEALTHS = 'no_wealths'
PROBLEM_NO_ROTATIONS = 'no_rotations'
PROBLEM_EMPTY_PATTERN = 'empty_pattern'
PROBLEM_EMPTY_SLOPE = 'empty_slope'


def t21_problems(d) -> List[str]:
    """PROBLEM_* codes of why a T21 never appears in game, or crashes it."""
    if not any(d.tile_ids) and not d.zones and not d.wealths:
        return []  # a Remove entry
    n = normalize_pattern_size(d.pattern_size)
    checks = (
        (PROBLEM_TILE_ZERO, 0 in d.tile_ids),
        (PROBLEM_SIZE_ZERO, d.pattern_size == 0),
        (PROBLEM_SIZE_LARGE, d.pattern_size > MAX_PATTERN_SIZE),
        (PROBLEM_SHADOWED, getattr(d, 'is_shadowed', False)),
        (PROBLEM_NO_ZONES, not d.zones),
        (PROBLEM_NO_WEALTHS, not d.wealths),
        (PROBLEM_NO_ROTATIONS, not allowed_rotations(d.rotations)),
        (PROBLEM_EMPTY_PATTERN, not any(pattern_cell_active(d.pattern, n, x, z) for x in range(n) for z in range(n))),
        (PROBLEM_EMPTY_SLOPE, d.min_slope > d.max_slope),
    )
    return [code for code, failed in checks if failed]


def pick_odds(descs: Sequence) -> List[int]:
    """Per T21 the largest n such that some cell and scenario offers it with n - 1 others; 0 for broken T21s."""
    ok = [not t21_problems(d) for d in descs]
    live = [d for d, good in zip(descs, ok) if good]
    if not live:
        return [0] * len(descs)
    period = math.lcm(*(d.pattern_size for d in live))

    def masks(keys, test):
        return {sum(1 << i for i, d in enumerate(live) if test(d, k)) for k in keys} - {0}

    dimensions = (
        masks(range(16), lambda d, z: z in d.zones),
        masks(range(4), lambda d, w: w in d.wealths),
        masks(range(4), lambda d, r: r in allowed_rotations(d.rotations)),
        masks((0, 1), lambda d, f: f in flips_to_states(d.flips)),
        masks([(x, z) for x in range(period) for z in range(period)],
              lambda d, c: pattern_cell_active(d.pattern, d.pattern_size, *c)),
        masks({d.min_slope for d in live}, lambda d, s: d.min_slope <= s <= d.max_slope),
    )
    groups = {(1 << len(live)) - 1}
    for dimension in dimensions:
        groups = {g & m for g in groups for m in dimension} - {0}
    odds = iter([max((g.bit_count() for g in groups if (g >> i) & 1), default=0) for i in range(len(live))])
    return [next(odds) if good else 0 for good in ok]


def analyze_tile_conflicts(t21_list: Sequence[T21Desc], tile_id: int = 0,
                           shadowed_list: Sequence[T21Desc] = ()) -> TileConflictReport:
    active = [d for d in t21_list if not d.is_shadowed]
    shadowed = list(shadowed_list) + [d for d in t21_list if d.is_shadowed]
    report = TileConflictReport(int(tile_id), active, shadowed, dict(zip(active, pick_odds(active))))
    for d in active + shadowed:
        found = t21_problems(d)
        if found:
            report.problems[d] = found
    return report


def pattern_claims(t21_list: Sequence[T21Desc]) -> List[List[List[T21Desc]]]:
    """[z][x] lists of the unbroken T21s whose pattern includes each cell, over the LCM of their sizes."""
    live = [d for d in t21_list if not t21_problems(d)]
    n = math.lcm(*(d.pattern_size for d in live))
    return [[[d for d in live if pattern_cell_active(d.pattern, d.pattern_size, x, z)] for x in range(n)]
            for z in range(n)]


def allocate_unique_t21_iid(virtual_dat, gid: int = T21_GROUP_ID) -> int:
    return allocate_free_iid(virtual_dat, ((EXEMPLAR_TYPE_ID, int(gid)),))


def _ensure_exemplar(src_entry: SC4Entry, virtual_dat) -> SC4Exemplar:
    exemplar = getattr(src_entry, 'exemplar', None)
    return exemplar if exemplar is not None else _load_exemplar(src_entry, virtual_dat)


def _sync_exemplar_id_prop(exemplar: SC4Exemplar, iid: int, virtual_dat) -> None:
    properties_def = getattr(virtual_dat, 'properties', None)
    if properties_def and PROP_EXEMPLAR_ID in properties_def:
        _set_prop(exemplar, properties_def, PROP_EXEMPLAR_ID, [int(iid) & 0xFFFFFFFF])


def _exemplar_entry(raw: bytes, tgi: Tuple[int, int, int], out_path: str,
                    virtual_dat) -> Tuple[SC4Entry, SC4Exemplar]:
    """A new entry for *out_path* with the body *raw* and its parsed exemplar."""
    entry = SC4Entry(struct.pack('<IIIII', *tgi, 0, len(raw)), 0, out_path)
    entry.content = entry.rawContent = raw
    entry.virtual_dat = virtual_dat
    entry.bStandard = False
    entry.exemplar = SC4Exemplar(entry, virtual_dat)
    return entry, entry.exemplar


def _rename(exemplar, entry, virtual_dat, prefix: str = '', suffix: str = '') -> None:
    properties_def = getattr(virtual_dat, 'properties', None)
    if properties_def and PROP_EXEMPLAR_NAME in properties_def:
        name = t21_display_name(exemplar, entry)
        if not (prefix and name.startswith(prefix)):
            _set_prop(exemplar, properties_def, PROP_EXEMPLAR_NAME, [prefix + name + suffix])


def write_t21_entries_to_dat(out_path: str, new_entries: Sequence[SC4Entry], virtual_dat=None, *,
                             append_existing: bool = False, maxis_folder: Optional[str] = None) -> str:
    """Atomically write *new_entries* to *out_path*, with *append_existing* keeping its other entries."""
    if maxis_folder is None:
        maxis_folder = getattr(virtual_dat, 'maxis_folder', None)
    if is_protected_archive(out_path, maxis_folder):
        raise PermissionError(f'Refusing to write to protected base-game archive: {out_path}')
    written = {}
    if append_existing and os.path.exists(out_path):
        with open(out_path, 'rb') as handle:
            if handle.read(4) != b'DBPF':
                raise ValueError(f'{out_path} is not a DBPF file. Select a .dat file or a new file name.')
        # From disk, not from virtual_dat, so that no entry of the file is dropped.
        for existing in DatFile(out_path, None, True).entries:
            existing.read_file(None, True, False)
            written[tuple(existing.tgi)] = existing
    for entry in new_entries:
        if getattr(entry, 'exemplar', None) is not None:
            entry.exemplar.Maj()
        entry.fileName = out_path
        written[tuple(entry.tgi)] = entry
    loaded = virtual_dat.LoadedEntriesOfFile(out_path) if hasattr(virtual_dat, 'LoadedEntriesOfFile') else ()
    os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
    write_entries_atomic(out_path, list(written.values()))
    _move_loaded_entries(loaded, written)
    return out_path


def _move_loaded_entries(loaded: Sequence[SC4Entry], written: dict) -> None:
    """Point the loaded entries of a rewritten file at their new place; unsaved edits keep their content."""
    for entry in loaded:
        new = written.get(tuple(entry.tgi))
        if new is None or new is entry:
            continue
        entry.fileLocation = entry.initialFileLocation = new.initialFileLocation
        entry.filesize = new.filesize
        if getattr(entry, 'dirty', False) and entry.rawContent is not None:
            continue
        entry.buffer = new.buffer
        entry.rawContent = entry.content = None


def _same_id_copy(src_entry, virtual_dat, out_path: str, what: str) -> Tuple[SC4Entry, SC4Exemplar]:
    if os.path.abspath(out_path).lower() == os.path.abspath(getattr(src_entry, 'fileName', '')).lower():
        raise ValueError(f'{what} output path must differ from source file path.')
    source = _ensure_exemplar(src_entry, virtual_dat)
    return _exemplar_entry(source.BinaryRep(), tuple(src_entry.tgi), out_path, virtual_dat)


def _new_id_copy(source, src_entry, virtual_dat, out_path, new_iid, gid) -> Tuple[SC4Entry, SC4Exemplar]:
    gid = int(gid) if gid is not None else int(src_entry.tgi[1])
    iid = int(new_iid) if new_iid is not None else allocate_unique_t21_iid(virtual_dat, gid)
    entry, exemplar = _exemplar_entry(source.BinaryRep(), (EXEMPLAR_TYPE_ID, gid, iid), out_path, virtual_dat)
    _sync_exemplar_id_prop(exemplar, iid, virtual_dat)
    return entry, exemplar


def _write_copy(entry, exemplar, virtual_dat, out_path, **options) -> Tuple[SC4Entry, SC4Exemplar]:
    write_t21_entries_to_dat(out_path, [entry], virtual_dat, **options)
    return entry, exemplar


def new_t21_config(tile_ids: Sequence[int], name: str) -> T21Config:
    """Every cell, rotation, flip, zone and wealth, as Maxis sets new T21s."""
    return T21Config(name=name, tile_ids=tuple(tile_ids), has_pattern_size_prop=True, zones=ALL_ZONES,
                     wealths=ALL_WEALTHS, slope_kind='network')


def build_new_t21(tile_ids: Sequence[int], virtual_dat, out_path: str, *, name: str, new_iid: Optional[int] = None,
                  gid: int = T21_GROUP_ID, append_existing: bool = False,
                  maxis_folder: Optional[str] = None) -> Tuple[SC4Entry, SC4Exemplar]:
    """A T21 without lot objects."""
    iid = int(new_iid) if new_iid is not None else allocate_unique_t21_iid(virtual_dat, gid)
    entry, exemplar = _exemplar_entry(b'EQZB1###' + bytes(16), (EXEMPLAR_TYPE_ID, int(gid), iid), out_path,
                                      virtual_dat)
    properties_def = virtual_dat.properties
    _set_prop(exemplar, properties_def, PROP_EXEMPLAR_TYPE, [EXEMPLAR_TYPE_T21])
    _set_prop(exemplar, properties_def, PROP_LOT_CONFIG_VERSION, [2])
    _sync_exemplar_id_prop(exemplar, iid, virtual_dat)
    apply_t21_config(exemplar, new_t21_config(tile_ids, name), properties_def)
    return _write_copy(entry, exemplar, virtual_dat, out_path, append_existing=append_existing,
                       maxis_folder=maxis_folder)


def build_override_t21(src_entry: SC4Entry, virtual_dat, out_path: str, *, append_existing: bool = False,
                       maxis_folder: Optional[str] = None) -> Tuple[SC4Entry, SC4Exemplar]:
    """The same TGI and rules in a plugin file."""
    entry, exemplar = _same_id_copy(src_entry, virtual_dat, out_path, 'Override')
    _sync_exemplar_id_prop(exemplar, entry.tgi[2], virtual_dat)
    return _write_copy(entry, exemplar, virtual_dat, out_path, append_existing=append_existing,
                       maxis_folder=maxis_folder)


def build_variant_t21(src_entry: SC4Entry, virtual_dat, out_path: str, *, new_iid: Optional[int] = None,
                      gid: Optional[int] = None, append_existing: bool = False,
                      maxis_folder: Optional[str] = None) -> Tuple[SC4Entry, SC4Exemplar]:
    source = _ensure_exemplar(src_entry, virtual_dat)
    entry, exemplar = _new_id_copy(source, src_entry, virtual_dat, out_path, new_iid, gid)
    _rename(exemplar, entry, virtual_dat, suffix=' (Variant)')
    return _write_copy(entry, exemplar, virtual_dat, out_path, append_existing=append_existing,
                       maxis_folder=maxis_folder)


def build_complementary_t21(src_entry: SC4Entry, virtual_dat, out_path: str, *, new_iid: Optional[int] = None,
                            gid: Optional[int] = None, append_existing: bool = False,
                            maxis_folder: Optional[str] = None) -> Tuple[SC4Entry, SC4Exemplar]:
    """A variant with the inverted pattern."""
    source = _ensure_exemplar(src_entry, virtual_dat)
    cfg = parse_t21_config(source)
    if not valid_pattern_size(cfg.pattern_size):
        raise ValueError(f'Pattern size {cfg.pattern_size} is not valid. Set a size from 1 to 4.')
    inverted = complement_pattern(cfg)
    if inverted is None:
        raise ValueError('The pattern of this T21 uses every cell, so no cells are left for a second T21.')
    entry, exemplar = _new_id_copy(source, src_entry, virtual_dat, out_path, new_iid, gid)
    properties_def = getattr(virtual_dat, 'properties', None) or {}
    if PROP_PATTERN in properties_def:
        _set_prop(exemplar, properties_def, PROP_PATTERN, list(inverted))
    if cfg.has_pattern_size_prop and PROP_PATTERN_SIZE in properties_def:
        _set_prop(exemplar, properties_def, PROP_PATTERN_SIZE, [cfg.pattern_size])
    _rename(exemplar, entry, virtual_dat, suffix=' (Complement)')
    return _write_copy(entry, exemplar, virtual_dat, out_path, append_existing=append_existing,
                       maxis_folder=maxis_folder)


REMOVED_PREFIX = '[Removed] '


def _flatten_cohort_props(exemplar: SC4Exemplar) -> None:
    """Copy the inherited properties into *exemplar* and unlink its parent cohort."""
    if exemplar.parentCohort == (0, 0, 0) and getattr(exemplar, 'link', None) is None:
        return
    present = {p.id for p in exemplar.props}
    visited = set()
    link = getattr(exemplar, 'link', None)
    while link is not None and id(link) not in visited:
        visited.add(id(link))
        parent = getattr(link, 'exemplar', None)
        if parent is None:
            break
        for prop in parent.props:
            if prop.id != 0 and prop.id not in present:
                exemplar.AddTextProp(prop.TextRep())
                present.add(prop.id)
        link = getattr(parent, 'link', None)
    exemplar.parentCohort = (0, 0, 0)
    exemplar.link = None


def build_cancellation_t21(src_entry: SC4Entry, virtual_dat, out_path: str, *, append_existing: bool = False,
                           maxis_folder: Optional[str] = None) -> Tuple[SC4Entry, SC4Exemplar]:
    """Override with only type, name and ID (Jondor's Cancellation Entry): without a tile ID the game does not
    load the T21."""
    entry, exemplar = _same_id_copy(src_entry, virtual_dat, out_path, 'Cancellation')
    _flatten_cohort_props(exemplar)  # so that nothing is inherited
    _sync_exemplar_id_prop(exemplar, entry.tgi[2], virtual_dat)
    keep = (PROP_EXEMPLAR_TYPE, PROP_EXEMPLAR_NAME, PROP_EXEMPLAR_ID)
    for prop_id in [p.id for p in exemplar.props if p.id not in keep]:
        exemplar.RemoveProp(prop_id)
    _rename(exemplar, entry, virtual_dat, prefix=REMOVED_PREFIX)
    return _write_copy(entry, exemplar, virtual_dat, out_path, append_existing=append_existing,
                       maxis_folder=maxis_folder)


COPY_OVERRIDE = 'override'
COPY_VARIANT = 'variant'
COPY_REMOVE = 'remove'
COPY_COMPLEMENT = 'complement'
COPY_NEW = 'new'  # not a copy: a new T21 for one tile
NEW_ID_MODES = (COPY_VARIANT, COPY_COMPLEMENT, COPY_NEW)
SAME_ID_MODES = (COPY_OVERRIDE, COPY_REMOVE)


def build_t21_copy(mode: str, src_entry: SC4Entry, virtual_dat, out_path: str, *, new_iid: Optional[int] = None,
                   **kwargs) -> Tuple[SC4Entry, SC4Exemplar]:
    builders = {COPY_OVERRIDE: build_override_t21, COPY_REMOVE: build_cancellation_t21,
                COPY_VARIANT: build_variant_t21, COPY_COMPLEMENT: build_complementary_t21}
    if mode not in builders:
        raise ValueError(f'Unknown Copy T21 mode: {mode!r}')
    if mode in NEW_ID_MODES:
        kwargs['new_iid'] = new_iid
    return builders[mode](src_entry, virtual_dat, out_path, **kwargs)
