"""Window-free data work of the main window."""
import datetime
import io
import logging
import os
import random
import re
import shutil
import struct
import xml.dom.minidom
from math import *  # noqa: F401,F403 -- category formulas are evaluated in this namespace
from pathlib import Path
from xml.sax.saxutils import quoteattr

from PIL import Image

from . import FSHConverter, config
from .ATCReader import ATC_PREVIEW_FRAME_MS, AVP
from .LotData import lot_stage, purpose_wealth
from .SC4BaseGame import MAXIS_LOCALE_ARCHIVE
from .SC4Constants import EXEMPLAR_TYPE, LTEXT_TYPE
from .SC4DataFunctions import LOT_CONFIG_PROPERTY_FIRST as ROW_FIRST
from .SC4DataFunctions import LOT_CONFIG_PROPERTY_LAST as ROW_LAST
from .SC4DataFunctions import readCategoryDef, rkt4_records
from .SC4DatTools import (COHORT_TYPE, CreateAProp, NoFreeIIDError, Prop, SC4Entry, SC4Exemplar, allocate_free_iid,
                          hex2str, write_entries_atomic)
from .SC4MenuScanner import EXEMPLAR_PATCH_GROUP, SUBMENU_BUTTON_GROUP, invalidate_menu_cache
from .SC4Resources import (Clamp, ConvertAPropToReadable, CreateAPropFromString, IsAChild, IsFromCategory,
                           conversion_target_kind, make_ltext_entry)
from .settings import *  # noqa: F401,F403
from .textutil import decode_sc4_text, encode_sc4_text
from .translation import *  # noqa: F401,F403
from .util import clamp_to_tile

try:
    import win32api
    import win32con
    HAS_WIN32 = True
except ImportError:
    HAS_WIN32 = False

logger = logging.getLogger(__name__)

# Group offsets of the per-language LTEXT variants, in namedLang order.
offsetGID = (0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 15, 16, 17, 18, 19, 20, 35)
LOT_GROUP = 0xA8FBD372
PIM_GROUP = 0x6A386D26
PNG_TYPE = 0x856DDBAC
FAMILY_GROUP = 1740496652
SEAPORT, AIRPORT, MUNICIPAL_AIRPORT = 0xCCB2391F, 0x0C8FBD1C, 0x0C8FBD30
AGRICULTURAL_FIELD, GROWABLE_RCI = 0x2CAA4E2A, 0xAC8FBB73
BUILDINGS_CATEGORY = 0x0C8FBB55
OCCUPANT_SIZE, FILLING_DEGREE, FAMILY = 0x27812810, 0x27812811, 662775920
CAPACITY, STAGE, OCCUPANT_GROUPS = 0x27812834, 0x27812837, 0xAA1DD396
RKT0, RKT1, RKT4 = 662775840, 662775841, 662775844
LOT_SIZE, SLOPE_BEFORE_FOUNDATION, ZONING, WEALTH, PURPOSE = (
    0x88EDC790, 0x88EDC792, 0x88EDC793, 0x88EDC795, 0x88EDC796)
UVNK, IDK, ITEM_NAME, ITEM_DESCRIPTION, ITEM_ICON = 0x8A416A99, 0xCA416AB5, 0x899AFBAD, 0x8A2602A9, 0x8A2602B8
LOT_RESOURCE_KEY = 0xEA260589
SUBMENUS, SUBMENU_PARENT, PATCH_TARGETS = 0xAA1DD399, 0x8A2602CA, 0x0062E78A
PURPOSE_IDS = {'R': 1, 'CS': 2, 'CO': 3, 'IM': 7, 'ID': 6, 'IHT': 8, 'IR': 5}
_APPEARANCE = (*range(0x27812820, 0x27812826), *range(0x27812920, 0x27812926), 0x49C9C93C, 0x6A845768)
LOT_DEFAULTS = {1246398704: (8,), 0x699B08A4: (0.0,), SLOPE_BEFORE_FOUNDATION: (90.0,), 0x88EDC798: (3379372341,),
                 0x88FCD877: (2299228948,), 0xE99B068C: (90.0,)}
_UNIT = 1048576  # lot object coordinates: one tile
_ATC_GIF_MAX_FRAMES = 120


def tgi_text(tgi):
    return '0x%08X 0x%08X 0x%08X' % tuple(tgi)


def prop_line(vdat, prop_id, values):
    return CreateAProp(vdat.properties[prop_id], values)


def text_line(vdat, prop_id, value):
    return CreateAPropFromString(vdat.properties[prop_id], value)


def time_id(*digit_range):
    """A random top hex digit from range(*digit_range), then the seconds since 2005-05-05."""
    elapsed = datetime.datetime.today() - datetime.datetime(2005, 5, 5, 21, 24, 15)
    seconds = elapsed.days * 86400 + elapsed.seconds
    return random.randrange(*digit_range) * 0x10000000 + (seconds & 0x0FFFFFFF)


def raw_entry(tgi, file_name, content):
    """A clean entry: the writers do not recompress it."""
    entry = SC4Entry(struct.pack('<IIIII', *tgi, 0, len(content)), 0, file_name)
    entry.content = entry.rawContent = content
    return entry


def new_entry(tgi, file_name, content):
    entry = raw_entry(tgi, file_name, content)
    entry.Maj()
    return entry


def new_exemplar(vdat, tgi, file_name, lines=(), signature='EQZT1###', content=None):
    """An entry with its parsed exemplar, built from property text *lines* or from exemplar *content*."""
    if content is None:
        content = '%s\r\nParentCohort=Key:{0x00000000,0x00000000,0x00000000}\r\nPropCount=0x%08x\r\n' % (
            signature, len(lines)) + '\r\n'.join(sorted(lines, key=lambda line: line[2:10]))
    entry = raw_entry(tgi, file_name, content)
    entry.exemplar = SC4Exemplar(entry, vdat)
    entry.exemplar.entry = entry
    return entry


def saved_exemplar(vdat, tgi, file_name, lines, cohort=False):
    entry = new_exemplar(vdat, tgi, file_name, signature='CQZT1###' if cohort else 'EQZT1###')
    for line in lines:
        entry.exemplar.AddTextProp(line)
    if cohort:
        entry.exemplar.sig = 'CQZB1###'
    entry.exemplar.Maj()
    return entry


def ltext_of(entry):
    entry.read_file(None, True, True)
    return decode_sc4_text(entry.content[4:])


def language_entries(vdat, key):
    """The LTEXT entry of each language offset of *key*, None where missing."""
    return [vdat.getEntry(key[0], key[1] + offset, key[2]) for offset in offsetGID]


def unused_output_path(folder, stem, extension):
    candidate = os.path.join(folder, stem + extension)
    index = 2
    while os.path.exists(candidate):
        candidate = os.path.join(folder, '%s_%d%s' % (stem, index, extension))
        index += 1
    return candidate


def safe_file_stem(name):
    return re.sub(r'[<>:"/\\|?*\x00-\x1F]+', '_', name).strip(' ._')[:80] or 'Converted_Building'


def load_order_key(path, scan_jobs):
    """The place of *path* in the load order of *scan_jobs* (see MainFrame.LoadDatas), or None if no job loads it.
    A file with a larger key wins a TGI."""
    target = os.path.normcase(os.path.abspath(path))
    found = None
    for index, (kind, name, recurse) in enumerate(scan_jobs):
        base = os.path.normcase(os.path.abspath(name))
        if kind == 'file':
            if base == target:
                found = (index, ())
            continue
        try:
            parts = os.path.relpath(target, base).split(os.sep)
        except ValueError:  # another drive
            continue
        if parts[0] != os.pardir and (recurse or len(parts) == 1):
            # VirtualDat loads the files of a folder before its subfolders, each sorted without case.
            found = (index, tuple((1, p.lower()) for p in parts[:-1]) + ((0, parts[-1].lower()),))
    return found


def model_state_choices(rkt4):
    """One 'Model #n' choice per state of an RKT4 value."""
    states = [state for state, _offset, _inner, _values in rkt4_records(rkt4 or ())]
    return [('Model #%d' % z, z) for z in range(max(states) + 1)] if states else []


# -- category rules ---------------------------------------------------------

def _chain(category):
    while category is not None:
        yield category
        category = category.parent


def _pairs(table):
    """(key, value) pairs of a DictWrapper, which has no items()."""
    return ((key, table[key]) for key in table.keys())


def _value_text(kind, value, int32_bits):
    if kind == 'Float32':
        return str(value)
    return hex2str(value, 64 if kind == 'Sint64' else int32_bits if kind.endswith('32') else 8)


def _category_lines(vdat, category, scope, volume, exemplar=None, emit=None):
    """Property lines of the category chain, the most specific category winning.
    With *exemplar* None a new exemplar is made and nothing is skipped for what it already has."""
    variables = {}
    for level in _chain(category):
        for name, formula in level.code:
            variables.setdefault(name, '(%s)' % formula)
    lines, done = [], set()

    def wanted(prop_id):
        return prop_id not in done and (emit is None or prop_id in emit)

    def add(prop_id, text):
        done.add(prop_id)
        lines.append(text_line(vdat, prop_id, text))

    for level in _chain(category):
        for prop_id, formula in _pairs(level.evalProperties):
            if (prop_id == FILLING_DEGREE and exemplar is not None) or not wanted(prop_id):
                continue
            code = formula
            try:
                previous = None
                while code != previous:
                    previous = code
                    for name, value in variables.items():
                        code = code.replace(name, value)
                values = eval(code, globals(), scope)
            except Exception:
                logger.exception('Error evaluating property %s\n  initial: %s\n  final: %s\n  variables: %s',
                                 hex2str(prop_id), formula, code, list(variables.items()))
                raise
            kind = vdat.properties[prop_id].Type
            add(prop_id, ','.join(_value_text(kind, v, 32)
                                  for v in (values if isinstance(values, tuple) else (values,))))
        for prop_id, template in _pairs(level.programProperties):
            if wanted(prop_id) and (exemplar is None or exemplar.GetProp(prop_id) is None):
                add(prop_id, str(template.replace('IID', '0x%08X' % scope.get('IID'))
                                 .replace('GID', '0x%08X' % scope.get('GID'))
                                 .replace('exemplarName', scope.get('exemplarName', ''))))
        for prop_id, value in _pairs(level.setProperties):
            # A localized key (UVNK, IDK) replaces the plain name or description.
            key = {ITEM_DESCRIPTION: UVNK, ITEM_NAME: IDK}.get(prop_id)
            if wanted(prop_id) and not (exemplar is not None and key and exemplar.GetProp(key)):
                add(prop_id, str(value))
        for paired, table in ((False, level.factorProperties), (True, level.pairedFactorProperties)):
            for prop_id, factors in _pairs(table):
                if not wanted(prop_id):
                    continue
                definition = vdat.properties[prop_id]
                parts = []
                for factor in factors:
                    if paired:
                        parts.append(factor[0])
                        factor = factor[1]
                    parts.append(_value_text(definition.Type, Clamp(definition, factor * volume), 8))
                add(prop_id, ','.join(parts))
    return sorted(lines, key=lambda line: line[2:10])


def _without_removed(category, lines):
    return [line for line in lines if str(line[2:10].upper()) not in category.removeProperties.values()]


def build_category_props_for_preset(virtual_dat, exemplar, category, scope, emit_prop_ids=None):
    """Sorted property text lines of *category* for *exemplar*, which stays unchanged: the caller adds the lines
    and removes category.removeProperties. *scope* holds the names the formulas use."""
    emit = None if emit_prop_ids is None else {int(prop_id) for prop_id in emit_prop_ids}
    lines = _without_removed(category, _category_lines(
        virtual_dat, category, scope, scope.get('volume', scope.get('Volume', 0)), exemplar, emit))
    for key, plain in ((UVNK, '899AFBAD'), (IDK, '8A2602A9')):
        if exemplar.GetProp(key) is not None:
            lines = [line for line in lines if str(line[2:10].upper()) != plain]
    return lines


def formula_scope(exemplar, size, filling_degree, lot_size, gid, iid, name):
    """*size* is Occupant Size: (width, height, depth)."""
    width, height, depth = size[:3]
    volume = height * width * depth * filling_degree
    return {'Height': height, 'height': height, 'Width': width, 'width': width, 'Depth': depth, 'depth': depth,
            'Volume': volume, 'volume': volume, 'LotSizeX': lot_size[0], 'LotSizeY': lot_size[1],
            'fillingDegree': filling_degree, 'IID': iid, 'GID': gid, 'exemplarName': name}


def recompute_scope(virtual_dat, exemplar, category, app_gid, filling_degree):
    name = exemplar.GetProp(32)
    lot_size = (1, 1)
    # Only ploppable buildings take the size of their lot.
    if (IsFromCategory(virtual_dat.categories[210746197], exemplar)
            and IsFromCategory(virtual_dat.categories[3431971885], exemplar)):
        lot = virtual_dat.FindLotFromBuilding(exemplar)
        if lot is not None:
            try:
                lot_size = tuple(lot.exemplar.GetProp(LOT_SIZE)[:2])
            except Exception:
                pass
    return formula_scope(exemplar, exemplar.GetProp(OCCUPANT_SIZE) or (0.0, 0.0, 0.0), filling_degree, lot_size,
                         app_gid, exemplar.entry.tgi[2], name[0] if name else "")


def _readable(vdat, prop):
    if prop is None:
        return ""
    try:
        return ConvertAPropToReadable(prop, vdat.properties[prop.id])
    except Exception:
        return prop.ToStr()


def _same_values(left, right):
    if left.typeValue != right.typeValue or len(left.values) != len(right.values):
        return False
    if left.typeValue == 2304:  # Float32
        return all(abs(float(a) - float(b)) <= 0.000001 for a, b in zip(left.values, right.values))
    return all(a == b for a, b in zip(left.values, right.values))


def _scalar_delta(definition, left, right):
    """-1, 0 or 1 for a change of one plain number, else None."""
    if (left is None or right is None or getattr(definition, "ShowAsHex", False)
            or left.typeValue not in (256, 768, 1792, 2048, 2304) or len(left.values) != 1 or len(right.values) != 1):
        return None
    change = float(right.values[0]) - float(left.values[0])
    return 0 if abs(change) <= 0.000001 else 1 if change > 0 else -1


def build_recompute_preview_rows(virtual_dat, exemplar, category, app_gid, filling_degree):
    """Dry run of a rebuild: one row dict per property."""
    scope = recompute_scope(virtual_dat, exemplar, category, app_gid, filling_degree)
    generated = {}
    for line in build_category_props_for_preset(virtual_dat, exemplar, category, scope):
        prop = Prop(line, False, exemplar)
        generated[prop.id] = (line, prop)
    current = {prop.id: prop for prop in exemplar.props}
    rows = []

    def add(prop_id, status, old, new, line=None, selected=True):
        try:
            definition = virtual_dat.properties[prop_id]
        except Exception:
            definition = None
        try:
            name = virtual_dat.properties[prop_id].Name
        except Exception:
            name = "0x%08X" % prop_id
        delta = _scalar_delta(definition, old, new)
        rows.append({"id": prop_id, "status": status, "name": name, "current": _readable(virtual_dat, old),
                     "recomputed": _readable(virtual_dat, new), "delta": delta,
                     "trend": {1: "\u2191", -1: "\u2193", 0: "="}.get(delta, ""), "line": line, "selected": selected})

    def compare(prop_id, line, prop):
        old = current.get(prop_id)
        if old is None:
            add(prop_id, recomputePreviewStatusAdd, None, prop, line)
        elif _same_values(old, prop):
            add(prop_id, recomputePreviewStatusSame, old, prop, line, False)
        else:
            add(prop_id, recomputePreviewStatusUpdate, old, prop, line)

    # The rules do not emit Filling Degree; a row makes accepting the preview store the tried value.
    line = text_line(virtual_dat, FILLING_DEGREE, str(filling_degree))
    compare(FILLING_DEGREE, line, Prop(line, False, exemplar))
    for prop_id in sorted(generated):
        if prop_id != FILLING_DEGREE:
            compare(prop_id, *generated[prop_id])
    for prop_id in sorted(category.removeProperties.keys()):
        if current.get(prop_id) is not None:
            add(prop_id, recomputePreviewStatusRemove, current[prop_id], None, None, False)
    return rows


# -- new descriptions and lots ------------------------------------------------

def description_exemplar(vdat, name, rtk, bbox, category, gid, folder, filling=None):
    """The unsaved building or prop exemplar for a model; *bbox* is (width, height, depth) in metres."""
    iid = time_id(1, 15, 2)
    extension = '._LooseDesc' if IsAChild(category, 3431971885) else '.SC4Desc'
    path = os.path.join(folder, '%s-0x%08x-0x%08x-0x%08x%s' % (name, EXEMPLAR_TYPE, gid, iid, extension))
    height = round(bbox[1], 4)
    width = round(clamp_to_tile(bbox[0]), 4)
    depth = round(clamp_to_tile(bbox[2]), 4)
    scope = formula_scope(None, (width, height, depth), 0.5 if filling is None else filling[0], (1, 1), gid, iid,
                          str(name))
    lines = _category_lines(vdat, category, scope, scope['volume'])
    created = {int(line[:10], 16) for line in lines}
    lines.append(text_line(vdat, 32, str(name)))
    if OCCUPANT_SIZE not in created:
        lines.append(prop_line(vdat, OCCUPANT_SIZE, (width, height, depth)))
    try:
        rtk = tuple(rtk)
    except Exception:
        logger.error('Failed to convert whatRTK: %r', rtk)
        raise
    key = RKT1 if rtk in vdat.standardModelsDict else RKT0
    if key not in created:
        lines.append(prop_line(vdat, key, rtk))
    return new_exemplar(vdat, (EXEMPLAR_TYPE, gid, iid), path, _without_removed(category, lines))


def description_texts(entry, name):
    """Placeholder LTEXT entries for the localized keys of a new description."""
    texts = []
    for key, label in ((UVNK, 'Name of the building'), (IDK, 'Description of the building')):
        tgi = entry.exemplar.GetProp(key)
        if tgi is not None and tgi != [0, 0, 0]:
            text = label + str(name)
            texts.append(raw_entry(tgi, entry.fileName, struct.pack('<HH', len(text), 4096) + encode_sc4_text(text)))
    return texts


def plop_lot_configuration(category_matches):
    """(growth stage, zone type, wealth types) of a new ploppable lot."""
    stages, zoning, wealth = (), 15, (0,)
    if category_matches(SEAPORT):
        stages, zoning = [(SEAPORT + n + 1, n) for n in range(1, 16)], 12
    elif category_matches(MUNICIPAL_AIRPORT):
        stages = [(0x7FF36953, 1), *((MUNICIPAL_AIRPORT + n, n) for n in range(2, 16))]
        zoning, wealth = 11, (1, 2, 3)
    elif category_matches(AIRPORT):
        stages = zip((0x0C8FBD21, 0x0C8FBD22, 0x0C8FBD23, 0x0C8FBD47, 0x0C8FBD49, 0x0C8FBD4C), (1, 2, 3) * 2)
        zoning, wealth = 11, (1, 2, 3)
    return next((value for category, value in stages if category_matches(category)), 255), zoning, wealth


def can_create_growable_lot(category_matches, entry_type):
    return entry_type == EXEMPLAR_TYPE and (category_matches(AGRICULTURAL_FIELD) or category_matches(GROWABLE_RCI))


def lot_lines(vdat, name, stage, size, zoning, wealth, purpose, overrides):
    """Lines of a new lot except its objects; *overrides* replaces values of LOT_DEFAULTS."""
    values = {16: (16,), STAGE: (stage,), 0x88EDC789: (2,), LOT_SIZE: size, ZONING: zoning, WEALTH: wealth,
              PURPOSE: (purpose,), 0xCBE243F7: (1,), **LOT_DEFAULTS, **overrides}
    return [text_line(vdat, 32, str(name))] + [prop_line(vdat, key, value) for key, value in values.items()]


def lot_object_lines(vdat, width, depth, building, object_id, building_id, texture):
    """The centred building row and one base texture row per tile; *building* is (width, depth) in tiles."""
    spans = [(size / 2.0, part / 2.0) for size, part in zip((width, depth), building)]
    (x, half_x), (y, half_y) = spans
    rows = [[0, 0, 2, int(x * _UNIT), 0, int(y * _UNIT), int((x - half_x) * _UNIT), int((y - half_y) * _UNIT),
             int((x + half_x) * _UNIT), int((y + half_y) * _UNIT), 0, object_id, building_id]]
    for h in range(depth):
        for w in range(width):
            left, top = w * _UNIT, h * _UNIT
            rows.append([2, 0, 0, left + _UNIT // 2, 0, top + _UNIT // 2, left, top, left + _UNIT, top + _UNIT, 0,
                         object_id + len(rows), texture])
    return [prop_line(vdat, ROW_FIRST + i, row) for i, row in enumerate(rows)]


def max_slopes(vdat, lot_width, lot_depth, width, height, depth):
    """(maximum slope before a foundation, maximum slope allowed) from the lot creation formulas."""
    scope = {'LotSizeX': lot_width, 'LotSizeY': lot_depth, 'lotwidth': lot_width, 'lotdepth': lot_depth,
             'Width': width, 'Height': height, 'Depth': depth}
    return (eval(vdat.MaxSlopeBeforeLotFoundation, globals(), dict(scope)),
            eval(vdat.MaxSlopeAllowed, globals(), dict(scope)))


def lot_config_rows(exemplar):
    rows = exemplar.GetPropRange(ROW_FIRST, ROW_LAST + 1)
    return [(prop_id, list(values)) for prop_id, values in sorted(rows.items())]


def lot_building_rows(exemplar):
    return [(prop_id, values) for prop_id, values in lot_config_rows(exemplar) if values and values[0] == 0]


def non_building_lot_object_rows(props, row_offset=3):
    return [row_offset + index for index, prop in enumerate(props)
            if ROW_FIRST <= prop.id <= ROW_LAST and prop.values and prop.values[0] != 0]


def converted_lot_row_values(rows, building_iid, preserve_transit_switches):
    """(rows with the building swapped, number of dropped transit switch rows)."""
    converted, buildings, removed = [], 0, 0
    for prop_id, values in rows:
        values = list(values)
        if values and values[0] == 0:
            if len(values) <= 12:
                raise ValueError('The lot building row is shorter than 13 values.')
            values[12] = building_iid
            buildings += 1
        if values and values[0] == 7 and not preserve_transit_switches:
            removed += 1
            continue
        converted.append((prop_id, values))
    if buildings != 1:
        raise ValueError('Conversion requires exactly one type-0 building row; found %d.' % buildings)
    return converted, removed


# -- lot and building conversion ----------------------------------------------

def _converted_building(vdat, source, category, name, tgi, lot_size, file_name, gid):
    """Fresh target rules around the appearance of *source*."""
    size = source.GetProp(OCCUPANT_SIZE)
    if size is None or len(size) < 3:
        raise ValueError(convertBuildingMissingOccupantSize)
    filling = source.GetProp(FILLING_DEGREE)
    filling = float(filling[0]) if filling else 0.5
    entry = new_exemplar(vdat, tgi, file_name)
    exemplar = entry.exemplar
    exemplar.AddTextProp(text_line(vdat, 32, name))
    exemplar.AddTextProp(prop_line(vdat, OCCUPANT_SIZE, tuple(size)))
    exemplar.AddTextProp(prop_line(vdat, FILLING_DEGREE, (filling,)))
    scope = formula_scope(None, size, filling, (int(lot_size[0]), int(lot_size[1])), gid, tgi[2], name)
    for prop_id in category.removeProperties.keys():
        exemplar.RemoveProp(prop_id)
    for line in build_category_props_for_preset(vdat, exemplar, category, scope):
        exemplar.AddTextProp(line)
    # The visual model is copied after the rules, so a reskin stays a reskin.
    for prop_id in _APPEARANCE:
        values = source.GetProp(prop_id)
        if values is not None and prop_id in vdat.properties:
            exemplar.AddTextProp(prop_line(vdat, prop_id, tuple(values)))
    exemplar.Maj()
    return entry


def _conversion_lot_values(vdat, building, category, lot_size):
    """(target kind, property values to set on the converted lot)."""
    kind = conversion_target_kind(category)
    extra = {}
    if kind == 'ploppable':
        stage, zoning, wealth = plop_lot_configuration(lambda ident: IsAChild(category, ident))
        zoning, purpose = (zoning,), 0
        if IsAChild(category, SEAPORT):
            extra = {SLOPE_BEFORE_FOUNDATION: (0.0,)}
    elif kind != 'growable':
        raise ValueError(convertBuildingUnsupportedCategory)
    else:
        if IsAChild(category, AGRICULTURAL_FIELD):
            stage, purpose, level = 1, 'IR', 0
        else:
            purpose, level = purpose_wealth(building.GetProp(OCCUPANT_GROUPS), "N", -1)
            stage = lot_stage(building.GetProp(CAPACITY), purpose, level,
                              int(lot_size[0]) * int(lot_size[1]), vdat.lotStages)
        if purpose not in PURPOSE_IDS:
            raise ValueError(convertBuildingUnsupportedPurpose % purpose)
        zoning = tuple(vdat.ComputeZoning(purpose, building.GetProp(OCCUPANT_SIZE)[1]))
        stage, wealth, purpose = int(stage), (int(level) + 1,), PURPOSE_IDS[purpose]
    return kind, {STAGE: (stage,), ZONING: zoning, WEALTH: tuple(wealth), PURPOSE: (purpose,), **extra}


def _converted_lot(vdat, source, building_iid, kind, values, name, tgi, file_name, override):
    entry = new_exemplar(vdat, tgi, file_name, content=source.Rep())
    exemplar = entry.exemplar
    rows = lot_config_rows(source)
    keep_switches = kind == 'ploppable'
    converted, _removed = converted_lot_row_values(rows, building_iid, keep_switches)
    if not keep_switches:
        switches = [prop_id for prop_id, row in rows if row and row[0] == 7]
        local = {prop.id for prop in source.props}
        if any(prop_id not in local for prop_id in switches):
            raise ValueError(convertBuildingInheritedTransitSwitches)
        for prop_id in switches:
            exemplar.RemoveProp(prop_id)
    for prop_id, row in converted:
        if row and row[0] == 0:
            exemplar.AddTextProp(prop_line(vdat, prop_id, tuple(row)))
    exemplar.AddTextProp(text_line(vdat, 32, name))
    for prop_id, value in values.items():
        exemplar.AddTextProp(prop_line(vdat, prop_id, value))
    if not override:
        exemplar.RemoveProp(0x88EDC791)  # lot family: a clone is independent
    exemplar.Maj()
    return entry


def _ltext_copies(vdat, source_key, target_key, file_name):
    if not source_key or len(source_key) < 3 or source_key[0] != LTEXT_TYPE:
        return []
    copies = []
    for offset in offsetGID:
        source = vdat.getEntry(source_key[0], source_key[1] + offset, source_key[2])
        if source is None:
            continue
        state = source.rawContent, getattr(source, 'content', None), source.compressed
        if state[1] is None:
            source.read_file(None, True, True)
        copies.append(new_entry((target_key[0], target_key[1] + offset, target_key[2]), file_name,
                                bytes(source.content)))
        if state[1] is None:
            source.rawContent, source.content, source.compressed = state
    return copies


def _finish_building_texts(vdat, source, entry, file_name, override):
    exemplar = entry.exemplar
    copies = []
    for key_prop, plain_prop, group in ((UVNK, ITEM_NAME, PIM_GROUP), (IDK, ITEM_DESCRIPTION, entry.tgi[1])):
        key = source.GetProp(key_prop)
        if key and tuple(key) != (0, 0, 0):
            target = tuple(key)
            if override:
                copies += _ltext_copies(vdat, key, target, file_name)
            elif key[0] == LTEXT_TYPE:
                proposed = (key[0], group, entry.tgi[2])
                found = _ltext_copies(vdat, key, proposed, file_name)
                if found:
                    target = proposed
                    copies += found
            exemplar.AddTextProp(prop_line(vdat, key_prop, target))
            exemplar.RemoveProp(plain_prop)
        else:
            exemplar.RemoveProp(key_prop)
            plain = source.GetProp(plain_prop)
            if plain is None and plain_prop == ITEM_NAME:
                plain = exemplar.GetProp(32)
            if plain is not None:
                exemplar.AddTextProp(prop_line(vdat, plain_prop, tuple(plain)))
    exemplar.Maj()
    return copies


def free_iid(vdat, tgi_prefixes, candidate_factory=None, forbidden_ids=None):
    try:
        return allocate_free_iid(vdat, tgi_prefixes, candidate_factory, forbidden_ids)
    except NoFreeIIDError:
        raise RuntimeError(convertBuildingNoFreeIID) from None


def conversion_pair_tgis(building_tgi, lot_tgi, author_gid, override, new_iid=None):
    """An override keeps both identities; a clone gets a fresh IID."""
    if override:
        return tuple(building_tgi), tuple(lot_tgi)
    if new_iid is None:
        raise ValueError('A new independent conversion requires a fresh IID.')
    return ((EXEMPLAR_TYPE, int(author_gid), int(new_iid)), (EXEMPLAR_TYPE, LOT_GROUP, int(new_iid)))


def conversion_filename_stem(template, *, name, source, category, gid, building_iid, lot_iid):
    values = {'name': str(name), 'source': str(source), 'category': str(category)}
    for key, value in (('gid', gid), ('building_iid', building_iid), ('lot_iid', lot_iid)):
        values[key] = '%08X' % (int(value) & 0xFFFFFFFF)
    try:
        rendered = str(template).format_map(values).strip()
    except KeyError as exc:
        raise ValueError(convertBuildingUnknownFilenamePlaceholder % exc.args[0]) from exc
    except ValueError as exc:
        raise ValueError(convertBuildingInvalidFilenameTemplate % exc) from exc
    root, extension = os.path.splitext(rendered)
    return safe_file_stem(root if extension.casefold() in ('.dat', '.sc4lot') else rendered)


def override_output_directory(plugins_root, configured_directory, create=True):
    root = Path(plugins_root).resolve()
    configured = Path(str(configured_directory).strip() or '.')
    if configured.is_absolute():
        raise ValueError(convertBuildingOverrideDirectoryRelative)
    target = (root / configured).resolve()
    if target != root and root not in target.parents:
        raise ValueError(convertBuildingOverrideDirectoryOutside)
    if create:
        target.mkdir(parents=True, exist_ok=True)
    return str(target)


def source_building_candidates(vdat, lot_exemplar, preferred_exemplar=None):
    """Descriptors of the building of a lot, or of the members of its building family."""
    rows = lot_building_rows(lot_exemplar)
    if len(rows) != 1 or len(rows[0][1]) <= 12:
        return []
    ident = rows[0][1][12]

    def buildings(category, match=lambda desc: True):
        return [desc for desc in (category.descriptors if category is not None else ())
                if desc.exemplar.entry.tgi[0] == EXEMPLAR_TYPE and match(desc) and desc.exemplar.GetProp(16) == [2]]

    candidates = (buildings(vdat.categories.get(BUILDINGS_CATEGORY), lambda d: d.exemplar.entry.tgi[2] == ident)
                  or buildings(vdat.categories.get(ident)))
    unique = {desc.exemplar.entry.tgi: desc for desc in candidates}
    result = sorted(unique.values(), key=lambda desc: (desc.name.casefold(), desc.exemplar.entry.tgi))
    if preferred_exemplar is not None:
        result.sort(key=lambda desc: desc.exemplar is not preferred_exemplar)
    return result


def build_conversion(vdat, building, lot_exemplar, selection, override, gid, plugins_root):
    """Entries of the converted pair and their file; nothing is written. *building* is the source descriptor."""
    category, name = selection['category'], selection['name']
    lot_size = lot_exemplar.GetProp(LOT_SIZE)
    if lot_size is None or len(lot_size) < 2:
        raise ValueError(convertBuildingMissingLotSize)
    new_iid = None
    if not override:
        prefixes = [(EXEMPLAR_TYPE, gid), (EXEMPLAR_TYPE, LOT_GROUP), (PNG_TYPE, PIM_GROUP)]
        prefixes += [(LTEXT_TYPE, group + offset) for group in (PIM_GROUP, gid) for offset in offsetGID]
        new_iid = free_iid(vdat, prefixes)
    building_tgi, lot_tgi = conversion_pair_tgis(building.exemplar.entry.tgi, lot_exemplar.entry.tgi, gid,
                                                 override, new_iid)
    options = config.load_conversion()
    stem = conversion_filename_stem(
        options['OverrideLotBuildingFilename' if override else 'ConvertedLotBuildingFilename'],
        name=name, source=building.name, category=category.Name, gid=gid,
        building_iid=building_tgi[2], lot_iid=lot_tgi[2])
    if override:
        folder = override_output_directory(plugins_root, options['OverrideOutputDirectory'])
        file_name = unused_output_path(folder, stem, '.dat')
    else:
        file_name = unused_output_path(plugins_root, stem, '.SC4Lot')
    building_entry = _converted_building(vdat, building.exemplar, category, name, building_tgi, lot_size,
                                         file_name, gid)
    kind, values = _conversion_lot_values(vdat, building_entry.exemplar, category, lot_size)
    if kind != selection['target_kind']:
        raise ValueError(convertBuildingUnsupportedCategory)
    lot_entry = _converted_lot(vdat, lot_exemplar, building_tgi[2], kind, values, name, lot_tgi, file_name,
                               override)
    entries = [building_entry, lot_entry]
    entries += _finish_building_texts(vdat, building.exemplar, building_entry, file_name, override)
    icon_iid = None
    if kind == 'ploppable':
        source_icon = building.exemplar.GetProp(ITEM_ICON)
        icon_iid = source_icon[0] if override and source_icon else lot_tgi[2]
        for prop_id, value in ((0x6A871B82, building_tgi[2]), (ITEM_ICON, icon_iid), (LOT_RESOURCE_KEY, lot_tgi[2])):
            building_entry.exemplar.AddTextProp(prop_line(vdat, prop_id, (value,)))
        building_entry.exemplar.Maj()
    return {'entries': entries, 'building': building_entry, 'lot': lot_entry, 'file': file_name,
            'tgis': (building_tgi, lot_tgi), 'icon_iid': icon_iid, 'kind': kind}


def remove_descriptors_for_tgis(vdat, tgis):
    tgis = set(tgis)
    for category in vdat.categories.values():
        category.descriptors[:] = [desc for desc in category.descriptors if desc.tgi not in tgis]


def publish_new_entries(vdat, entries):
    """Index written entries. Cohorts are listed only at load time otherwise, so add the new ones here."""
    vdat.addEntries(entries, None, False, False)
    cohorts = getattr(vdat, 'cohorts', None)
    if isinstance(cohorts, list):
        known = {id(entry) for entry in cohorts}
        cohorts.extend(e for e in entries if e.tgi[0] == COHORT_TYPE and id(e) not in known)
    invalidate_menu_cache(vdat)


# -- submenus -------------------------------------------------------------------

def used_occupant_group_ids(vdat):
    """Occupant Group IDs that a new submenu button must not take."""
    used = set()

    def collect(values):
        for value in values:
            try:
                used.add(int(value) & 0xFFFFFFFF)
            except (TypeError, ValueError):
                pass

    definition = getattr(vdat, 'properties', {}).get(OCCUPANT_GROUPS)
    collect(getattr(definition, 'Options', {}) or {})
    for entry in getattr(vdat, 'allEntries', ()) or ():
        exemplar = getattr(entry, 'exemplar', None)
        if exemplar is not None:
            try:
                collect(exemplar.GetProp(OCCUPANT_GROUPS) or ())
            except Exception:
                pass
    return used


def submenu_button_entries(vdat, result, file_name, gid):
    """Icon, LTEXT and exemplar entries of a new submenu button from the dialog *result*."""
    iid = result.button_id
    name_key, description_key = (LTEXT_TYPE, PIM_GROUP, iid), (LTEXT_TYPE, gid, iid)
    png = io.BytesIO()
    result.icon_image.save(png, 'PNG')
    entries = [new_entry((PNG_TYPE, PIM_GROUP, iid), file_name, png.getvalue()),
               make_ltext_entry(*name_key, result.name, file_name)]
    lines = [prop_line(vdat, key, value) for key, value in (
        (16, (0x28,)), (ITEM_ICON, (iid,)), (0x8A2602B9, (result.item_order,)), (0x8A2602BB, (iid,)),
        (SUBMENU_PARENT, (result.parent_id,)), (0x8A2602CC, (1,)), (UVNK, name_key))]
    lines.append(text_line(vdat, 32, result.name))
    if result.description:
        entries.append(make_ltext_entry(*description_key, result.description, file_name))
        lines.append(prop_line(vdat, IDK, description_key))
    entries.append(saved_exemplar(vdat, (EXEMPLAR_TYPE, SUBMENU_BUTTON_GROUP, iid), file_name, lines))
    return entries


def writable(path):
    return bool(path) and os.path.isfile(path) and os.access(path, os.W_OK)


def next_backup_path(file_name):
    candidate, suffix = file_name + '.bak', 1
    while os.path.exists(candidate):
        candidate = file_name + '.bak.%d' % suffix
        suffix += 1
    return candidate


def plan_exemplar_submenu_updates(targets, submenu_id, removals=()):
    """({package: targets}, [(target, reason)]) for direct membership changes."""
    packages, skipped = {}, []
    for adding, group in ((True, targets), (False, removals)):
        for target in group:
            if target.kind != 'building':
                skipped.append((target, 'unsupported'))
            elif (submenu_id in (target.exemplar.GetProp(SUBMENUS) or ())) == adding:
                skipped.append((target, 'present' if adding else 'absent'))
            elif not writable(target.exemplar.entry.fileName):
                skipped.append((target, 'unwritable'))
            else:
                packages.setdefault(target.exemplar.entry.fileName, []).append(target)
    return packages, skipped


def _set_submenus(vdat, exemplar, values):
    if values:
        exemplar.AddTextProp(prop_line(vdat, SUBMENUS, tuple(values)))
    else:
        exemplar.RemoveProp(SUBMENUS)
    exemplar.Maj()


def remove_submenu_membership(vdat, exemplar, submenu_id):
    _set_submenus(vdat, exemplar, sorted(set(exemplar.GetProp(SUBMENUS) or ()) - {submenu_id}))


def execute_exemplar_submenu_updates(vdat, packages, submenu_id, create_backups=True, remove_tgis=()):
    """(updated targets, [(file, error)], backups); a failed package gets its old values back."""
    updated, failures, backups = [], [], []
    removing = set(remove_tgis)
    for file_name, targets in packages.items():
        originals = [(t, tuple(t.exemplar.GetProp(SUBMENUS) or ())) for t in targets]
        try:
            for target, old in originals:
                if target.tgi in removing:
                    remove_submenu_membership(vdat, target.exemplar, submenu_id)
                else:
                    _set_submenus(vdat, target.exemplar, sorted(set(old) | {submenu_id}))
            entries = list(vdat.LoadedEntriesOfFile(file_name))
            if not entries:
                raise ValueError('Package has no indexed entries')
            if create_backups:
                backup = next_backup_path(file_name)
                shutil.copy2(file_name, backup)
                backups.append(backup)
            # Untouched siblings must not be recompressed by the rewrite.
            write_entries_atomic(file_name, entries, bRecompress=False)
            updated.extend(targets)
        except Exception as exc:
            logger.exception('Could not update submenu membership in %s', file_name)
            for target, old in originals:
                _set_submenus(vdat, target.exemplar, old)
            failures.append((file_name, str(exc)))
    invalidate_menu_cache(vdat)
    return updated, failures, backups


def remove_patch_submenu_member(vdat, menu_id, target_tgi):
    """Take *target_tgi* out of every writable patch cohort of *menu_id*; returns how many changed."""
    pair = (int(target_tgi[1]) & 0xFFFFFFFF, int(target_tgi[2]) & 0xFFFFFFFF)
    touched = 0
    for entry in list(getattr(vdat, 'cohorts', ()) or ()):
        tgi = tuple(getattr(entry, 'tgi', ()) or ())
        if len(tgi) < 2 or (int(tgi[1]) & 0xFFFFFFFF) != EXEMPLAR_PATCH_GROUP:
            continue
        exemplar = getattr(entry, 'exemplar', None)
        if exemplar is None:
            continue
        menus = exemplar.GetProp(SUBMENUS) or exemplar.GetProp(SUBMENU_PARENT) or ()
        if menu_id not in {int(v) & 0xFFFFFFFF for v in menus}:
            continue
        flat = [int(v) & 0xFFFFFFFF for v in exemplar.GetProp(PATCH_TARGETS) or ()]
        pairs = list(zip(flat[::2], flat[1::2]))
        file_name = entry.fileName
        if pair not in pairs or not writable(file_name):
            continue
        remaining = tuple(v for other in pairs if other != pair for v in other)
        entries = list(vdat.LoadedEntriesOfFile(file_name))
        if remaining:
            exemplar.AddTextProp(prop_line(vdat, PATCH_TARGETS, remaining))
            exemplar.Maj()
            write_entries_atomic(file_name, entries, bRecompress=False)
        else:
            others = [e for e in entries if e is not entry]
            if others:
                write_entries_atomic(file_name, others, bRecompress=False)
            else:
                os.unlink(file_name)
            vdat.RemoveEntry(entry)
        touched += 1
    if touched:
        invalidate_menu_cache(vdat)
    return touched


# -- families -------------------------------------------------------------------

def family_cohorts(vdat, family):
    """(the cohort of the standard TGI or None, candidate cohorts of the family)."""
    iid = family + 0x10000000 & 0xFFFFFFFF
    chosen = vdat.getEntry(COHORT_TYPE, FAMILY_GROUP, iid)
    return chosen, [chosen] if chosen is not None else vdat.getEntries(COHORT_TYPE, 0, iid, gMask=0)


def load_cohort_exemplar(vdat, cohort):
    if 'exemplar' in cohort.__dict__:
        return True
    try:
        cohort.read_file(None, True, True)
        cohort.exemplar = SC4Exemplar(cohort, vdat)
        cohort.rawContent = cohort.content = None
        return True
    except Exception:
        logger.debug('Unable to load family cohort exemplar 0x%08X 0x%08X 0x%08X from %s', *cohort.tgi,
                     cohort.fileName, exc_info=True)
        return False


def family_category(vdat, family):
    """(new category of an unknown family or None, its cohort to list or None)."""
    chosen, candidates = family_cohorts(vdat, family)
    if chosen is not None:
        chosen.cats = [4089082401]
    name, named = '0x%08X' % family, False
    for cohort in candidates:
        if load_cohort_exemplar(vdat, cohort):
            title = cohort.exemplar.GetProp(32)
            if title is not None:
                name, named, chosen = title[0] + ' - [0x%08X]' % family, True, cohort
                break
    if not named:
        builtin = vdat.builtin_family_names.get(family)
        if builtin:
            name, named = builtin + ' - [0x%08X]' % family, True
    try:
        node = xml.dom.minidom.parseString(
            '<?xml version="1.0" encoding="UTF-8"?><CATEGORY Name=%s ID="%s" ParentID="%s"></CATEGORY>' % (
                quoteattr(name), hex2str(family), hex2str(4089086497 if named else 4089087265))).documentElement
    except Exception:
        logger.warning('Problem with family %s 0x%08X', name, family, exc_info=True)
        return None, None
    return readCategoryDef(node), chosen if named else None


# -- models, game folders and thumbnails -------------------------------------------

def model_occupant_bbox(model):
    """(width, height, depth) of the largest readable mesh of *model*, or None."""
    if model is None:
        return None
    meshes = getattr(model, 's3dMeshes', None) or []
    candidates = []
    if len(meshes) >= 5:  # zoom 5 first: the normal best-fit mesh
        if not isinstance(meshes[4], list):
            candidates.append(meshes[4])
        elif meshes[4]:
            candidates.append(meshes[4][0])
    for group in meshes:
        candidates.extend(group if isinstance(group, list) else [group])
    candidates.append(getattr(model, 'mainMesh', None))
    seen, best, best_volume = set(), None, -1
    for mesh in candidates:
        entry = getattr(mesh, 'entry', None)
        key = getattr(entry, 'tgi', id(mesh))
        if mesh is None or key in seen:
            continue
        seen.add(key)
        if entry is None:
            continue
        try:
            mesh.ReadFile()
            box = (mesh.bboxX, mesh.bboxY, mesh.bboxZ)
        except Exception:
            logger.exception('Failed to read S3D bounds for %r', key)
            continue
        if box[0] * box[1] * box[2] > best_volume:
            best, best_volume = box, box[0] * box[1] * box[2]
    return best


def existing_unique_paths(paths):
    found = {}
    for path in paths:
        if path and os.path.isdir(path):
            found.setdefault(os.path.normcase(os.path.normpath(path)), os.path.normpath(path))
    return list(found.values())


def common_sc4_install_folders():
    roots = [os.environ[name] for name in ('ProgramFiles(x86)', 'ProgramFiles', 'ProgramW6432')
             if os.environ.get(name)]
    galaxy = os.path.join('GOG Galaxy', 'Games')
    relative = [os.path.join('Maxis', 'SimCity 4'), os.path.join('Maxis', 'SimCity 4 Deluxe'),
                'SimCity 4 Deluxe Edition', 'SimCity 4 Deluxe',
                os.path.join('Steam', 'steamapps', 'common', 'SimCity 4 Deluxe')]
    relative += [os.path.join(store, name) for store in (galaxy, 'GOG Games')
                 for name in ('SimCity 4 Deluxe Edition', 'SimCity 4 Deluxe')]
    return existing_unique_paths(os.path.join(root, rel) for root in roots for rel in relative)


def _registry_values(subkey, name):
    """The value of HKLM\\subkey as each registry view gives it."""
    if not HAS_WIN32:
        return
    access_modes = [0]
    for flag_name in ('KEY_WOW64_32KEY', 'KEY_WOW64_64KEY'):
        flag = getattr(win32con, flag_name, None)
        if flag is not None:
            access_modes.append(win32con.KEY_READ | flag)
    for access in access_modes:
        try:
            key = win32api.RegOpenKeyEx(win32con.HKEY_LOCAL_MACHINE, subkey, 0, access)
            yield win32api.RegQueryValueEx(key, name)[0]
        except Exception:
            pass


def sc4_install_folder_from_registry():
    for value in _registry_values('SOFTWARE\\Maxis\\SimCity 4', 'Install Dir'):
        folder = str(value)
        if folder and os.path.isdir(folder):
            return os.path.normpath(folder)
    return ''


def user_group_id_from_registry():
    return next(_registry_values('SOFTWARE\\Maxis\\SimCity 4\\Tools', 'User Group ID'), None)


def maxis_locale_file():
    """The Maxis locale DAT for the game language, relative to the install folder."""
    language = 1
    if HAS_WIN32:
        try:
            key = win32api.RegOpenKeyEx(win32con.HKEY_LOCAL_MACHINE, 'SOFTWARE\\Maxis\\SimCity 4\\1.0')
            language = win32api.RegQueryValueEx(key, 'Language')[0]
        except Exception:
            pass
    names = ('English French German Italian Spanish Swedish Finnish Dutch Danish Portgese Czech Hebrew Greek '
             'Japanese Korean Russian SChinese TChinese UKEnglsh Polish Thai Norwgian').split()
    return os.path.join(dict(enumerate(names, 1)).get(language, 'English'), MAXIS_LOCALE_ARCHIVE)


def generate_atc_thumbnail(virtual_dat, atc, dest_path):
    """Save frame 0 of an animated prop as 64 and 128 px thumbnails, plus a looping GIF if it animates."""
    atc.read_file()
    if atc.fsh_tgi is None or atc.avp_iids is None or atc.avp_tid is None:
        return
    avp_iid = next((i for i in reversed(atc.avp_iids) if i), 0)  # last set zoom has the largest frame
    if not avp_iid:
        return
    avp_entry = virtual_dat.getEntry(atc.avp_tid, atc.avp_gid, avp_iid)
    fsh_entry = virtual_dat.getEntry(*atc.fsh_tgi)
    if avp_entry is None or fsh_entry is None:
        return
    avp = AVP(avp_entry, 256)
    if not avp.chunks:
        return
    plane, (x, y), (w, h), _hotspot = avp.chunks[0]
    if w <= 0 or h <= 0:
        return
    fsh_entry.read_file(None, True, True)
    try:
        layers, has_alpha, img, alpha, size = FSHConverter.decodeFSH(fsh_entry.content)
    finally:
        fsh_entry.content = fsh_entry.rawContent = None
    pixels = size[0] * size[1]
    cache = {}

    def crop(fx, fy, frame_plane):
        left, top = max(0, min(size[0], fx)), max(0, min(size[1], fy))
        right, bottom = max(left, min(size[0], fx + w)), max(top, min(size[1], fy + h))
        if right <= left or bottom <= top:
            return None
        index = frame_plane if 0 <= frame_plane < layers else 0
        if index not in cache:
            layer = Image.frombytes('RGB', size, img[index * pixels * 3:(index + 1) * pixels * 3])
            if has_alpha:  # the grey of the S3D thumbnails behind it
                mask = Image.frombytes('L', size, alpha[index * pixels:(index + 1) * pixels])
                layer = Image.composite(layer, Image.new('RGB', size, (128, 128, 128)), mask)
            cache[index] = layer
        return cache[index].crop((left, top, right, bottom))

    cropped = crop(x, y, plane)
    if cropped is None:
        return
    head, name = os.path.split(dest_path)
    large_dir = head + 'Large'
    os.makedirs(large_dir, exist_ok=True)
    frames = [cropped.resize((128, 128), Image.BICUBIC)]
    frames[0].save(os.path.join(large_dir, name))
    cropped.resize((64, 64), Image.BICUBIC).save(dest_path)
    # Frames walk the sheet as ATC.draw_le does: along the row, then down, then to the next layer.
    for _ in range(1, min(int(getattr(atc, 'num_frames', 1) or 1), _ATC_GIF_MAX_FRAMES)):
        x += w
        if x + w > size[0]:
            x, y = 0, y + h
            if y + h > size[1]:
                y, plane = 0, plane + 1
        frame = crop(x, y, plane)
        if frame is None:
            break
        frames.append(frame.resize((128, 128), Image.BICUBIC))
    if len(frames) > 1:
        paletted = [f.quantize(colors=256, method=Image.Quantize.FASTOCTREE, dither=Image.Dither.NONE)
                    for f in frames]
        paletted[0].save(os.path.join(large_dir, os.path.splitext(name)[0] + '.gif'), save_all=True,
                         append_images=paletted[1:], duration=ATC_PREVIEW_FRAME_MS, loop=0, disposal=2, optimize=False)
