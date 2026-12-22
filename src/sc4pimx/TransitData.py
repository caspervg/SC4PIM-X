"""Transit-switch rows, preset property lines and transit-enabled lot objects, without wx."""
from __future__ import annotations

import logging
import math
import re
from dataclasses import dataclass
from typing import Iterable, Optional

from .SC4DataFunctions import ToCoord, ToUnsigned
from .SC4Resources import CreateAPropFromString
from .translation import *

logger = logging.getLogger(__name__)

PROP_TRANSIT_SWITCH_POINT = 0xE90E25A1
PROP_TRANSIT_SWITCH_ENTRY_COST = 0xE90E25A2
PROP_TRANSIT_SWITCH_TRAFFIC_CAPACITY = 0xE90E25A3
PROP_OCCUPANT_GROUPS = 0xAA1DD396
# The only properties a preset writes; hand-tuned exemplar values survive.
APPLY_PROP_IDS = frozenset((PROP_TRANSIT_SWITCH_POINT, PROP_TRANSIT_SWITCH_ENTRY_COST,
                            PROP_TRANSIT_SWITCH_TRAFFIC_CAPACITY, PROP_OCCUPANT_GROUPS))

# A switch row is 4 bytes: direction, edge mask, travel from, travel to.
SWITCH_ROW_SIZE = 4
ART_OUTSIDE_TO_INSIDE, ART_INSIDE_TO_OUTSIDE = 0x81, 0x82
SWITCH_ART_LIST = ((ART_OUTSIDE_TO_INSIDE, LEXTransitSwitchArtIn), (ART_INSIDE_TO_OUTSIDE, LEXTransitSwitchArtOut))
EDGE_BIT_SOUTH, EDGE_BIT_EAST, EDGE_BIT_NORTH, EDGE_BIT_WEST = 0x10, 0x20, 0x40, 0x80
EDGE_BITS_ALL = 0xF0
TRAVEL_WALK, TRAVEL_CAR, TRAVEL_BUS, TRAVEL_TRAIN, TRAVEL_FREIGHT_TRUCK = range(5)
TRAVEL_FREIGHT_TRAIN, TRAVEL_SUBWAY, TRAVEL_EL_TRAIN, TRAVEL_MONORAIL = range(5, 9)
SWITCH_TRAVEL_TYPES = tuple(enumerate((
    LEXTransitSwitchTravelWalk, LEXTransitSwitchTravelCar, LEXTransitSwitchTravelBus,
    LEXTransitSwitchTravelTrain, LEXTransitSwitchTravelFreightTruck, LEXTransitSwitchTravelFreightTrain,
    LEXTransitSwitchTravelSubway, LEXTransitSwitchTravelElTrain, LEXTransitSwitchTravelMonorail)))
_ART_LABELS, _TRAVEL_LABELS = dict(SWITCH_ART_LIST), dict(SWITCH_TRAVEL_TYPES)


@dataclass
class SwitchRow:
    art: int
    edges: int
    frm: int
    to: int
    expert: bool = False  # a byte outside the known values; shown read-only, saved as raw
    raw: tuple[int, int, int, int] = (0, 0, 0, 0)

    def as_bytes(self) -> tuple[int, int, int, int]:
        if self.expert:
            return self.raw
        return (self.art & 0xFF, self.edges & 0xFF, self.frm & 0xFF, self.to & 0xFF)


def decode_switch_array(values: Iterable[int]) -> list[SwitchRow]:
    data = [int(value) & 0xFF for value in values]
    extra = len(data) % SWITCH_ROW_SIZE
    if extra:
        logger.warning("TSEC array length %d is not a multiple of %d; truncating %d trailing byte(s)",
                       len(data), SWITCH_ROW_SIZE, extra)
    rows = []
    for start in range(0, len(data) - extra, SWITCH_ROW_SIZE):
        art, edges, frm, to = raw = tuple(data[start:start + SWITCH_ROW_SIZE])
        expert = art not in _ART_LABELS or bool(edges & 0x0F) or frm > 8 or to > 8
        rows.append(SwitchRow(art, edges, frm, to, expert, raw))
    return rows


def encode_switch_array(rows: Iterable[SwitchRow]) -> list[int]:
    return [byte for row in rows for byte in row.as_bytes()]


def format_switch_bytes(values: Iterable[int]) -> str:
    return ",".join("0x%02X" % (int(value) & 0xFF) for value in values)


def parse_switch_bytes_text(text: str) -> list[int]:
    """Hex bytes, with or without 0x, separated by commas, semicolons or blanks."""
    out = []
    for token in filter(None, re.split(r"[\s,;]+", str(text).strip())):
        try:
            value = int(token, 16)
        except ValueError as exc:
            raise ValueError(LEXTransitSwitchRawHexInvalidToken % token) from exc
        if not 0 <= value <= 0xFF:
            raise ValueError(LEXTransitSwitchRawHexByteRange % token)
        out.append(value)
    if len(out) % SWITCH_ROW_SIZE:
        raise ValueError(LEXTransitSwitchRawHexCountError % SWITCH_ROW_SIZE)
    return out


def default_switch_row(through_travel: int = TRAVEL_WALK) -> SwitchRow:
    return SwitchRow(ART_OUTSIDE_TO_INSIDE, EDGE_BITS_ALL, TRAVEL_WALK, int(through_travel))


def _byte_label(labels, value):
    value = int(value) & 0xFF
    return labels.get(value, "0x%02X" % value)


def art_label(value: int) -> str:
    return _byte_label(_ART_LABELS, value)


def travel_label(value: int) -> str:
    return _byte_label(_TRAVEL_LABELS, value)


def edge_label(value: int) -> str:
    """Matches the option names of the property in new_properties.xml, join order included."""
    mask = int(value) & 0xF0
    if not mask:
        return "—"
    if mask == EDGE_BITS_ALL:
        return LEXTransitSwitchEdgeAllSides
    north = (EDGE_BIT_NORTH, LEXTransitSwitchEdgeNorth)
    east = (EDGE_BIT_EAST, LEXTransitSwitchEdgeEast)
    south = (EDGE_BIT_SOUTH, LEXTransitSwitchEdgeSouth)
    west = (EDGE_BIT_WEST, LEXTransitSwitchEdgeWest)
    order = (west, north, east, south) if mask & EDGE_BIT_WEST else (north, south, east)
    return "+".join(label for bit, label in order if mask & bit)


def row_hex(row: SwitchRow) -> str:
    return " ".join("%02X" % byte for byte in row.as_bytes())


# Preset property lines: 0x<id>:{"<name>"}=<type>:<count>:(<values>)
_PROP_LINE_RE = re.compile(r'^0x([0-9a-fA-F]{8}):\{"[^"]*"\}=[A-Za-z0-9]+:\d+:\((.*)\)$')


def parse_prop_line(line: str) -> Optional[tuple[int, str]]:
    match = _PROP_LINE_RE.match(line)
    return (int(match.group(1), 16), match.group(2)) if match else None


def prop_line_bytes(values: str) -> list[int]:
    out = []
    for token in filter(None, map(str.strip, values.split(","))):
        try:
            out.append(int(token, 0))
        except ValueError:
            logger.warning("Could not parse TSEC byte token %r", token)
    return out


def _switch_line(virtual_dat, rows):
    values = ",".join("0x%02x" % byte for byte in encode_switch_array(rows))
    return CreateAPropFromString(virtual_dat.properties[PROP_TRANSIT_SWITCH_POINT], values)


def _oriented(rows, mask):
    """Give the through network (a non-walk type paired with itself) the edge mask."""
    through = next((row.frm for row in rows if row.frm == row.to != TRAVEL_WALK), None)
    return [SwitchRow(row.art, mask, row.frm, row.to)
            if through is not None and row.frm == row.to == through and not row.expert else row for row in rows]


def _with_subway_walk(rows):
    pair = {TRAVEL_SUBWAY, TRAVEL_WALK}
    present = {row.art for row in rows if {row.frm, row.to} == pair}
    return rows + [SwitchRow(art, EDGE_BITS_ALL, frm, to) for art, frm, to in (
        (ART_OUTSIDE_TO_INSIDE, TRAVEL_SUBWAY, TRAVEL_WALK),
        (ART_INSIDE_TO_OUTSIDE, TRAVEL_WALK, TRAVEL_SUBWAY)) if art not in present]


def apply_overrides(
    virtual_dat,
    prop_lines: Iterable[str],
    orientation_mask: Optional[int],
    add_subway_walk: bool,
    override_cost: Optional[float],
    override_capacity: Optional[float],
) -> list[str]:
    floats = {PROP_TRANSIT_SWITCH_ENTRY_COST: override_cost,
              PROP_TRANSIT_SWITCH_TRAFFIC_CAPACITY: override_capacity}

    def float_line(prop_id):
        return CreateAPropFromString(virtual_dat.properties[prop_id], str(float(floats[prop_id])))

    output, seen = [], set()
    for line in prop_lines:
        parsed = parse_prop_line(line)
        if parsed:
            prop_id, values = parsed
            seen.add(prop_id)
            if prop_id == PROP_TRANSIT_SWITCH_POINT and (orientation_mask is not None or add_subway_walk):
                rows = decode_switch_array(prop_line_bytes(values))
                if orientation_mask is not None:
                    rows = _oriented(rows, orientation_mask)
                if add_subway_walk:
                    rows = _with_subway_walk(rows)
                line = _switch_line(virtual_dat, rows)
            elif floats.get(prop_id) is not None:
                line = float_line(prop_id)
        output.append(line)
    output += [float_line(prop_id) for prop_id, value in floats.items() if value is not None and prop_id not in seen]
    return output


def preset_lines(virtual_dat, preset, base_lines, override_cost, override_capacity):
    """The lines a registry preset writes, given the lines its category generates."""
    switches = _switch_line(virtual_dat, decode_switch_array(preset.switches))
    lines, replaced = [], False
    for line in base_lines:
        parsed = parse_prop_line(line)
        is_switch = parsed is not None and parsed[0] == PROP_TRANSIT_SWITCH_POINT
        lines.append(switches if is_switch else line)
        replaced = replaced or is_switch
    if not replaced:
        lines.append(switches)
    lines = apply_overrides(virtual_dat, lines, None, False, override_cost, override_capacity)
    manual = {prop_id for prop_id, value in ((PROP_TRANSIT_SWITCH_ENTRY_COST, override_cost),
                                             (PROP_TRANSIT_SWITCH_TRAFFIC_CAPACITY, override_capacity))
              if value is not None}
    keep = APPLY_PROP_IDS - (set(preset.blank_prop_ids) - manual)
    return [line for line in lines if (parsed := parse_prop_line(line)) and parsed[0] in keep]


def override_from_field(current: str, seeded: str) -> Optional[float]:
    """An edited cost/capacity field as float; None when unchanged, blank or unparsable."""
    current = (current or "").strip()
    if current == (seeded or "").strip():
        return None
    try:
        return float(current)
    except ValueError:
        return None


def build_eval_scope(virtual_dat, exemplar, app_GID: int) -> Optional[dict]:
    """Names for category formulas; None without an Occupant Size."""
    size = exemplar.GetProp(0x27812810)
    if size is None or len(size) < 3:
        return None
    width, height, depth = map(float, size[:3])
    try:
        filling = exemplar.GetProp(0x27812811)[0]
    except Exception:
        filling = 0.5
    name = exemplar.GetProp(0x20)
    lot = (1, 1)
    try:
        found = exemplar.GetProp(0x88EDC790)
        if found is None or len(found) < 2:
            desc = virtual_dat.FindLotFromBuilding(exemplar)
            found = desc.exemplar.GetProp(0x88EDC790) if desc is not None else None
        if found is not None and len(found) >= 2:
            lot = found
    except Exception:
        logger.exception("Could not resolve LotSize for preset eval scope")
    scope = {"Height": height, "Width": width, "Depth": depth, "Volume": height * width * depth * filling}
    scope.update({key.lower(): value for key, value in scope.items()})
    scope.update(LotSizeX=lot[0], LotSizeY=lot[1], fillingDegree=filling, IID=exemplar.entry.tgi[2],
                 GID=app_GID, exemplarName=name[0] if name else "")
    return scope


TRANSIT_OBJECT_TYPE = 7
# (value, name, short name) of a lot object's network
NETWORK_TYPES = (
    (0, "Road", "Rd"), (1, "Rail", "Rail"), (2, "Highway", "Hwy"), (3, "Street", "St"), (4, "Pipe", "Pipe"),
    (5, "Powerline", "Pwr"), (6, "Avenue", "Ave"), (7, "Subway", "Sub"), (8, "Light rail", "El"),
    (9, "Monorail", "Mono"), (10, "One-way road", "OWR"), (11, "Dirt road", "Dirt"),
    (12, "Ground highway", "GHwy"))
# SC4Path transports preselected per network; empty shows all.
NETWORK_TO_TRANSPORTS = {0: (1, 2), 1: (3,), 2: (1,), 3: (1, 2), 4: (), 5: (), 6: (1, 2), 7: (4,), 8: (6,),
                         9: (7,), 10: (1, 2), 11: (1, 2), 12: (1,)}
EDGE_PRESETS = (
    ("Parking lot", 0x00000000), ("South", 0x00000200), ("North", 0x02000000), ("East", 0x00000002),
    ("West", 0x00020000), ("South-west 90", 0x00020200), ("North-west 90", 0x02020000),
    ("North-east 90", 0x02000002), ("South-east 90", 0x00000202), ("North-south", 0x02000200),
    ("East-west", 0x00020002), ("SEW tee", 0x00020202), ("NSE tee", 0x02000202), ("NEW tee", 0x02020002),
    ("NSW tee", 0x02020200), ("4-way intersection", 0x02020202), ("NS west side (ave/hwy)", 0x02040200),
    ("NS east side (ave/hwy)", 0x02000204), ("EW north side (ave/hwy)", 0x04020002),
    ("EW south side (ave/hwy)", 0x00020402))
_EDGE_NAMES = {mask: name for name, mask in EDGE_PRESETS}
_NETWORKS = {value: names for value, *names in NETWORK_TYPES}
DEFAULT_TRANSIT_SETTINGS = {"network": 0, "rotation": 0, "rep14": 0, "direction_mask": 0x00020002, "rep16": 0}
# Value 2 of a lot object: each step turns the tile (edge mask and paths) 90 degrees clockwise.
ROTATION_CHOICES = [(0, LEXFacingNorth), (1, LEXFacingEast), (2, LEXFacingSouth), (3, LEXFacingWest)]
# A direction mask holds one byte per edge, North/West/South/East from the most significant.
DIRECTION_BYTE_SHIFTS = (("N", 24), ("W", 16), ("S", 8), ("E", 0))
VALID_DIRECTION_VALUES = (0x00, 0x01, 0x02, 0x03, 0x04, 0xFF)


def direction_bytes(value):
    """(north, west, south, east)."""
    return tuple((int(value) >> shift) & 0xFF for _, shift in DIRECTION_BYTE_SHIFTS)


def pack_direction(north, west, south, east):
    return sum((int(byte) & 0xFF) << shift for byte, (_, shift) in zip((north, west, south, east),
                                                                        DIRECTION_BYTE_SHIFTS))


def format_hex32(value):
    return "0x%08X" % (int(value) & 0xFFFFFFFF)


def parse_hex32(text):
    value = int(str(text).strip(), 0)
    if not 0 <= value <= 0xFFFFFFFF:
        raise ValueError(value)
    return value


def mask_label(mask):
    return _EDGE_NAMES.get(int(mask) & 0xFFFFFFFF) or format_hex32(mask)


def network_label(value):
    value = int(value)
    return _NETWORKS[value][0] if value in _NETWORKS else "Network %d" % value


def network_short_label(value):
    value = int(value)
    return _NETWORKS[value][1] if value in _NETWORKS else "N%d" % value


def is_transit_object(values):
    return bool(values) and values[0] == TRANSIT_OBJECT_TYPE


def ensure_transit_values(values):
    """Pad a type-7 lot object, in place, to the 16 transit values."""
    if is_transit_object(values):
        values.extend([0] * (16 - len(values)))
    return values


def tile_quad(tile_x, tile_y):
    """[minx, miny, maxx, maxy] in lot units, 16 per tile."""
    x, y = int(tile_x) * 16, int(tile_y) * 16
    return [x, y, x + 16, y + 16]


def quad_for_values(values):
    return [ToCoord(value) for value in (values[6], values[7], values[8], values[9])]


def make_transit_values(object_id, tile_x, tile_y, settings=None):
    settings = DEFAULT_TRANSIT_SETTINGS if settings is None else settings

    def setting(name):
        return int(settings.get(name, DEFAULT_TRANSIT_SETTINGS[name]))

    quad = tile_quad(tile_x, tile_y)
    return [TRANSIT_OBJECT_TYPE, 0, setting("rotation") & 0xF,
            ToUnsigned((quad[0] + 8) * 65536), 0, ToUnsigned((quad[1] + 8) * 65536),
            *(ToUnsigned(value * 65536) for value in quad),
            0, object_id, setting("network"), setting("rep14"), setting("direction_mask"), setting("rep16")]


def cached_transit(values):
    """[tile x, tile y, rotation, (network, 0), mask, object id, value 13, SC4Path IID]."""
    values = ensure_transit_values(values[:])
    return [int(math.floor(ToCoord(values[3]) / 16.0)), int(math.floor(ToCoord(values[5]) / 16.0)),
            values[2], (values[12], 0), values[14], values[11], values[13], values[15]]


def remove_cached_transit(cache, object_id):
    cache[:] = [item for item in cache if not (len(item) > 5 and item[5] == object_id)]


def transit_path_info(tex_data):
    return tex_data[8] if len(tex_data) > 8 and isinstance(tex_data[8], dict) else None


def transit_path_status(tex_data):
    info = transit_path_info(tex_data)
    if not info:
        return ""
    iid = int(info.get("iid", 0) or 0)
    if not iid:
        return "No SC4Path ID"
    path_file = info.get("path_file")
    if path_file is None:
        return "SC4Path 0x%08X: %s" % (iid, info.get("error") or "missing")
    count = len(getattr(path_file, "warnings", None) or ())
    suffix = " (%d warning%s)" % (count, "" if count == 1 else "s") if count else ""
    return "SC4Path 0x%08X: %d paths, %d stops%s" % (iid, len(path_file.paths), len(path_file.stops), suffix)
