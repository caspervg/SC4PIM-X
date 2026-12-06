"""Type 21 (T21) Network Lot data model, pattern/conflict engine, and builders.

Pure Python + DBPF structs (zero wx/OpenGL dependency) so all engine math,
conflict detection, and exemplar cloning/swapping can be unit-tested headlessly.
"""

from __future__ import annotations

import logging
import math
import os
import random
import struct
import tempfile
import time
from dataclasses import dataclass, field
from typing import Dict, Iterable, List, Optional, Sequence, Set, Tuple

from .SC4DataFunctions import (
    LOT_CONFIG_PROPERTY_FIRST,
    LOT_CONFIG_PROPERTY_LAST,
    ToCoord,
    ToUnsigned,
)
from .SC4DatTools import (
    T21_EXEMPLAR_KIND,
    CreateAProp,
    DatFile,
    SC4Entry,
    SC4Exemplar,
    WriteADat,
)

logger = logging.getLogger(__name__)

# TGI & Category constants
EXEMPLAR_TYPE_ID = 0x6534284A  # 1697917002
EXEMPLAR_TYPE_T21 = T21_EXEMPLAR_KIND  # 0x21 (33)
T21_GROUP_ID = 0x89AC5643
T21_CATEGORY_ID = 0x7A21C001

# T21 Property IDs
PROP_EXEMPLAR_TYPE = 0x00000010
PROP_EXEMPLAR_NAME = 0x00000020
PROP_EXEMPLAR_ID = 0x00000021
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
PROP_RKT0 = 0x27812820
PROP_RKT4 = 0x27812824
PROP_RKT4XM = 0x27812825

# RE-verified kPropertyID_FlipsAllowed (0xCC3E4755) values:
#   0 = Any tile (both flipped & unflipped)
#   1 = Flipped tiles only
#   2 = Unflipped tiles only
FLIP_ANY = 0
FLIP_FLIPPED_ONLY = 1
FLIP_UNFLIPPED_ONLY = 2

PROTECTED_BASE_ARCHIVES = frozenset({
    "simcity_1.dat",
    "simcity_2.dat",
    "simcity_3.dat",
    "simcity_4.dat",
    "simcity_5.dat",
    "ep1.dat",
    "sound.dat",
    "sounds.dat",
    "intro.dat",
    "loteditor.dat",
    "simcitylocale.dat",
})

# Zone labels (matching new_properties.xml 0x88EDC793 options)
ZONE_NAMES = {
    0x00: "None",
    0x01: "R-Low",
    0x02: "R-Med",
    0x03: "R-High",
    0x04: "C-Low",
    0x05: "C-Med",
    0x06: "C-High",
    0x07: "Ag",
    0x08: "I-Med",
    0x09: "I-High",
    0x0A: "Military",
    0x0B: "Airport",
    0x0C: "Seaport",
    0x0D: "Spaceport",
    0x0E: "Landfill",
    0x0F: "Plopped",
}

WEALTH_NAMES = {
    0x00: "None",
    0x01: "$",
    0x02: "$$",
    0x03: "$$$",
}

PAIR_COMPETES = "COMPETES"
PAIR_OVERRIDDEN = "OVERRIDDEN"
PAIR_DISJOINT = "DISJOINT"


def is_protected_archive(file_path: Optional[str], maxis_folder: Optional[str] = None) -> bool:
    """True if *file_path* is a read-only Maxis base-game archive."""
    if not file_path:
        return False
    base = os.path.basename(file_path).lower()
    if base in PROTECTED_BASE_ARCHIVES:
        return True
    if maxis_folder:
        try:
            abs_file = os.path.abspath(file_path)
            abs_maxis = os.path.abspath(maxis_folder)
            if os.path.commonpath([abs_file, abs_maxis]).lower() == abs_maxis.lower():
                return True
        except ValueError:
            # Different drives on Windows
            pass
    return False


# ---------------------------------------------------------------------------
# Coordinate & Flip Transform Helpers (Involution)
# ---------------------------------------------------------------------------


def t21_view_rotation(user_view_rot: int, tile_rot: int, flipped: bool = False) -> int:
    """Effective LotEditorWin view rotation aligning FSH North, SC4Path, and RKT1.
    The editor shows a flipped tile mirrored, which turns the other way round."""
    return (int(user_view_rot) + 2 + (int(tile_rot) if flipped else -int(tile_rot))) % 4


def flip_prop_coords(lx: float, lz: float, orient: int) -> Tuple[float, float, int]:
    """Self-inverse (involution) transform for a prop on a flipped network tile."""
    return (16.0 - float(lx), float(lz), (-int(orient)) & 3)


def flip_lot_object_values(values: Sequence[int]) -> List[int]:
    """Return a copy of a LotConfigPropertyLotObject row mirrored for a flipped tile.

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
            return (0x0F, 0x0F, 0x0F, 0x0F)
        return (0x00, 0x00, 0x00, 0x00)
    vals = [int(b) & 0xFF for b in raw_pattern[:4]]
    while len(vals) < 4:
        vals.append(0)
    return (vals[0], vals[1], vals[2], vals[3])


def normalize_pattern_size(raw_size: Optional[Sequence[int] | int]) -> int:
    """Normalize 0xCA81B8D4 grid dimension N into [1..4] (default 4)."""
    if raw_size is None:
        return 4
    if isinstance(raw_size, (list, tuple)):
        if not raw_size:
            return 4
        val = int(raw_size[0])
    else:
        val = int(raw_size)
    if val < 1:
        return 4
    if val > 4:
        return 4
    return val


def pattern_cell_active(pattern: Sequence[int], grid_size: int, gx: int, gz: int) -> bool:
    """True when world grid cell (gx, gz) is enabled by *pattern* (mod *grid_size*).

    Isolated here as the single source of truth for 0x49D55951 row/bit indexing.
    """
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


def pattern_intersection_cells(
    pat_a: Sequence[int], size_a: int, pat_b: Sequence[int], size_b: int
) -> List[Tuple[int, int]]:
    """Return colliding (gx, gz) cells over lcm(size_a, size_b) x lcm(size_a, size_b)."""
    na = normalize_pattern_size(size_a)
    nb = normalize_pattern_size(size_b)
    period = math.lcm(na, nb)
    hits: List[Tuple[int, int]] = []
    for gz in range(period):
        for gx in range(period):
            if pattern_cell_active(pat_a, na, gx, gz) and pattern_cell_active(pat_b, nb, gx, gz):
                hits.append((gx, gz))
    return hits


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


@dataclass
class T21Config:
    """Structured representation of a T21 exemplar's applicability properties."""

    name: str = ""
    has_name_prop: bool = True
    tile_ids: Tuple[int, ...] = (0,)
    pattern: Tuple[int, int, int, int] = (0x0F, 0x0F, 0x0F, 0x0F)
    has_pattern_prop: bool = True
    pattern_size: int = 4
    has_pattern_size_prop: bool = False
    rotations: int = 0x0F
    flips: int = FLIP_ANY
    zones: Tuple[int, ...] = ()
    wealths: Tuple[int, ...] = ()
    min_slope: float = 0.0
    max_slope: float = 64.0
    slope_kind: str = "none"  # "network" (0xAA120972/3 present) | "none" (game default 0..64)

    @property
    def primary_tile_id(self) -> int:
        return self.tile_ids[0] if self.tile_ids else 0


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
    pattern = tuple(int(b) & 0xFF for b in raw_pat) if raw_pat is not None and len(raw_pat) == 4 else (0x0F,) * 4

    raw_size = exemplar.GetProp(PROP_PATTERN_SIZE)
    has_size = raw_size is not None and len(raw_size) > 0
    # Kept as 0 so it can be flagged: the game divides by it.
    pattern_size = 0 if has_size and int(raw_size[0]) == 0 else normalize_pattern_size(raw_size)

    raw_rot = exemplar.GetProp(PROP_ROTATIONS)
    rotations = (int(raw_rot[0]) & 0x0F) if (raw_rot is not None and len(raw_rot) > 0) else 0x0F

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
    max_slope = float(net_max[0]) if net_max else 64.0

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


def apply_t21_config(exemplar, cfg: T21Config, properties_def: dict) -> None:
    """Write *cfg* properties back onto *exemplar* and mark it modified."""
    if cfg.name.strip():
        exemplar.AddTextProp(CreateAProp(properties_def[PROP_EXEMPLAR_NAME], [cfg.name.strip()]))
    elif not cfg.has_name_prop:
        exemplar.RemoveProp(PROP_EXEMPLAR_NAME)

    tile_vals = [int(t) & 0xFFFFFFFF for t in cfg.tile_ids] if cfg.tile_ids else [0]
    exemplar.AddTextProp(CreateAProp(properties_def[PROP_NETWORK_TILE_ID], tile_vals))

    pat_vals = list(normalize_pattern(cfg.pattern, default_all=False))
    exemplar.AddTextProp(CreateAProp(properties_def[PROP_PATTERN], pat_vals))

    if cfg.has_pattern_size_prop or cfg.pattern_size != 4:
        if PROP_PATTERN_SIZE in properties_def:
            exemplar.AddTextProp(
                CreateAProp(properties_def[PROP_PATTERN_SIZE], [normalize_pattern_size(cfg.pattern_size)])
            )
    else:
        exemplar.RemoveProp(PROP_PATTERN_SIZE)

    exemplar.AddTextProp(CreateAProp(properties_def[PROP_ROTATIONS], [int(cfg.rotations) & 0x0F]))
    exemplar.AddTextProp(CreateAProp(properties_def[PROP_FLIPS], [int(cfg.flips) & 0xFF]))

    for pid, vals in ((PROP_ZONES, cfg.zones), (PROP_WEALTH, cfg.wealths)):
        if vals:
            exemplar.AddTextProp(CreateAProp(properties_def[pid], [int(v) & 0xFF for v in vals]))
        else:
            exemplar.RemoveProp(pid)

    if cfg.slope_kind == "network":
        exemplar.AddTextProp(CreateAProp(properties_def[PROP_NET_MIN_SLOPE], [float(cfg.min_slope)]))
        exemplar.AddTextProp(CreateAProp(properties_def[PROP_NET_MAX_SLOPE], [float(cfg.max_slope)]))
    else:
        exemplar.RemoveProp(PROP_NET_MIN_SLOPE)
        exemplar.RemoveProp(PROP_NET_MAX_SLOPE)

    exemplar.modified = True


def format_t21_summary(cfg: T21Config) -> str:
    """Compact rule summary for list columns, e.g. 'R:0123 F:Any $-$$$ 4x4'."""
    rot_chars = "".join(str(r) for r in range(4) if (cfg.rotations >> r) & 1) or "-"
    flip_str = {FLIP_ANY: "Any", FLIP_FLIPPED_ONLY: "Flip", FLIP_UNFLIPPED_ONLY: "Unflip"}.get(
        cfg.flips, str(cfg.flips)
    )
    w_set = sorted(set(cfg.wealths))
    if w_set == [0]:
        w_str = "W:0"
    else:
        w_str = ",".join(WEALTH_NAMES.get(w, str(w)) for w in w_set)
    return f"R:{rot_chars} F:{flip_str} {w_str} {cfg.pattern_size}x{cfg.pattern_size}"


def parse_tile_id_text(text: str) -> Tuple[Tuple[int, ...], List[str]]:
    """Tile IDs typed as hex or decimal, separated by commas, semicolons or spaces.
    Returns (ids, tokens that are not a 32-bit number)."""
    ids: List[int] = []
    bad: List[str] = []
    for token in text.replace(";", ",").replace(",", " ").split():
        try:
            value = int(token, 0)
        except ValueError:
            bad.append(token)
            continue
        if not 0 <= value <= 0xFFFFFFFF:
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
# Compact T21Desc (Memory-Safe Descriptor for 10k+ T21s)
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


class T21Desc:
    """Lightweight descriptor for a Type 21 (Network Lot) exemplar.

    Extracts all metadata needed for browsing, filtering, conflict detection,
    and sibling lookups into compact __slots__ so the heavy SC4Exemplar Prop
    tree can be freed immediately during startup and re-parsed lazily on open.
    """

    __slots__ = (
        "entry",
        "virtual_dat",
        "name",
        "tile_ids",
        "pattern",
        "pattern_size",
        "rotations",
        "flips",
        "zones",
        "wealths",
        "min_slope",
        "max_slope",
        "slope_kind",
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
        self.entry = entry
        self.virtual_dat = virtual_dat or getattr(entry, "virtual_dat", None)
        self.is_base_game = bool(getattr(entry, "bStandard", False)) or is_protected_archive(
            getattr(entry, "fileName", None), maxis_folder
        )
        self.is_shadowed = bool(is_shadowed)
        self.is_override = False
        self.cats = []
        self._exemplar_ref = None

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
        else:
            self.name = t21_display_name(None, entry)
            self.tile_ids = (0,)
            self.pattern = (0x0F, 0x0F, 0x0F, 0x0F)
            self.pattern_size = 4
            self.rotations = 0x0F
            self.flips = FLIP_ANY
            self.zones = ()
            self.wealths = ()
            self.min_slope = 0.0
            self.max_slope = 64.0
            self.slope_kind = "none"
            self.prop_iids = ()
            self.prop_count = 0

    @property
    def tgi(self) -> Tuple[int, int, int]:
        return tuple(self.entry.tgi)

    @property
    def fileName(self) -> str:
        return getattr(self.entry, "fileName", "") or ""

    @property
    def primary_tile_id(self) -> int:
        return self.tile_ids[0] if self.tile_ids else 0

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
        self.name = cfg.name if cfg.name.strip() else t21_display_name(exemplar, self.entry)
        self.tile_ids = cfg.tile_ids
        self.pattern = cfg.pattern
        self.pattern_size = cfg.pattern_size
        self.rotations = cfg.rotations
        self.flips = cfg.flips
        self.zones = cfg.zones
        self.wealths = cfg.wealths
        self.min_slope = cfg.min_slope
        self.max_slope = cfg.max_slope
        self.slope_kind = cfg.slope_kind
        self.prop_iids, self.prop_count = _extract_prop_iids_and_count(exemplar)

        if self.virtual_dat is not None and not self.is_shadowed:
            providers = self.virtual_dat.providerFiles(self.entry.tgi)
            self.is_override = len(providers) > 1

    def to_config(self) -> T21Config:
        return T21Config(
            name=self.name,
            has_name_prop=not self.name.startswith("T21 0x"),
            tile_ids=self.tile_ids,
            pattern=self.pattern,
            has_pattern_prop=True,
            pattern_size=self.pattern_size,
            has_pattern_size_prop=(self.pattern_size != 4),
            rotations=self.rotations,
            flips=self.flips,
            zones=self.zones,
            wealths=self.wealths,
            min_slope=self.min_slope,
            max_slope=self.max_slope,
            slope_kind=self.slope_kind,
        )

    def rules_summary(self) -> str:
        return format_t21_summary(self.to_config())

    def status_badge(self) -> str:
        if self.is_base_game and self.is_shadowed:
            return "Base (Overridden)"
        if self.is_base_game:
            return "Base"
        if self.is_shadowed:
            return "Shadowed"
        if self.is_override:
            return "Override"
        return "Plugin"

    def matches_scenario(
        self,
        *,
        zone: Optional[int] = None,
        wealth: Optional[int] = None,
        rotation: Optional[int] = None,
        flipped: Optional[bool] = None,
        slope: Optional[float] = None,
    ) -> bool:
        """True if this T21 applies to the given preview scenario filters."""
        if zone is not None and zone not in self.zones:
            return False
        if wealth is not None and wealth not in self.wealths:
            return False
        if rotation is not None and not ((self.rotations >> (rotation % 4)) & 1):
            return False
        if flipped is not None:
            flip_state = 1 if flipped else 0
            if flip_state not in flips_to_states(self.flips):
                return False
        if slope is not None:
            if not (self.min_slope <= slope <= self.max_slope):
                return False
        return True

    def applies_at(self, x: int, z: int, zone: int, wealth: int, rotation: int, flipped: bool, slope: float = 0.0) -> bool:
        """Game test (cSC4NetworkLotManager::IsLotCompatible) for world cell (x, z)."""
        return pattern_cell_active(self.pattern, self.pattern_size, x, z) and self.matches_scenario(
            zone=zone, wealth=wealth, rotation=rotation, flipped=flipped, slope=slope)


T21Config.matches_scenario = T21Desc.matches_scenario
T21Config.applies_at = T21Desc.applies_at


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
    """Most common wealth 1..3 among neighbouring lots (ties go higher); diagonals only
    when no edge neighbour has a lot. 0 when no neighbour has wealth."""
    counts = [0, 0, 0, 0]
    for w in edge_lots or diagonal_lots:
        counts[w if 0 < w <= 3 else 0] += 1
    best = 0
    for w in (1, 2, 3):
        if counts[w] and (best == 0 or counts[w] >= counts[best]):
            best = w
    return best


def cell_candidates(virtual_dat, piece_id: int, x: int, z: int, zone: int, wealth: int,
                    rotation: int, flipped: bool, slope: float = 0.0) -> List["T21Desc"]:
    """Active T21s the game could place on this cell; it picks one uniformly at random."""
    return [d for d in virtual_dat.t21TileIndex.get(piece_id, ())
            if not d.is_shadowed and d.applies_at(x, z, zone, wealth, rotation, flipped, slope)]


# ---------------------------------------------------------------------------
# Conflict & Overlap Inspector Engine
# ---------------------------------------------------------------------------


@dataclass
class ConflictWitness:
    """Exact intersection witness across all 6 T21 applicability dimensions."""

    zones: Tuple[int, ...]
    wealths: Tuple[int, ...]
    rotations: Tuple[int, ...]
    flips: Tuple[int, ...]
    slope_range: Tuple[float, float]
    cells: Tuple[Tuple[int, int], ...]

    def describe(self) -> str:
        z_str = ", ".join(ZONE_NAMES.get(z, hex(z)) for z in self.zones[:4])
        if len(self.zones) > 4:
            z_str += f" (+{len(self.zones) - 4})"
        w_str = ", ".join(WEALTH_NAMES.get(w, str(w)) for w in self.wealths)
        r_str = ",".join(str(r) for r in self.rotations)
        f_names = []
        if 0 in self.flips:
            f_names.append("Unflip")
        if 1 in self.flips:
            f_names.append("Flip")
        f_str = "/".join(f_names)
        s_lo, s_hi = self.slope_range
        return (
            f"Zones:[{z_str}] Wealth:[{w_str}] Rot:[{r_str}] "
            f"Flip:[{f_str}] Slope:[{s_lo:.1f}-{s_hi:.1f}] "
            f"Cells:{len(self.cells)}"
        )


@dataclass
class TileConflictPair:
    """Pairwise comparison result between two T21 descriptors on the same tile_id."""

    tile_id: int
    left: T21Desc
    right: T21Desc
    status: str  # PAIR_COMPETES | PAIR_OVERRIDDEN | PAIR_DISJOINT
    witness: Optional[ConflictWitness] = None


@dataclass
class TileConflictReport:
    """Per network tile_id: odds of each T21 and the ones that are broken.
    Overlap is not a problem: the game picks one of the matching T21s at random."""

    tile_id: int
    active: List[T21Desc] = field(default_factory=list)
    shadowed: List[T21Desc] = field(default_factory=list)
    pairs: List[TileConflictPair] = field(default_factory=list)
    odds: Dict[T21Desc, int] = field(default_factory=dict)
    problems: Dict[T21Desc, List[str]] = field(default_factory=dict)

    @property
    def problem_count(self) -> int:
        return len(self.problems)

    @property
    def max_odds(self) -> int:
        return max(self.odds.values(), default=0)


def t21_problems(d) -> List[str]:
    """Why a T21 never appears in game, or crashes it. Empty when it is fine."""
    out = []
    if d.pattern_size == 0:
        out.append("pattern size 0 causes the game to crash")
    if getattr(d, "is_shadowed", False):
        out.append("a file that loads later has the same TGI")
    if not d.zones:
        out.append("zone list is empty")
    if not d.wealths:
        out.append("wealth list is empty")
    if not d.rotations & 0x0F:
        out.append("no rotation is permitted")
    n = normalize_pattern_size(d.pattern_size)
    if not any(pattern_cell_active(d.pattern, n, x, z) for x in range(n) for z in range(n)):
        out.append("pattern is empty")
    if d.min_slope > d.max_slope:
        out.append("slope range is empty")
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
        masks(range(4), lambda d, r: (d.rotations >> r) & 1),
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


def compare_t21_pair(tile_id: int, a: T21Desc, b: T21Desc) -> TileConflictPair:
    """Compare two T21Desc instances sharing *tile_id* across all 6 dimensions."""
    if a.tgi == b.tgi:
        return TileConflictPair(tile_id=tile_id, left=a, right=b, status=PAIR_OVERRIDDEN)

    zones = tuple(sorted(set(a.zones) & set(b.zones)))
    if not zones:
        return TileConflictPair(tile_id=tile_id, left=a, right=b, status=PAIR_DISJOINT)

    wealths = tuple(sorted(set(a.wealths) & set(b.wealths)))
    if not wealths:
        return TileConflictPair(tile_id=tile_id, left=a, right=b, status=PAIR_DISJOINT)

    rot_mask = a.rotations & b.rotations
    if rot_mask == 0:
        return TileConflictPair(tile_id=tile_id, left=a, right=b, status=PAIR_DISJOINT)
    rotations = tuple(r for r in range(4) if (rot_mask >> r) & 1)

    flips = tuple(sorted(flips_to_states(a.flips) & flips_to_states(b.flips)))
    if not flips:
        return TileConflictPair(tile_id=tile_id, left=a, right=b, status=PAIR_DISJOINT)

    s_lo = max(float(a.min_slope), float(b.min_slope))
    s_hi = min(float(a.max_slope), float(b.max_slope))
    if s_lo > s_hi:
        return TileConflictPair(tile_id=tile_id, left=a, right=b, status=PAIR_DISJOINT)

    cells = pattern_intersection_cells(a.pattern, a.pattern_size, b.pattern, b.pattern_size)
    if not cells:
        return TileConflictPair(tile_id=tile_id, left=a, right=b, status=PAIR_DISJOINT)

    return TileConflictPair(
        tile_id=tile_id,
        left=a,
        right=b,
        status=PAIR_COMPETES,
        witness=ConflictWitness(
            zones=zones,
            wealths=wealths,
            rotations=rotations,
            flips=flips,
            slope_range=(s_lo, s_hi),
            cells=tuple(cells),
        ),
    )


def analyze_tile_conflicts(
    t21_list: Sequence[T21Desc], tile_id: int = 0, shadowed_list: Sequence[T21Desc] = ()
) -> TileConflictReport:
    """Odds, problems and pairwise overlap of all T21s targeting *tile_id*."""
    active = [d for d in t21_list if not d.is_shadowed]
    shadowed = list(shadowed_list) + [d for d in t21_list if d.is_shadowed]
    report = TileConflictReport(tile_id=int(tile_id), active=active, shadowed=shadowed,
                                odds=dict(zip(active, pick_odds(active))))
    for d in active + shadowed:
        found = t21_problems(d)
        if found:
            report.problems[d] = found
    for i in range(len(active)):
        for j in range(i + 1, len(active)):
            report.pairs.append(compare_t21_pair(int(tile_id), active[i], active[j]))
    active_by_tgi = {d.tgi: d for d in active}
    for sh in shadowed:
        winner = active_by_tgi.get(sh.tgi)
        if winner is not None and winner is not sh:
            report.pairs.append(
                TileConflictPair(tile_id=int(tile_id), left=winner, right=sh, status=PAIR_OVERRIDDEN)
            )
    return report


def compute_pattern_heatmap(
    t21_list: Sequence[T21Desc],
    *,
    zone: Optional[int] = None,
    wealth: Optional[int] = None,
    rotation: Optional[int] = None,
    flipped: Optional[bool] = None,
    slope: Optional[float] = None,
    grid_size: int = 4,
) -> List[List[List[T21Desc]]]:
    """Return an N×N matrix [gz][gx] of active T21Descs claiming each cell."""
    n = normalize_pattern_size(grid_size)
    grid: List[List[List[T21Desc]]] = [[[] for _ in range(n)] for _ in range(n)]
    for desc in t21_list:
        if desc.is_shadowed:
            continue
        if not desc.matches_scenario(
            zone=zone, wealth=wealth, rotation=rotation, flipped=flipped, slope=slope
        ):
            continue
        for gz in range(n):
            for gx in range(n):
                if pattern_cell_active(desc.pattern, desc.pattern_size, gx, gz):
                    grid[gz][gx].append(desc)
    return grid


# ---------------------------------------------------------------------------
# Safe Cloning, Override, Complementary, Cancellation & Bulk-Swap Builders
# ---------------------------------------------------------------------------


def allocate_unique_t21_iid(virtual_dat, gid: int = T21_GROUP_ID) -> int:
    """Allocate a fresh Instance ID unused in *virtual_dat* for (0x6534284A, gid, iid)."""
    used_tgis = getattr(virtual_dat, "TGIIndex", {}) if virtual_dat is not None else {}
    for _ in range(500):
        seconds = int(time.time())
        iid = (random.randrange(1, 16) << 28) | ((seconds ^ random.getrandbits(28)) & 0x0FFFFFFF)
        if (EXEMPLAR_TYPE_ID, gid, iid) not in used_tgis:
            return iid
    return random.getrandbits(32) | 0x10000000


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
    raw = src_exemplar.BinaryRep()
    header = struct.pack("IIIII", tgi[0], tgi[1], tgi[2], 0, len(raw))
    entry = SC4Entry(header, 0, out_path)
    entry.content = raw
    entry.rawContent = raw
    entry.virtual_dat = virtual_dat
    entry.bStandard = False
    ex = SC4Exemplar(entry, virtual_dat)
    entry.exemplar = ex
    if flatten_cohort:
        _flatten_cohort_props(ex, skip_lot_objects=skip_cohort_lot_objects)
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
    if is_protected_archive(out_path, maxis_folder):
        raise PermissionError(f"Refusing to write to protected base-game archive: {out_path}")

    entries_by_tgi = {}
    ordered_entries: List[SC4Entry] = []

    if append_existing and os.path.exists(out_path):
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

    out_dir = os.path.dirname(os.path.abspath(out_path))
    os.makedirs(out_dir, exist_ok=True)
    fd, tmp_path = tempfile.mkstemp(prefix=".sc4pimx_t21_", suffix=".tmp", dir=out_dir)
    os.close(fd)
    try:
        WriteADat(tmp_path, ordered_entries, None, compress)
        os.replace(tmp_path, out_path)
    except Exception:
        try:
            os.remove(tmp_path)
        except OSError:
            pass
        raise

    for entry in ordered_entries:
        entry.fileName = out_path
    return out_path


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
        base_name = t21_display_name(ex, src_entry)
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
    clear_objects: bool = False,
    maxis_folder: Optional[str] = None,
) -> Tuple[SC4Entry, SC4Exemplar]:
    """Clone *src_entry* as a new variant with inverted 0x49D55951 across 0xCA81B8D4."""
    src_ex = _ensure_exemplar(src_entry, virtual_dat)
    cfg = parse_t21_config(src_ex)
    inv_pat = invert_pattern(cfg.pattern, cfg.pattern_size)
    if not any(inv_pat):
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
        base_name = t21_display_name(ex, src_entry)
        ex.AddTextProp(CreateAProp(props_def[PROP_EXEMPLAR_NAME], [base_name + " (Complement)"]))

    if clear_objects:
        for lcp in range(LOT_CONFIG_PROPERTY_FIRST, LOT_CONFIG_PROPERTY_LAST + 1):
            if ex.GetProp(lcp) is not None:
                ex.RemoveProp(lcp)
        ex.ReindexLotConfig(False)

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
    null_pattern: bool = False,
    append_existing: bool = False,
    name_prefix: str = "[Cancel] ",
    maxis_folder: Optional[str] = None,
) -> Tuple[SC4Entry, SC4Exemplar]:
    """Create a cancellation (suppressor) T21 overriding *src_entry* with 0 lot objects."""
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

    # Strip all LotConfigPropertyLotObject entries (0x88EDC900..0x88EDCDFF)
    lcp_keys = list(ex.GetPropRange(LOT_CONFIG_PROPERTY_FIRST, LOT_CONFIG_PROPERTY_LAST + 1).keys())
    for lcp in lcp_keys:
        ex.RemoveProp(lcp)

    props_def = getattr(virtual_dat, "properties", None) or {}
    if null_pattern and PROP_PATTERN in props_def:
        ex.AddTextProp(CreateAProp(props_def[PROP_PATTERN], [0, 0, 0, 0]))
    if name_prefix and PROP_EXEMPLAR_NAME in props_def:
        base_name = t21_display_name(ex, src_entry)
        if not base_name.startswith(name_prefix):
            ex.AddTextProp(CreateAProp(props_def[PROP_EXEMPLAR_NAME], [name_prefix + base_name]))

    ex.ReindexLotConfig(False)
    ex.Maj()
    write_t21_entries_to_dat(
        out_path, [entry], virtual_dat, append_existing=append_existing, maxis_folder=maxis_folder
    )
    return entry, ex


def swap_prop_iid_in_exemplar(
    exemplar: SC4Exemplar,
    old_iid: int,
    new_iid: int,
    *,
    new_footprint_size: Optional[Tuple[float, float]] = None,
    reindex: bool = True,
) -> int:
    """Replace *old_iid* with *new_iid* across all prop/flora LotObject rows.

    Returns the number of prop/flora rows modified.
    """
    old_u = int(old_iid) & 0xFFFFFFFF
    new_u = int(new_iid) & 0xFFFFFFFF
    changed = 0
    lcp_map = exemplar.GetPropRange(LOT_CONFIG_PROPERTY_FIRST, LOT_CONFIG_PROPERTY_LAST + 1)
    props_def = getattr(getattr(exemplar, "virtualDAT", None), "properties", None)

    for lcp_id, vals in lcp_map.items():
        if not vals or vals[0] not in (1, 4) or len(vals) < 13:
            continue
        row = list(vals)
        row_hit = False
        for idx in range(12, len(row)):
            if (int(row[idx]) & 0xFFFFFFFF) == old_u:
                row[idx] = new_u
                row_hit = True
        if row_hit:
            if new_footprint_size is not None and len(row) >= 10:
                w, d = float(new_footprint_size[0]), float(new_footprint_size[1])
                if (int(row[2]) & 3) in (1, 3):
                    w, d = d, w
                hw = w * 0.5
                hd = d * 0.5
                cx = ToCoord(row[3])
                cz = ToCoord(row[5])
                row[6] = ToUnsigned(int(round((cx - hw) * 65536)))
                row[7] = ToUnsigned(int(round((cz - hd) * 65536)))
                row[8] = ToUnsigned(int(round((cx + hw) * 65536)))
                row[9] = ToUnsigned(int(round((cz + hd) * 65536)))
            if props_def and lcp_id in props_def:
                exemplar.AddTextProp(CreateAProp(props_def[lcp_id], row))
            else:
                for p in exemplar.props:
                    if p.id == lcp_id:
                        p.values = row
                        break
            changed += 1

    if changed > 0:
        exemplar.modified = True
        if reindex:
            exemplar.ReindexLotConfig(False)
    return changed


def collect_referenced_prop_iids(descs: Iterable[T21Desc]) -> dict:
    """Return {prop_iid: (t21_count, placement_count)} across *descs*."""
    stats = {}
    for desc in descs:
        ex = desc.exemplar
        seen_in_desc = set()
        lcp_map = ex.GetPropRange(LOT_CONFIG_PROPERTY_FIRST, LOT_CONFIG_PROPERTY_LAST + 1)
        for vals in lcp_map.values():
            if not vals or vals[0] not in (1, 4) or len(vals) < 13:
                continue
            for raw_iid in vals[12:]:
                iid = int(raw_iid) & 0xFFFFFFFF
                t21_cnt, place_cnt = stats.get(iid, (0, 0))
                if iid not in seen_in_desc:
                    t21_cnt += 1
                    seen_in_desc.add(iid)
                stats[iid] = (t21_cnt, place_cnt + 1)
    return stats
