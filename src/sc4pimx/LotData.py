"""Lot editor data work without widgets: lot object rows, editor settings and growth stages.

A lot object row is [type, lod, flag, x, height, z, minx, minz, maxx, maxz, usage, object ID, ...], coordinates in
16.16 fixed point metres. Types: 0 building, 1 prop, 2 texture, 4 flora, 5 water, 6 land, 7 transit.
"""
import calendar
import logging
import math

from .SC4CityContext import (BAT_VERTICAL_SCALE, CONTEXT_LEVELS, SEASON_AUTUMN, SEASON_SPRING, SEASON_SUMMER,
                             SEASON_WINTER, STYLE_CIVIC, STYLE_INDUSTRIAL, STYLE_MIXED, STYLE_RURAL, STYLE_SUBURBAN,
                             STYLE_URBAN)
from .SC4DataFunctions import (LOT_CONFIG_PROPERTY_FIRST, LOT_CONFIG_PROPERTY_LAST, ToCoord, ToTile, ToUnsigned)
from .SC4DatTools import CreateAProp
from .SC4PropTiming import clamp_date
from .SC4T21Data import T21_RULE_PROPS
from .TransitData import TRANSIT_OBJECT_TYPE
from .translation import *  # noqa: F401,F403

logger = logging.getLogger("sc4pimx.SC4LotPreview")

LOT_SIZE_PROP = 0x88EDC790
ROW_IDS = range(LOT_CONFIG_PROPERTY_FIRST, LOT_CONFIG_PROPERTY_LAST + 1)
# A T21 prop can stand on the tiles next to its own tile, up to this many tiles from its tile.
T21_PROP_REACH = 1
# Turn about y of a full-geometry model for each lot object orientation.
FULL_GEOMETRY_YAW = (0, -90, 180, 90)

LAYER_BASE = "base_textures"
LAYER_OVERLAY = "overlay_textures"
LAYER_WATER = "water_constraints"
LAYER_LAND = "land_constraints"
LAYER_TRANSIT = "transit"
LAYER_SC4PATHS = "sc4_paths"
LAYER_ROAD_EDGES = "road_edges"
LAYER_BUILDING = "building"
LAYER_PROPS = "props"
LAYER_FLORA = "flora"
LAYER_SNAP_GRID = "snap_grid"
LAYER_SELECTION = "selection"
LAYER_MISSING = "missing_markers"
LAYER_CARDINALS = "cardinal_labels"
LAYER_CITY_CONTEXT = "city_context"
LAYER_LEGACY_BACKGROUND = "terrain_background"
LAYER_SHADOWS = "shadows"
LAYER_3D_ONLY = {LAYER_SHADOWS, LAYER_CITY_CONTEXT}
LAYER_SPECS = [
    (LAYER_BASE, LEXLayerBaseTextures), (LAYER_OVERLAY, LEXLayerOverlayTextures),
    (LAYER_WATER, LEXLayerWaterConstraints), (LAYER_LAND, LEXLayerLandConstraints),
    (LAYER_TRANSIT, LEXLayerTransit), (LAYER_SC4PATHS, LEXLayerSC4Paths), (LAYER_ROAD_EDGES, LEXLayerRoadEdges),
    (LAYER_BUILDING, LEXLayerBuilding), (LAYER_PROPS, LEXLayerProps), (LAYER_FLORA, LEXLayerFlora),
    (LAYER_SHADOWS, LEXLayerShadows), (LAYER_SNAP_GRID, LEXLayerSnapGrid), (LAYER_SELECTION, LEXLayerSelection),
    (LAYER_MISSING, LEXLayerMissingMarkers), (LAYER_CARDINALS, LEXLayerCardinalLabels),
    (LAYER_CITY_CONTEXT, LEXLayerCityContext)]

DEFAULT_PROP_MARKER_COLOR = (1.0, 1.0, 0.0)
_LABELS = dict(LAYER_SPECS)
OVERLAY_COLOR_SPECS = tuple((key, _LABELS[key], setting, colour) for key, setting, colour in (
    (LAYER_WATER, "WaterConstraintColor", (0.05, 0.3, 0.95)),
    (LAYER_LAND, "LandConstraintColor", (0.95, 0.55, 0.05)),
    (LAYER_ROAD_EDGES, "RoadEdgeColor", (1.0, 1.0, 1.0)),
    (LAYER_BUILDING, "BuildingMarkerColor", (0.0, 0.0, 1.0)),
    (LAYER_PROPS, "PropMarkerColor", DEFAULT_PROP_MARKER_COLOR),
    (LAYER_FLORA, "FloraMarkerColor", (0.0, 1.0, 0.0)),
    (LAYER_SNAP_GRID, "SnapGridColor", (0.5, 0.0, 0.2)),
    (LAYER_SELECTION, "SelectionColor", (1.0, 0.0, 0.0)),
    (LAYER_MISSING, "MissingMarkerColor", (1.0, 0.0, 0.0)),
    (LAYER_CARDINALS, "CardinalLabelColor", (1.0, 0.85, 0.2))))
OVERLAY_COLOR_DEFAULTS = {spec[0]: spec[3] for spec in OVERLAY_COLOR_SPECS}
_OPACITIES = {LAYER_BUILDING: 0.9, LAYER_PROPS: 0.65, LAYER_FLORA: 0.65}
OVERLAY_OPACITY_SPECS = {key: (setting.replace("Color", "Opacity"), _OPACITIES.get(key, 1.0))
                         for key, _, setting, _ in OVERLAY_COLOR_SPECS}
OVERLAY_OPACITY_DEFAULTS = {key: opacity for key, (_, opacity) in OVERLAY_OPACITY_SPECS.items()}

_LEVELS = set(CONTEXT_LEVELS)
# attribute: (config key, default, saved when the attribute is missing, allowed values)
CONTEXT_SETTINGS = {
    "contextStyle": ("CityContextStyle", "auto", "auto", {
        "auto", STYLE_URBAN, STYLE_SUBURBAN, STYLE_INDUSTRIAL, STYLE_CIVIC, STYLE_RURAL, STYLE_MIXED}),
    "contextDensity": ("CityContextDensity", "auto", "medium", _LEVELS | {"auto"}),
    "contextHeight": ("CityContextHeight", "auto", "medium", _LEVELS | {"auto"}),
    "contextTraffic": ("CityContextTraffic", "medium", "medium", _LEVELS | {"off"}),
    "contextPedestrians": ("CityContextPedestrians", "medium", "medium", _LEVELS | {"off"}),
    "contextDetail": ("CityContextDetail", "high", "high", _LEVELS),
    "contextSeason": ("CityContextSeason", "auto", "auto", {
        "auto", SEASON_SPRING, SEASON_SUMMER, SEASON_AUTUMN, SEASON_WINTER}),
    "contextVisibilityMode": ("CityContextVisibilityMode", "lens", "lens", {"normal", "lens", "ghost"}),
    "contextFadeStyle": ("CityContextFadeStyle", "smooth", "smooth", {"smooth", "fine", "ordered", "cutaway"})}


def parse_overlay_color(value, default=DEFAULT_PROP_MARKER_COLOR):
    text = value.strip() if isinstance(value, str) else ""
    if len(text) == 7 and text[0] == "#":
        try:
            return tuple(int(text[i:i + 2], 16) / 255.0 for i in (1, 3, 5))
        except ValueError:
            pass
    return default


def format_overlay_color(color):
    return "#" + "".join("%02X" % max(0, min(255, round(float(c) * 255))) for c in color)


def _clamp01(value):
    return max(0.0, min(1.0, value))


def parse_overlay_opacity(value, default=1.0):
    """0..1 from a stored percentage."""
    try:
        return _clamp01(float(value) / 100.0)
    except (TypeError, ValueError):
        return default


def marker_overlay_alpha(mode_edit, target_mode, active=0.65):
    return active if mode_edit == target_mode else active * 0.5


def marker_detail_alpha(fill_alpha):
    return math.sqrt(math.sqrt(_clamp01(fill_alpha)))


parse_prop_marker_color = parse_overlay_color
format_prop_marker_color = format_overlay_color


def default_layers(view=None):
    return {key: key != LAYER_SHADOWS for key, _ in LAYER_SPECS if view != "2d" or key not in LAYER_3D_ONLY}


def load_layers(settings, view):
    layers = default_layers(view)
    if isinstance(settings, dict):
        layers.update((key, bool(settings[key])) for key in layers if key in settings)
        # The old 3D terrain toggle became the city context.
        if view == "3d" and LAYER_CITY_CONTEXT not in settings and LAYER_LEGACY_BACKGROUND in settings:
            layers[LAYER_CITY_CONTEXT] = bool(settings[LAYER_LEGACY_BACKGROUND])
    return layers


def _number(settings, key, default, low, high, kind):
    try:
        return max(low, min(high, kind(settings.get(key, default))))
    except (TypeError, ValueError):
        return default


def read_editor_settings(settings):
    """Editor attributes from the [LotEditor] config table."""
    state = {
        "visibleLayers2D": load_layers(settings.get("VisibleLayers2D", {}), "2d"),
        "visibleLayers3D": load_layers(settings.get("VisibleLayers3D", {}), "3d"),
        "previewDate": clamp_date(settings.get("PreviewMonth", 1), settings.get("PreviewDay", 1)),
        "previewMinutes": max(0, min(1439, int(settings.get("PreviewMinutes", 720)))),
        "showInactiveProps": bool(settings.get("ShowInactiveProps", False)),
        "overlayColors": {key: parse_overlay_color(settings.get(setting), colour)
                          for key, _, setting, colour in OVERLAY_COLOR_SPECS},
        "overlayOpacities": {key: parse_overlay_opacity(settings.get(setting, opacity * 100), opacity)
                             for key, (setting, opacity) in OVERLAY_OPACITY_SPECS.items()},
        "showFps": bool(settings.get("ShowFps", False)),
        "contextFadeOpacity": parse_overlay_opacity(settings.get("CityContextFadeOpacity", 20), 0.20),
        "contextLensRadius": _number(settings, "CityContextLensRadius", 140, 40, 400, int),
        "contextVerticalScale": _number(settings, "CityContextVerticalScale", BAT_VERTICAL_SCALE, 0.5, 2.0, float),
        "shadowLockToView": bool(settings.get("ShadowLockToView", True)),
        "_undo_limit": max(1, int(settings.get("UndoLimit", 40))),
        "swap2D3D": bool(settings.get("Swap2D3D", False)),
        "catalogOnRight": bool(settings.get("CatalogOnRight", False))}
    for name, (key, default, _, allowed) in CONTEXT_SETTINGS.items():
        value = str(settings.get(key, default))
        state[name] = value if value in allowed else default
    return state


def editor_state(editor):
    def get(name, default):
        return getattr(editor, name, default)

    state = {
        "Swap2D3D": bool(get("swap2D3D", False)), "CatalogOnRight": bool(get("catalogOnRight", False)),
        "VisibleLayers2D": dict(get("visibleLayers2D", default_layers())),
        "VisibleLayers3D": dict(get("visibleLayers3D", default_layers())),
        "PreviewMonth": int(editor.previewDate.month), "PreviewDay": int(editor.previewDate.day),
        "PreviewMinutes": int(editor.previewMinutes), "ShowInactiveProps": bool(editor.showInactiveProps),
        "ShadowLockToView": bool(get("shadowLockToView", True)), "ShowFps": bool(get("showFps", False)),
        "LightingProfile": str(get("lightingProfileId", "maxis")),
        "CityContextFadeOpacity": round(_clamp01(float(get("contextFadeOpacity", 0.20))) * 100),
        "CityContextLensRadius": int(get("contextLensRadius", 140))}
    for name, (key, _, missing, _) in CONTEXT_SETTINGS.items():
        state[key] = str(get(name, missing))
    colours = get("overlayColors", OVERLAY_COLOR_DEFAULTS)
    for key, _, setting, colour in OVERLAY_COLOR_SPECS:
        state[setting] = format_overlay_color(colours.get(key, colour))
    opacities = get("overlayOpacities", OVERLAY_OPACITY_DEFAULTS)
    for key, (setting, opacity) in OVERLAY_OPACITY_SPECS.items():
        state[setting] = round(_clamp01(opacities.get(key, opacity)) * 100)
    return state


def advance_date(month, day, days):
    """(month, day) *days* later in a non-leap year."""
    day += days
    while day > calendar.monthrange(1, month)[1]:
        day -= calendar.monthrange(1, month)[1]
        month = month % 12 + 1
    return month, day


def ToTileOrigin(val):
    # A tile quad covers the whole tile that holds the stored centre, which need not be the tile centre.
    return math.floor(ToTile(val))


def RotCW(x, y):
    return (-y, x)


def RotCCW(x, y):
    return (y, -x)


def LotObjectExceedsBounds(values, max_x, max_y, is_t21=False):
    """True if the row lies outside a max_x x max_y tile lot."""
    kind = values[0]
    if kind in (1, 4):  # only the centre counts
        reach = T21_PROP_REACH if is_t21 else 0
        x, z = ToTile(values[3]), ToTile(values[5])
        return not (-reach <= x <= max_x + reach and -reach <= z <= max_y + reach)
    if kind == 0:
        return (ToTile(values[6]) < 0 or ToTile(values[7]) < 0
                or ToTile(values[8]) > max_x or ToTile(values[9]) > max_y)
    if kind in (2, 5, 6, TRANSIT_OBJECT_TYPE):
        return not (0 <= ToTileOrigin(values[3]) < max_x and 0 <= ToTileOrigin(values[5]) < max_y)
    return False


def cardinal_label_points(half_x, half_y, margin, turns=0):
    """(label, x, y) round a lot in centred lot space, +y south; *turns* quarter turns of the lot against the city."""
    points = [(LEXFacingNorth, -1.0, -half_y - margin), (LEXFacingSouth, -1.0, half_y + margin),
              (LEXFacingEast, half_x + margin, -1.0), (LEXFacingWest, -half_x - margin, -1.0)]
    for _ in range(turns % 4):
        points = [(label, -y, x) for label, x, y in points]
    return tuple(points)


def fixed(value):
    """Metres as unsigned 16.16."""
    return ToUnsigned(value * 65536)


def box_of(row):
    return [ToCoord(value) for value in row[6:10]]


def set_box(row, box):
    """Write a [minx, miny, maxx, maxy] box and its centre."""
    row[3], row[5] = fixed((box[0] + box[2]) / 2), fixed((box[1] + box[3]) / 2)
    row[6:10] = map(fixed, box)


def union_box(rows):
    boxes = [box_of(row) for row in rows]
    if not boxes:
        return (None, None, None, None)
    minx, miny, maxx, maxy = zip(*boxes)
    return (min(minx), min(miny), max(maxx), max(maxy))


def center_on_tile(row):
    """Move a 1x1 tile object (16 m) to the tile that holds its position."""
    x, y = ((math.floor(ToCoord(row[i]) / 16.0) + 0.5) * 16.0 for i in (3, 5))
    set_box(row, (x - 8.0, y - 8.0, x + 8.0, y + 8.0))


def lot_rows(exemplar):
    """(property ID, row) of each lot object; the rows are the exemplar's own lists."""
    for prop_id in ROW_IDS:
        row = exemplar.GetProp(prop_id)
        if row is None:
            return
        yield prop_id, row


def find_row(exemplar, object_id):
    return next((row for _, row in lot_rows(exemplar) if row[11] == object_id), None)


def next_ids(exemplar):
    """(object ID, property ID) for a new lot object."""
    object_id, prop_id = 0, ROW_IDS.start - 1
    for prop_id, row in lot_rows(exemplar):
        object_id = max(object_id, row[11])
    return object_id + 1, prop_id + 1


def add_row(exemplar, definitions, prop_id, row):
    exemplar.AddTextProp(CreateAProp(definitions[prop_id], row[:]))


def turn_row(row, order, rot_func, center=None):
    """Turn a row about its own position, or about *center* (which also moves it); True if its box turned."""
    row[2] = (row[2] & 0xFFFFFFF0) + order[row[2] & 15]
    if row[0] not in (0, 1, 4):
        return False
    cx, cy = center or (ToCoord(row[3]), ToCoord(row[5]))
    x0, y0, x1, y1 = box_of(row)
    xs, ys = zip(*(rot_func(x - cx, y - cy) for x in (x0, x1) for y in (y0, y1)))
    if center:
        x, y = rot_func(ToCoord(row[3]) - cx, ToCoord(row[5]) - cy)
        row[3], row[5] = fixed(x + cx), fixed(y + cy)
    row[6:10] = map(fixed, (min(xs) + cx, min(ys) + cy, max(xs) + cx, max(ys) + cy))
    return True


def snap_offset(center, box, step):
    """(dx, dy) that puts the centre or the corner nearest to the grid onto it."""
    # Scaled by 10 so that decimal grid steps round as expected.
    step *= 10
    x0, y0, x1, y1 = (v * 10 for v in box)
    candidates = []
    for point in ((center[0] * 10, center[1] * 10), (x0, y0), (x0, y1), (x1, y0), (x1, y1)):
        snapped = [round(v / step) * step for v in point]
        candidates.append((math.dist(snapped, point), [(s - v) / 10.0 for s, v in zip(snapped, point)]))
    return tuple(min(candidates, key=lambda c: c[0])[1])


def snap_grid_points(width, depth, step):
    """Line end points of the snap grid, one step beyond the lot."""
    points = []
    y, x = -step, -step
    while True:
        points += [(-step, y), (width + step, y)]
        y += step
        if y > depth + step:
            break
    while True:
        points += [(x, -step), (x, depth + step)]
        x += step
        if x > width + step:
            return points


def take_snapshot(exemplar, is_t21):
    """(rows, {T21 rule property: local text or None}) for undo."""
    rows = [row[:] for _, row in lot_rows(exemplar)]
    rules = {}
    if is_t21:
        local = {p.id: p for p in exemplar.props}
        rules = {pid: local[pid].TextRep() if pid in local else None for pid in T21_RULE_PROPS}
    return rows, rules


def restore_snapshot(exemplar, definitions, snapshot):
    rows, rules = snapshot
    for pid, text in rules.items():
        exemplar.RemoveProp(pid)
        if text is not None:
            exemplar.AddTextProp(text)
    for prop_id in [p for p in ROW_IDS if exemplar.GetProp(p) is not None]:
        exemplar.RemoveProp(prop_id)
    for prop_id, row in zip(ROW_IDS, rows):
        add_row(exemplar, definitions, prop_id, row)
    exemplar.ReindexLotConfig()


# occupant group: (purpose, wealth or None to keep it); later entries win
_PURPOSES = {
    0x1000: ("R", None), 0x11010: ("R", 0), 0x11020: ("R", 1), 0x11030: ("R", 2), 0x1001: ("C", None),
    0x13110: ("CS", 0), 0x13120: ("CS", 1), 0x13130: ("CS", 2), 0x13320: ("CO", 1), 0x13330: ("CO", 2),
    0x1002: ("I", None), 0x14100: ("IR", 0), 0x14200: ("ID", 1), 0x14300: ("IM", 1), 0x14400: ("IHT", 2)}
_CAPACITY_KEYS = {
    ("R", 0): 0x1010, ("R", 1): 0x1020, ("R", 2): 0x1030, ("CS", 0): 0x3110, ("CS", 1): 0x3120,
    ("CS", 2): 0x3130, ("CO", 1): 0x3320, ("CO", 2): 0x3330, ("IR", 0): 0x4100, ("ID", 1): 0x4200,
    ("IM", 1): 0x4300, ("IHT", 2): 0x4400}


def purpose_wealth(groups, purpose, wealth):
    for group, (name, level) in _PURPOSES.items():
        if group in groups:
            purpose, wealth = name, wealth if level is None else level
    return purpose, wealth


def lot_stage(capacities, purpose, wealth, tiles, lot_stages):
    """Growth stage from the [key, value, ...] capacity list."""
    key = _CAPACITY_KEYS[purpose, wealth]
    try:
        capacity = capacities[capacities.index(key) + 1]
    except AttributeError:
        logger.exception("Capacity container has no index() method: %r (%s), key=%r",
                         capacities, type(capacities).__name__, key)
        raise
    except KeyError:
        logger.exception("Capacity key lookup failed: %r (%s), key=%r", capacities, type(capacities).__name__, key)
        raise
    ratios = lot_stages[purpose, wealth]
    ratio = capacity if purpose == "IR" else capacity / tiles
    return max((i + 2 for i, needed in enumerate(ratios) if ratio >= needed), default=1)
