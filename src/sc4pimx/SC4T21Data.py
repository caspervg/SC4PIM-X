"""Type 21 (T21) Network Lot data model, pattern/conflict engine, and builders.

No UI code and no OpenGL, so the tests run the engine, the conflict checks and the builders without a window.
SC4DatTools imports wx, so this module needs wx installed.
"""

from __future__ import annotations

import logging
import math
import os
import struct
from dataclasses import dataclass, field, fields
from typing import Dict, List, Optional, Sequence, Set, Tuple

from .SC4BaseGame import is_base_game_entry, is_protected_archive
from .SC4Constants import EXEMPLAR_TYPE as EXEMPLAR_TYPE_ID
from .SC4Constants import (
    PROP_EXEMPLAR_ID,
    PROP_EXEMPLAR_NAME,
    PROP_EXEMPLAR_TYPE,
    T21_EXEMPLAR_KIND,
    T21_GROUP_ID,
)
from .SC4Constants import T21_CATEGORY_ID as T21_CATEGORY_ID
from .SC4DataFunctions import (
    LOT_CONFIG_PROPERTY_FIRST,
    LOT_CONFIG_PROPERTY_LAST,
    ToCoord,
    ToUnsigned,
)
from .SC4DatTools import (
    CreateAProp,
    DatFile,
    SC4Entry,
    SC4Exemplar,
    allocate_free_iid,
    write_entries_atomic,
)

logger = logging.getLogger(__name__)

EXEMPLAR_TYPE_T21 = T21_EXEMPLAR_KIND

# T21 Property IDs
PROP_LOT_CONFIG_VERSION = 0x88EDC789
PROP_NETWORK_TILE_ID = 0xC9A5A1BE
PROP_PATTERN = 0x49D55951
PROP_PATTERN_SIZE = 0xCA81B8D4
PROP_ROTATIONS = 0xEC3BD470
PROP_FLIPS = 0xCC3E4755
PROP_ZONES = 0x88EDC793
PROP_WEALTH = 0x88EDC795
PROP_MIN_SLOPE = 0x699B08A4
PROP_MAX_SLOPE = 0xE99B068C
PROP_NET_MIN_SLOPE = 0xAA120972
PROP_NET_MAX_SLOPE = 0xAA120973

# kPropertyID_FlipsAllowed (0xCC3E4755) values:
#   0 = Any tile (both flipped & unflipped)
#   1 = Flipped tiles only
#   2 = Unflipped tiles only
FLIP_ANY = 0
FLIP_FLIPPED_ONLY = 1
FLIP_UNFLIPPED_ONLY = 2
# In the order of LEXT21FlipNames and LEXT21FlipShort.
FLIP_VALUES = (FLIP_ANY, FLIP_FLIPPED_ONLY, FLIP_UNFLIPPED_ONLY)

# Rules that the game uses when the exemplar does not set them.
DEFAULT_PATTERN = (0x0F, 0x0F, 0x0F, 0x0F)
DEFAULT_PATTERN_SIZE = 4
MAX_PATTERN_SIZE = 4  # the pattern has four bytes
ALL_ROTATIONS = 0x0F
DEFAULT_MAX_SLOPE = 64.0
# A missing zone or wealth list never matches. New T21s list all values, as Maxis T21s do.
ALL_ZONES = tuple(range(16))
ALL_WEALTHS = tuple(range(4))

# Zone groups of 0x88EDC793, in the order of LEXT21ZoneGroups.
ZONE_GROUP_NONE, ZONE_GROUP_R, ZONE_GROUP_C, ZONE_GROUP_I, ZONE_GROUP_OTHER, ZONE_GROUP_CIVIC = range(6)


@dataclass(frozen=True)
class Zone:
    """A zone value of 0x88EDC793. Its labels are LEXT21ZoneCodes[code] and LEXT21ZoneLabels[code]."""

    code: int
    group: int
    colour: Tuple[float, float, float]  # of the zoned cells in the T21 Editor

    @property
    def wealthless(self) -> bool:
        """A lot in this zone has no wealth, but it counts as a lot (the other zones and civic)."""
        return self.group in (ZONE_GROUP_OTHER, ZONE_GROUP_CIVIC)


_GREEN, _BLUE, _AG, _YELLOW, _GREY = (0.3, 0.8, 0.3), (0.3, 0.5, 0.95), (0.85, 0.75, 0.3), (0.9, 0.8, 0.2), (0.6, 0.6, 0.6)
ZONES = (
    Zone(0x00, ZONE_GROUP_NONE, _GREY),
    Zone(0x01, ZONE_GROUP_R, _GREEN),
    Zone(0x02, ZONE_GROUP_R, _GREEN),
    Zone(0x03, ZONE_GROUP_R, _GREEN),
    Zone(0x04, ZONE_GROUP_C, _BLUE),
    Zone(0x05, ZONE_GROUP_C, _BLUE),
    Zone(0x06, ZONE_GROUP_C, _BLUE),
    Zone(0x07, ZONE_GROUP_I, _AG),  # agriculture
    Zone(0x08, ZONE_GROUP_I, _YELLOW),
    Zone(0x09, ZONE_GROUP_I, _YELLOW),
    Zone(0x0A, ZONE_GROUP_OTHER, _GREY),  # military
    Zone(0x0B, ZONE_GROUP_OTHER, _GREY),  # airport
    Zone(0x0C, ZONE_GROUP_OTHER, _GREY),  # seaport
    Zone(0x0D, ZONE_GROUP_OTHER, _GREY),  # spaceport
    Zone(0x0E, ZONE_GROUP_OTHER, _GREY),  # landfill
    Zone(0x0F, ZONE_GROUP_CIVIC, _GREY),  # civic: plopped buildings
)
# Zone values per group, in the order of LEXT21ZoneGroups.
ZONE_GROUPS = tuple(tuple(z.code for z in ZONES if z.group == g) for g in range(ZONE_GROUP_CIVIC + 1))


# ---------------------------------------------------------------------------
# Coordinate & Flip Transform Helpers (Involution)
# ---------------------------------------------------------------------------


# In rotation 2, the lot frame and the city cell are the same (game-rules.md, Position, Height and Facing).
WORLD_FRAME_ROTATION = 2


def lot_to_world(ox: float, oz: float, rot: int, flipped: bool) -> Tuple[float, float]:
    """T21 lot coordinates -> metres inside the tile (x east, z south).
    This flip model mirrors the position in the world frame."""
    x, z = ox, oz
    for _ in range((int(rot) - WORLD_FRAME_ROTATION) & 3):
        x, z = 16 - z, x
    return (16 - x, z) if flipped else (x, z)


def world_to_lot(x: float, z: float, rot: int, flipped: bool) -> Tuple[float, float]:
    """The inverse of lot_to_world."""
    if flipped:
        x = 16 - x
    for _ in range((int(rot) - WORLD_FRAME_ROTATION) & 3):
        x, z = z, 16 - x
    return x, z


def view_rotation(rot: int, flipped: bool) -> int:
    """Rotation of the unflipped lot frame the editor shows a (rot, flipped) tile in:
    a flipped tile at R is the mirrored lot frame at -R."""
    return (-rot if flipped else rot) & 3


def t21_view_rotation(user_view_rot: int, tile_rot: int, flipped: bool = False) -> int:
    """LotEditorWin view rotation that shows the tile (tile_rot, flipped) in the world frame, turned by the user."""
    return (int(user_view_rot) + WORLD_FRAME_ROTATION - view_rotation(int(tile_rot), flipped)) % 4


def flip_lot_object_values(values: Sequence[int]) -> List[int]:
    """Return a copy of a LotConfigPropertyLotObject row mirrored for a flipped tile.
    This flip model mirrors in the lot frame; shown at view_rotation, it gives the positions of lot_to_world.

    Mirrors X center (values[3]), swaps/mirrors X bounds (values[6], values[8]),
    and transforms facing orientation (values[2] -> (-o) & 3). Self-inverse.
    """
    out = list(values)
    if len(out) < 10:
        return out
    out[2] = (-int(out[2])) & 3
    cx = ToCoord(out[3])
    min_x = ToCoord(out[6])
    max_x = ToCoord(out[8])
    out[3] = ToUnsigned(int(round((16.0 - cx) * 65536)))
    out[6] = ToUnsigned(int(round((16.0 - max_x) * 65536)))
    out[8] = ToUnsigned(int(round((16.0 - min_x) * 65536)))
    return out


# ---------------------------------------------------------------------------
# Placement Pattern Helpers (0x49D55951 & 0xCA81B8D4)
# ---------------------------------------------------------------------------


def normalize_pattern(raw_pattern: Optional[Sequence[int]], default_all: bool = True) -> Tuple[int, int, int, int]:
    """Normalize a 0x49D55951 value to a 4-tuple of Uint8 bytes."""
    if raw_pattern is None or len(raw_pattern) == 0:
        if default_all:
            return DEFAULT_PATTERN
        return (0x00, 0x00, 0x00, 0x00)
    vals = [int(b) & 0xFF for b in raw_pattern[:4]]
    while len(vals) < 4:
        vals.append(0)
    return (vals[0], vals[1], vals[2], vals[3])


def normalize_pattern_size(raw_size: Optional[Sequence[int] | int]) -> int:
    """Normalize 0xCA81B8D4 grid dimension N into [1..4] (default 4)."""
    if raw_size is None:
        return DEFAULT_PATTERN_SIZE
    if isinstance(raw_size, (list, tuple)):
        if not raw_size:
            return DEFAULT_PATTERN_SIZE
        val = int(raw_size[0])
    else:
        val = int(raw_size)
    return val if valid_pattern_size(val) else DEFAULT_PATTERN_SIZE


def valid_pattern_size(size: int) -> bool:
    """True for a 0xCA81B8D4 value that the game uses correctly: 1 to 4."""
    return 1 <= int(size) <= MAX_PATTERN_SIZE


def pattern_cell_active(pattern: Sequence[int], grid_size: int, gx: int, gz: int) -> bool:
    """True when world grid cell (gx, gz) is enabled by *pattern* (mod *grid_size*): row gz, bit gx."""
    n = normalize_pattern_size(grid_size)
    row = int(gz) % n
    col = int(gx) % n
    b = int(pattern[row]) if row < len(pattern) else 0
    return bool((b >> col) & 1)


def set_pattern_cell(
    pattern: Sequence[int], grid_size: int, gx: int, gz: int, active: bool
) -> Tuple[int, int, int, int]:
    """Return updated 4-byte pattern with cell (gx, gz) set to *active*."""
    n = normalize_pattern_size(grid_size)
    vals = list(normalize_pattern(pattern, default_all=False))
    row = int(gz) % n
    col = int(gx) % n
    if active:
        vals[row] = (vals[row] | (1 << col)) & 0xFF
    else:
        vals[row] = (vals[row] & ~(1 << col)) & 0xFF
    return (vals[0], vals[1], vals[2], vals[3])


def invert_pattern(pattern: Sequence[int], grid_size: int = 4) -> Tuple[int, int, int, int]:
    """Invert active bits within the N×N grid (cells >= N are cleared to 0)."""
    n = normalize_pattern_size(grid_size)
    mask = (1 << n) - 1
    vals = list(normalize_pattern(pattern, default_all=False))
    out = [0, 0, 0, 0]
    for r in range(n):
        out[r] = (vals[r] ^ mask) & mask
    return (out[0], out[1], out[2], out[3])


def complement_pattern(cfg) -> Optional[Tuple[int, int, int, int]]:
    """The pattern of a complement of *cfg*: its inverted pattern.
    None when the pattern size is not valid or the pattern uses every cell."""
    if not valid_pattern_size(cfg.pattern_size):
        return None
    inverted = invert_pattern(cfg.pattern, cfg.pattern_size)
    return inverted if any(inverted) else None


PATTERN_PRESETS = ("all", "checker", "diagonal", "invert", "clear")
_PRESET_CELLS = {
    "all": lambda x, z: True,
    "checker": lambda x, z: (x + z) % 2 == 0,
    "diagonal": lambda x, z: x == z,
    "clear": lambda x, z: False,
}


def pattern_preset(preset: str, pattern: Sequence[int], grid_size: int) -> Tuple[int, int, int, int]:
    """The pattern that the preset *preset* (one of PATTERN_PRESETS) makes from *pattern* in the N×N grid."""
    n = normalize_pattern_size(grid_size)
    if preset == "invert":
        return invert_pattern(pattern, n)
    cell = _PRESET_CELLS[preset]
    rows = [sum(1 << x for x in range(n) if cell(x, z)) if z < n else 0 for z in range(4)]
    return (rows[0], rows[1], rows[2], rows[3])


def allowed_rotations(mask: int) -> Tuple[int, ...]:
    """The tile rotations 0..3 that a 0xEC3BD470 mask permits."""
    return tuple(r for r in range(4) if (int(mask) >> r) & 1)


def flips_to_states(flip_value: int) -> Set[int]:
    """Map 0xCC3E4755 value to physical flip states {0=unflipped, 1=flipped}."""
    v = int(flip_value)
    if v == FLIP_FLIPPED_ONLY:
        return {1}
    if v == FLIP_UNFLIPPED_ONLY:
        return {0}
    return {0, 1}


# ---------------------------------------------------------------------------
# T21Config & Exemplar Parsing / Writing
# ---------------------------------------------------------------------------


@dataclass(eq=False, slots=True)
class T21Config:
    """Structured representation of a T21 exemplar's applicability properties.
    Equality is identity, so a config can be a dict key, as a T21Desc can."""

    name: str = ""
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
    slope_kind: str = "none"  # "network" (0xAA120972/3 present) | "none" (game default 0..64)

    @property
    def primary_tile_id(self) -> int:
        return self.tile_ids[0] if self.tile_ids else 0

    def failed_tests(
        self,
        *,
        zone: Optional[int] = None,
        wealth: Optional[int] = None,
        rotation: Optional[int] = None,
        flipped: Optional[bool] = None,
        slope: Optional[float] = None,
    ) -> List[Tuple[str, object]]:
        """The rule tests that this T21 fails, as (kind, value) pairs. A test without a value is skipped.
        SC4T21Labels.why_not_text gives the text of a pair."""
        out: List[Tuple[str, object]] = []
        if zone is not None and zone not in self.zones:
            out.append(("zone", zone))
        if wealth is not None and wealth not in self.wealths:
            out.append(("wealth", wealth))
        if rotation is not None and rotation % 4 not in allowed_rotations(self.rotations):
            out.append(("rotation", rotation))
        if flipped is not None and (1 if flipped else 0) not in flips_to_states(self.flips):
            out.append(("flip", flipped))
        if slope is not None and not self.min_slope <= slope <= self.max_slope:
            out.append(("slope", slope))
        return out

    def matches_scenario(self, **tests) -> bool:
        """True if this T21 applies to the given preview scenario filters (the arguments of failed_tests)."""
        return not self.failed_tests(**tests)

    def why_not_at(self, x: int, z: int, zone: int, wealth: int, rotation: int, flipped: bool,
                   slope: float = 0.0) -> List[Tuple[str, object]]:
        """The game tests (cSC4NetworkLotManager::IsLotCompatible) that this T21 fails at world cell (x, z)."""
        out: List[Tuple[str, object]] = []
        if not pattern_cell_active(self.pattern, self.pattern_size, x, z):
            out.append(("pattern", (x, z)))
        return out + self.failed_tests(zone=zone, wealth=wealth, rotation=rotation, flipped=flipped, slope=slope)

    def applies_at(self, x: int, z: int, zone: int, wealth: int, rotation: int, flipped: bool, slope: float = 0.0) -> bool:
        """True if the game can place this T21 at world cell (x, z)."""
        return not self.why_not_at(x, z, zone, wealth, rotation, flipped, slope)


def t21_display_name(exemplar, entry=None) -> str:
    """Safe display name for a T21 exemplar (never crashes when 0x20 is omitted)."""
    if exemplar is not None:
        name_prop = exemplar.GetProp(PROP_EXEMPLAR_NAME)
        if name_prop and len(name_prop) > 0 and str(name_prop[0]).strip():
            return str(name_prop[0])
        if entry is None:
            entry = getattr(exemplar, "entry", None)
    if entry is not None and getattr(entry, "tgi", None):
        t, g, i = entry.tgi
        return "T21 0x%08X" % i
    return "Unnamed T21"


def parse_t21_config(exemplar) -> T21Config:
    """Extract a normalized T21Config from an SC4Exemplar (following parent cohorts)."""
    name_prop = exemplar.GetProp(PROP_EXEMPLAR_NAME)
    has_name = bool(name_prop is not None and len(name_prop) > 0)
    name = str(name_prop[0]) if has_name else ""

    raw_tiles = exemplar.GetProp(PROP_NETWORK_TILE_ID)
    if raw_tiles is not None and len(raw_tiles) > 0:
        tile_ids = tuple(int(v) & 0xFFFFFFFF for v in raw_tiles)
    else:
        tile_ids = (0,)

    raw_pat = exemplar.GetProp(PROP_PATTERN)
    has_pat = raw_pat is not None and len(raw_pat) > 0
    # The game only honours an exactly-4-byte pattern; anything else means every cell.
    pattern = tuple(int(b) & 0xFF for b in raw_pat) if raw_pat is not None and len(raw_pat) == 4 else DEFAULT_PATTERN

    raw_size = exemplar.GetProp(PROP_PATTERN_SIZE)
    has_size = raw_size is not None and len(raw_size) > 0
    # Kept as it is, also 0 or larger than 4, so t21_problems can flag it and a save keeps it.
    pattern_size = int(raw_size[0]) if has_size else DEFAULT_PATTERN_SIZE

    raw_rot = exemplar.GetProp(PROP_ROTATIONS)
    rotations = (int(raw_rot[0]) & 0x0F) if (raw_rot is not None and len(raw_rot) > 0) else ALL_ROTATIONS

    raw_flip = exemplar.GetProp(PROP_FLIPS)
    flips = int(raw_flip[0]) if (raw_flip is not None and len(raw_flip) > 0) else FLIP_ANY

    # Absent zone/wealth means the game never matches; out-of-range codes are ignored.
    zones = tuple(sorted({int(z) for z in exemplar.GetProp(PROP_ZONES) or () if 0 <= int(z) < 16}))
    wealths = tuple(sorted({int(w) for w in exemplar.GetProp(PROP_WEALTH) or () if 0 <= int(w) < 4}))

    # The game reads only the network pair for T21s (0x699B08A4/0xE99B068C are ignored).
    net_min = exemplar.GetProp(PROP_NET_MIN_SLOPE)
    net_max = exemplar.GetProp(PROP_NET_MAX_SLOPE)
    slope_kind = "network" if (net_min or net_max) else "none"
    min_slope = float(net_min[0]) if net_min else 0.0
    max_slope = float(net_max[0]) if net_max else DEFAULT_MAX_SLOPE

    return T21Config(
        name=name,
        has_name_prop=has_name,
        tile_ids=tile_ids,
        pattern=pattern,
        has_pattern_prop=has_pat,
        pattern_size=pattern_size,
        has_pattern_size_prop=has_size,
        rotations=rotations,
        flips=flips,
        zones=zones,
        wealths=wealths,
        min_slope=min_slope,
        max_slope=max_slope,
        slope_kind=slope_kind,
    )


def edited_pattern_size(cfg: T21Config, shown: int) -> int:
    """The pattern size to write when the pattern grid of *cfg* has the size *shown*.
    The grid cannot show a size larger than 4, so that size stays until the user changes the grid size."""
    if cfg.pattern_size > MAX_PATTERN_SIZE and shown == normalize_pattern_size(cfg.pattern_size):
        return cfg.pattern_size
    return shown


def pattern_size_prop_needed(cfg: T21Config, size: int) -> bool:
    """True when a T21 with the rules *cfg* and the pattern size *size* has the pattern size property.
    A size other than 4 needs it, and a T21 that has it keeps it."""
    return size != DEFAULT_PATTERN_SIZE or cfg.has_pattern_size_prop


def _clear_prop(exemplar, prop_id: int, cleared: list, properties_def: dict) -> None:
    """Remove the property *prop_id* from *exemplar*. RemoveProp removes only the local value, so when the
    parent cohort has the property too, write *cleared* (the value that means "not set") over it."""
    exemplar.RemoveProp(prop_id)
    if exemplar.GetProp(prop_id) is not None:
        exemplar.AddTextProp(CreateAProp(properties_def[prop_id], cleared))


def apply_t21_config(exemplar, cfg: T21Config, properties_def: dict) -> None:
    """Write *cfg* properties back onto *exemplar* and mark it modified."""
    if cfg.name.strip():
        exemplar.AddTextProp(CreateAProp(properties_def[PROP_EXEMPLAR_NAME], [cfg.name.strip()]))
    elif not cfg.has_name_prop:
        _clear_prop(exemplar, PROP_EXEMPLAR_NAME, [""], properties_def)

    tile_vals = [int(t) & 0xFFFFFFFF for t in cfg.tile_ids] if cfg.tile_ids else [0]
    exemplar.AddTextProp(CreateAProp(properties_def[PROP_NETWORK_TILE_ID], tile_vals))

    pat_vals = list(normalize_pattern(cfg.pattern, default_all=False))
    exemplar.AddTextProp(CreateAProp(properties_def[PROP_PATTERN], pat_vals))

    if pattern_size_prop_needed(cfg, cfg.pattern_size):
        if PROP_PATTERN_SIZE in properties_def:
            exemplar.AddTextProp(CreateAProp(properties_def[PROP_PATTERN_SIZE], [int(cfg.pattern_size) & 0xFF]))
    else:
        _clear_prop(exemplar, PROP_PATTERN_SIZE, [DEFAULT_PATTERN_SIZE], properties_def)

    exemplar.AddTextProp(CreateAProp(properties_def[PROP_ROTATIONS], [int(cfg.rotations) & 0x0F]))
    exemplar.AddTextProp(CreateAProp(properties_def[PROP_FLIPS], [int(cfg.flips) & 0xFF]))

    for pid, vals in ((PROP_ZONES, cfg.zones), (PROP_WEALTH, cfg.wealths)):
        if vals:
            exemplar.AddTextProp(CreateAProp(properties_def[pid], [int(v) & 0xFF for v in vals]))
        else:
            _clear_prop(exemplar, pid, [], properties_def)

    if cfg.slope_kind == "network":
        exemplar.AddTextProp(CreateAProp(properties_def[PROP_NET_MIN_SLOPE], [float(cfg.min_slope)]))
        exemplar.AddTextProp(CreateAProp(properties_def[PROP_NET_MAX_SLOPE], [float(cfg.max_slope)]))
    else:
        _clear_prop(exemplar, PROP_NET_MIN_SLOPE, [0.0], properties_def)
        _clear_prop(exemplar, PROP_NET_MAX_SLOPE, [DEFAULT_MAX_SLOPE], properties_def)

    exemplar.modified = True


def parse_id(text: str) -> Optional[int]:
    """An ID typed as hex (0x...) or decimal, or None when it is not a number from 1 to 0xFFFFFFFF.
    A tile ID of 0 removes the T21 from the game, so 0 is never a valid ID."""
    try:
        value = int(text.strip(), 0)
    except ValueError:
        return None
    return value if 0 < value <= 0xFFFFFFFF else None


def parse_tile_id_text(text: str) -> Tuple[Tuple[int, ...], List[str]]:
    """Tile IDs typed as hex or decimal, separated by commas, semicolons or spaces.
    Returns (ids, tokens that parse_id refuses)."""
    ids: List[int] = []
    bad: List[str] = []
    for token in text.replace(";", ",").replace(",", " ").split():
        value = parse_id(token)
        if value is None:
            bad.append(token)
        elif value not in ids:
            ids.append(value)
    return tuple(ids), bad


def replace_tile_id(tile_ids: Sequence[int], old: int, new: int) -> Tuple[int, ...]:
    """*tile_ids* with *old* replaced by *new* in place; the other IDs stay."""
    out = [new if t == old else t for t in tile_ids] if old in tile_ids else [new, *tile_ids]
    return tuple(dict.fromkeys(out))


def format_tile_ids(tile_ids: Sequence[int]) -> str:
    """Format single or multi-value tile IDs cleanly."""
    if not tile_ids:
        return "0x00000000"
    first = "0x%08X" % (int(tile_ids[0]) & 0xFFFFFFFF)
    if len(tile_ids) > 1:
        return f"{first} (+{len(tile_ids) - 1})"
    return first


# ---------------------------------------------------------------------------
# T21Desc: the T21 rules that the list needs, without the exemplar
# ---------------------------------------------------------------------------


def _extract_prop_iids_and_count(exemplar) -> Tuple[Tuple[int, ...], int]:
    """Scan 0x88EDC900..0x88EDCDFF for prop/flora IIDs without retaining Prop objects."""
    iids: Set[int] = set()
    count = 0
    lcp_map = exemplar.GetPropRange(LOT_CONFIG_PROPERTY_FIRST, LOT_CONFIG_PROPERTY_LAST + 1)
    for vals in lcp_map.values():
        if not vals:
            continue
        if vals[0] in (1, 4):
            count += 1
            for iid in vals[12:]:
                iids.add(int(iid) & 0xFFFFFFFF)
    return tuple(sorted(iids)), count


STATUS_BASE_OVERRIDDEN = "base_overridden"
STATUS_BASE = "base"
STATUS_SHADOWED = "shadowed"
STATUS_OVERRIDE = "override"
STATUS_PLUGIN = "plugin"


class T21Desc(T21Config):
    """Lightweight descriptor for a Type 21 (Network Lot) exemplar.

    Holds the rules as a T21Config, and the metadata for browsing, filtering, conflict detection
    and sibling lookups, in __slots__. So the heavy SC4Exemplar Prop tree can be freed during
    startup and re-parsed lazily on open. *name* is the display name.
    Equality is identity, as for T21Config.
    """

    __slots__ = (
        "entry",
        "virtual_dat",
        "prop_iids",
        "prop_count",
        "is_base_game",
        "is_shadowed",
        "is_override",
        "cats",
        "_exemplar_ref",
    )

    def __init__(
        self,
        entry: SC4Entry,
        virtual_dat=None,
        *,
        maxis_folder: Optional[str] = None,
        is_shadowed: bool = False,
        release_exemplar: bool = False,
    ):
        T21Config.__init__(self, name=t21_display_name(None, entry), has_name_prop=False)
        self.entry = entry
        self.virtual_dat = virtual_dat or getattr(entry, "virtual_dat", None)
        if maxis_folder is None:
            maxis_folder = getattr(self.virtual_dat, "maxis_folder", None)
        self.is_base_game = is_base_game_entry(entry, maxis_folder)
        self.is_shadowed = bool(is_shadowed)
        self.is_override = False
        self.cats = []
        self._exemplar_ref = None
        self.prop_iids = ()
        self.prop_count = 0

        ex = getattr(entry, "exemplar", None)
        if ex is not None:
            self.refresh_from_exemplar(ex)
            if release_exemplar and not getattr(ex, "modified", False):
                ex.free()
                try:
                    del entry.exemplar
                except AttributeError:
                    pass
            else:
                self._exemplar_ref = ex

    @property
    def tgi(self) -> Tuple[int, int, int]:
        return tuple(self.entry.tgi)

    @property
    def fileName(self) -> str:
        return getattr(self.entry, "fileName", "") or ""

    @property
    def exemplar(self) -> SC4Exemplar:
        """Lazily re-parse and return the full SC4Exemplar when needed."""
        existing = getattr(self.entry, "exemplar", None)
        if existing is not None:
            self._exemplar_ref = existing
            return existing
        if self._exemplar_ref is not None and getattr(self._exemplar_ref, "entry", None) is not None:
            self.entry.exemplar = self._exemplar_ref
            return self._exemplar_ref
        self.entry.read_file(None, True, True)
        ex = SC4Exemplar(self.entry, self.virtual_dat)
        self.entry.exemplar = ex
        self.entry.rawContent = None
        self.entry.content = None
        self._exemplar_ref = ex
        return ex

    @exemplar.setter
    def exemplar(self, value) -> None:
        self._exemplar_ref = value
        if value is not None:
            self.entry.exemplar = value

    def refresh_from_exemplar(self, exemplar: SC4Exemplar) -> None:
        """Synchronize compact summary fields from a live SC4Exemplar."""
        cfg = parse_t21_config(exemplar)
        for f in fields(T21Config):
            setattr(self, f.name, getattr(cfg, f.name))
        if not cfg.name.strip():
            self.name = t21_display_name(exemplar, self.entry)
        self.prop_iids, self.prop_count = _extract_prop_iids_and_count(exemplar)

        if self.virtual_dat is not None and not self.is_shadowed:
            providers = self.virtual_dat.providerFiles(self.entry.tgi)
            self.is_override = len(providers) > 1

    def to_config(self) -> T21Config:
        """A plain copy of the rules, with the name of the exemplar rather than the display name."""
        cfg = T21Config(**{f.name: getattr(self, f.name) for f in fields(T21Config)})
        if not self.has_name_prop:
            cfg.name = ""
        return cfg

    @property
    def status(self) -> str:
        """STATUS_* code: where the T21 comes from, and if another file replaces it."""
        if self.is_base_game and self.is_shadowed:
            return STATUS_BASE_OVERRIDDEN
        if self.is_base_game:
            return STATUS_BASE
        if self.is_shadowed:
            return STATUS_SHADOWED
        if self.is_override:
            return STATUS_OVERRIDE
        return STATUS_PLUGIN


# Game's network-cell zone/wealth reduction (GetZoneTypeForNetwork / GetWealthForNetwork).
NETWORK_ZONE_PRIORITY = (18, 4, 7, 6, 5, 4, 3, 8, 2, 1, 16, 16, 16, 16, 17, 16)


def network_zone(own: int, edges: Sequence[int], diagonals: Sequence[int] = ()) -> int:
    """Zone a network cell matches T21s with. *edges* in W, N, E, S order; diagonals only
    count when the edges give none, agriculture or landfill."""
    if own:
        return own
    best = 0
    for group in (edges, diagonals):
        if group is diagonals and best not in (0, 7, 14):
            break
        for zone in group:
            if NETWORK_ZONE_PRIORITY[zone] < NETWORK_ZONE_PRIORITY[best]:
                best = zone
    return best


def network_wealth(edge_lots: Sequence[int], diagonal_lots: Sequence[int] = ()) -> int:
    """Most common wealth among the neighbouring lots, 0 for a lot without wealth; diagonals only
    when no edge neighbour has a lot. A wealth must reach the count of the lots without wealth,
    and ties go higher."""
    counts = [0, 0, 0, 0]
    for w in edge_lots or diagonal_lots:
        counts[w if 0 < w <= 3 else 0] += 1
    best = 0
    for w in (1, 2, 3):
        if counts[w] and counts[w] >= counts[best]:
            best = w
    return best


def cell_candidates(virtual_dat, piece_id: int, x: int, z: int, zone: int, wealth: int,
                    rotation: int, flipped: bool, slope: float = 0.0) -> List["T21Desc"]:
    """Active T21s the game could place on this cell; it picks one uniformly at random."""
    return [d for d in virtual_dat.FindT21sByTileId(piece_id)
            if not d.is_shadowed and d.applies_at(x, z, zone, wealth, rotation, flipped, slope)]


# ---------------------------------------------------------------------------
# Overlap: which T21 the game picks on a tile, and which T21s never appear
# ---------------------------------------------------------------------------


@dataclass
class TileConflictReport:
    """Per network tile ID: odds of each T21 and the ones that are broken.
    Overlap is not a problem: the game picks one of the matching T21s at random."""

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


# Codes of t21_problems. SC4T21Labels.problem_text gives the text.
PROBLEM_TILE_ZERO = "tile_zero"
PROBLEM_SIZE_ZERO = "size_zero"
PROBLEM_SIZE_LARGE = "size_large"
PROBLEM_SHADOWED = "shadowed"
PROBLEM_NO_ZONES = "no_zones"
PROBLEM_NO_WEALTHS = "no_wealths"
PROBLEM_NO_ROTATIONS = "no_rotations"
PROBLEM_EMPTY_PATTERN = "empty_pattern"
PROBLEM_EMPTY_SLOPE = "empty_slope"


def t21_problems(d) -> List[str]:
    """Why a T21 never appears in game, or crashes it, as PROBLEM_* codes. Empty when it is fine."""
    if not any(d.tile_ids) and not d.zones and not d.wealths:
        return []  # a Remove entry: the game does not load a T21 without a tile ID
    out = []
    if 0 in d.tile_ids:
        out.append(PROBLEM_TILE_ZERO)
    if d.pattern_size == 0:
        out.append(PROBLEM_SIZE_ZERO)
    elif d.pattern_size > MAX_PATTERN_SIZE:
        out.append(PROBLEM_SIZE_LARGE)
    if getattr(d, "is_shadowed", False):
        out.append(PROBLEM_SHADOWED)
    if not d.zones:
        out.append(PROBLEM_NO_ZONES)
    if not d.wealths:
        out.append(PROBLEM_NO_WEALTHS)
    if not allowed_rotations(d.rotations):
        out.append(PROBLEM_NO_ROTATIONS)
    n = normalize_pattern_size(d.pattern_size)
    if not any(pattern_cell_active(d.pattern, n, x, z) for x in range(n) for z in range(n)):
        out.append(PROBLEM_EMPTY_PATTERN)
    if d.min_slope > d.max_slope:
        out.append(PROBLEM_EMPTY_SLOPE)
    return out


def pick_odds(descs: Sequence) -> List[int]:
    """Per T21, the largest n such that it shares some cell and scenario with n - 1 others,
    i.e. where the game picks it 1 of n. 0 for broken T21s."""
    ok = [not t21_problems(d) for d in descs]
    live = [d for d, good in zip(descs, ok) if good]
    if not live:
        return [0] * len(descs)
    period = math.lcm(*(d.pattern_size for d in live))

    def masks(keys, test):
        return {sum(1 << i for i, d in enumerate(live) if test(d, k)) for k in keys} - {0}

    dims = (
        masks(range(16), lambda d, z: z in d.zones),
        masks(range(4), lambda d, w: w in d.wealths),
        masks(range(4), lambda d, r: r in allowed_rotations(d.rotations)),
        masks((0, 1), lambda d, f: f in flips_to_states(d.flips)),
        masks([(x, z) for x in range(period) for z in range(period)],
              lambda d, c: pattern_cell_active(d.pattern, d.pattern_size, *c)),
        masks({d.min_slope for d in live}, lambda d, s: d.min_slope <= s <= d.max_slope),
    )
    groups = {(1 << len(live)) - 1}
    for dim in dims:
        groups = {g & m for g in groups for m in dim} - {0}
    odds = [0] * len(live)
    for g in groups:
        n = bin(g).count("1")
        for i in range(len(live)):
            if (g >> i) & 1 and n > odds[i]:
                odds[i] = n
    it = iter(odds)
    return [next(it) if good else 0 for good in ok]


def analyze_tile_conflicts(
    t21_list: Sequence[T21Desc], tile_id: int = 0, shadowed_list: Sequence[T21Desc] = ()
) -> TileConflictReport:
    """Odds and problems of all T21s for *tile_id*."""
    active = [d for d in t21_list if not d.is_shadowed]
    shadowed = list(shadowed_list) + [d for d in t21_list if d.is_shadowed]
    report = TileConflictReport(tile_id=int(tile_id), active=active, shadowed=shadowed,
                                odds=dict(zip(active, pick_odds(active))))
    for d in active + shadowed:
        found = t21_problems(d)
        if found:
            report.problems[d] = found
    return report


def pattern_claims(t21_list: Sequence[T21Desc]) -> List[List[List[T21Desc]]]:
    """[z][x] lists of the T21s whose pattern includes each world cell, over one full period: the LCM
    of the pattern sizes, so 3x3 and 4x4 patterns show a 12x12 grid. As pick_odds, without T21s with errors."""
    live = [d for d in t21_list if not t21_problems(d)]
    n = math.lcm(*(d.pattern_size for d in live)) if live else 1
    return [[[d for d in live if pattern_cell_active(d.pattern, d.pattern_size, x, z)] for x in range(n)]
            for z in range(n)]


# ---------------------------------------------------------------------------
# Safe Cloning, Override, Complementary, Cancellation & Bulk-Swap Builders
# ---------------------------------------------------------------------------


def allocate_unique_t21_iid(virtual_dat, gid: int = T21_GROUP_ID) -> int:
    """Allocate a fresh Instance ID unused in *virtual_dat* for (0x6534284A, gid, iid).
    Raises NoFreeIIDError when no free ID is found."""
    return allocate_free_iid(virtual_dat, ((EXEMPLAR_TYPE_ID, int(gid)),))


def _ensure_exemplar(src_entry: SC4Entry, virtual_dat) -> SC4Exemplar:
    ex = getattr(src_entry, "exemplar", None)
    if ex is not None:
        return ex
    src_entry.read_file(None, True, True)
    ex = SC4Exemplar(src_entry, virtual_dat)
    src_entry.rawContent = None
    src_entry.content = None
    return ex


def _flatten_cohort_props(ex: SC4Exemplar, *, skip_lot_objects: bool = False) -> None:
    """Copy inherited properties from the parent cohort chain onto *ex* and unlink."""
    if ex.parentCohort == (0, 0, 0) and getattr(ex, "link", None) is None:
        return
    existing_ids = {p.id for p in ex.props}
    visited = set()
    link_entry = getattr(ex, "link", None)
    while link_entry is not None and id(link_entry) not in visited:
        visited.add(id(link_entry))
        parent_ex = getattr(link_entry, "exemplar", None)
        if parent_ex is None:
            break
        for p in parent_ex.props:
            if p.id == 0 or p.id in existing_ids:
                continue
            if skip_lot_objects and LOT_CONFIG_PROPERTY_FIRST <= p.id <= LOT_CONFIG_PROPERTY_LAST:
                continue
            ex.AddTextProp(p.TextRep())
            existing_ids.add(p.id)
        link_entry = getattr(parent_ex, "link", None)
    ex.parentCohort = (0, 0, 0)
    ex.link = None


def _clone_exemplar_into_entry(
    src_exemplar: SC4Exemplar,
    tgi: Tuple[int, int, int],
    out_path: str,
    virtual_dat,
    *,
    flatten_cohort: bool = False,
    skip_cohort_lot_objects: bool = False,
) -> Tuple[SC4Entry, SC4Exemplar]:
    """Deep-copy *src_exemplar* into a new SC4Entry targeting *out_path*."""
    entry, ex = _exemplar_entry(src_exemplar.BinaryRep(), tgi, out_path, virtual_dat)
    if flatten_cohort:
        _flatten_cohort_props(ex, skip_lot_objects=skip_cohort_lot_objects)
    return entry, ex


def _exemplar_entry(raw: bytes, tgi: Tuple[int, int, int], out_path: str, virtual_dat) -> Tuple[SC4Entry, SC4Exemplar]:
    header = struct.pack("IIIII", tgi[0], tgi[1], tgi[2], 0, len(raw))
    entry = SC4Entry(header, 0, out_path)
    entry.content = raw
    entry.rawContent = raw
    entry.virtual_dat = virtual_dat
    entry.bStandard = False
    ex = SC4Exemplar(entry, virtual_dat)
    entry.exemplar = ex
    return entry, ex


def new_t21_config(tile_ids: Sequence[int], name: str) -> T21Config:
    """Rules of a new T21, as Maxis sets them: every cell, rotation, flip, zone and wealth, slope 0 to 64."""
    return T21Config(name=name, tile_ids=tuple(tile_ids), has_pattern_size_prop=True, zones=ALL_ZONES,
                     wealths=ALL_WEALTHS, slope_kind="network")


def build_new_t21(
    tile_ids: Sequence[int],
    virtual_dat,
    out_path: str,
    *,
    name: str,
    new_iid: Optional[int] = None,
    gid: int = T21_GROUP_ID,
    append_existing: bool = False,
    maxis_folder: Optional[str] = None,
) -> Tuple[SC4Entry, SC4Exemplar]:
    """A T21 without lot objects for *tile_ids*, with the property set of a Maxis T21."""
    out_iid = int(new_iid) if new_iid is not None else allocate_unique_t21_iid(virtual_dat, gid)
    tgi = (EXEMPLAR_TYPE_ID, int(gid), out_iid)
    entry, ex = _exemplar_entry(b"EQZB1###" + struct.pack("IIII", 0, 0, 0, 0), tgi, out_path, virtual_dat)
    props_def = virtual_dat.properties
    ex.AddTextProp(CreateAProp(props_def[PROP_EXEMPLAR_TYPE], [EXEMPLAR_TYPE_T21]))
    ex.AddTextProp(CreateAProp(props_def[PROP_LOT_CONFIG_VERSION], [2]))
    _sync_exemplar_id_prop(ex, out_iid, virtual_dat)
    apply_t21_config(ex, new_t21_config(tile_ids, name), props_def)
    ex.Maj()
    write_t21_entries_to_dat(
        out_path, [entry], virtual_dat, append_existing=append_existing, maxis_folder=maxis_folder
    )
    return entry, ex


def _sync_exemplar_id_prop(exemplar: SC4Exemplar, iid: int, virtual_dat) -> None:
    props_def = getattr(virtual_dat, "properties", None)
    if props_def and PROP_EXEMPLAR_ID in props_def:
        exemplar.AddTextProp(CreateAProp(props_def[PROP_EXEMPLAR_ID], [int(iid) & 0xFFFFFFFF]))


def write_t21_entries_to_dat(
    out_path: str,
    new_entries: Sequence[SC4Entry],
    virtual_dat=None,
    *,
    append_existing: bool = False,
    compress: bool = True,
    maxis_folder: Optional[str] = None,
) -> str:
    """Atomically write *new_entries* to *out_path*, preserving sibling entries if appending."""
    if maxis_folder is None:
        maxis_folder = getattr(virtual_dat, "maxis_folder", None)
    if is_protected_archive(out_path, maxis_folder):
        raise PermissionError(f"Refusing to write to protected base-game archive: {out_path}")

    entries_by_tgi = {}
    ordered_entries: List[SC4Entry] = []

    if append_existing and os.path.exists(out_path):
        with open(out_path, "rb") as handle:
            if handle.read(4) != b"DBPF":
                raise ValueError(f"{out_path} is not a DBPF file. Select a .dat file or a new file name.")
        # Read existing entries directly from disk so shadowed sibling entries
        # and entries outside virtual_dat (or with differing path casing) are
        # never dropped when rewriting the target .dat.
        disk_dat = DatFile(out_path, None, True)
        for existing in disk_dat.entries:
            existing.read_file(None, True, False)
            key = tuple(existing.tgi)
            if key in entries_by_tgi:
                idx = ordered_entries.index(entries_by_tgi[key])
                ordered_entries[idx] = existing
            else:
                ordered_entries.append(existing)
            entries_by_tgi[key] = existing

    for entry in new_entries:
        if getattr(entry, "exemplar", None) is not None:
            entry.exemplar.Maj()
        entry.fileName = out_path
        key = tuple(entry.tgi)
        if key in entries_by_tgi:
            idx = ordered_entries.index(entries_by_tgi[key])
            ordered_entries[idx] = entry
        else:
            ordered_entries.append(entry)
        entries_by_tgi[key] = entry

    loaded = virtual_dat.LoadedEntriesOfFile(out_path) if hasattr(virtual_dat, "LoadedEntriesOfFile") else ()
    os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
    write_entries_atomic(out_path, ordered_entries, compress)
    _move_loaded_entries(loaded, ordered_entries)
    return out_path


def _move_loaded_entries(loaded: Sequence[SC4Entry], written: Sequence[SC4Entry]) -> None:
    """Point the loaded entries of a rewritten file at the new place of their TGI.
    The writer used its own copies, so the loaded entries still had the old offsets.
    An entry with an unsaved edit keeps its content."""
    by_tgi = {tuple(e.tgi): e for e in written}
    for entry in loaded:
        new = by_tgi.get(tuple(entry.tgi))
        if new is None or new is entry or (getattr(entry, "dirty", False) and entry.rawContent is not None):
            continue
        entry.fileLocation = entry.initialFileLocation = new.initialFileLocation
        entry.filesize = new.filesize
        entry.buffer = new.buffer
        entry.rawContent = None
        entry.content = None


def build_override_t21(
    src_entry: SC4Entry,
    virtual_dat,
    out_path: str,
    *,
    append_existing: bool = False,
    flatten_cohort: bool = False,
    maxis_folder: Optional[str] = None,
) -> Tuple[SC4Entry, SC4Exemplar]:
    """Clone *src_entry* with identical TGI & 0x00000021 into a plugin override .dat."""
    if os.path.abspath(out_path).lower() == os.path.abspath(getattr(src_entry, "fileName", "")).lower():
        raise ValueError("Override output path must differ from source file path.")
    src_ex = _ensure_exemplar(src_entry, virtual_dat)
    tgi = tuple(src_entry.tgi)
    entry, ex = _clone_exemplar_into_entry(src_ex, tgi, out_path, virtual_dat, flatten_cohort=flatten_cohort)
    _sync_exemplar_id_prop(ex, tgi[2], virtual_dat)
    ex.Maj()
    write_t21_entries_to_dat(
        out_path, [entry], virtual_dat, append_existing=append_existing, maxis_folder=maxis_folder
    )
    return entry, ex


def build_variant_t21(
    src_entry: SC4Entry,
    virtual_dat,
    out_path: str,
    *,
    new_iid: Optional[int] = None,
    gid: Optional[int] = None,
    append_existing: bool = False,
    flatten_cohort: bool = False,
    name_suffix: str = " (Variant)",
    maxis_folder: Optional[str] = None,
) -> Tuple[SC4Entry, SC4Exemplar]:
    """Clone *src_entry* with a new unique IID and synchronized 0x00000021."""
    src_ex = _ensure_exemplar(src_entry, virtual_dat)
    out_gid = int(gid) if gid is not None else int(src_entry.tgi[1])
    out_iid = int(new_iid) if new_iid is not None else allocate_unique_t21_iid(virtual_dat, out_gid)
    tgi = (EXEMPLAR_TYPE_ID, out_gid, out_iid)
    entry, ex = _clone_exemplar_into_entry(src_ex, tgi, out_path, virtual_dat, flatten_cohort=flatten_cohort)
    _sync_exemplar_id_prop(ex, out_iid, virtual_dat)
    props_def = getattr(virtual_dat, "properties", None)
    if name_suffix and props_def and PROP_EXEMPLAR_NAME in props_def:
        base_name = t21_display_name(ex, entry)
        ex.AddTextProp(CreateAProp(props_def[PROP_EXEMPLAR_NAME], [base_name + name_suffix]))
    ex.Maj()
    write_t21_entries_to_dat(
        out_path, [entry], virtual_dat, append_existing=append_existing, maxis_folder=maxis_folder
    )
    return entry, ex


def build_complementary_t21(
    src_entry: SC4Entry,
    virtual_dat,
    out_path: str,
    *,
    new_iid: Optional[int] = None,
    gid: Optional[int] = None,
    append_existing: bool = False,
    maxis_folder: Optional[str] = None,
) -> Tuple[SC4Entry, SC4Exemplar]:
    """Clone *src_entry* as a new variant with inverted 0x49D55951 across 0xCA81B8D4."""
    src_ex = _ensure_exemplar(src_entry, virtual_dat)
    cfg = parse_t21_config(src_ex)
    if not valid_pattern_size(cfg.pattern_size):
        raise ValueError(f"Pattern size {cfg.pattern_size} is not valid. Set a size from 1 to 4.")
    inv_pat = complement_pattern(cfg)
    if inv_pat is None:
        raise ValueError("The pattern of this T21 uses every cell, so no cells are left for a second T21.")

    out_gid = int(gid) if gid is not None else int(src_entry.tgi[1])
    out_iid = int(new_iid) if new_iid is not None else allocate_unique_t21_iid(virtual_dat, out_gid)
    tgi = (EXEMPLAR_TYPE_ID, out_gid, out_iid)
    entry, ex = _clone_exemplar_into_entry(src_ex, tgi, out_path, virtual_dat)
    _sync_exemplar_id_prop(ex, out_iid, virtual_dat)

    props_def = getattr(virtual_dat, "properties", None) or {}
    if PROP_PATTERN in props_def:
        ex.AddTextProp(CreateAProp(props_def[PROP_PATTERN], list(inv_pat)))
    if cfg.has_pattern_size_prop and PROP_PATTERN_SIZE in props_def:
        ex.AddTextProp(CreateAProp(props_def[PROP_PATTERN_SIZE], [cfg.pattern_size]))
    if PROP_EXEMPLAR_NAME in props_def:
        base_name = t21_display_name(ex, entry)
        ex.AddTextProp(CreateAProp(props_def[PROP_EXEMPLAR_NAME], [base_name + " (Complement)"]))

    ex.Maj()
    write_t21_entries_to_dat(
        out_path, [entry], virtual_dat, append_existing=append_existing, maxis_folder=maxis_folder
    )
    return entry, ex


def build_cancellation_t21(
    src_entry: SC4Entry,
    virtual_dat,
    out_path: str,
    *,
    append_existing: bool = False,
    name_prefix: str = "[Removed] ",
    maxis_folder: Optional[str] = None,
) -> Tuple[SC4Entry, SC4Exemplar]:
    """Override *src_entry* with only Exemplar Type, Name and Exemplar ID, as Jondor's Cancellation Entry.
    Without a network tile ID the game does not load the T21, so it leaves the random pick."""
    if os.path.abspath(out_path).lower() == os.path.abspath(getattr(src_entry, "fileName", "")).lower():
        raise ValueError("Cancellation output path must differ from source file path.")
    src_ex = _ensure_exemplar(src_entry, virtual_dat)
    tgi = tuple(src_entry.tgi)
    # Flatten non-LotObject cohort properties and unlink parentCohort so
    # ReindexLotConfig() and the game never inherit LotObjects from a cohort.
    entry, ex = _clone_exemplar_into_entry(
        src_ex, tgi, out_path, virtual_dat, flatten_cohort=True, skip_cohort_lot_objects=True
    )
    _sync_exemplar_id_prop(ex, tgi[2], virtual_dat)

    keep = (PROP_EXEMPLAR_TYPE, PROP_EXEMPLAR_NAME, PROP_EXEMPLAR_ID)
    for pid in [p.id for p in ex.props if p.id not in keep]:
        ex.RemoveProp(pid)

    props_def = getattr(virtual_dat, "properties", None) or {}
    if name_prefix and PROP_EXEMPLAR_NAME in props_def:
        base_name = t21_display_name(ex, entry)
        if not base_name.startswith(name_prefix):
            ex.AddTextProp(CreateAProp(props_def[PROP_EXEMPLAR_NAME], [name_prefix + base_name]))

    ex.ReindexLotConfig(False)
    ex.Maj()
    write_t21_entries_to_dat(
        out_path, [entry], virtual_dat, append_existing=append_existing, maxis_folder=maxis_folder
    )
    return entry, ex


# Copy T21 modes.
COPY_OVERRIDE = "override"
COPY_VARIANT = "variant"
COPY_REMOVE = "remove"
COPY_COMPLEMENT = "complement"
COPY_NEW = "new"  # not a copy: a T21 without lot objects for one tile
NEW_ID_MODES = (COPY_VARIANT, COPY_COMPLEMENT, COPY_NEW)
SAME_ID_MODES = (COPY_OVERRIDE, COPY_REMOVE)


def build_t21_copy(
    mode: str, src_entry: SC4Entry, virtual_dat, out_path: str, *, new_iid: Optional[int] = None, **kwargs
) -> Tuple[SC4Entry, SC4Exemplar]:
    """Write the copy of *src_entry* that *mode* asks for. *kwargs* go to the builder.
    Raises ValueError for a mode that is not a copy."""
    builders = {
        COPY_OVERRIDE: build_override_t21,
        COPY_REMOVE: build_cancellation_t21,
        COPY_VARIANT: build_variant_t21,
        COPY_COMPLEMENT: build_complementary_t21,
    }
    if mode not in builders:
        raise ValueError(f"Unknown Copy T21 mode: {mode!r}")
    if mode in NEW_ID_MODES:
        kwargs["new_iid"] = new_iid
    return builders[mode](src_entry, virtual_dat, out_path, **kwargs)
