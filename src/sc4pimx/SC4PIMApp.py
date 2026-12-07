"""Main SC4PIM application with lot editor and data browser."""
import datetime
import faulthandler
import functools
import io
import logging
import os.path
import random
import re
import shutil
import struct
import sys
import tempfile
import threading
import time
import xml.dom.minidom
from math import *
from pathlib import Path
from xml.sax.saxutils import quoteattr

import wx.lib.agw.ultimatelistctrl as ULC
import wx.lib.mixins.listctrl as listmix

from .SC4DataFunctions import (
    FinalizeCategory,
    model_is_prelit,
    night_state_for,
    readCategoryDef,
)

try:
    import win32api
    import win32con
    HAS_WIN32 = True
except ImportError:
    HAS_WIN32 = False
from . import SC4IconMakerDlg, config, treeDnD
from . import translation as translation_catalog
from .ATCReader import ATC_PREVIEW_FRAME_MS
from .ATCViewer import *
from .ConvertLotBuildingDlg import MODE_OVERRIDE, ConvertLotBuildingDialog
from .DependenciesDlg import *
from .logsetup import configure_logging
from .paths import asset_path, ensure_user_data_dir, image_db_dir, image_db_path, is_user_override, override_label, user_data_path
from .S3DViewer import S3DViewer
from .SC4Data import conversion_target_kind, list_convertible_categories, make_ltext_entry, model_viewer
from .SC4DataFunctions import (
    LOT_CONFIG_PROPERTY_FIRST as _LOT_CONFIG_PROPERTY_FIRST,
    LOT_CONFIG_PROPERTY_LAST as _LOT_CONFIG_PROPERTY_LAST,
)
from .SC4LotPreview import *
from .SC4Constants import EXEMPLAR_TYPE
from .SC4Constants import EXEMPLAR_TYPE as _BUILDING_EXEMPLAR_TYPE
from .SC4Constants import LTEXT_TYPE as _LTEXT_TYPE
from .SC4MenuScanner import EXEMPLAR_PATCH_GROUP, SUBMENU_BUTTON_GROUP, invalidate_menu_cache
from .SC4T21Data import (
    EXEMPLAR_TYPE_T21,
    FLIP_ANY,
    FLIP_FLIPPED_ONLY,
    FLIP_UNFLIPPED_ONLY,
    PROP_PATTERN_SIZE,
    WEALTH_NAMES,
    T21_CATEGORY_ID,
    T21_GROUP_ID,
    T21Desc,
    EXEMPLAR_TYPE_ID,
    allocate_unique_t21_iid,
    build_cancellation_t21,
    build_complementary_t21,
    build_new_t21,
    build_override_t21,
    build_variant_t21,
    format_tile_ids,
    is_protected_archive,
    t21_display_name,
    t21_problems,
)
from .settings import *
from .TablerIcons import dialog_button, dialog_button_sizer, icon_bitmap, icon_button, set_button_icon
from .textutil import decode_sc4_string_prop, decode_sc4_text, decode_unicode_escape, encode_sc4_text
from .translation import *
from . import UITheme
from .UITheme import alternating_list_colours, property_table_colours
from .util import DictWrapper, basic_cmp, clamp_to_tile
from .version import get_version

logger = logging.getLogger(__name__)

offsetGID = [
    0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 15, 16, 17, 18, 19, 20, 35]
_preload_config_result = None
_faulthandler_file = None

# Keep incremental GUI-thread startup work within roughly one display frame.
# The continuation is queued with CallAfter, so wx can service pending paint
# and input events without imposing a fixed sleep after every generator yield.
_STARTUP_TIMESLICE_SECONDS = 0.010

_PLOP_LOT_SEAPORT_CATEGORY = 0xCCB2391F
_PLOP_LOT_AIRPORT_CATEGORY = 0x0C8FBD1C
_PLOP_LOT_MUNICIPAL_AIRPORT_CATEGORY = 0x0C8FBD30
_GROWABLE_LOT_AGRICULTURAL_FIELD_CATEGORY = 0x2CAA4E2A
_GROWABLE_LOT_RCI_CATEGORY = 0xAC8FBB73
# Safety cap on animated-prop GIF length (frames). Vanilla ATCs sit well under
# this; the cap just bounds file size/time for a pathological frame count.
_ATC_GIF_MAX_FRAMES = 120
_LOT_CONFIG_BUILDING_TYPE = 0
_LOT_CONFIG_TRANSIT_SWITCH_TYPE = 7
_LOT_EXEMPLAR_GROUP = 0xA8FBD372
_PIM_RESOURCE_GROUP = 0x6A386D26
_PNG_ICON_TYPE = 0x856DDBAC
_COHORT_TYPE = 0x05342861
_BUILDING_UVNK = 0x8A416A99
_BUILDING_IDK = 0xCA416AB5
_BUILDING_ITEM_NAME = 0x899AFBAD
_BUILDING_ITEM_DESCRIPTION = 0x8A2602A9
_BUILDING_LOT_RESOURCE_KEY = 0xEA260589
_BUILDING_ITEM_ICON = 0x8A2602B8
_BUILDING_APPEARANCE_PROPERTIES = (
    0x27812820, 0x27812821, 0x27812822, 0x27812823, 0x27812824, 0x27812825,
    0x27812920, 0x27812921, 0x27812922, 0x27812923, 0x27812924, 0x27812925,
    0x49C9C93C, 0x6A845768,
)
_PLOP_LOT_SEAPORT_STAGES = tuple(
    (_PLOP_LOT_SEAPORT_CATEGORY + stage + 1, stage) for stage in range(1, 16)
)
_PLOP_LOT_MUNICIPAL_AIRPORT_STAGES = (
    (0x7FF36953, 1),
    *((_PLOP_LOT_MUNICIPAL_AIRPORT_CATEGORY + stage, stage) for stage in range(2, 16)),
)
_PLOP_LOT_AIRPORT_STAGES = (
    (0x0C8FBD21, 1),
    (0x0C8FBD22, 2),
    (0x0C8FBD23, 3),
    (0x0C8FBD47, 1),
    (0x0C8FBD49, 2),
    (0x0C8FBD4C, 3),
)


def _env_true(name):
    return os.environ.get(name, '').strip().lower() in ('1', 'true', 'yes', 'on')


def _exit_after(stage):
    target = os.environ.get('SC4PIM_EXIT_AFTER', '').strip()
    if target and target == stage:
        logger.debug('exit after %s', stage)
        sys.exit(0)


def _plop_lot_configuration(category_matches):
    """Return the stage, zone type, and wealth types for a new ploppable lot."""
    if category_matches(_PLOP_LOT_SEAPORT_CATEGORY):
        stage_categories = _PLOP_LOT_SEAPORT_STAGES
        zoning = 12
        wealth_types = (0,)
    elif category_matches(_PLOP_LOT_MUNICIPAL_AIRPORT_CATEGORY):
        stage_categories = _PLOP_LOT_MUNICIPAL_AIRPORT_STAGES
        zoning = 11
        wealth_types = (1, 2, 3)
    elif category_matches(_PLOP_LOT_AIRPORT_CATEGORY):
        stage_categories = _PLOP_LOT_AIRPORT_STAGES
        zoning = 11
        wealth_types = (1, 2, 3)
    else:
        stage_categories = ()
        zoning = 15
        wealth_types = (0,)

    stage = next((value for category_id, value in stage_categories if category_matches(category_id)), 255)
    return stage, zoning, wealth_types


def _can_create_growable_lot(category_matches, entry_type):
    """Return whether a building supports creating a growable lot."""
    return entry_type == _BUILDING_EXEMPLAR_TYPE and (
        category_matches(_GROWABLE_LOT_AGRICULTURAL_FIELD_CATEGORY)
        or category_matches(_GROWABLE_LOT_RCI_CATEGORY)
    )


def _cohort_choice_sort_key(choice):
    """Sort cohort choices without comparing the SC4Entry objects themselves."""
    name, entry = choice
    return name, entry.tgi


def _non_building_lot_object_rows(props, row_offset=3):
    """Return property-table rows for non-building lot-config objects."""
    return [
        row_offset + index
        for index, prop in enumerate(props)
        if (_LOT_CONFIG_PROPERTY_FIRST <= prop.id <= _LOT_CONFIG_PROPERTY_LAST
            and prop.values and prop.values[0] != 0)
    ]


def _lot_config_rows(exemplar):
    """Return resolved lot-config rows ordered by property ID."""
    rows = exemplar.GetPropRange(_LOT_CONFIG_PROPERTY_FIRST, _LOT_CONFIG_PROPERTY_LAST + 1)
    return [(prop_id, list(values)) for prop_id, values in sorted(rows.items())]


def _lot_building_rows(exemplar):
    return [
        (prop_id, values) for prop_id, values in _lot_config_rows(exemplar)
        if values and values[0] == _LOT_CONFIG_BUILDING_TYPE
    ]


def _converted_lot_row_values(rows, building_iid, preserve_transit_switches):
    """Patch one building row and apply the target-dependent TE policy."""
    converted = []
    building_rows = 0
    removed_transit_rows = 0
    for prop_id, source_values in rows:
        values = list(source_values)
        if not values:
            converted.append((prop_id, values))
            continue
        if values[0] == _LOT_CONFIG_BUILDING_TYPE:
            if len(values) <= 12:
                raise ValueError('The lot building row is shorter than 13 values.')
            values[12] = building_iid
            building_rows += 1
        if values[0] == _LOT_CONFIG_TRANSIT_SWITCH_TYPE and not preserve_transit_switches:
            removed_transit_rows += 1
            continue
        converted.append((prop_id, values))
    if building_rows != 1:
        raise ValueError('Conversion requires exactly one type-0 building row; found %d.' % building_rows)
    return converted, removed_transit_rows


def _new_entry(tgi, file_name, content):
    buffer = struct.pack('<IIIII', tgi[0], tgi[1], tgi[2], 0, 0)
    entry = SC4Entry(buffer, 0, file_name)
    entry.content = entry.rawContent = content
    entry.Maj()
    return entry


def _new_exemplar_entry(tgi, file_name, virtual_dat, content=None):
    if content is None:
        content = (
            'EQZT1###\r\n'
            'ParentCohort=Key:{0x00000000,0x00000000,0x00000000}\r\n'
            'PropCount=0x00000000\r\n'
        )
    entry = _new_entry(tgi, file_name, content)
    exemplar = SC4Exemplar(entry, virtual_dat)
    exemplar.entry = entry
    entry.exemplar = exemplar
    return entry


def _new_populated_exemplar_entry(tgi, file_name, virtual_dat, props, cohort=False):
    """Create a normalized binary exemplar/cohort from property text lines."""
    signature = 'CQZT1###' if cohort else 'EQZT1###'
    content = (
        signature + '\r\n'
        'ParentCohort=Key:{0x00000000,0x00000000,0x00000000}\r\n'
        'PropCount=0x00000000\r\n'
    )
    entry = _new_exemplar_entry(tgi, file_name, virtual_dat, content=content)
    for prop in props:
        entry.exemplar.AddTextProp(prop)
    if cohort:
        entry.exemplar.sig = 'CQZB1###'
    entry.exemplar.Maj()
    return entry


def _new_exemplar_patch_entry(iid, file_name, virtual_dat, props):
    """Create a cohort recognized by SC4ResourceLoadingHooks as an Exemplar Patch."""
    return _new_populated_exemplar_entry(
        (_COHORT_TYPE, EXEMPLAR_PATCH_GROUP, int(iid) & 0xFFFFFFFF),
        file_name,
        virtual_dat,
        props,
        cohort=True,
    )


def _new_submenu_button_entry(iid, file_name, virtual_dat, props):
    """Create a Mayor Mode submenu button in the group recognized by the game."""
    return _new_populated_exemplar_entry(
        (_BUILDING_EXEMPLAR_TYPE, SUBMENU_BUTTON_GROUP, int(iid) & 0xFFFFFFFF),
        file_name,
        virtual_dat,
        props,
    )


def _clone_exemplar_entry(source_exemplar, tgi, file_name, virtual_dat):
    return _new_exemplar_entry(tgi, file_name, virtual_dat, source_exemplar.Rep())


def _build_converted_building_entry(virtual_dat, source_exemplar, category, name,
                                    tgi, lot_size, file_name, app_gid):
    """Build fresh target semantics while retaining the source appearance."""
    occupant_size = source_exemplar.GetProp(0x27812810)
    if occupant_size is None or len(occupant_size) < 3:
        raise ValueError(convertBuildingMissingOccupantSize)
    filling = source_exemplar.GetProp(0x27812811)
    filling_degree = float(filling[0]) if filling else 0.5
    entry = _new_exemplar_entry(tgi, file_name, virtual_dat)
    exemplar = entry.exemplar
    exemplar.AddTextProp(CreateAPropFromString(virtual_dat.properties[32], name))
    exemplar.AddTextProp(CreateAProp(virtual_dat.properties[0x27812810], tuple(occupant_size)))
    exemplar.AddTextProp(CreateAProp(virtual_dat.properties[0x27812811], (filling_degree,)))

    width, height, depth = occupant_size[:3]
    scope = {
        'Height': height, 'height': height,
        'Width': width, 'width': width,
        'Depth': depth, 'depth': depth,
        'LotSizeX': int(lot_size[0]), 'LotSizeY': int(lot_size[1]),
        'fillingDegree': filling_degree,
        'Volume': width * height * depth * filling_degree,
        'volume': width * height * depth * filling_degree,
        'IID': tgi[2], 'GID': app_gid, 'exemplarName': name,
    }
    for prop_id in category.removeProperties.keys():
        exemplar.RemoveProp(prop_id)
    for line in build_category_props_for_preset(virtual_dat, exemplar, category, scope):
        exemplar.AddTextProp(line)

    # Category rules define function. These properties define the visual model
    # and are deliberately copied afterwards so a reskin remains a reskin.
    for prop_id in _BUILDING_APPEARANCE_PROPERTIES:
        values = source_exemplar.GetProp(prop_id)
        if values is not None and prop_id in virtual_dat.properties:
            exemplar.AddTextProp(CreateAProp(virtual_dat.properties[prop_id], tuple(values)))
    exemplar.Maj()
    return entry


def _conversion_lot_configuration(virtual_dat, building_exemplar, category, lot_size):
    target_kind = conversion_target_kind(category)
    if target_kind == 'ploppable':
        stage, zoning, wealth_types = _plop_lot_configuration(
            lambda category_id: IsAChild(category, category_id)
        )
        result = {
            'kind': target_kind, 'stage': stage, 'zoning': tuple((zoning,)),
            'wealth': tuple(wealth_types), 'purpose': (0,),
        }
        if IsAChild(category, _PLOP_LOT_SEAPORT_CATEGORY):
            result['max_slope_before_foundation'] = (0.0,)
        return result
    if target_kind != 'growable':
        raise ValueError(convertBuildingUnsupportedCategory)
    if IsAChild(category, _GROWABLE_LOT_AGRICULTURAL_FIELD_CATEGORY):
        stage, purpose, wealth = 1, 'IR', 0
    else:
        stage, purpose, wealth = ComputeStagePurposeWealth(
            building_exemplar.GetProp(0x27812834),
            building_exemplar.GetProp(0xAA1DD396),
            int(lot_size[0]), int(lot_size[1]),
        )
    purposes = {'R': 1, 'CS': 2, 'CO': 3, 'IM': 7, 'ID': 6, 'IHT': 8, 'IR': 5}
    if purpose not in purposes:
        raise ValueError(convertBuildingUnsupportedPurpose % purpose)
    zoning = virtual_dat.ComputeZoning(purpose, building_exemplar.GetProp(0x27812810)[1])
    return {
        'kind': target_kind, 'stage': int(stage), 'zoning': tuple(zoning),
        'wealth': (int(wealth) + 1,), 'purpose': (purposes[purpose],),
    }


def _build_converted_lot_entry(virtual_dat, source_exemplar, building_iid,
                               target_config, name, tgi, file_name, override_mode):
    entry = _clone_exemplar_entry(source_exemplar, tgi, file_name, virtual_dat)
    exemplar = entry.exemplar
    rows = _lot_config_rows(source_exemplar)
    preserve_te = target_config['kind'] == 'ploppable'
    converted_rows, removed_te = _converted_lot_row_values(rows, building_iid, preserve_te)
    if not preserve_te:
        local_ids = {prop.id for prop in source_exemplar.props}
        inherited_te = [
            prop_id for prop_id, values in rows
            if values and values[0] == _LOT_CONFIG_TRANSIT_SWITCH_TYPE and prop_id not in local_ids
        ]
        if inherited_te:
            raise ValueError(convertBuildingInheritedTransitSwitches)
    for prop_id, values in rows:
        if values and values[0] == _LOT_CONFIG_TRANSIT_SWITCH_TYPE and not preserve_te:
            exemplar.RemoveProp(prop_id)
    for prop_id, values in converted_rows:
        if values and values[0] == _LOT_CONFIG_BUILDING_TYPE:
            exemplar.AddTextProp(CreateAProp(virtual_dat.properties[prop_id], tuple(values)))

    exemplar.AddTextProp(CreateAPropFromString(virtual_dat.properties[32], name))
    replacements = {
        0x27812837: (target_config['stage'],),
        0x88EDC793: target_config['zoning'],
        0x88EDC795: target_config['wealth'],
        0x88EDC796: target_config['purpose'],
    }
    if 'max_slope_before_foundation' in target_config:
        replacements[0x88EDC792] = target_config['max_slope_before_foundation']
    for prop_id, values in replacements.items():
        exemplar.AddTextProp(CreateAProp(virtual_dat.properties[prop_id], tuple(values)))
    if not override_mode:
        exemplar.RemoveProp(0x88EDC791)  # LotConfigPropertyFamily: clones are independent.
    exemplar.Maj()
    return entry, removed_te


def _candidate_iid():
    init = datetime.datetime(2005, 5, 5, 21, 24, 15)
    elapsed = datetime.datetime.today() - init
    seconds = elapsed.days * 24 * 3600 + elapsed.seconds
    return random.randrange(1, 16) * 0x10000000 + (seconds & 0x0FFFFFFF)


def _allocate_conversion_iid(
        virtual_dat, tgi_prefixes, candidate_factory=None, forbidden_ids=None):
    forbidden_ids = {
        int(value) & 0xFFFFFFFF for value in (forbidden_ids or ())
    }
    for attempt in range(256):
        if candidate_factory is not None:
            candidate = int(candidate_factory()) & 0xFFFFFFFF
        else:
            candidate = _candidate_iid()
        if attempt and candidate_factory is None:
            candidate = (candidate + attempt * 0x00100001) & 0xFFFFFFFF
        if (candidate and candidate not in forbidden_ids
                and all(virtual_dat.getEntry(t, g, candidate) is None
                        for t, g in tgi_prefixes)):
            return candidate
    raise RuntimeError(convertBuildingNoFreeIID)


def _used_occupant_group_ids(virtual_dat):
    """Return known and loaded Occupant Group IDs unavailable to submenu buttons."""
    values = set()
    prop_def = getattr(virtual_dat, 'properties', {}).get(0xAA1DD396)
    for value in getattr(prop_def, 'Options', {}) or {}:
        try:
            values.add(int(value) & 0xFFFFFFFF)
        except (TypeError, ValueError):
            continue
    for entry in getattr(virtual_dat, 'allEntries', ()) or ():
        exemplar = getattr(entry, 'exemplar', None)
        if exemplar is None:
            continue
        try:
            groups = exemplar.GetProp(0xAA1DD396) or ()
        except Exception:
            continue
        for value in groups:
            try:
                values.add(int(value) & 0xFFFFFFFF)
            except (TypeError, ValueError):
                continue
    return values


def _entry_content_copy(entry):
    old_raw = entry.rawContent
    old_content = getattr(entry, 'content', None)
    old_compressed = entry.compressed
    if old_content is None:
        entry.read_file(None, True, True)
    content = bytes(entry.content)
    if old_content is None:
        entry.rawContent = old_raw
        entry.content = old_content
        entry.compressed = old_compressed
    return content


def _copy_ltext_chain(virtual_dat, source_key, target_key, file_name):
    entries = []
    if not source_key or len(source_key) < 3 or source_key[0] != _LTEXT_TYPE:
        return entries
    for offset in offsetGID:
        source = virtual_dat.getEntry(source_key[0], source_key[1] + offset, source_key[2])
        if source is None:
            continue
        target_tgi = (target_key[0], target_key[1] + offset, target_key[2])
        entries.append(_new_entry(target_tgi, file_name, _entry_content_copy(source)))
    return entries


def _finish_building_text_resources(virtual_dat, source_exemplar, building_entry,
                                    file_name, override_mode):
    exemplar = building_entry.exemplar
    entries = []
    keys = (
        (_BUILDING_UVNK, _BUILDING_ITEM_NAME, _PIM_RESOURCE_GROUP),
        (_BUILDING_IDK, _BUILDING_ITEM_DESCRIPTION, building_entry.tgi[1]),
    )
    for key_prop, direct_prop, clone_group in keys:
        source_key = source_exemplar.GetProp(key_prop)
        if source_key and tuple(source_key) != (0, 0, 0):
            target_key = tuple(source_key)
            copied = []
            if not override_mode and source_key[0] == _LTEXT_TYPE:
                proposed_key = (source_key[0], clone_group, building_entry.tgi[2])
                copied = _copy_ltext_chain(
                    virtual_dat, source_key, proposed_key, file_name
                )
                if copied:
                    target_key = proposed_key
            elif override_mode:
                copied = _copy_ltext_chain(
                    virtual_dat, source_key, target_key, file_name
                )
            exemplar.AddTextProp(CreateAProp(virtual_dat.properties[key_prop], target_key))
            exemplar.RemoveProp(direct_prop)
            entries.extend(copied)
        else:
            exemplar.RemoveProp(key_prop)
            direct = source_exemplar.GetProp(direct_prop)
            if direct is None and direct_prop == _BUILDING_ITEM_NAME:
                direct = exemplar.GetProp(32)
            if direct is not None:
                exemplar.AddTextProp(CreateAProp(virtual_dat.properties[direct_prop], tuple(direct)))
    exemplar.Maj()
    return entries


def _write_entries_atomic(file_name, entries, bRecompress=True):
    directory = os.path.dirname(file_name) or os.curdir
    fd, temporary = tempfile.mkstemp(prefix='.sc4pimx-convert-', suffix='.tmp', dir=directory)
    os.close(fd)
    try:
        for entry in entries:
            entry.fileName = file_name
        WriteADat(temporary, entries, None, bRecompress)
        os.replace(temporary, file_name)
    except Exception:
        try:
            os.unlink(temporary)
        except OSError:
            pass
        raise


def _next_backup_path(file_name):
    """Return a non-destructive backup name next to *file_name*."""
    candidate = file_name + '.bak'
    suffix = 1
    while os.path.exists(candidate):
        candidate = file_name + '.bak.%d' % suffix
        suffix += 1
    return candidate


def _plan_exemplar_submenu_updates(targets, submenu_id, removals=()):
    """Group direct building-exemplar membership additions and removals by package."""
    packages = {}
    skipped = []
    for target in targets:
        if target.kind != 'building':
            skipped.append((target, 'unsupported'))
            continue
        current = set(target.exemplar.GetProp(0xAA1DD399) or ())
        if submenu_id in current:
            skipped.append((target, 'present'))
            continue
        file_name = target.exemplar.entry.fileName
        if not file_name or not os.path.isfile(file_name) or not os.access(file_name, os.W_OK):
            skipped.append((target, 'unwritable'))
            continue
        packages.setdefault(file_name, []).append(target)
    for target in removals:
        if target.kind != 'building':
            skipped.append((target, 'unsupported'))
            continue
        current = set(target.exemplar.GetProp(0xAA1DD399) or ())
        if submenu_id not in current:
            skipped.append((target, 'absent'))
            continue
        file_name = target.exemplar.entry.fileName
        if not file_name or not os.path.isfile(file_name) or not os.access(file_name, os.W_OK):
            skipped.append((target, 'unwritable'))
            continue
        packages.setdefault(file_name, []).append(target)
    return packages, skipped


def _set_exemplar_submenu_membership(virtual_dat, exemplar, submenu_id):
    values = sorted(set(exemplar.GetProp(0xAA1DD399) or ()) | {submenu_id})
    exemplar.AddTextProp(CreateAProp(virtual_dat.properties[0xAA1DD399], tuple(values)))
    exemplar.Maj()


def _remove_exemplar_submenu_membership(virtual_dat, exemplar, submenu_id):
    values = sorted(set(exemplar.GetProp(0xAA1DD399) or ()) - {submenu_id})
    if values:
        exemplar.AddTextProp(CreateAProp(virtual_dat.properties[0xAA1DD399], tuple(values)))
    else:
        exemplar.RemoveProp(0xAA1DD399)
    exemplar.Maj()


def _execute_exemplar_submenu_updates(virtual_dat, packages, submenu_id, create_backups=True, remove_tgis=()):
    """Apply a prepared direct-membership plan, writing each package once."""
    updated = []
    failures = []
    backups = []
    remove_set = set(remove_tgis)
    for file_name, targets in packages.items():
        originals = {
            target.tgi: tuple(target.exemplar.GetProp(0xAA1DD399) or ())
            for target in targets
        }
        try:
            for target in targets:
                if target.tgi in remove_set:
                    _remove_exemplar_submenu_membership(virtual_dat, target.exemplar, submenu_id)
                else:
                    _set_exemplar_submenu_membership(virtual_dat, target.exemplar, submenu_id)
            entries = list(virtual_dat.GetAllEntriesFromFile(file_name))
            if not entries:
                raise ValueError('Package has no indexed entries')
            if create_backups:
                backup = _next_backup_path(file_name)
                shutil.copy2(file_name, backup)
                backups.append(backup)
            # bRecompress=False: the touched building exemplar(s) already
            # decided their own compression state in Maj() (preserve pre-edit
            # state by default); untouched siblings pulled in by the whole-file
            # rewrite must never be swept into recompression here.
            _write_entries_atomic(file_name, entries, bRecompress=False)
            updated.extend(targets)
        except Exception as exc:
            logger.exception('Could not update submenu membership in %s', file_name)
            for target in targets:
                old = originals[target.tgi]
                if old:
                    target.exemplar.AddTextProp(
                        CreateAProp(virtual_dat.properties[0xAA1DD399], old)
                    )
                else:
                    target.exemplar.RemoveProp(0xAA1DD399)
                target.exemplar.Maj()
            failures.append((file_name, str(exc)))
    invalidate_menu_cache(virtual_dat)
    return updated, failures, backups


def _source_building_candidates(virtual_dat, lot_exemplar, preferred_exemplar=None):
    rows = _lot_building_rows(lot_exemplar)
    if len(rows) != 1 or len(rows[0][1]) <= 12:
        return []
    building_iid = rows[0][1][12]
    root = virtual_dat.categories.get(0x0C8FBB55)
    descriptors = list(root.descriptors) if root is not None else []
    direct = [
        desc for desc in descriptors
        if desc.exemplar.entry.tgi[0] == _BUILDING_EXEMPLAR_TYPE
        and desc.exemplar.entry.tgi[2] == building_iid
        and desc.exemplar.GetProp(16) == [2]
    ]
    if direct:
        candidates = direct
    else:
        family = virtual_dat.categories.get(building_iid)
        candidates = [] if family is None else [
            desc for desc in family.descriptors
            if desc.exemplar.entry.tgi[0] == _BUILDING_EXEMPLAR_TYPE
            and desc.exemplar.GetProp(16) == [2]
        ]
    unique = {}
    for desc in candidates:
        unique[desc.exemplar.entry.tgi] = desc
    result = sorted(unique.values(), key=lambda desc: (desc.name.casefold(), desc.exemplar.entry.tgi))
    if preferred_exemplar is not None:
        result.sort(key=lambda desc: desc.exemplar is not preferred_exemplar)
    return result


def _safe_conversion_file_stem(name):
    stem = re.sub(r'[<>:"/\\|?*\x00-\x1F]+', '_', name).strip(' ._')
    return stem[:80] or 'Converted_Building'


def _conversion_tgi_text(tgi):
    return '0x%08X-0x%08X-0x%08X' % tuple(tgi)


def _conversion_pair_tgis(source_building_tgi, source_lot_tgi, author_gid,
                          override_mode, new_iid=None):
    """Apply the identity contract for override packages and new clones."""
    if override_mode:
        return tuple(source_building_tgi), tuple(source_lot_tgi)
    if new_iid is None:
        raise ValueError('A new independent conversion requires a fresh IID.')
    return (
        (_BUILDING_EXEMPLAR_TYPE, int(author_gid), int(new_iid)),
        (_BUILDING_EXEMPLAR_TYPE, _LOT_EXEMPLAR_GROUP, int(new_iid)),
    )


def _conversion_filename_stem(template, *, name, source, category, gid,
                              building_iid, lot_iid):
    values = {
        'name': str(name),
        'source': str(source),
        'category': str(category),
        'gid': '%08X' % (int(gid) & 0xFFFFFFFF),
        'building_iid': '%08X' % (int(building_iid) & 0xFFFFFFFF),
        'lot_iid': '%08X' % (int(lot_iid) & 0xFFFFFFFF),
    }
    try:
        rendered = str(template).format_map(values).strip()
    except KeyError as exc:
        raise ValueError(convertBuildingUnknownFilenamePlaceholder % exc.args[0]) from exc
    except ValueError as exc:
        raise ValueError(convertBuildingInvalidFilenameTemplate % exc) from exc
    root, extension = os.path.splitext(rendered)
    if extension.casefold() in ('.dat', '.sc4lot'):
        rendered = root
    return _safe_conversion_file_stem(rendered)


def _override_output_directory(plugins_root, configured_directory, create=True):
    """Resolve a configured relative override directory inside Plugins."""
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


def _unused_output_path(root_folder, stem, extension):
    candidate = os.path.join(root_folder, stem + extension)
    index = 2
    while os.path.exists(candidate):
        candidate = os.path.join(root_folder, '%s_%d%s' % (stem, index, extension))
        index += 1
    return candidate


def _render_conversion_icon(parent, virtual_dat, source_lot_exemplar, file_name, icon_iid):
    frame = LotEditorWin(parent, -1, convertBuildingIconPreviewTitle, size=(800, 800))
    try:
        frame.Display(source_lot_exemplar, virtual_dat, True)
        frame.Show()
        frame.on_draw()
        frame.on_draw()
        image = frame.Save()
        icon_image = SC4IconMakerDlg.compose_lot_icon(image)
        output = io.BytesIO()
        try:
            icon_image.save(output, 'PNG')
            return _new_entry(
                (_PNG_ICON_TYPE, _PIM_RESOURCE_GROUP, icon_iid),
                file_name, output.getvalue(),
            )
        finally:
            output.close()
    finally:
        # Destroy() skips EVT_CLOSE, leaving the Display() redraw timer pending.
        frame.Close(True)


def _deduplicate_entries(entries):
    by_tgi = {}
    order = []
    for entry in entries:
        if entry.tgi not in by_tgi:
            order.append(entry.tgi)
        by_tgi[entry.tgi] = entry
    return [by_tgi[tgi] for tgi in order]


def publish_new_t21_entry(nb, virtual_dat, maxis_folder, entry, is_override=False):
    """Register a new T21 entry, list it, and open it in a tab of *nb*. Returns its descriptor."""
    tgi = tuple(entry.tgi)
    if is_override:
        # The copy wins the TGI: the T21s it replaces move to the shadowed list.
        superseded = [d for d in list(virtual_dat.t21Descriptors) if d.tgi == tgi]
        for old_desc in superseded:
            virtual_dat.UnregisterT21Descriptor(old_desc)
            old_desc.is_shadowed = True
            virtual_dat.RegisterT21Descriptor(old_desc, shadowed=True)
        _remove_descriptors_for_tgis(virtual_dat, (tgi,))
    virtual_dat.addEntries([entry], None, False, False)
    desc = T21Desc(entry, virtual_dat, maxis_folder=maxis_folder, release_exemplar=False)
    virtual_dat.RegisterT21Descriptor(desc)
    t21_cat = virtual_dat.categories.get(T21_CATEGORY_ID)
    if t21_cat is not None:
        if is_override:
            for sh in virtual_dat.t21ShadowedDescriptors:
                if sh.tgi == tgi and sh not in t21_cat.descriptors:
                    t21_cat.descriptors.append(sh)
        if desc not in t21_cat.descriptors:
            t21_cat.descriptors.append(desc)
            desc.cats.append(t21_cat.ID)
    if is_override:
        nb.RefreshOpenDescriptor(desc, virtual_dat)
    nb.AddNewDesc(desc, virtual_dat, False)
    if nb.parent.listItemsCat is t21_cat:
        nb.parent.FillItemsList(t21_cat)
    nb.parent.tree.RefreshCounts()
    return desc


def _remove_descriptors_for_tgis(virtual_dat, tgis):
    tgis = set(tgis)
    for category in virtual_dat.categories.values():
        category.descriptors[:] = [
            desc for desc in category.descriptors
            if (desc.tgi if isinstance(desc, T21Desc) else desc.exemplar.entry.tgi) not in tgis
        ]


def _publish_new_entries(virtual_dat, entries):
    """Index freshly written entries and keep the derived views in sync.

    ``addEntries`` only maintains ``allEntries``/``TGIIndex``; the cohort list
    is otherwise built once during Finalize, so a patch cohort written at
    runtime would stay invisible to everything that reads ``cohorts`` (the
    submenu membership model included) until the next restart.
    """
    virtual_dat.addEntries(entries, None, False, False)
    cohorts = getattr(virtual_dat, 'cohorts', None)
    if isinstance(cohorts, list):
        known = {id(entry) for entry in cohorts}
        for entry in entries:
            if entry.tgi[0] == _COHORT_TYPE and id(entry) not in known:
                cohorts.append(entry)
    invalidate_menu_cache(virtual_dat)


def create_submenu_flow(window, frame, virtual_dat, source_icon=None, parent_id=None):
    """Author a brand-new Submenus-DLL button. Returns its button ID, or None.

    Owns everything the New Submenu dialog deliberately does not: allocating a
    free IID, writing the exemplar/LTEXT/icon entries and publishing them. The
    dialog only collects the fields.
    """
    from .SC4NewSubmenuDlg import open_new_submenu_dialog

    prefixes = [
        (_BUILDING_EXEMPLAR_TYPE, SUBMENU_BUTTON_GROUP),
        (_PNG_ICON_TYPE, _PIM_RESOURCE_GROUP),
        (_LTEXT_TYPE, _PIM_RESOURCE_GROUP),
    ]
    occupant_group_ids = _used_occupant_group_ids(virtual_dat)
    suggested_id = _allocate_conversion_iid(
        virtual_dat, prefixes, forbidden_ids=occupant_group_ids,
    )

    result = open_new_submenu_dialog(
        window, virtual_dat, suggested_id,
        lambda: _allocate_conversion_iid(
            virtual_dat, prefixes, forbidden_ids=occupant_group_ids),
        source_icon=source_icon,
        parent_id=parent_id,
    )
    if result is None:
        return None

    iid = result.button_id
    if not all(virtual_dat.getEntry(t, g, iid) is None for t, g in prefixes):
        wx.MessageBox(LEXNewSubmenuIdCollision, LEXNewSubmenuDialogTitle, wx.OK | wx.ICON_ERROR, window)
        return None
    if iid in occupant_group_ids:
        wx.MessageBox(
            LEXNewSubmenuOccupantGroupCollision % iid,
            LEXNewSubmenuDialogTitle,
            wx.OK | wx.ICON_ERROR,
            window,
        )
        return None

    file_name = _unused_output_path(frame.rootFolder, _safe_conversion_file_stem(result.name), '.SC4Desc')

    icon_tgi = (_PNG_ICON_TYPE, _PIM_RESOURCE_GROUP, iid)
    name_ltext_tgi = (_LTEXT_TYPE, _PIM_RESOURCE_GROUP, iid)
    desc_ltext_tgi = (_LTEXT_TYPE, frame.GID, iid)

    cIO = io.BytesIO()
    result.icon_image.save(cIO, 'PNG')
    icon_entry = _new_entry(icon_tgi, file_name, cIO.getvalue())
    cIO.close()
    name_entry = make_ltext_entry(*name_ltext_tgi, result.name, file_name)
    entries = [icon_entry, name_entry]

    props = [
        CreateAProp(virtual_dat.properties[16], (0x28,)),
        CreateAPropFromString(virtual_dat.properties[32], result.name),
        CreateAProp(virtual_dat.properties[0x8A2602B8], (iid,)),
        CreateAProp(virtual_dat.properties[0x8A2602B9], (result.item_order,)),
        CreateAProp(virtual_dat.properties[0x8A2602BB], (iid,)),
        CreateAProp(virtual_dat.properties[0x8A2602CA], (result.parent_id,)),
        CreateAProp(virtual_dat.properties[0x8A2602CC], (1,)),
        CreateAProp(virtual_dat.properties[0x8A416A99], name_ltext_tgi),
    ]
    if result.description:
        desc_entry = make_ltext_entry(*desc_ltext_tgi, result.description, file_name)
        entries.append(desc_entry)
        props.append(CreateAProp(virtual_dat.properties[0xCA416AB5], desc_ltext_tgi))

    submenu_entry = _new_submenu_button_entry(iid, file_name, virtual_dat, props)
    entries.append(submenu_entry)

    _write_entries_atomic(file_name, entries)
    _publish_new_entries(virtual_dat, entries)

    wx.MessageBox(
        LEXNewSubmenuSuccess % (result.name, iid, os.path.basename(file_name)),
        LEXNewSubmenuDialogTitle, wx.OK | wx.ICON_INFORMATION, window,
    )
    assignment = _choose_post_create_assignment(window, result.name)
    if assignment == 'exemplar':
        exemplar_into_submenu_flow(window, virtual_dat, parent_id=iid)
    elif assignment == 'patch':
        patch_into_submenu_flow(window, frame, virtual_dat, parent_id=iid)
    return iid


def _choose_post_create_assignment(window, submenu_name):
    """Ask how a newly created submenu should receive its first members."""
    dlg = wx.Dialog(window, -1, LEXSubmenuPostCreateTitle,
                    style=wx.DEFAULT_DIALOG_STYLE)
    choice = {'value': None}
    root = wx.BoxSizer(wx.VERTICAL)
    message = wx.StaticText(dlg, -1, LEXSubmenuPostCreateHelp % submenu_name)
    message.Wrap(520)
    root.Add(message, 0, wx.EXPAND | wx.ALL, 12)
    buttons = wx.BoxSizer(wx.HORIZONTAL)

    def add_button(label, value, icon=None):
        button = wx.Button(dlg, -1, label)
        if icon:
            set_button_icon(button, icon)
        button.Bind(wx.EVT_BUTTON, lambda _event: (choice.update(value=value), dlg.EndModal(wx.ID_OK)))
        buttons.Add(button, 0, wx.LEFT, 8)

    add_button(LEXSubmenuPostCreateExemplar, 'exemplar')
    add_button(LEXSubmenuPostCreatePatch, 'patch')
    add_button(LEXSubmenuPostCreateDone, None)
    root.Add(buttons, 0, wx.ALIGN_RIGHT | wx.LEFT | wx.RIGHT | wx.BOTTOM, 12)
    dlg.SetSizerAndFit(root)
    dlg.CentreOnParent()
    try:
        dlg.ShowModal()
        return choice['value']
    finally:
        dlg.Destroy()


def exemplar_into_submenu_flow(window, virtual_dat, seed=None, parent_id=None):
    """Assign buildings by editing their source exemplars and packages."""
    from .SC4SubmenuPatchDlg import MODE_EXEMPLAR, open_submenu_assignment_dialog

    result = open_submenu_assignment_dialog(
        window, virtual_dat, seed_target=seed, parent_id=parent_id,
        mode=MODE_EXEMPLAR,
    )
    if result is None:
        return None
    removals = list(getattr(result, 'removals', ()))
    packages, skipped = _plan_exemplar_submenu_updates(
        result.targets, result.parent_id, removals=removals,
    )
    update_count = sum(len(targets) for targets in packages.values())
    if not update_count:
        wx.MessageBox(LEXSubmenuExemplarNothingToUpdate, LEXSubmenuExemplarBatchDialogTitle,
                      wx.OK | wx.ICON_INFORMATION, window)
        return 0
    answer = wx.MessageBox(
        LEXSubmenuExemplarConfirm % (update_count, len(packages), len(skipped)),
        LEXSubmenuExemplarConfirmTitle,
        wx.YES_NO | wx.NO_DEFAULT | wx.ICON_WARNING,
        window,
    )
    if answer != wx.YES:
        return None
    updated, failures, backups = _execute_exemplar_submenu_updates(
        virtual_dat, packages, result.parent_id,
        create_backups=result.create_backups,
        remove_tgis={t.tgi for t in removals},
    )
    if failures:
        details = '\n'.join('%s: %s' % (os.path.basename(path), error)
                            for path, error in failures)
        message = LEXSubmenuExemplarResultPartial % (len(updated), len(failures), details)
        style = wx.OK | wx.ICON_WARNING
    else:
        message = LEXSubmenuExemplarResultSuccess % (len(updated), len(packages), len(backups))
        style = wx.OK | wx.ICON_INFORMATION
    wx.MessageBox(message, LEXSubmenuExemplarResultTitle, style, window)
    return len(updated)


def patch_into_submenu_flow(window, frame, virtual_dat, seed=None, parent_id=None):
    """Assign existing items to a submenu via a patch cohort.

    Returns how many items were patched, or None if the dialog was cancelled.
    """
    from .SC4SubmenuPatchDlg import open_submenu_patch_dialog

    result = open_submenu_patch_dialog(window, virtual_dat, seed_target=seed, parent_id=parent_id)
    if result is None:
        return None

    building_targets = [t for t in result.targets if t.kind == 'building']
    flora_targets = [t for t in result.targets if t.kind == 'flora']

    def flat_targets(targets):
        flat = []
        for t in targets:
            flat.append(t.tgi[1])
            flat.append(t.tgi[2])
        return tuple(flat)

    prefixes = [(_COHORT_TYPE, EXEMPLAR_PATCH_GROUP)]
    first_id = _allocate_conversion_iid(virtual_dat, prefixes)
    second_id = first_id
    if building_targets and flora_targets:
        while second_id == first_id:
            second_id = _allocate_conversion_iid(virtual_dat, prefixes)

    file_name = _unused_output_path(
        frame.rootFolder, 'SubmenuPatch_0x%08X' % result.parent_id, '.SC4Desc',
    )
    entries = []
    patched_count = 0

    def build_cohort(iid, props):
        return _new_exemplar_patch_entry(iid, file_name, virtual_dat, props)

    if building_targets:
        entries.append(build_cohort(first_id, [
            CreateAProp(virtual_dat.properties[0x0062E78A], flat_targets(building_targets)),
            CreateAProp(virtual_dat.properties[0xAA1DD399], (result.parent_id,)),
        ]))
        patched_count += len(building_targets)

    if flora_targets:
        entries.append(build_cohort(second_id, [
            CreateAProp(virtual_dat.properties[0x0062E78A], flat_targets(flora_targets)),
            CreateAProp(virtual_dat.properties[0x8A2602CA], (result.parent_id,)),
            CreateAProp(virtual_dat.properties[0x8A2602CC], (4,)),
        ]))
        patched_count += len(flora_targets)

    _write_entries_atomic(file_name, entries)
    _publish_new_entries(virtual_dat, entries)

    wx.MessageBox(LEXSubmenuPatchSuccess % (patched_count, os.path.basename(file_name)),
                  LEXSubmenuPatchDialogTitle, wx.OK | wx.ICON_INFORMATION, window)
    return patched_count


def change_submenu_icon_flow(window, virtual_dat, menu_entry):
    """Replace (or add) the PNG icon a submenu button points at.

    Rewrites the package the icon lives in, keeping every other entry in that
    file byte-for-byte -- the same whole-file rewrite the property page's Save
    performs, which is the only safe way to touch one entry of a DBPF.
    """
    from .SC4MenuScanner import PNG_ICON_TYPE, menu_icon_entry, menu_icon_png
    from .SC4NewSubmenuDlg import open_submenu_icon_dialog

    icon_entry = menu_icon_entry(virtual_dat, menu_entry)
    if icon_entry is not None:
        target_file = icon_entry.fileName
        old_icon_tgi = tuple(icon_entry.tgi)
    elif menu_entry.tgi is not None and menu_entry.file_name:
        # The button exists but has no icon resource yet: add one next to it.
        target_file = menu_entry.file_name
        old_icon_tgi = None
    else:
        wx.MessageBox(LEXSubmenuIconNoTarget, LEXSubmenuIconDialogTitle, wx.OK | wx.ICON_INFORMATION, window)
        return False
    icon_tgi = (PNG_ICON_TYPE, _PIM_RESOURCE_GROUP,
                menu_entry.icon_id if menu_entry.icon_id is not None else menu_entry.value)

    current = None
    png = menu_icon_png(virtual_dat, menu_entry)
    if png:
        try:
            cIO = io.BytesIO(png)
            current = Image.open(cIO).convert('RGB')
            current.load()
            cIO.close()
        except Exception:
            current = None

    image = open_submenu_icon_dialog(window, menu_entry.label, current_image=current)
    if image is None:
        return False

    entries = list(virtual_dat.GetAllEntriesFromFile(target_file))
    if not entries:
        wx.MessageBox(LEXSubmenuIconWriteFailed % target_file, LEXSubmenuIconDialogTitle,
                      wx.OK | wx.ICON_ERROR, window)
        return False

    cIO = io.BytesIO()
    image.save(cIO, 'PNG')
    new_entry = _new_entry(icon_tgi, target_file, cIO.getvalue())
    cIO.close()

    try:
        for entry in entries:
            entry.read_file(None, True, False)
        rewritten = [new_entry if tuple(entry.tgi) == old_icon_tgi else entry for entry in entries]
        if all(entry is not new_entry for entry in rewritten):
            rewritten.append(new_entry)
        _write_entries_atomic(target_file, rewritten)
    except Exception as exc:
        logger.exception('Failed to write submenu icon into %s', target_file)
        wx.MessageBox(LEXSubmenuIconWriteFailed % exc, LEXSubmenuIconDialogTitle,
                      wx.OK | wx.ICON_ERROR, window)
        return False

    _publish_new_entries(virtual_dat, [new_entry])
    wx.MessageBox(LEXSubmenuIconSuccess % (menu_entry.label, os.path.basename(target_file)),
                  LEXSubmenuIconDialogTitle, wx.OK | wx.ICON_INFORMATION, window)
    return True


def _open_submenu_button_page(frame, virtual_dat, tgi):
    """Open a discovered submenu button in the property editor.

    Submenu buttons are not browsable assets, so they have no descriptor of
    their own; wrapping the entry gives the generic property page (and its
    save path) something to work with, which is how a submenu's name, parent
    or item order gets corrected after the fact.
    """
    entry = virtual_dat.getEntry(*tgi)
    if entry is None or getattr(entry, 'exemplar', None) is None:
        return
    frame.FillPropList(BuildingDesc(entry), False)


def _remove_patch_submenu_member(virtual_dat, menu_id, target_tgi):
    """Remove *target_tgi* from any writable patch cohort assigning it to *menu_id*."""
    target_pair = (int(target_tgi[1]) & 0xFFFFFFFF, int(target_tgi[2]) & 0xFFFFFFFF)
    touched = 0
    cohorts = list(getattr(virtual_dat, 'cohorts', ()) or ())
    for entry in cohorts:
        tgi = tuple(getattr(entry, 'tgi', ()) or ())
        if len(tgi) < 2 or (int(tgi[1]) & 0xFFFFFFFF) != EXEMPLAR_PATCH_GROUP:
            continue
        exemplar = getattr(entry, 'exemplar', None)
        if exemplar is None:
            continue
        values = exemplar.GetProp(0xAA1DD399) or exemplar.GetProp(0x8A2602CA) or ()
        if menu_id not in {int(v) & 0xFFFFFFFF for v in values}:
            continue
        targets = exemplar.GetProp(0x0062E78A) or ()
        pairs = [
            (int(targets[i]) & 0xFFFFFFFF, int(targets[i + 1]) & 0xFFFFFFFF)
            for i in range(0, len(targets) - 1, 2)
        ]
        if target_pair not in pairs:
            continue
        file_name = entry.fileName
        if not file_name or not os.path.isfile(file_name) or not os.access(file_name, os.W_OK):
            continue
        remaining = [pair for pair in pairs if pair != target_pair]
        entries = list(virtual_dat.GetAllEntriesFromFile(file_name))
        if remaining:
            flat = tuple(v for pair in remaining for v in pair)
            exemplar.AddTextProp(CreateAProp(virtual_dat.properties[0x0062E78A], flat))
            exemplar.Maj()
            _write_entries_atomic(file_name, entries, bRecompress=False)
        else:
            remaining_entries = [e for e in entries if e is not entry]
            if remaining_entries:
                _write_entries_atomic(file_name, remaining_entries, bRecompress=False)
            else:
                os.unlink(file_name)
            if hasattr(virtual_dat, 'cohorts') and entry in virtual_dat.cohorts:
                virtual_dat.cohorts.remove(entry)
            if hasattr(virtual_dat, 'allEntries') and entry in virtual_dat.allEntries:
                virtual_dat.allEntries.remove(entry)
        touched += 1
    if touched:
        invalidate_menu_cache(virtual_dat)
    return touched


def remove_member_from_submenu_flow(window, virtual_dat, menu_id, member):
    """Remove a single building or flora member from *menu_id* (exemplar or patch)."""
    from .SC4MenuScanner import VIA_PATCH

    answer = wx.MessageBox(
        LEXSubmenuTreeRemoveConfirm % member.name,
        LEXSubmenuTreeRemoveConfirmTitle,
        wx.YES_NO | wx.NO_DEFAULT | wx.ICON_WARNING,
        window,
    )
    if answer != wx.YES:
        return False

    try:
        if member.via == VIA_PATCH:
            touched = _remove_patch_submenu_member(virtual_dat, menu_id, member.tgi)
            if not touched:
                wx.MessageBox(
                    LEXSubmenuTreeRemoveNotWritable % member.name,
                    LEXSubmenuTreeRemoveConfirmTitle,
                    wx.OK | wx.ICON_WARNING,
                    window,
                )
                return False
            wx.MessageBox(
                LEXSubmenuTreeRemoveSuccess % member.name,
                LEXSubmenuTreeRemoveConfirmTitle,
                wx.OK | wx.ICON_INFORMATION,
                window,
            )
            return True

        descriptor = getattr(member, 'descriptor', None)
        exemplar = getattr(descriptor, 'exemplar', None)
        file_name = getattr(getattr(exemplar, 'entry', None), 'fileName', None)
        if exemplar is None or not file_name or not os.path.isfile(file_name) or not os.access(file_name, os.W_OK):
            wx.MessageBox(
                LEXSubmenuTreeRemoveNotWritable % member.name,
                LEXSubmenuTreeRemoveConfirmTitle,
                wx.OK | wx.ICON_WARNING,
                window,
            )
            return False

        if member.kind == 'flora':
            exemplar.RemoveProp(0x8A2602CA)
            exemplar.RemoveProp(0x8A2602CC)
            exemplar.Maj()
        else:
            _remove_exemplar_submenu_membership(virtual_dat, exemplar, menu_id)
        entries = list(virtual_dat.GetAllEntriesFromFile(file_name))
        _write_entries_atomic(file_name, entries, bRecompress=False)
        invalidate_menu_cache(virtual_dat)
        wx.MessageBox(
            LEXSubmenuTreeRemoveSuccess % member.name,
            LEXSubmenuTreeRemoveConfirmTitle,
            wx.OK | wx.ICON_INFORMATION,
            window,
        )
        return True
    except Exception as exc:
        logger.exception('Could not remove %s from submenu 0x%08X', member.name, menu_id)
        wx.MessageBox(
            LEXSubmenuTreeRemoveFailed % (member.name, exc),
            LEXSubmenuTreeRemoveConfirmTitle,
            wx.OK | wx.ICON_ERROR,
            window,
        )
        return False


def open_submenu_tree_view(frame, virtual_dat):
    """Show the tree viewer wired to the frame's create/patch/open actions."""
    from .SC4SubmenuTreeDlg import SubmenuTreeActions, open_submenu_tree

    actions = SubmenuTreeActions(
        new_submenu=lambda parent_id: create_submenu_flow(frame, frame, virtual_dat, parent_id=parent_id),
        edit_exemplars=lambda parent_id: exemplar_into_submenu_flow(
            frame, virtual_dat, parent_id=parent_id),
        create_patch=lambda parent_id: patch_into_submenu_flow(
            frame, frame, virtual_dat, parent_id=parent_id),
        open_descriptor=lambda descriptor: frame.FillPropList(descriptor, False),
        open_menu=lambda tgi: _open_submenu_button_page(frame, virtual_dat, tgi),
        change_icon=lambda menu_entry: change_submenu_icon_flow(frame, virtual_dat, menu_entry),
        remove_member=lambda menu_id, member: remove_member_from_submenu_flow(
            frame, virtual_dat, menu_id, member),
    )
    return open_submenu_tree(frame, virtual_dat, actions=actions)


def build_category_props_for_preset(virtual_dat, exemplar, category, scope, emit_prop_ids=None):
    """Apply a category's eval/program/set/factor properties to an exemplar.

    Walks the category up to the root collecting ``<eval>`` variables, then
    generates the prop strings each level dictates (child wins over parent
    via ``propCreated`` dedup). Returns the list of text-prop lines, sorted,
    filtered for UVNK/IDK presence, with ``category.removeProperties``
    excluded. Caller is responsible for calling ``exemplar.AddTextProp``
    on each line and for running ``category.removeProperties`` removals.

    If ``emit_prop_ids`` is supplied, only those property IDs are generated.
    This is used by focused tools such as the Transit Preset wizard so
    category formulas for unrelated properties cannot block a partial apply.

    ``scope`` is the locals dict the expressions evaluate against; the helper
    needs at minimum ``Volume``/``volume``/``IID``/``GID``/``exemplarName`` and
    whatever variables the category eval blocks reference (typically
    ``Height``/``Width``/``Depth``/``LotSizeX``/``LotSizeY``/``fillingDegree``).
    Built-ins from ``from math import *`` and the helpers from
    ``from .settings import *`` are reachable via module globals.

    This is the shared core of ``OnRebuildProperties`` and the Transit Preset
    wizard. Behavior must stay byte-identical for the rebuild path.
    """
    cat = category
    variablesName = []
    variables = []
    while 1:
        for variable, what in cat.code:
            if variable not in variablesName:
                variablesName.append(variable)
                variables.append((variable, '(' + what + ')'))

        if cat.parent is not None:
            cat = cat.parent
        else:
            break

    props = []
    propCreated = []
    emit_prop_ids = None if emit_prop_ids is None else {int(prop_id) for prop_id in emit_prop_ids}
    walker = category
    volume = scope.get('volume', scope.get('Volume', 0))
    IID = scope.get('IID')
    GID = scope.get('GID')
    exemplarName = scope.get('exemplarName', '')

    while 1:
        for prop2CreatID in walker.evalProperties.keys():
            if prop2CreatID == 662775825:
                pass
            elif emit_prop_ids is not None and prop2CreatID not in emit_prop_ids:
                pass
            elif prop2CreatID in propCreated:
                pass
            else:
                propCreated.append(prop2CreatID)
                codetxt = walker.evalProperties[prop2CreatID]
                initialCode = codetxt
                try:
                    while 1:
                        codetxt2 = codetxt
                        for variable, what in variables:
                            codetxt = codetxt.replace(variable, what)

                        if codetxt == codetxt2:
                            break

                    values = eval(codetxt, globals(), scope)
                except Exception:
                    logger.exception(
                        'Error evaluating property %s\n  initial: %s\n  final: %s\n  variables: %s',
                        hex2str(prop2CreatID), initialCode, codetxt, variables)
                    raise

                prop2CreatValue = []
                if not isinstance(values, tuple):
                    values = (values,)
                for v in values:
                    if virtual_dat.properties[prop2CreatID].Type == 'Float32':
                        prop2CreatValue.append(str(v))
                    elif virtual_dat.properties[prop2CreatID].Type == 'Sint64':
                        prop2CreatValue.append(hex2str(v, 64))
                    elif virtual_dat.properties[prop2CreatID].Type[-2:] == '32':
                        prop2CreatValue.append(hex2str(v, 32))
                    else:
                        prop2CreatValue.append(hex2str(v, 8))

                props.append(
                    CreateAPropFromString(virtual_dat.properties[prop2CreatID], ','.join(prop2CreatValue)))

        for prop2CreatID in walker.programProperties.keys():
            if emit_prop_ids is not None and prop2CreatID not in emit_prop_ids:
                pass
            elif prop2CreatID in propCreated:
                pass
            elif exemplar.GetProp(prop2CreatID) is not None:
                pass
            else:
                propCreated.append(prop2CreatID)
                prop2CreatValue = walker.programProperties[prop2CreatID]
                props.append(CreateAPropFromString(
                    virtual_dat.properties[prop2CreatID],
                    str(prop2CreatValue.replace('IID', '0x%08X' % IID).replace(
                        'GID', '0x%08X' % GID).replace('exemplarName', exemplarName))))

        for prop2CreatID in walker.setProperties.keys():
            if emit_prop_ids is not None and prop2CreatID not in emit_prop_ids:
                pass
            elif prop2CreatID in propCreated:
                pass
            elif prop2CreatID == 2317746857 and exemplar.GetProp(2319542937):
                pass
            elif prop2CreatID == 2308635565 and exemplar.GetProp(3393284789):
                pass
            else:
                propCreated.append(prop2CreatID)
                prop2CreatValue = walker.setProperties[prop2CreatID]
                props.append(CreateAPropFromString(
                    virtual_dat.properties[prop2CreatID], str(prop2CreatValue)))

        for prop2CreatID in walker.factorProperties.keys():
            if emit_prop_ids is not None and prop2CreatID not in emit_prop_ids:
                pass
            elif prop2CreatID in propCreated:
                pass
            else:
                propCreated.append(prop2CreatID)
                factors = walker.factorProperties[prop2CreatID]
                prop2CreatValue = []
                for factor in factors:
                    v = factor * volume
                    v = Clamp(virtual_dat.properties[prop2CreatID], v)
                    if virtual_dat.properties[prop2CreatID].Type == 'Float32':
                        prop2CreatValue.append(str(v))
                    elif virtual_dat.properties[prop2CreatID].Type == 'Sint64':
                        prop2CreatValue.append(hex2str(v, 64))
                    elif virtual_dat.properties[prop2CreatID].Type[:-2] == 32:
                        prop2CreatValue.append(hex2str(v, 32))
                    else:
                        prop2CreatValue.append(hex2str(v, 8))

                props.append(CreateAPropFromString(
                    virtual_dat.properties[prop2CreatID], ','.join(prop2CreatValue)))

        for prop2CreatID in walker.pairedFactorProperties.keys():
            if emit_prop_ids is not None and prop2CreatID not in emit_prop_ids:
                pass
            elif prop2CreatID in propCreated:
                pass
            else:
                propCreated.append(prop2CreatID)
                factors = walker.pairedFactorProperties[prop2CreatID]
                prop2CreatValue = []
                for factor in factors:
                    v = factor[1] * volume
                    v = Clamp(virtual_dat.properties[prop2CreatID], v)
                    if virtual_dat.properties[prop2CreatID].Type == 'Float32':
                        prop2CreatValue.append(factor[0])
                        prop2CreatValue.append(str(v))
                    elif virtual_dat.properties[prop2CreatID].Type == 'Sint64':
                        prop2CreatValue.append(factor[0])
                        prop2CreatValue.append(hex2str(v, 64))
                    elif virtual_dat.properties[prop2CreatID].Type[:-2] == 32:
                        prop2CreatValue.append(factor[0])
                        prop2CreatValue.append(hex2str(v, 32))
                    else:
                        prop2CreatValue.append(factor[0])
                        prop2CreatValue.append(hex2str(v, 8))

                props.append(CreateAPropFromString(
                    virtual_dat.properties[prop2CreatID], ','.join(prop2CreatValue)))

        if walker.parent is not None:
            walker = walker.parent
        else:
            break

    props.sort(key=functools.cmp_to_key(lambda x, y: basic_cmp(x[2:2 + 8], y[2:2 + 8])))
    props = [p for p in props if str(p[2:2 + 8].upper()) not in category.removeProperties.values()]

    UVNK = exemplar.GetProp(2319542937)
    IDK = exemplar.GetProp(3393284789)
    if UVNK is not None:
        props = [p for p in props if str(p[2:2 + 8].upper()) != '899AFBAD']
    if IDK is not None:
        props = [p for p in props if str(p[2:2 + 8].upper()) != '8A2602A9']
    return props


def _prop_from_text(exemplar, line):
    """Parse a text property line without adding it to the exemplar."""
    return Prop(line, False, exemplar)


def _prop_display_value(virtual_dat, prop):
    if prop is None:
        return ""
    try:
        return ConvertAPropToReadable(prop, virtual_dat.properties[prop.id])
    except Exception:
        return prop.ToStr()


def _prop_display_name(virtual_dat, prop_id):
    try:
        return virtual_dat.properties[prop_id].Name
    except Exception:
        return "0x%08X" % prop_id


def _prop_values_equal(left, right):
    if left is None or right is None:
        return left is right
    if left.typeValue != right.typeValue:
        return False
    if len(left.values) != len(right.values):
        return False
    for a, b in zip(left.values, right.values):
        if left.typeValue == 2304:
            if abs(float(a) - float(b)) > 0.000001:
                return False
        elif a != b:
            return False
    return True


def _prop_scalar_delta(prop_def, left, right):
    """Return -1/0/1 for simple numeric value changes, or None for non-scalars."""
    if left is None or right is None:
        return None
    if getattr(prop_def, "ShowAsHex", False):
        return None
    if left.typeValue not in (256, 768, 1792, 2048, 2304):
        return None
    if len(left.values) != 1 or len(right.values) != 1:
        return None
    old = float(left.values[0])
    new = float(right.values[0])
    if abs(new - old) <= 0.000001:
        return 0
    return 1 if new > old else -1


def _prop_trend_icon(delta):
    if delta == 1:
        return "↑"
    if delta == -1:
        return "↓"
    if delta == 0:
        return "="
    return ""


def _current_local_prop_map(exemplar):
    return {prop.id: prop for prop in exemplar.props}


def _recompute_scope(virtual_dat, exemplar, category, app_gid, filling_degree):
    IID = exemplar.entry.tgi[2]
    _occ = exemplar.GetProp(662775824) or (0.0, 0.0, 0.0)
    Height = height = _occ[1]
    Width = width = _occ[0]
    Depth = depth = _occ[2]
    _nm = exemplar.GetProp(32)
    exemplarName = _nm[0] if _nm else ""
    LotSizeX = 1
    LotSizeY = 1
    if IsFromCategory(virtual_dat.categories[210746197], exemplar):
        if IsFromCategory(virtual_dat.categories[3431971885], exemplar):
            lotDesc = virtual_dat.FindLotFromBuilding(exemplar)
            if lotDesc is not None:
                try:
                    LotSizeX = lotDesc.exemplar.GetProp(2297284496)[0]
                    LotSizeY = lotDesc.exemplar.GetProp(2297284496)[1]
                except Exception:
                    pass
    Volume = volume = Height * Width * Depth * filling_degree
    return {
        'Height': Height, 'height': height,
        'Width': Width, 'width': width,
        'Depth': Depth, 'depth': depth,
        'Volume': Volume, 'volume': volume,
        'LotSizeX': LotSizeX, 'LotSizeY': LotSizeY,
        'fillingDegree': filling_degree,
        'IID': IID, 'GID': app_gid,
        'exemplarName': exemplarName,
    }


def build_recompute_preview_rows(virtual_dat, exemplar, category, app_gid, filling_degree):
    """Return row dictionaries describing a dry-run rebuild for one filling degree."""
    scope = _recompute_scope(virtual_dat, exemplar, category, app_gid, filling_degree)
    generated_lines = build_category_props_for_preset(virtual_dat, exemplar, category, scope)
    generated = {}
    for line in generated_lines:
        prop = _prop_from_text(exemplar, line)
        generated[prop.id] = (line, prop)

    current = _current_local_prop_map(exemplar)
    rows = []

    def add_row(prop_id, status, current_prop, generated_prop, line=None, selected=True):
        try:
            prop_def = virtual_dat.properties[prop_id]
        except Exception:
            prop_def = None
        delta = _prop_scalar_delta(prop_def, current_prop, generated_prop)
        rows.append({
            "id": prop_id,
            "status": status,
            "name": _prop_display_name(virtual_dat, prop_id),
            "current": _prop_display_value(virtual_dat, current_prop),
            "recomputed": _prop_display_value(virtual_dat, generated_prop),
            "delta": delta,
            "trend": _prop_trend_icon(delta),
            "line": line,
            "selected": selected,
        })

    # Filling Degree drives the dry-run but is not emitted by the category
    # generator. Show it explicitly so accepting a preview stores the candidate.
    fd_line = CreateAPropFromString(virtual_dat.properties[662775825], str(filling_degree))
    fd_prop = _prop_from_text(exemplar, fd_line)
    current_fd = current.get(662775825)
    if current_fd is None:
        add_row(662775825, recomputePreviewStatusAdd, None, fd_prop, fd_line, True)
    elif not _prop_values_equal(current_fd, fd_prop):
        add_row(662775825, recomputePreviewStatusUpdate, current_fd, fd_prop, fd_line, True)
    else:
        add_row(662775825, recomputePreviewStatusSame, current_fd, fd_prop, fd_line, False)

    for prop_id in sorted(generated):
        if prop_id == 662775825:
            continue
        line, generated_prop = generated[prop_id]
        current_prop = current.get(prop_id)
        if current_prop is None:
            add_row(prop_id, recomputePreviewStatusAdd, None, generated_prop, line, True)
        elif _prop_values_equal(current_prop, generated_prop):
            add_row(prop_id, recomputePreviewStatusSame, current_prop, generated_prop, line, False)
        else:
            add_row(prop_id, recomputePreviewStatusUpdate, current_prop, generated_prop, line, True)

    for prop_id in sorted(category.removeProperties.keys()):
        current_prop = current.get(prop_id)
        if current_prop is not None:
            add_row(prop_id, recomputePreviewStatusRemove, current_prop, None, None, False)

    return rows


def _read_s3d_bbox(mesh):
    """Return an S3D mesh bbox as (width, height, depth), or None if unreadable."""
    if mesh is None or getattr(mesh, 'entry', None) is None:
        return None
    mesh.ReadFile()
    return (mesh.bboxX, mesh.bboxY, mesh.bboxZ)


def _model_occupant_bbox(model):
    """Compute Occupant Size from the best available model mesh."""
    if model is None:
        return None
    candidates = []
    meshes = getattr(model, 's3dMeshes', None)
    if meshes:
        # Standard SC4 models use zoom 5 for the normal best-fit render path.
        if len(meshes) >= 5 and isinstance(meshes[4], list) and meshes[4]:
            candidates.append(meshes[4][0])
        elif len(meshes) >= 5 and not isinstance(meshes[4], list):
            candidates.append(meshes[4])
        for group in meshes:
            if isinstance(group, list):
                candidates.extend(group)
            else:
                candidates.append(group)
    main_mesh = getattr(model, 'mainMesh', None)
    if main_mesh is not None:
        candidates.append(main_mesh)

    seen = set()
    best = None
    best_volume = -1
    for mesh in candidates:
        entry = getattr(mesh, 'entry', None)
        key = getattr(entry, 'tgi', id(mesh))
        if key in seen:
            continue
        seen.add(key)
        try:
            bbox = _read_s3d_bbox(mesh)
        except Exception:
            logger.exception('Failed to read S3D bounds for %r', key)
            continue
        if bbox is None:
            continue
        volume = bbox[0] * bbox[1] * bbox[2]
        if volume > best_volume:
            best = bbox
            best_volume = volume
    return best


def _existing_unique_paths(paths):
    seen = set()
    result = []
    for path in paths:
        if not path or not os.path.isdir(path):
            continue
        normalised = os.path.normcase(os.path.normpath(path))
        if normalised in seen:
            continue
        seen.add(normalised)
        result.append(os.path.normpath(path))
    return result


def _common_sc4_install_folders():
    install_roots = []
    for env_name in ('ProgramFiles(x86)', 'ProgramFiles', 'ProgramW6432'):
        root = os.environ.get(env_name)
        if root:
            install_roots.append(root)

    relative_paths = [
        os.path.join('Maxis', 'SimCity 4'),
        os.path.join('Maxis', 'SimCity 4 Deluxe'),
        'SimCity 4 Deluxe Edition',
        'SimCity 4 Deluxe',
        os.path.join('Steam', 'steamapps', 'common', 'SimCity 4 Deluxe'),
        os.path.join('GOG Galaxy', 'Games', 'SimCity 4 Deluxe Edition'),
        os.path.join('GOG Galaxy', 'Games', 'SimCity 4 Deluxe'),
        os.path.join('GOG Games', 'SimCity 4 Deluxe Edition'),
        os.path.join('GOG Games', 'SimCity 4 Deluxe'),
    ]
    return _existing_unique_paths(os.path.join(root, rel) for root in install_roots for rel in relative_paths)


def _read_sc4_install_folder_from_registry():
    if not HAS_WIN32:
        return ''
    access_modes = [0]
    for flag_name in ('KEY_WOW64_32KEY', 'KEY_WOW64_64KEY'):
        flag = getattr(win32con, flag_name, None)
        if flag is not None:
            access_modes.append(win32con.KEY_READ | flag)

    for access in access_modes:
        try:
            key = win32api.RegOpenKeyEx(win32con.HKEY_LOCAL_MACHINE, 'SOFTWARE\\Maxis\\SimCity 4', 0, access)
            install_folder = str(win32api.RegQueryValueEx(key, 'Install Dir')[0])
            if install_folder and os.path.isdir(install_folder):
                return os.path.normpath(install_folder)
        except Exception:
            pass
    return ''


def _read_user_group_id_from_registry():
    if not HAS_WIN32:
        return None
    access_modes = [0]
    for flag_name in ('KEY_WOW64_32KEY', 'KEY_WOW64_64KEY'):
        flag = getattr(win32con, flag_name, None)
        if flag is not None:
            access_modes.append(win32con.KEY_READ | flag)

    for access in access_modes:
        try:
            key = win32api.RegOpenKeyEx(win32con.HKEY_LOCAL_MACHINE, 'SOFTWARE\\Maxis\\SimCity 4\\Tools', 0, access)
            return win32api.RegQueryValueEx(key, 'User Group ID')[0]
        except Exception:
            pass
    return None


def _enable_faulthandler():
    global _faulthandler_file
    if not _env_true('SC4PIM_FAULTHANDLER'):
        return
    try:
        _faulthandler_file = open(ensure_user_data_dir() / 'faulthandler.log', 'w')
    except OSError:
        _faulthandler_file = None
    if _faulthandler_file is not None:
        faulthandler.enable(file=_faulthandler_file, all_threads=True)
        faulthandler.dump_traceback_later(60, repeat=True, file=_faulthandler_file)
    else:
        faulthandler.enable(all_threads=True)
        faulthandler.dump_traceback_later(60, repeat=True)


def _enable_high_dpi():
    """Mark the process DPI-aware on Windows so text renders crisp on 4K/HiDPI.

    Without this Windows treats the app as DPI-unaware and bitmap-stretches the
    whole window on a high-DPI display, blurring all text and controls. We ask
    for Per-Monitor-v2 (controls re-scale when dragged between monitors of
    different DPI), falling back to the older system-DPI APIs on pre-1703
    Windows. Must run before any window -- including the splash -- is created.

    A bundled manifest (see SC4PIMX.spec) declares the same awareness for the
    frozen exe; this runtime call additionally covers running from source.
    """
    if not sys.platform.startswith('win'):
        return
    import ctypes

    # PER_MONITOR_AWARE_V2 (Windows 10 1703+).
    try:
        ctx = ctypes.c_void_p(-4)  # DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2
        if ctypes.windll.user32.SetProcessDpiAwarenessContext(ctx):
            return
    except (AttributeError, OSError):
        pass
    # Per-Monitor aware (Windows 8.1+): shcore.SetProcessDpiAwareness(2).
    try:
        if ctypes.windll.shcore.SetProcessDpiAwareness(2) == 0:
            return
    except (AttributeError, OSError):
        pass
    # System-DPI aware (Windows Vista+).
    try:
        ctypes.windll.user32.SetProcessDPIAware()
    except (AttributeError, OSError):
        pass


class StartupPanel(wx.Panel):
    """In-window startup status and progress surface."""

    def __init__(self, parent, title='please wait'):
        wx.Panel.__init__(self, parent, -1)
        self.SetBackgroundColour(wx.SystemSettings.GetColour(wx.SYS_COLOUR_WINDOW))
        self.errors = []
        self.value = 0

        outer = wx.BoxSizer(wx.VERTICAL)
        status_row = wx.BoxSizer(wx.HORIZONTAL)
        text_sizer = wx.BoxSizer(wx.VERTICAL)
        self.label_g1 = wx.StaticText(self, -1, title,
                                      style=wx.ST_ELLIPSIZE_MIDDLE)
        font = self.label_g1.GetFont()
        font.SetWeight(wx.FONTWEIGHT_BOLD)
        self.label_g1.SetFont(font)
        text_sizer.Add(self.label_g1, 0, wx.EXPAND | wx.BOTTOM, 3)
        self.label_detail = wx.StaticText(self, -1, '',
                                          style=wx.ST_ELLIPSIZE_MIDDLE)
        text_sizer.Add(self.label_detail, 0, wx.EXPAND)
        status_row.Add(text_sizer, 1, wx.EXPAND | wx.RIGHT, 12)
        self.g1 = wx.Gauge(self, -1, 1000, size=Size(240, -1))
        status_row.Add(self.g1, 0, wx.ALIGN_CENTER_VERTICAL)
        outer.Add(status_row, 0, wx.EXPAND | wx.ALL, 10)

        self.SetSizer(outer)

        self._pulse_timer = wx.Timer(self)
        self.Bind(wx.EVT_TIMER, self._on_pulse, self._pulse_timer)

    def StartPulse(self):
        """Begin the indeterminate gauge animation (main thread only)."""
        if not wx.IsMainThread():
            wx.CallAfter(self.StartPulse)
            return
        self._pulse_timer.Start(120)

    def StopPulse(self):
        if not wx.IsMainThread():
            wx.CallAfter(self.StopPulse)
            return
        if self._pulse_timer.IsRunning():
            self._pulse_timer.Stop()
        # Stopping the timer leaves the native marquee animating; setting a
        # value returns the gauge to determinate mode and freezes it.
        self.g1.SetValue(0)

    def SetProgress(self, value, maximum=None):
        """Update determinate progress on the gauge. Safe to call from any thread."""
        if not wx.IsMainThread():
            wx.CallAfter(self.SetProgress, value, maximum)
            return
        if maximum is None or maximum <= 0:
            if not self._pulse_timer.IsRunning():
                self._pulse_timer.Start(120)
            return
        if self._pulse_timer.IsRunning():
            self._pulse_timer.Stop()
        maximum = int(maximum)
        if self.g1.GetRange() != maximum:
            self.g1.SetRange(maximum)
        self.g1.SetValue(max(0, min(int(value), maximum)))

    def _on_pulse(self, event):
        self.g1.Pulse()

    def Increment(self):
        self.value += 1

    def SetStatus(self, text, detail='', progress=None):
        """Update the visible progress text and optional gauge value. Safe from any thread."""
        if not wx.IsMainThread():
            wx.CallAfter(self.SetStatus, text, detail, progress)
            return
        if self.label_g1.GetLabel() != text:
            self.label_g1.SetLabel(text)
        self.label_detail.SetLabel(detail)
        if progress is not None:
            self.SetProgress(progress[0], progress[1])

    def LogError(self, what):
        self.errors.append(str(what))

    def SetReady(self, background_work=False):
        if background_work:
            self.SetStatus(startupWorkspaceReady, startupFinishingPreviewCache)
        else:
            self.SetStatus(startupWorkspaceReady, '')


class StartupPreviewPanel(wx.Panel):
    """Startup thumbnail renderer occupying the normal lower-left viewer slot."""

    def __init__(self, parent):
        wx.Panel.__init__(self, parent, -1, size=Size(288, 256))
        self.SetMinSize(Size(288, 256))
        self.SetBackgroundColour(wx.SystemSettings.GetColour(wx.SYS_COLOUR_WINDOW))
        self.preview_sizer = wx.BoxSizer(wx.VERTICAL)
        self.preview_bitmap = wx.StaticBitmap(self, -1, wx.Bitmap(1, 1))
        self.preview_label = wx.StaticText(self, -1, '')
        self.preview_sizer.Add(self.preview_bitmap, 0, wx.ALIGN_CENTER | wx.TOP, 6)
        self.preview_sizer.Add(self.preview_label, 0, wx.ALIGN_CENTER | wx.ALL, 5)
        self.SetSizer(self.preview_sizer)
        self.preview_bitmap.Hide()
        self.preview_label.Hide()
        self._embedded_preview = None

    def AttachPreview(self, panel, label=''):
        self.ClearPreview(destroy_embedded=True)
        self._embedded_preview = panel
        self.preview_sizer.Insert(0, panel, 0, wx.ALIGN_CENTER)
        self.preview_label.SetLabel(label)
        self.preview_label.Show(bool(label))
        panel.Show()
        self.Layout()
        self.GetParent().Layout()

    def ShowBitmapPreview(self, item, bitmap):
        if bitmap is None or not bitmap.IsOk():
            return
        if self._embedded_preview is not None:
            self.ClearPreview(destroy_embedded=True)
        image = bitmap.ConvertToImage().Scale(256, 171, wx.IMAGE_QUALITY_BICUBIC)
        self.preview_bitmap.SetBitmap(image.ConvertToBitmap())
        self.preview_label.SetLabel(getattr(item, 'hex_iid', str(item)))
        self.preview_bitmap.Show()
        self.preview_label.Show()
        self.Layout()
        self.GetParent().Layout()

    def ClearPreview(self, destroy_embedded=False):
        panel = self._embedded_preview
        if panel is not None:
            self.preview_sizer.Detach(panel)
            panel.Hide()
            if destroy_embedded:
                panel.Destroy()
            self._embedded_preview = None
        self.preview_bitmap.Hide()
        self.preview_label.SetLabel('')
        self.preview_label.Hide()
        self.Layout()


class RecomputePreviewListCtrl(ULC.UltimateListCtrl):
    def __init__(self, parent):
        ULC.UltimateListCtrl.__init__(
            self,
            parent,
            -1,
            agwStyle=ULC.ULC_REPORT | ULC.ULC_HRULES | ULC.ULC_SHOW_TOOLTIPS | ULC.ULC_SINGLE_SEL,
        )
        self.Bind(wx.EVT_SIZE, self._on_size)

    def _apply_text(self, info, label):
        info._mask = ULC.ULC_MASK_TEXT
        label = label or ""
        if "\n" in label or "\r" in label:
            info._text = label.replace("\r\n", " ").replace("\r", " ").replace("\n", " ")
            info._tooltip = label
            info._mask |= ULC.ULC_MASK_TOOLTIP
        else:
            info._text = label

    def InsertItem(self, index, label):
        info = ULC.UltimateListItem()
        info._itemId = index
        self._apply_text(info, label)
        info._mask |= ULC.ULC_MASK_KIND
        info._kind = 1
        self._mainWin.InsertItem(info)
        return index

    def InsertHeaderItem(self, index, label):
        info = ULC.UltimateListItem()
        info._itemId = index
        self._apply_text(info, label)
        info.SetTextColour(wx.Colour(78, 86, 94))
        info._mask |= ULC.ULC_MASK_FONTCOLOUR
        font = self.GetFont()
        font.SetWeight(wx.FONTWEIGHT_BOLD)
        info.SetFont(font)
        info._mask |= ULC.ULC_MASK_FONT
        self._mainWin.InsertItem(info)
        return index

    def SetItem(self, index, col, label):
        info = ULC.UltimateListItem()
        info._itemId = index
        info._col = col
        self._apply_text(info, label)
        self._mainWin.SetItem(info)
        return True

    def SetCellImage(self, index, col, image):
        self.SetItemColumnImage(index, col, image)

    def CheckItem(self, index, checked, send_event=False):
        item = ULC.CreateListItem(index, 0)
        item = self._mainWin.GetItem(item, 0)
        self._mainWin.CheckItem(item, checked, send_event)

    def SetCellTextColour(self, index, col, colour):
        info = ULC.UltimateListItem()
        info._itemId = index
        info._col = col
        info._mask = ULC.ULC_MASK_FONTCOLOUR
        info.SetTextColour(colour)
        self._mainWin.SetItem(info)

    def SetRowTextColour(self, index, colour):
        for col in range(self.GetColumnCount()):
            self.SetCellTextColour(index, col, colour)

    def _on_size(self, event):
        event.Skip()
        wx.CallAfter(self.AutoFillLastColumn)

    def AutoFillLastColumn(self):
        count = self.GetColumnCount()
        if count < 2:
            return
        used = sum(self.GetColumnWidth(c) for c in range(count - 1))
        remaining = self.GetClientSize().width - used - 4
        if remaining > 80:
            self.SetColumnWidth(count - 1, remaining)


class RecomputePreviewDialog(wx.Dialog):
    """Dry-run preview for category property recomputation."""

    def __init__(self, parent, category, filling_degree):
        wx.Dialog.__init__(self, parent, -1, "%s - %s" % (recomputePreviewTitle, category.Name),
                           style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER)
        UITheme.apply_app_icon(self)
        self.page = parent
        self.category = category
        self.rows = []
        self._apply_all = False
        self._preview_timer = wx.Timer(self)

        root = wx.BoxSizer(wx.VERTICAL)
        top = wx.BoxSizer(wx.VERTICAL)
        fd_row = wx.BoxSizer(wx.HORIZONTAL)
        fd_row.Add(wx.StaticText(self, -1, recomputePreviewFillingDegree), 0,
                   wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 8)
        self.fillingDegree = wx.TextCtrl(self, -1, str(filling_degree), style=wx.TE_PROCESS_ENTER)
        self.showUnchanged = wx.CheckBox(self, -1, recomputePreviewShowUnchanged)
        fd_row.Add(self.fillingDegree, 0, wx.RIGHT, 6)
        fd_row.Add(self.showUnchanged, 0, wx.ALIGN_CENTER_VERTICAL)
        top.Add(fd_row, 0, wx.EXPAND)
        root.Add(top, 0, wx.EXPAND | wx.ALL, 8)

        self._visible_row_indices = []
        self.list = RecomputePreviewListCtrl(self)
        self.list.InsertColumn(0, recomputePreviewColApply, width=55)
        self.list.InsertColumn(1, recomputePreviewColStatus, width=90)
        self.list.InsertColumn(2, recomputePreviewColTrend, width=38)
        self.list.InsertColumn(3, recomputePreviewColProperty, width=220)
        self.list.InsertColumn(4, recomputePreviewColCurrent, width=260)
        self.list.InsertColumn(5, recomputePreviewColRecomputed, width=260)
        self._trend_images = wx.ImageList(16, 16, True)
        self._trend_icon_indices = {
            1: self._trend_images.Add(
                icon_bitmap("arrow-up", 16, UITheme.as_html(UITheme.select((20, 115, 55), (74, 222, 128))))
            ),
            -1: self._trend_images.Add(
                icon_bitmap("arrow-down", 16, UITheme.as_html(UITheme.select((170, 35, 35), (248, 113, 113))))
            ),
            0: self._trend_images.Add(
                icon_bitmap("minus", 16, UITheme.as_html(UITheme.select((95, 100, 105), (156, 163, 175))))
            ),
        }
        self.list.SetImageList(self._trend_images, wx.IMAGE_LIST_SMALL)
        root.Add(self.list, 1, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 8)

        self.status = wx.StaticText(self, -1, "")
        root.Add(self.status, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 8)

        row_buttons = wx.BoxSizer(wx.HORIZONTAL)
        self.selectAll = wx.Button(self, -1, recomputePreviewSelectAll)
        self.selectNone = wx.Button(self, -1, recomputePreviewSelectNone)
        set_button_icon(self.selectAll, "select-all")
        set_button_icon(self.selectNone, "deselect")
        row_buttons.Add(self.selectAll, 0, wx.RIGHT, 4)
        row_buttons.Add(self.selectNone, 0, wx.RIGHT, 4)
        root.Add(row_buttons, 0, wx.ALIGN_RIGHT | wx.LEFT | wx.RIGHT | wx.BOTTOM, 8)

        buttons = wx.BoxSizer(wx.HORIZONTAL)
        self.applySelected = wx.Button(self, wx.ID_OK, recomputePreviewApplySelected)
        self.applyAll = wx.Button(self, -1, recomputePreviewApplyAll)
        self.cancel = dialog_button(self, wx.ID_CANCEL)
        set_button_icon(self.applySelected, "check")
        set_button_icon(self.applyAll, "checks")
        self.applySelected.SetDefault()
        buttons.AddStretchSpacer(1)
        buttons.Add(self.applySelected, 0, wx.RIGHT, 6)
        buttons.Add(self.applyAll, 0, wx.RIGHT, 6)
        buttons.Add(self.cancel, 0)
        root.Add(buttons, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 8)

        self.SetSizer(root)
        self.SetMinSize((900, 480))
        self.SetSize((980, 560))
        self.Bind(wx.EVT_TEXT_ENTER, self.OnPreview, self.fillingDegree)
        self.Bind(wx.EVT_TEXT, self.OnFillingDegreeChanged, self.fillingDegree)
        self.Bind(wx.EVT_TIMER, self.OnPreviewTimer, self._preview_timer)
        self.Bind(wx.EVT_CHECKBOX, self.OnShowUnchanged, self.showUnchanged)
        self.list.Bind(ULC.EVT_LIST_ITEM_CHECKED, self.OnTableChecked)
        self.Bind(wx.EVT_BUTTON, self.OnSelectAll, self.selectAll)
        self.Bind(wx.EVT_BUTTON, self.OnSelectNone, self.selectNone)
        self.Bind(wx.EVT_BUTTON, self.OnApplySelected, self.applySelected)
        self.Bind(wx.EVT_BUTTON, self.OnApplyAll, self.applyAll)
        self.RefreshPreview()
        self.Layout()
        self.CentreOnParent()

    def _status_tag(self, status):
        return "[%s]" % status

    def _status_colour(self, status):
        if status == recomputePreviewStatusAdd:
            return UITheme.select((20, 115, 55), (74, 222, 128))
        if status == recomputePreviewStatusUpdate:
            return UITheme.select((150, 95, 0), (251, 191, 36))
        if status == recomputePreviewStatusRemove:
            return UITheme.select((170, 35, 35), (248, 113, 113))
        return UITheme.select((95, 100, 105), (156, 163, 175))

    def _trend_colour(self, delta):
        if delta == 1:
            return UITheme.select((20, 115, 55), (74, 222, 128))
        if delta == -1:
            return UITheme.select((170, 35, 35), (248, 113, 113))
        return UITheme.select((95, 100, 105), (156, 163, 175))

    def _group_specs(self, show_unchanged):
        specs = [
            (recomputePreviewStatusAdd, recomputePreviewGroupAdd),
            (recomputePreviewStatusUpdate, recomputePreviewGroupUpdate),
            (recomputePreviewStatusRemove, recomputePreviewGroupRemove),
        ]
        if show_unchanged:
            specs.append((recomputePreviewStatusSame, recomputePreviewGroupSame))
        return specs

    def _selected_count(self):
        return sum(1 for row in self.rows if row["selected"])

    def _update_apply_summary(self):
        selected = self._selected_count()
        self.applySelected.SetLabel(recomputePreviewApplySelectedCount % selected)
        self.applySelected.Enable(selected > 0)
        self.Layout()

    def FillingDegreeValue(self):
        try:
            value = float(self.fillingDegree.GetValue().strip())
        except ValueError:
            raise ValueError(recomputePreviewInvalidFillingDegree)
        if value < 0.0:
            raise ValueError(recomputePreviewInvalidFillingDegree)
        return value

    def RefreshPreview(self):
        try:
            filling_degree = self.FillingDegreeValue()
        except ValueError as exc:
            self.status.SetLabel(str(exc))
            return
        self.rows = build_recompute_preview_rows(
            self.page.virtual_dat, self.page.exemplar, self.category,
            self.page.parent.parent.GID, filling_degree)
        self.RefreshList()

    def RefreshList(self):
        self.list.Freeze()
        try:
            self.list.DeleteAllItems()
            self._visible_row_indices = []
            shown = 0
            selected = 0
            changes = 0
            show_unchanged = self.showUnchanged.GetValue()
            for row in self.rows:
                if row["status"] != recomputePreviewStatusSame:
                    changes += 1
                if row["selected"]:
                    selected += 1
            for status, label in self._group_specs(show_unchanged):
                group = [(idx, row) for idx, row in enumerate(self.rows) if row["status"] == status]
                if not group:
                    continue
                header = self.list.InsertHeaderItem(self.list.GetItemCount(), "%s (%d)" % (label, len(group)))
                self.list.SetRowTextColour(header, UITheme.select((78, 86, 94), (186, 194, 204)))
                for idx, row in group:
                    item = self.list.InsertItem(self.list.GetItemCount(), "")
                    self._visible_row_indices.append((item, idx))
                    self.list.SetItem(item, 1, self._status_tag(row["status"]))
                    self.list.SetItem(item, 2, "")
                    if row["delta"] in self._trend_icon_indices:
                        self.list.SetCellImage(item, 2, self._trend_icon_indices[row["delta"]])
                    self.list.SetItem(item, 3, row["name"])
                    self.list.SetItem(item, 4, row["current"])
                    self.list.SetItem(item, 5, row["recomputed"])
                    self.list.SetCellTextColour(item, 1, self._status_colour(row["status"]))
                    if row["delta"] == 1:
                        self.list.SetCellTextColour(item, 5, UITheme.select((20, 115, 55), (74, 222, 128)))
                    elif row["delta"] == -1:
                        self.list.SetCellTextColour(item, 5, UITheme.select((170, 35, 35), (248, 113, 113)))
                    self.list.CheckItem(item, bool(row["selected"]))
                    shown += 1
            if shown == 0:
                item = self.list.InsertItem(0, "")
                self.list.SetItem(item, 3, recomputePreviewNoChanges)
            self.status.SetLabel(recomputePreviewCount % (changes, selected))
            self._update_apply_summary()
        finally:
            self.list.Thaw()

    def _sync_checks(self):
        if not hasattr(self.list, "IsItemChecked"):
            return
        for item, idx in self._visible_row_indices:
            if 0 <= idx < len(self.rows):
                self.rows[idx]["selected"] = self.list.IsItemChecked(item)
        self._update_apply_summary()

    def SelectedRows(self):
        self._sync_checks()
        return [row for row in self.rows if row["selected"]]

    def OnPreview(self, event):
        if self._preview_timer.IsRunning():
            self._preview_timer.Stop()
        self.RefreshPreview()

    def OnFillingDegreeChanged(self, event):
        self._preview_timer.StartOnce(250)
        event.Skip()

    def OnPreviewTimer(self, event):
        self.RefreshPreview()

    def OnShowUnchanged(self, event):
        self._sync_checks()
        self.RefreshList()

    def OnTableChecked(self, event):
        self._sync_checks()
        event.Skip()

    def OnSelectAll(self, event):
        for row in self.rows:
            if row["status"] != recomputePreviewStatusSame:
                row["selected"] = True
        self.RefreshList()

    def OnSelectNone(self, event):
        for row in self.rows:
            row["selected"] = False
        self.RefreshList()

    def OnApplySelected(self, event):
        self._apply_all = False
        self.EndModal(wx.ID_OK)

    def OnApplyAll(self, event):
        for row in self.rows:
            if row["status"] != recomputePreviewStatusSame:
                row["selected"] = True
        self._apply_all = True
        self.EndModal(wx.ID_OK)


class MyTreeCtrl(wx.TreeCtrl):

    def __init__(self, virtual_dat, wx_parent, main_frame, style, size):
        wx.TreeCtrl.__init__(self, wx_parent, -1, style=style | wx.TR_EDIT_LABELS, size=size)
        self.parent = main_frame
        self.virtual_dat = virtual_dat
        self.root = self.AddRoot(treeRootMsg)
        self.resources_item = self.AppendItem(self.root, treeResourceMsg)
        self.standard_models_item = self.AppendItem(self.resources_item, treeStdModelMsg)
        self.SetItemData(self.standard_models_item, virtual_dat.standardModels)
        self.other_models_item = self.AppendItem(self.resources_item, treeOtherModelMsg)
        self.SetItemData(self.other_models_item, virtual_dat.otherModels)
        self.atcs_item = self.AppendItem(self.resources_item, treeAnimMsg)
        self.SetItemData(self.atcs_item, virtual_dat.atcs)
        self.descriptions_item = self.AppendItem(self.root, treeDescMsg)

        def CreateCat(cat, root):
            item = self.AppendItem(root, cat.Name)
            self.SetItemData(item, cat)
            cat.item = item
            for child in cat.childs:
                CreateCat(child, item)

        CreateCat(virtual_dat.rootCategory, self.descriptions_item)
        self.entry2Item = {}
        self.families = {}
        self.Bind(wx.EVT_RIGHT_DOWN, self.OnRightDown)
        self.Bind(wx.EVT_TREE_BEGIN_LABEL_EDIT, self.OnBeginEdit)
        self.Bind(wx.EVT_TREE_END_LABEL_EDIT, self.OnEndEdit)

    # ------------------------------------------------------------------
    # Tree navigation helpers: descriptor counts, collapse/expand state
    # persistence and incremental category search.
    # ------------------------------------------------------------------

    def _walk(self, item=None):
        """Yield every tree item in pre-order (parents before children)."""
        if item is None:
            item = self.GetRootItem()
        yield item
        child, cookie = self.GetFirstChild(item)
        while child.IsOk():
            yield from self._walk(child)
            child = self.GetNextSibling(child)

    def _item_key(self, item):
        """A stable string identifier for a tree item, or None if unkeyable.

        Used to persist which categories the user left expanded.
        """
        for fixed, key in ((self.root, 'root'),
                            (self.resources_item, 'res'),
                            (self.standard_models_item, 'std'),
                            (self.other_models_item, 'oth'),
                            (self.atcs_item, 'atc'),
                            (self.descriptions_item, 'desc')):
            if item == fixed:
                return key
        data = self.GetItemData(item)
        if data is not None and hasattr(data, 'ID') and hasattr(data, 'descriptors'):
            return 'cat:%s' % (data.ID,)
        return None

    def RefreshCounts(self):
        """Append a ``(N)`` descriptor count to every category label."""
        self.Freeze()
        try:
            for item, base in ((self.standard_models_item, treeStdModelMsg),
                               (self.other_models_item, treeOtherModelMsg),
                               (self.atcs_item, treeAnimMsg)):
                data = self.GetItemData(item)
                count = len(data) if data is not None else 0
                self.SetItemText(item, '%s (%d)' % (base, count))
            for cat in self.virtual_dat.categories.values():
                cat_item = getattr(cat, 'item', None)
                if cat_item is None or not cat_item.IsOk():
                    continue
                count = len(cat.descriptors)
                if count:
                    self.SetItemText(cat_item, '%s (%d)' % (cat.Name, count))
                else:
                    self.SetItemText(cat_item, cat.Name)
        finally:
            self.Thaw()

    def GetExpandedKeys(self):
        """Identifiers of every currently expanded item, for persistence."""
        keys = []
        for item in self._walk():
            if self.ItemHasChildren(item) and self.IsExpanded(item):
                key = self._item_key(item)
                if key is not None:
                    keys.append(key)
        return keys

    def ApplyExpandedKeys(self, keys):
        """Restore a previously saved expansion state (collapse everything else)."""
        wanted = set(keys or [])
        if not wanted:
            return
        self.Freeze()
        try:
            self.CollapseAll()
            for item in self._walk():
                if self._item_key(item) in wanted:
                    self.Expand(item)
        finally:
            self.Thaw()

    def FindCategory(self, text, after_selection=False):
        """Select the next category whose label contains *text*.

        Returns True on a match. With ``after_selection`` the search starts
        just past the current selection and wraps around, so repeated calls
        cycle through every match.
        """
        needle = (text or '').strip().lower()
        if not needle:
            return False
        items = list(self._walk())
        start = 0
        if after_selection:
            current = self.GetSelection()
            for i, item in enumerate(items):
                if item == current:
                    start = i + 1
                    break
        order = items[start:] + items[:start]
        for item in order:
            if needle in self.GetItemText(item).lower():
                self.EnsureVisible(item)
                self.SelectItem(item)
                return True
        return False

    def OnBeginEdit(self, event):
        item = event.GetItem()
        data = self.GetItemData(item)
        if data is not None and data.__class__ == DictWrapper and data.parentID == 4089087265:
            pass
        else:
            event.Veto()
        return

    def OnEndEdit(self, event):
        if event.IsEditCancelled():
            return
        item = event.GetItem()
        data = self.GetItemData(item)
        file_name_base = 'Family ' + event.GetLabel()
        family = data.ID
        instance_id = family + 268435456 & 4294967295
        buffer = struct.pack('III', 87304289, 1740496652, instance_id)
        buffer += struct.pack('II', 0, 0)
        entry = SC4Entry(buffer, 0, os.path.join(self.parent.rootFolder,
                                                 '%s-0x%08x-0x%08x-0x%08x.SC4Desc' % (file_name_base, 87304289,
                                                                                      1740496652, instance_id)))
        entry.virtualDAT = self.virtual_dat
        props = []
        descs_in_family = self.virtual_dat.categories[family].descriptors
        type_prop = 30
        if descs_in_family:
            for desc in descs_in_family:
                type_prop = desc.exemplar.GetProp(16)[0]
                break

        props.append(CreateAPropFromString(self.virtual_dat.properties[16], '0x%08X' % type_prop))
        props.append(CreateAPropFromString(self.virtual_dat.properties[32], str(event.GetLabel())))
        props.append(CreateAPropFromString(self.virtual_dat.properties[662775920], '0x%08X' % family))

        def prop_sort(x, y):
            return (x[2:2 + 8] > y[2:2 + 8]) - (x[2:2 + 8] < y[2:2 + 8])

        props.sort(key=functools.cmp_to_key(prop_sort))
        buffer = 'CQZT1###\r\n' + 'ParentCohort=Key:{0x00000000,0x00000000,0x00000000}\r\n' + 'PropCount=0x%08x\r\n' % len(
            props)
        buffer += '\r\n'.join(props)
        entry.content = entry.rawContent = buffer
        exemplar = SC4Exemplar(entry, self.virtual_dat)
        exemplar.sig = 'CQZB1###'
        exemplar.entry = entry
        entry.exemplar = exemplar
        descriptor = BuildingDesc(entry)
        self.parent.FillPropList(descriptor, False)
        entry.exemplar.Maj()
        entries = [entry]
        WriteADat(entry.fileName, entries, None, True)
        self.virtual_dat.addEntries(entries, None, False, False)
        self.virtual_dat.cohorts.append(entry)
        self.virtual_dat.categories[family].descriptors.append(descriptor)
        self.Delete(item)
        self.virtual_dat.categories[data.parentID].childs.remove(data)
        data.parentID = 4089086497
        data.parent = self.virtual_dat.categories[data.parentID]
        data.parent.childs.append(data)
        data.Name = event.GetLabel() + ' - [0x%08X]' % family
        item = self.AppendItem(data.parent.item, data.Name)
        self.SetItemData(item, data)
        data.item = item
        self.EnsureVisible(item)
        self.SelectItem(item)
        return

    def OnRightDown(self, event):
        pt = event.GetPosition()
        item, flags = self.HitTest(pt)
        if item:
            self.SelectItem(item)
            data = self.GetItemData(item)
            if data is not None:
                if data.__class__ == DictWrapper:
                    if data.parentID == 4089087265:
                        self.EditLabel(item)
        return

    def Recategorize(self, desc, is_old=True, do_finalize=True):
        def ensure_cohort_exemplar(cohort):
            if cohort is None:
                return False
            if 'exemplar' in cohort.__dict__:
                return True
            try:
                cohort.read_file(None, True, True)
                cohort.exemplar = SC4Exemplar(cohort, self.virtual_dat)
                cohort.rawContent = None
                cohort.content = None
                return True
            except Exception:
                logger.debug(
                    'Unable to load family cohort exemplar 0x%08X 0x%08X 0x%08X from %s',
                    cohort.tgi[0],
                    cohort.tgi[1],
                    cohort.tgi[2],
                    cohort.fileName,
                    exc_info=True,
                )
                return False

        if is_old:
            for idCat, category in self.virtual_dat.categories.items():
                try:
                    category.descriptors.remove(desc)
                    continue
                except ValueError:
                    pass

        if not Categorize(self.virtual_dat.rootCategory, desc):
            if desc.exemplar.GetProp(16)[0] == 2:
                self.virtual_dat.categories[3540939231].descriptors.append(desc)
                desc.cats = [3540939231]
            if desc.exemplar.GetProp(16)[0] == 16:
                self.virtual_dat.categories[3379372343].descriptors.append(desc)
                desc.cats = [3379372343]
        prop_families = desc.exemplar.GetProp(662775920)
        if prop_families:
            for raw_family in prop_families:
                family = raw_family & 0xFFFFFFFF
                if family not in self.virtual_dat.categories:
                    parent_family_cat_id = 4089087265
                    name = '0x%08X' % family
                    is_named_family = False
                    chosen_cohort = self.virtual_dat.getEntry(87304289, 1740496652, family + 268435456 & 4294967295)
                    if chosen_cohort is None:
                        potential_cohorts = []
                        potential_cohorts = self.virtual_dat.getEntries(87304289, 0, family + 268435456 & 4294967295,
                                                                        gMask=0)
                    else:
                        chosen_cohort.cats = [
                            4089082401]
                        potential_cohorts = [chosen_cohort]
                    for cohort in potential_cohorts:
                        if ensure_cohort_exemplar(cohort):
                            name = cohort.exemplar.GetProp(32)
                            if name is not None:
                                name = name[0] + ' - [0x%08X]' % family
                                parent_family_cat_id = 4089086497
                                is_named_family = True
                                chosen_cohort = cohort
                                break
                    if not is_named_family:
                        builtin = self.virtual_dat.builtin_family_names.get(family)
                        if builtin:
                            name = builtin + ' - [0x%08X]' % family
                            parent_family_cat_id = 4089086497
                            is_named_family = True

                    xml_str = '<?xml version="1.0" encoding="UTF-8"?><temp><CATEGORY Name=%s ID="%s" ParentID="%s">' % (
                        quoteattr(name), hex2str(family), hex2str(parent_family_cat_id))
                    xml_str += '</CATEGORY></temp>'
                    try:
                        xml_doc = xml.dom.minidom.parseString(xml_str)
                    except Exception:
                        logger.warning('Problem with family %s 0x%08X', name, family,
                                       exc_info=True)
                        return

                    for subNode in xml_doc.documentElement.childNodes:
                        if subNode.nodeType == subNode.ELEMENT_NODE and subNode.tagName == 'CATEGORY':
                            category = readCategoryDef(subNode)
                            if category.parentID != 0:
                                category.parent = self.virtual_dat.categories[category.parentID]
                                category.imgName = category.parent.imgName
                                category.imgIdx = category.parent.imgIdx
                                self.virtual_dat.categories[category.parentID].childs.append(category)
                            else:
                                self.virtual_dat.rootCategory = category
                            self.virtual_dat.categories[category.ID] = category
                            item = self.AppendItem(category.parent.item, category.Name)
                            self.SetItemData(item, category)
                            category.item = item

                    if chosen_cohort and is_named_family and ensure_cohort_exemplar(chosen_cohort):
                        desc_cohort = BuildingDesc(chosen_cohort)
                        self.virtual_dat.categories[family].descriptors.append(desc_cohort)
                try:
                    self.virtual_dat.categories[family].descriptors.append(desc)
                except Exception:
                    logger.warning('Bizarre problem with family %s 0x%08X in %s',
                                   name, family, desc.exemplar.entry.fileName)

        if do_finalize:
            FinalizeCategory(self.virtual_dat.rootCategory)
            self.parent.RefreshItemsList()
            self.RefreshCounts()
        return

    def UpdateEntry(self, entry, virtual_dat, is_standard, dlg):
        if dlg:
            dlg.Increment()
        if entry.tgi[0] == 2058686020:
            if entry.tgi[1] == 159781726 and entry.tgi[2] & 15 in [3, 8, 13]:
                virtual_dat.allTextures.append(entry)
        if entry.tgi[0] == 1523640343 and entry.tgi[2] & 4095 == 0:
            model = SC4Model(entry.tgi[1], entry.tgi[2], virtual_dat)
            if model.complete:
                virtual_dat.standardModelsDict[entry.tgi] = model
                virtual_dat.standardModels.append(StandardModel(entry, model))
            else:
                # Animated / single-mesh S3Ds don't follow the IID+N variant
                # pattern that SC4Model expects, so they fail is_valid and were
                # previously dropped. Fall back to SC4ModelMesh so they reach
                # otherModels and the thumbnail pipeline.
                del model
                what = SC4ModelMesh(entry.tgi[1], entry.tgi[2], virtual_dat)
                if what.is_valid:
                    virtual_dat.otherModels.append(StandardModel(entry, what))
                    virtual_dat.otherModelsDict[entry.tgi] = what
        if entry.tgi[0] == 698733036:
            atc = ATC(entry, virtual_dat)
            virtual_dat.atcsDict[entry.tgi] = atc
            virtual_dat.atcs.append(ATCProxy(entry, atc))
        if entry.tgi[0] == 87304289:
            if 'exemplar' not in entry.__dict__:
                try:
                    entry.read_file(None, True, True)
                except OSError as exc:
                    # Unreadable source file (e.g. a >MAX_PATH path on a
                    # process without Win32 long-path support): skip this
                    # entry the way the cold scan skips the whole file.
                    logger.warning('Skipping unreadable entry %s in %s: %s',
                                   entry.tgi, entry.fileName, exc)
                    return
                exemplar = SC4Exemplar(entry, virtual_dat)
                entry.exemplar = exemplar
                entry.rawContent = None
                entry.content = None
            else:
                entry.rawContent = None
                entry.content = None
                exemplar = entry.exemplar
        # Index base-game Maxis T21s (canonical group 0x89AC5643) compactly so
        # the unified T21 browser can display and clone them as safe overrides
        # without parsing unrelated SimCity_1..5.dat exemplars.
        if is_standard and entry.tgi[0] == EXEMPLAR_TYPE and entry.tgi[1] == T21_GROUP_ID:
            if 'exemplar' not in entry.__dict__:
                try:
                    entry.read_file(None, True, True)
                except OSError as exc:
                    logger.warning('Skipping unreadable entry %s in %s: %s',
                                   entry.tgi, entry.fileName, exc)
                    return
                exemplar = SC4Exemplar(entry, virtual_dat)
                entry.exemplar = exemplar
                entry.rawContent = None
                entry.content = None
            else:
                entry.rawContent = None
                entry.content = None
                exemplar = entry.exemplar
            _0x10 = exemplar.GetProp(16)
            if _0x10 is not None and _0x10[0] == EXEMPLAR_TYPE_T21:
                maxis_dir = getattr(self.parent, 'maxisFolder', None)
                desc = T21Desc(entry, virtual_dat, maxis_folder=maxis_dir, release_exemplar=True)
                virtual_dat.RegisterT21Descriptor(desc)
                t21_cat = virtual_dat.categories.get(T21_CATEGORY_ID)
                if t21_cat is not None:
                    t21_cat.descriptors.append(desc)
                    desc.cats.append(t21_cat.ID)
            else:
                entry.exemplar.free()
                del entry.exemplar
            return
        if not is_standard and entry.tgi[0] == EXEMPLAR_TYPE:
            if 'exemplar' not in entry.__dict__:
                try:
                    entry.read_file(None, True, True)
                except OSError as exc:
                    # See the cohort branch above: skip, don't abort startup.
                    logger.warning('Skipping unreadable entry %s in %s: %s',
                                   entry.tgi, entry.fileName, exc)
                    return
                exemplar = SC4Exemplar(entry, virtual_dat)
                entry.exemplar = exemplar
                entry.rawContent = None
                entry.content = None
            else:
                entry.rawContent = None
                entry.content = None
                exemplar = entry.exemplar
            desc = None
            _0x10 = exemplar.GetProp(16)
            if _0x10 is not None and _0x10[0] == EXEMPLAR_TYPE_T21:
                maxis_dir = getattr(self.parent, 'maxisFolder', None)
                desc = T21Desc(entry, virtual_dat, maxis_folder=maxis_dir, release_exemplar=True)
                virtual_dat.RegisterT21Descriptor(desc)
                t21_cat = virtual_dat.categories.get(T21_CATEGORY_ID)
                if t21_cat is not None:
                    t21_cat.descriptors.append(desc)
                    desc.cats.append(t21_cat.ID)
                return
            if _0x10 is not None and _0x10[0] == 30:
                desc = PropDesc(entry)
            if _0x10 is not None and _0x10[0] == 2:
                desc = BuildingDesc(entry)
            if _0x10 is not None and _0x10[0] == 17:
                desc = FoundationDesc(entry)
            if _0x10 is not None and _0x10[0] == 15:
                desc = FloraDesc(entry)
            if _0x10 is not None and _0x10[0] == 16:
                desc = LotDesc(entry)
            if _0x10 is not None and _0x10[0] == SUBMENU_BUTTON_KIND:
                # Submenu buttons have no place in the asset browser, but the
                # submenu tree and the parent-menu pickers read their props, so
                # keep the parsed exemplar instead of freeing it.
                return
            if desc is not None:
                self.Recategorize(desc, False, False)
            else:
                del desc
                entry.exemplar.free()
                del entry.exemplar
                del exemplar
        return


_T21_RULE_COLUMNS = ('rot', 'flip', 'zones', 'wealth', 'size', 'props')
_T21_FLIP_INDEX = {FLIP_ANY: 0, FLIP_FLIPPED_ONLY: 1, FLIP_UNFLIPPED_ONLY: 2}
# Above this many values, a column filter list is too long to use. The search box is better there.
_COLUMN_FILTER_MAX_VALUES = 60


def _t21_column_tokens(desc, key):
    """The values of a T21 rule column. A row can have several, for example one per zone."""
    if key == 'rot':
        return {str(r) for r in range(4) if (desc.rotations >> r) & 1}
    if key == 'zones':
        return {LEXT21ZoneCodes[z] for z in desc.zones if 0 <= z < len(LEXT21ZoneCodes)}
    if key == 'wealth':
        return {WEALTH_NAMES.get(w, str(w)) for w in desc.wealths}
    return {_t21_column_text(desc, key)}


def _t21_column_text(desc, key):
    if key == 'rot':
        return ''.join(sorted(_t21_column_tokens(desc, key))) or '-'
    if key == 'flip':
        idx = _T21_FLIP_INDEX.get(desc.flips)
        return LEXT21FlipShort[idx] if idx is not None else str(desc.flips)
    if key == 'zones':
        if set(desc.zones) >= set(range(16)):
            return LEXT21ColumnAll
        return ' '.join(LEXT21ZoneCodes[z] for z in sorted(set(desc.zones)) if 0 <= z < len(LEXT21ZoneCodes))
    if key == 'wealth':
        if set(desc.wealths) >= set(WEALTH_NAMES):
            return LEXT21ColumnAll
        return ','.join(WEALTH_NAMES.get(w, str(w)) for w in sorted(set(desc.wealths)))
    if key == 'size':
        return '%dx%d' % (desc.pattern_size, desc.pattern_size)
    if key == 'props':
        return str(desc.prop_count)
    return ''


def _column_token_sort_key(key, token):
    if key == 'zones' and token in LEXT21ZoneCodes:
        return (0, LEXT21ZoneCodes.index(token), '')
    if key == 'wealth':
        names = list(WEALTH_NAMES.values())
        if token in names:
            return (0, names.index(token), '')
    if key in ('props', 'size') and token[:1].isdigit():
        return (0, int(token.split('x')[0]), '')
    return (1, 0, token.casefold())


class ColumnFilterPopup(wx.PopupTransientWindow):
    """Checklist of the values of one list column. A change filters the list at once."""

    def __init__(self, parent, values, counts, allowed, on_change):
        wx.PopupTransientWindow.__init__(self, parent, wx.BORDER_SIMPLE)
        self._values = values
        self._on_change = on_change
        panel = wx.Panel(self)
        sizer = wx.BoxSizer(wx.VERTICAL)
        buttons = wx.BoxSizer(wx.HORIZONTAL)
        for label, state in ((LEXColumnFilterAll, True), (LEXColumnFilterNone, False)):
            btn = wx.Button(panel, label=label, style=wx.BU_EXACTFIT)
            btn.Bind(wx.EVT_BUTTON, lambda _e, st=state: self._set_all(st))
            buttons.Add(btn, 0, wx.RIGHT, 4)
        sizer.Add(buttons, 0, wx.ALL, 4)
        labels = ['%s  (%d)' % (v if v else LEXColumnFilterEmpty, counts[v]) for v in values]
        self.checks = wx.CheckListBox(panel, choices=labels, size=(220, min(22 * len(labels) + 6, 420)))
        for i, v in enumerate(values):
            self.checks.Check(i, allowed is None or v in allowed)
        self.checks.Bind(wx.EVT_CHECKLISTBOX, lambda _e: self._changed())
        sizer.Add(self.checks, 1, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 4)
        panel.SetSizer(sizer)
        sizer.Fit(panel)
        self.SetClientSize(panel.GetSize())

    def _set_all(self, state):
        for i in range(self.checks.GetCount()):
            self.checks.Check(i, state)
        self._changed()

    def _changed(self):
        checked = {self._values[i] for i in self.checks.GetCheckedItems()}
        self._on_change(None if len(checked) == len(self._values) else checked)


class VirtualListCtrl(wx.ListCtrl, listmix.ListCtrlAutoWidthMixin):

    def __init__(self, parent):
        wx.ListCtrl.__init__(self, parent, -1, style=wx.LC_REPORT | wx.LC_VIRTUAL | wx.TAB_TRAVERSAL | wx.LC_SINGLE_SEL)
        listmix.ListCtrlAutoWidthMixin.__init__(self)
        self.SetItemCount(0)
        # all_datas is the full backing list; list_datas is the filtered view
        # that is actually displayed. They are the same object when no filter
        # is active. Row indices everywhere refer to list_datas.
        self.all_datas = []
        self.list_datas = []
        self.filter_text = ''
        self.scope_filter = None
        # Column key -> the values a row must have one of. Set from the header right-click menu.
        self.column_filters = {}
        self.column_labels = []
        self.on_filter_change = None
        # Active column layout; FillItemsList* sets the appropriate keys.
        self.columns = ['name', 'file']
        # False for the T21 list: each fill is one more full redraw.
        self.fill_last_column = True
        self.sort_col = -1
        self.sort_ascending = True
        odd_background, even_background = alternating_list_colours()
        self.attr1 = wx.ItemAttr()
        self.attr1.SetBackgroundColour(odd_background)
        self.attr2 = wx.ItemAttr()
        self.attr2.SetBackgroundColour(even_background)
        # Lazily-loaded row thumbnails. thumb_provider maps a list_datas entry
        # to a JPG path (or None); thumb_index caches path -> image-list index.
        self.thumb_size = 32
        self.thumbs = None
        # A 1x1 image list used when thumbnails are off: wxMSW will not shrink
        # a list's row height back after SetImageList(None), but swapping in a
        # tiny image list does, so non-thumbnail views keep compact rows.
        self.thumbs_empty = None
        self.thumb_index = {}
        self.thumb_provider = None
        self.Bind(wx.EVT_LIST_COL_CLICK, self.OnListHeaderClick)
        self.Bind(wx.EVT_LIST_COL_RIGHT_CLICK, self.OnListHeaderRightClick)
        return

    def _doResize(self):
        if self.fill_last_column:
            listmix.ListCtrlAutoWidthMixin._doResize(self)

    def SetThumbnailProvider(self, provider):
        """Show a small thumbnail per row.

        *provider* is a callable mapping a ``list_datas`` entry to a thumbnail
        JPG path, or None to disable thumbnails for the current layout. The
        image list is created on first use and the JPGs are decoded lazily by
        :meth:`OnGetItemImage` -- only rows actually scrolled into view pay the
        decode cost. When disabled the image list is detached so rows without
        thumbnails keep their normal (compact) height.
        """
        self.thumb_provider = provider
        if self.thumbs is None:
            self.thumbs = wx.ImageList(self.thumb_size, self.thumb_size, True)
        if self.thumbs_empty is None:
            self.thumbs_empty = wx.ImageList(1, 1, True)
        self.SetImageList(self.thumbs if provider is not None else self.thumbs_empty,
                          wx.IMAGE_LIST_SMALL)

    def _thumb_index(self, path):
        key = str(path)
        cached = self.thumb_index.get(key)
        if cached is not None:
            return cached
        idx = -1
        try:
            if os.path.exists(key):
                img = wx.Image(key, wx.BITMAP_TYPE_JPEG)
                if img.IsOk():
                    if img.GetWidth() != self.thumb_size or img.GetHeight() != self.thumb_size:
                        img = img.Scale(self.thumb_size, self.thumb_size, wx.IMAGE_QUALITY_HIGH)
                    added = self.thumbs.Add(img.ConvertToBitmap())
                    if added != -1:
                        idx = added
        except Exception:
            logger.exception('Failed to load list thumbnail %s', key)
            idx = -1
        self.thumb_index[key] = idx
        return idx

    def SetData(self, datas):
        """Replace the backing list and re-apply the current filter."""
        self.all_datas = datas if datas is not None else []
        self._refilter()

    def SetFilter(self, text):
        """Restrict the displayed rows to those matching *text* (name or ID)."""
        self.filter_text = (text or '').strip().lower()
        self._refilter()

    def _haystack(self, data):
        """Lower-cased searchable text for a row: its name and any IDs."""
        parts = []
        name = self._column_value(data, 'name')
        if name:
            parts.append(name)
        tgi = self._column_value(data, 'tgi')
        if tgi:
            parts.append(tgi)
        if isinstance(data, T21Desc):
            for tid in data.tile_ids:
                parts.append('0x%08X' % tid)
            for pid in data.prop_iids:
                parts.append('0x%08X' % pid)
            parts.append(data.rules_summary())
            parts.append(data.status_badge())
        file_name = getattr(data, 'fileName', '') or ''
        if file_name:
            parts.append(file_name)
        model = getattr(data, 'sc4Model', None)
        if model is not None:
            try:
                parts.append('%08X-%08X' % (model.GID, model.IID))
            except Exception:
                pass
        return ' '.join(parts).lower()

    def _refilter(self):
        rows = self.all_datas
        if self.scope_filter is not None:
            rows = [d for d in rows if self.scope_filter(d)]
        for key, allowed in self.column_filters.items():
            rows = [d for d in rows if self._column_tokens(d, key) & allowed]
        if self.filter_text:
            needle = self.filter_text
            self.list_datas = [d for d in rows if needle in self._haystack(d)]
        else:
            self.list_datas = rows
        self.DeleteAllItems()
        self.SetItemCount(len(self.list_datas))
        if self.on_filter_change is not None:
            self.on_filter_change()

    def _column_value(self, data, key):
        try:
            if key == 'name':
                return data.name or ''
            if key == 'file':
                return data.fileName or ''
            if key == 'tile_id':
                return format_tile_ids(getattr(data, 'tile_ids', ()))
            if key in _T21_RULE_COLUMNS:
                return _t21_column_text(data, key) if isinstance(data, T21Desc) else ''
            if key == 'status':
                return data.status_badge() if isinstance(data, T21Desc) else ''
            if key == 'tgi':
                tgi = data.tgi if isinstance(data, T21Desc) else data.exemplar.entry.tgi
                return '%08X-%08X-%08X' % (tgi[0], tgi[1], tgi[2])
            if key == 'date':
                entry = data.entry if isinstance(data, T21Desc) else data.exemplar.entry
                return time.ctime(entry.dateUpdated)
        except Exception:
            return ''
        return ''

    def Refresh(self, **kwargs):
        if len(self.list_datas) != self.GetItemCount():
            self.SetItemCount(len(self.list_datas))
        wx.ListCtrl.Refresh(self)

    def OnGetItemText(self, item, col):
        if col >= len(self.columns) or item >= len(self.list_datas):
            return ''
        return self._column_value(self.list_datas[item], self.columns[col])

    def OnListHeaderClick(self, event):
        col = event.GetColumn()
        if not self.all_datas or col >= len(self.columns):
            return
        if self.sort_col == col:
            self.sort_ascending = not self.sort_ascending
        else:
            self.sort_col = col
            self.sort_ascending = True
        key = self.columns[col]

        def sort_key(data):
            if key == 'tgi':
                try:
                    return tuple(data.tgi if isinstance(data, T21Desc) else data.exemplar.entry.tgi)
                except Exception:
                    return ()
            if key == 'date':
                try:
                    entry = data.entry if isinstance(data, T21Desc) else data.exemplar.entry
                    return entry.dateUpdated
                except Exception:
                    return 0
            if key in ('props', 'size') and isinstance(data, T21Desc):
                return '%010d' % (data.prop_count if key == 'props' else data.pattern_size)
            return self._column_value(data, key).upper()

        try:
            self.all_datas.sort(key=sort_key, reverse=not self.sort_ascending)
        except Exception:
            logger.exception('Failed to sort resource list')
            return
        self._refilter()

    def _column_tokens(self, data, key):
        if key in ('rot', 'zones', 'wealth') and isinstance(data, T21Desc):
            return _t21_column_tokens(data, key)
        return {self._column_value(data, key)}

    def SetColumnLabels(self, labels):
        """Header texts of the active layout. A filtered column gets a mark after its text."""
        self.column_labels = list(labels)
        self.column_filters = {}
        self._update_header_labels()

    def _update_header_labels(self):
        for col, label in enumerate(self.column_labels[:self.GetColumnCount()]):
            key = self.columns[col] if col < len(self.columns) else None
            item = self.GetColumn(col)
            # Change only the text. Writing back the image field gives the header an image slot,
            # which hides the text of a narrow column.
            item.SetMask(wx.LIST_MASK_TEXT)
            item.SetText(label + LEXColumnFilterMark if key in self.column_filters else label)
            self.SetColumn(col, item)

    def OnListHeaderRightClick(self, event):
        col = event.GetColumn()
        if col < 0 or col >= len(self.columns):
            return
        key = self.columns[col]
        rows = self.all_datas
        if self.scope_filter is not None:
            rows = [d for d in rows if self.scope_filter(d)]
        counts = {}
        for d in rows:
            for token in self._column_tokens(d, key):
                counts[token] = counts.get(token, 0) + 1
        pos = wx.GetMousePosition()
        if len(counts) > _COLUMN_FILTER_MAX_VALUES:
            popup = wx.PopupTransientWindow(self, wx.BORDER_SIMPLE)
            text = wx.StaticText(popup, label=LEXColumnFilterTooMany % len(counts))
            text.SetPosition((6, 6))
            popup.SetClientSize(text.GetSize() + (12, 12))
            popup.Position(pos, (0, 0))
            popup.Popup()
            return
        values = sorted(counts, key=lambda t: _column_token_sort_key(key, t))

        def on_change(allowed):
            if allowed is None:
                self.column_filters.pop(key, None)
            else:
                self.column_filters[key] = allowed
            self._update_header_labels()
            self._refilter()

        popup = self.filter_popup = ColumnFilterPopup(self, values, counts, self.column_filters.get(key), on_change)
        popup.Position(pos, (0, 0))
        popup.Popup()

    def OnGetItemImage(self, item):
        if self.thumb_provider is None or item >= len(self.list_datas):
            return -1
        try:
            path = self.thumb_provider(self.list_datas[item])
        except Exception:
            return -1
        if not path:
            return -1
        return self._thumb_index(path)

    def OnGetItemAttr(self, item):
        if item % 2 == 1:
            return self.attr1
        else:
            return self.attr2


class AutoWidthMixinList(wx.ListCtrl, listmix.ListCtrlAutoWidthMixin):

    def __init__(self, parent, identifier, pos=wx.DefaultPosition, size=wx.DefaultSize, style=0):
        wx.ListCtrl.__init__(self, parent, identifier, pos, size, style)
        listmix.ListCtrlAutoWidthMixin.__init__(self)


class MixinList(wx.ListCtrl):

    def __init__(self, parent, identifier, pos=wx.DefaultPosition, size=wx.DefaultSize, style=0):
        wx.ListCtrl.__init__(self, parent, identifier, pos, size, style)


# Widest the property table's Value column grows to fit its text.
_PROP_VALUE_MAX_WIDTH = 6000


class PropListCtrl(ULC.UltimateListCtrl):
    """The exemplar property table.

    An owner-drawn UltimateListCtrl so individual cells can use their own font:
    the ID column and any hex-valued cell of the Value column are drawn in a
    monospace font so hex digits line up. ``ULC_SHOW_TOOLTIPS`` surfaces the
    full text of any cell too narrow to display it. The ``InsertItem``/
    ``SetItem`` overrides keep the wx.ListCtrl ``(index, col, label)`` calling
    convention so the rest of the code is unchanged.
    """

    def __init__(self, parent):
        ULC.UltimateListCtrl.__init__(
            self, parent, -1,
            agwStyle=ULC.ULC_REPORT | ULC.ULC_HRULES | ULC.ULC_SHOW_TOOLTIPS)
        self._mono = _monospace_font(self.GetFont())
        # (text, font) of every Value cell, measured lazily so the Value column
        # can grow past the client width (with a horizontal scrollbar) to fit
        # its longest text. None means the measured width is stale.
        self._value_cells = {}
        self._value_width = None
        self.Bind(wx.EVT_SIZE, self._on_size)

    def _apply_text(self, info, label):
        # ULC forbids multiline cell text without ULC_HAS_VARIABLE_ROW_HEIGHT;
        # collapse newlines for display and keep the full text as a tooltip.
        info._mask = ULC.ULC_MASK_TEXT
        label = label or ''
        if '\n' in label or '\r' in label:
            info._text = label.replace('\r\n', ' ').replace('\r', ' ').replace('\n', ' ')
            info._tooltip = label
            info._mask |= ULC.ULC_MASK_TOOLTIP
        else:
            info._text = label
        # UltimateListCtrl normally forces SYS_COLOUR_HIGHLIGHTTEXT for a
        # selected row. An explicit per-cell colour is reapplied later by its
        # report-mode painter, keeping values readable on the pale selection
        # background without changing how unselected rows are rendered.
        info.SetTextColour(self.GetForegroundColour())
        info._mask |= ULC.ULC_MASK_FONTCOLOUR

    def InsertItem(self, *args):
        # One arg: native UltimateListCtrl call. Two: wx-style (index, label).
        if len(args) == 1:
            return ULC.UltimateListCtrl.InsertItem(self, args[0])
        index, label = args
        info = ULC.UltimateListItem()
        info._itemId = index
        self._apply_text(info, label)
        self._mainWin.InsertItem(info)
        return index

    def SetItem(self, *args):
        # One arg: native UltimateListCtrl call. Three: wx-style cell setter.
        if len(args) == 1:
            return ULC.UltimateListCtrl.SetItem(self, args[0])
        index, col, label = args
        info = ULC.UltimateListItem()
        info._itemId = index
        info._col = col
        self._apply_text(info, label)
        mono = col == 1 or (col == 4 and _is_hex_value(info._text))
        if mono:
            info.SetFont(self._mono)
            info._mask |= ULC.ULC_MASK_FONT
        if col == self.GetColumnCount() - 1:
            self._value_cells[index] = (info._text, self._mono if mono else None)
            self._value_width = None
        self._mainWin.SetItem(info)
        return True

    def DeleteAllItems(self):
        self._value_cells = {}
        self._value_width = None
        return ULC.UltimateListCtrl.DeleteAllItems(self)

    def DeleteItem(self, index):
        self._value_cells = {i - (i > index): cell
                             for i, cell in self._value_cells.items() if i != index}
        self._value_width = None
        return ULC.UltimateListCtrl.DeleteItem(self, index)

    def _measure_value_width(self):
        if self._value_width is None:
            widest = 0
            for text, font in self._value_cells.values():
                if text:
                    widest = max(widest, self.GetFullTextExtent(text, font)[0])
            # Cell padding, capped so a huge array doesn't make the table
            # absurdly wide; the tooltip and editor still show the rest.
            self._value_width = min(widest + 16, _PROP_VALUE_MAX_WIDTH) if widest else 0
        return self._value_width

    def _on_size(self, event):
        event.Skip()
        wx.CallAfter(self.AutoFillLastColumn)

    def AutoFillLastColumn(self):
        """Stretch the last column to consume the remaining client width."""
        if not self:
            return
        count = self.GetColumnCount()
        if count < 2:
            return
        used = sum(self.GetColumnWidth(c) for c in range(count - 1))
        remaining = self.GetClientSize().width - used - 4
        width = max(remaining, self._measure_value_width())
        if width > 60 and width != self.GetColumnWidth(count - 1):
            self.SetColumnWidth(count - 1, width)


class EditDialog(sc.SizedDialog):

    def __init__(self, parent, title, txt):
        sc.SizedDialog.__init__(self, parent, -1, title, style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER)
        pane = self.GetContentsPane()
        pane.SetSizerType('vertical')
        wx.StaticText(pane, 1, editUnicodeWarning)
        self.editor = wx.TextCtrl(pane, -1, txt, style=wx.TE_MULTILINE, size=Size(400, 100))
        self.editor.SetSizerProps(expand=True, proportion=1)
        self.SetButtonSizer(dialog_button_sizer(self))
        self.Fit()
        self.SetMinSize(self.GetSize())

    def GetValue(self):
        return self.editor.GetValue()


# A property value made up solely of 0x.. hex tokens (a lone hex value, a
# comma-separated hex list, or a space-separated TGI triple).
_HEX_VALUE_RE = re.compile(r'^0x[0-9A-Fa-f]+(?:[\s,]+0x[0-9A-Fa-f]+)*$')


def _is_hex_value(text):
    return bool(_HEX_VALUE_RE.match(text.strip())) if text else False


def _monospace_font(base_font):
    """A monospace wx.Font for the property table.

    Consolas is preferred: it was hinted by Microsoft for crisp small-size
    rendering, which matters because UltimateListCtrl draws into a buffer and
    so only gets grayscale (not ClearType) antialiasing -- thinner faces like
    Cascadia Mono look mushy under it.
    """
    try:
        available = set(wx.FontEnumerator.GetFacenames())
    except Exception:
        available = set()
    size = base_font.GetPointSize()
    for name in ('Consolas', 'Cascadia Mono', 'Courier New'):
        if name in available:
            return wx.Font(size, wx.FONTFAMILY_TELETYPE, wx.FONTSTYLE_NORMAL,
                           wx.FONTWEIGHT_NORMAL, faceName=name)
    return wx.Font(size, wx.FONTFAMILY_TELETYPE, wx.FONTSTYLE_NORMAL, wx.FONTWEIGHT_NORMAL)


class NoteBookPanel(wx.Panel):

    def __init__(self, parent, descriptor, virtual_dat):
        wx.Panel.__init__(self, parent)
        self.parent = parent
        self.descriptor = descriptor
        self.exemplar = descriptor.exemplar
        self.virtual_dat = virtual_dat
        self.lotEditorWin = None
        self.RebuildViewer()
        self.bClose = wx.Button(self, -1, propertyPageClose)
        set_button_icon(self.bClose, "x")
        self.Bind(wx.EVT_BUTTON, self.parent.OnCloseTab, self.bClose)
        self.bSave = UITheme.UnsavedChangesButton(self, -1, propertyPageSave)
        set_button_icon(self.bSave, "device-floppy")
        self.bSave.Enable(False)
        self.Bind(wx.EVT_BUTTON, self.OnSaveTab, self.bSave)
        self.cbCompressOnSave = wx.CheckBox(self, -1, propertyPageCompressOnSave)
        self.cbCompressOnSave.SetValue(bool(self.exemplar.entry.compressed))
        self.cbCompressOnSave.SetToolTip(propertyPageCompressOnSaveTooltip)
        self.listProperties = PropListCtrl(self)
        self.listProperties.InsertColumn(0, propertyPageColumnName)
        self.listProperties.InsertColumn(1, propertyPageColumnNameValue)
        self.listProperties.InsertColumn(2, propertyPageColumnDataType)
        self.listProperties.InsertColumn(3, propertyPageColumnRep)
        self.listProperties.InsertColumn(4, propertyPageColumnValue)
        # Column widths live in the main window's session settings so a width
        # the user drags in one tab survives into later tabs and is persisted.
        mw = self.parent.parent._mw_settings
        self.listProperties.SetColumnWidth(0, int(mw['PropColName']))
        self.listProperties.SetColumnWidth(1, int(mw['PropColNameValue']))
        self.listProperties.SetColumnWidth(2, int(mw['PropColType']))
        self.listProperties.SetColumnWidth(3, int(mw['PropColRep']))
        self.Bind(wx.EVT_SET_FOCUS, self.parent.OnFocus, self.listProperties)
        self.Bind(wx.EVT_LIST_ITEM_ACTIVATED, self.OnActivated, self.listProperties)
        self.listProperties.Bind(wx.EVT_LIST_COL_END_DRAG, self.OnPropColResize)
        self.selectLotObjectsID = wx.NewIdRef()
        self.copyPropertiesShortcutID = wx.NewIdRef()
        self.pastePropertiesShortcutID = wx.NewIdRef()
        self.deletePropertiesShortcutID = wx.NewIdRef()
        self.addPropertyShortcutID = wx.NewIdRef()
        self.Bind(wx.EVT_MENU, self.OnSelectLotObjectsExceptBuilding,
                  id=self.selectLotObjectsID)
        self.Bind(wx.EVT_MENU, self.OnShortcutCopyProperties,
                  id=self.copyPropertiesShortcutID)
        self.Bind(wx.EVT_MENU, self.OnShortcutPasteProperties,
                  id=self.pastePropertiesShortcutID)
        self.Bind(wx.EVT_MENU, self.OnShortcutDeleteProperties,
                  id=self.deletePropertiesShortcutID)
        self.Bind(wx.EVT_MENU, self.OnShortcutAddProperty,
                  id=self.addPropertyShortcutID)
        self.SetAcceleratorTable(wx.AcceleratorTable([
            (wx.ACCEL_CTRL | wx.ACCEL_SHIFT, ord('A'), int(self.selectLotObjectsID)),
            (wx.ACCEL_CTRL, ord('C'), int(self.copyPropertiesShortcutID)),
            (wx.ACCEL_CTRL, ord('V'), int(self.pastePropertiesShortcutID)),
            (wx.ACCEL_NORMAL, wx.WXK_DELETE, int(self.deletePropertiesShortcutID)),
            (wx.ACCEL_NORMAL, wx.WXK_INSERT, int(self.addPropertyShortcutID)),
        ]))
        self.listProperties.DeleteAllItems()
        self.FillTheList()
        box = wx.BoxSizer(wx.VERTICAL)
        box.Add(self.listProperties, 1, wx.ALL | wx.GROW, 0)
        horiz = wx.BoxSizer(wx.HORIZONTAL)
        horiz.Add(self.bSave, 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 6)
        horiz.Add(self.bClose, 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 8)
        horiz.Add(self.cbCompressOnSave, 0, wx.ALIGN_CENTER_VERTICAL)
        box.Add(horiz, 0, wx.ALIGN_CENTER_HORIZONTAL | wx.ALL, 6)
        self.SetSizer(box)
        self.listProperties.Bind(wx.EVT_RIGHT_DOWN, self.OnRightClick)

    def OnPropColResize(self, event):
        """Capture a user column-drag and re-fill the stretch column."""
        event.Skip()
        wx.CallAfter(self._capture_prop_col_widths)

    def _capture_prop_col_widths(self):
        if self.listProperties.GetColumnCount() < 4:
            return
        self.listProperties.AutoFillLastColumn()
        mw = self.parent.parent._mw_settings
        mw['PropColName'] = int(self.listProperties.GetColumnWidth(0))
        mw['PropColNameValue'] = int(self.listProperties.GetColumnWidth(1))
        mw['PropColType'] = int(self.listProperties.GetColumnWidth(2))
        mw['PropColRep'] = int(self.listProperties.GetColumnWidth(3))

    def RebuildViewer(self):
        self.view = model_viewer(self.exemplar, self.virtual_dat, self.parent.parent, self.exemplar.entry.tgi)
        return

    def _safe_exemplar_name(self):
        name_prop = self.exemplar.GetProp(32)
        if name_prop and len(name_prop) > 0 and str(name_prop[0]).strip():
            return name_prop[0]
        return t21_display_name(self.exemplar, self.exemplar.entry)

    def UndoInCaseModified(self):
        instance_id = self.exemplar.entry.tgi[2]
        tex_entry = VirtualDat.this.getEntry(2238569388, 1782082854, instance_id)
        if tex_entry is not None:
            tex_entry.content = tex_entry.rawContent = None
        if self.exemplar.modified:
            self.exemplar.Reread()
            self.descriptor.name = self._safe_exemplar_name()
            if isinstance(self.descriptor, T21Desc):
                self.virtual_dat.RefreshT21Descriptor(self.descriptor, self.exemplar)
            else:
                self.parent.parent.tree.Recategorize(self.descriptor)
            self.parent.SetPageText(self.parent.currentPage, self.descriptor.name)
            self.parent.parent.listItems.Refresh()
            self.listProperties.DeleteAllItems()
            self.FillTheList()
            item = self.parent.parent.tree.GetSelection()
            try:
                data = self.parent.parent.tree.GetItemData(item)
            except Exception:
                data = None

            if data:
                if data.__class__.__name__ == 'list':
                    self.parent.parent.FillItemsListModel(data)
                elif data.__class__.__name__ == 'DictWrapper':
                    self.parent.parent.FillItemsList(data)
        return

    def OnClose(self):
        self.UndoInCaseModified()
        # Child window: page destruction would skip its EVT_CLOSE teardown.
        editor = getattr(self, 'lotEditorWin', None)
        if editor:
            editor.Close(True)
        self.lotEditorWin = None

    def Change(self, descriptor):
        self.UndoInCaseModified()
        self.listProperties.DeleteAllItems()
        self.descriptor = descriptor
        self.exemplar = descriptor.exemplar
        self.FillTheList()

    def FillTheList(self):
        # Build the rows frozen: the owner-drawn list otherwise repaints on
        # every insert, which is visibly slow for large exemplars.
        self.listProperties.Freeze()
        try:
            self._fill_the_list()
        finally:
            self.listProperties.Thaw()
            self.listProperties.AutoFillLastColumn()

    def _fill_the_list(self):
        colours = property_table_colours()
        idx = self.listProperties.InsertItem(self.listProperties.GetItemCount(), propertyPageFilename)
        self.listProperties.SetItemBackgroundColour(idx, colours["metadata"])
        self.listProperties.SetItem(idx, 4, '%s' % self.exemplar.entry.fileName)
        idx = self.listProperties.InsertItem(self.listProperties.GetItemCount(), 'TGI')
        self.listProperties.SetItemBackgroundColour(idx, colours["metadata"])
        self.listProperties.SetItem(idx, 4, '0x%08X 0x%08X 0x%08X' % (self.exemplar.entry.tgi[0],
                                                                            self.exemplar.entry.tgi[1],
                                                                            self.exemplar.entry.tgi[2]))
        idx = self.listProperties.InsertItem(self.listProperties.GetItemCount(), propertyPageParentCohort)
        self.listProperties.SetItemBackgroundColour(idx, colours["metadata"])
        self.listProperties.SetItem(idx, 4, '0x%08X 0x%08X 0x%08X' % (self.exemplar.parentCohort[0],
                                                                            self.exemplar.parentCohort[1],
                                                                            self.exemplar.parentCohort[2]))
        for prop in self.exemplar.props:
            try:
                name = self.virtual_dat.properties[prop.id].Name
                formatted = ConvertAPropToReadable(prop, self.virtual_dat.properties[prop.id])
            except KeyError:
                name = '0x%08X' % prop.id
                formatted = prop.ToStr()

            idx = self.listProperties.InsertItem(self.listProperties.GetItemCount(), name)
            self.listProperties.SetItem(idx, 1, '0x%08X' % prop.id)
            self.listProperties.SetItem(idx, 2, '%s' % Prop.format2String[prop.typeValue])
            self.listProperties.SetItem(idx, 3, '%d' % prop.count)
            self.listProperties.SetItem(idx, 4, '%s' % formatted)
            if prop.id == 138265735:
                if prop.values != [0.0] * 256:
                    self.listProperties.SetItemBackgroundColour(idx, colours["invalid"])
            if prop.id == 709468037:
                if self.virtual_dat.getEntry(0, 2527069872, prop.values[0]) is None:
                    self.listProperties.SetItemBackgroundColour(idx, colours["invalid"])
            if prop.id == 2317746872:
                if self.virtual_dat.getEntry(2238569388, 1782082854, prop.values[0]) is None:
                    self.listProperties.SetItemBackgroundColour(idx, colours["invalid"])
            if prop.id == 3928360329:
                if self.virtual_dat.getEntry(1697917002, 2835075954, prop.values[0]) is None:
                    self.listProperties.SetItemBackgroundColour(idx, colours["invalid"])

        def FamilyFill(cohort):
            if cohort is not None:
                idx = self.listProperties.InsertItem(self.listProperties.GetItemCount(), propertyPageFamily)
                formatted = '0x%08X 0x%08X 0x%08X' % (cohort.tgi[0], cohort.tgi[1], cohort.tgi[2])
                self.listProperties.SetItem(idx, 4, '%s' % formatted)
                self.listProperties.SetItemBackgroundColour(idx, colours["family_header"])
                for prop in cohort.exemplar.props:
                    try:
                        name = self.virtual_dat.properties[prop.id].Name
                        formatted = ConvertAPropToReadable(prop, self.virtual_dat.properties[prop.id])
                    except KeyError:
                        name = '0x%08X' % prop.id
                        formatted = prop.ToStr()

                    idx = self.listProperties.InsertItem(self.listProperties.GetItemCount(), name)
                    self.listProperties.SetItem(idx, 1, '0x%08X' % prop.id)
                    self.listProperties.SetItem(idx, 2, '%s' % Prop.format2String[prop.typeValue])
                    self.listProperties.SetItem(idx, 3, '%d' % prop.count)
                    self.listProperties.SetItem(idx, 4, '%s' % formatted)
                    self.listProperties.SetItemBackgroundColour(idx, colours["family_value"])

                RecurseFill(cohort.exemplar.link)
            return

        def RecurseFill(link):
            if link is not None:
                idx = self.listProperties.InsertItem(self.listProperties.GetItemCount(), propertyPageInherited)
                formatted = '0x%08X 0x%08X 0x%08X' % (link.tgi[0], link.tgi[1], link.tgi[2])
                self.listProperties.SetItem(idx, 4, '%s' % formatted)
                self.listProperties.SetItemBackgroundColour(idx, colours["inherited_header"])
                for prop in link.exemplar.props:
                    try:
                        name = self.virtual_dat.properties[prop.id].Name
                        formatted = ConvertAPropToReadable(prop, self.virtual_dat.properties[prop.id])
                    except KeyError:
                        name = '0x%08X' % prop.id
                        formatted = prop.ToStr()

                    idx = self.listProperties.InsertItem(self.listProperties.GetItemCount(), name)
                    self.listProperties.SetItem(idx, 1, '0x%08X' % prop.id)
                    self.listProperties.SetItem(idx, 2, '%s' % Prop.format2String[prop.typeValue])
                    self.listProperties.SetItem(idx, 3, '%d' % prop.count)
                    self.listProperties.SetItem(idx, 4, '%s' % formatted)
                    self.listProperties.SetItemBackgroundColour(idx, colours["inherited_value"])

                RecurseFill(link.exemplar.link)
            return

        RecurseFill(self.exemplar.link)
        UVNK = self.exemplar.GetProp(2319542937)
        IDK = self.exemplar.GetProp(3393284789)
        if UVNK or IDK:
            idx = self.listProperties.InsertItem(self.listProperties.GetItemCount(), propertyPageLTEXT)
            self.listProperties.SetItemBackgroundColour(idx, colours["ltext_header"])
            if UVNK:
                try:
                    uvnks = [self.virtual_dat.getEntry(UVNK[0], UVNK[1] + i, UVNK[2]) for i in offsetGID]
                except Exception:
                    uvnks = []

                for i, uvnk in enumerate(uvnks):
                    if uvnk:
                        uvnk.read_file(None, True, True)
                        try:
                            txt = decode_sc4_text(uvnk.content[4:])
                        except UnicodeDecodeError:
                            txt = uvnk.content.decode('utf-8', errors='replace')

                        idx = self.listProperties.InsertItem(self.listProperties.GetItemCount(),
                                                                   self.virtual_dat.properties[2319542937].Name)
                        self.listProperties.SetItem(idx, 4, txt)
                        self.listProperties.SetItem(idx, 1, '0x%08X' % uvnk.tgi[1])
                        self.listProperties.SetItem(idx, 2, namedLang[i])
                        self.listProperties.SetItemData(idx, 805306368 + offsetGID[i])
                        self.listProperties.SetItemBackgroundColour(idx, colours["ltext_value"])

            if IDK and IDK != UVNK:
                try:
                    idks = [self.virtual_dat.getEntry(IDK[0], IDK[1] + i, IDK[2]) for i in offsetGID]
                except Exception:
                    idks = []

                for i, idk in enumerate(idks):
                    if idk:
                        idk.read_file(None, True, True)
                        try:
                            txt = decode_sc4_text(idk.content[4:])
                        except UnicodeDecodeError:
                            txt = idk.content.decode('utf-8', errors='replace')

                        idx = self.listProperties.InsertItem(self.listProperties.GetItemCount(),
                                                                   self.virtual_dat.properties[3393284789].Name)
                        self.listProperties.SetItem(idx, 4, txt)
                        self.listProperties.SetItem(idx, 1, '0x%08X' % idk.tgi[1])
                        self.listProperties.SetItem(idx, 2, namedLang[i])
                        self.listProperties.SetItemData(idx, 1073741824 + offsetGID[i])
                        self.listProperties.SetItemBackgroundColour(idx, colours["ltext_value"])

        propFamilies = self.exemplar.GetProp(662775920)
        if propFamilies:
            for family in propFamilies:
                choosenCohort = self.virtual_dat.getEntry(87304289, 1740496652, family + 268435456 & 4294967295)
                if choosenCohort is None:
                    potentialCohorts = self.virtual_dat.getEntries(87304289, 0, family + 268435456 & 4294967295, gMask=0)
                else:
                    potentialCohorts = [
                        choosenCohort]
                for cohort in potentialCohorts:
                    if cohort:
                        FamilyFill(cohort)
                        break

        self.RebuildViewer()
        if self.view:
            zoom = self.parent.parent.cbZoom.GetClientData(self.parent.parent.cbZoom.GetSelection())
            rot = self.parent.parent.cbRotation.GetClientData(self.parent.parent.cbRotation.GetSelection())
            state, night = self.parent.parent._resolve_state()
            self.parent.parent._apply_night_mode(night)

            if zoom == -1:
                nZoom = 0
            else:
                nZoom = zoom
            self.view.draw(self.parent.parent.viewer, self.parent.parent.staticFileName, zoom, rot, state)
            self.parent.parent.currentModel = self.view
        else:
            self.parent.parent.currentModel = None
            self.parent.parent.staticFileName.SetLabel(unknownRK)
        return

    def OnEditLTEXT(self, ltext_entry):
        ltext_entry.read_file(None, True, True)
        try:
            txt = decode_sc4_text(ltext_entry.content[4:])
        except UnicodeDecodeError:
            txt = ltext_entry.content.decode('utf-8', errors='replace')

        dlg = EditDialog(self, editUnicodeTitle, txt)
        if dlg.ShowModal() == wx.ID_OK:
            unicode_text = dlg.GetValue()
            new_val = encode_sc4_text(unicode_text)
            buffer = struct.pack('H', len(unicode_text))
            buffer += struct.pack('H', 4096)
            buffer += new_val
            ltext_entry.content = ltext_entry.rawContent = buffer
            ltext_entry.Maj()
            self.InternalSave(ltext_entry.fileName)
            dlg.Destroy()
            return True
        dlg.Destroy()
        return False

    def MarkDirty(self):
        """Keep the tab save action available after in-editor mutations."""
        self.exemplar.modified = True
        self.bSave.Enable(True)

    def OnAddToFamily(self, event):
        title = 'Add to family'
        value = ''
        msg = 'Enter the family ID you want this building/prop to be part of\n\nPlease make sure you get your own family range\nTo get your own range go to \n   http://www.sc4devotion.com\n   http://www.simtropolis.com'
        dlg = wx.TextEntryDialog(self, msg, title, value)
        if dlg.ShowModal() == wx.ID_OK:
            newValue = dlg.GetValue()
            try:
                newPropStr = CreateAPropFromString(self.virtual_dat.properties[662775920], newValue)
                if not self.exemplar.AddTextProp(newPropStr):
                    dlg.Destroy()
                    return
            except Exception:
                dlg.Destroy()
                raise

            self.listProperties.DeleteAllItems()
            self.bSave.Enable(True)
            self.descriptor.name = self._safe_exemplar_name()
            self.parent.SetPageText(self.parent.currentPage, self.descriptor.name)
            self.parent.parent.listItems.Refresh()
            self.parent.parent.tree.Recategorize(self.descriptor)
            self.FillTheList()
        dlg.Destroy()

    def ChangeCohort(self):
        if bAdvancedUser:
            lst = [
                [
                    resetParentCohortMsg, None]]

            def CohortName(c):
                try:
                    return c.exemplar.GetProp(32)[0]
                except Exception:
                    return hex2str(c.tgi[0]) + '-' + hex2str(c.tgi[1]) + '-' + hex2str(c.tgi[2])

            lst2 = [[CohortName(c), c] for c in self.virtual_dat.cohorts]

            lst2.sort(key=_cohort_choice_sort_key)
            lst = lst + lst2
            dlg = wx.SingleChoiceDialog(self, chooseParentCohortMsg, appTitle, [l[0] for l in lst])
            if dlg.ShowModal() == wx.ID_OK:
                if dlg.GetSelection() == 0:
                    self.exemplar.parentCohort = (0, 0, 0)
                else:
                    self.exemplar.parentCohort = lst[dlg.GetSelection()][1].tgi
                self.exemplar.LinkToParent()
                self.exemplar.modified = True
                self.bSave.Enable(True)
                self.parent.parent.tree.Recategorize(self.descriptor)
                self.listProperties.DeleteAllItems()
                self.FillTheList()
            dlg.Destroy()
        else:
            self.exemplar.parentCohort = (0, 0, 0)
            self.exemplar.LinkToParent()
            self.exemplar.modified = True
            self.bSave.Enable(True)
            self.parent.parent.tree.Recategorize(self.descriptor)
            self.listProperties.DeleteAllItems()
            self.FillTheList()
        return

    def _refresh_lot_editor_geometry(self):
        # LotEditorWin caches lot size (px 2297284496) once in Display(); an
        # open editor won't see later edits to that prop from this list.
        frame = self.lotEditorWin
        if frame is None:
            return
        try:
            frame.Display(self.exemplar, self.virtual_dat)
        except RuntimeError:
            self.lotEditorWin = None

    def OnActivated(self, event):
        allowedPropEdit = [
            32, 662775824, 2308635565, 2317746857, 2317746872, 1246398704, 1771767972, 2297284498, 3919251084,
            2297284501, 2297284502, 662775920, 662775825, 2854081430, 0xAA1DD399]
        listItems = event.GetEventObject()
        idx = event.GetIndex()
        if idx < 3:
            if idx == 2:
                self.ChangeCohort()
            return
        if idx - 3 >= len(self.exemplar.props):
            if listItems.GetItemData(idx) & 805306368 == 805306368:
                offset = listItems.GetItemData(idx) & 255
                UVNK = self.exemplar.GetProp(2319542937)
                uvnk = self.virtual_dat.getEntry(UVNK[0], UVNK[1] + offset, UVNK[2])
                if self.OnEditLTEXT(uvnk):
                    self.listProperties.DeleteAllItems()
                    self.FillTheList()
            elif listItems.GetItemData(idx) & 1073741824 == 1073741824:
                offset = listItems.GetItemData(idx) & 255
                IDK = self.exemplar.GetProp(3393284789)
                idk = self.virtual_dat.getEntry(IDK[0], IDK[1] + offset, IDK[2])
                if self.OnEditLTEXT(idk):
                    self.listProperties.DeleteAllItems()
                    self.FillTheList()
            return
        title = self._safe_exemplar_name()
        prop = self.exemplar.props[idx - 3]
        if not bAdvancedUser:
            if prop.id not in allowedPropEdit:
                return
        if prop.id == 662775825:
            self.OnRebuildProperties(1)
            return
        if prop.id == 0xE90E25A1:
            # Transit Switch Point: route to the dedicated TSEC editor
            # instead of the generic comma-separated hex text-entry dialog.
            self.OnEditTransitSwitches(event)
            return
        if prop.id == 0xAA1DD396:
            self.OnEditOccupantGroups(event)
            return
        if prop.id == 0xAA1DD399:
            self.OnEditBuildingSubmenus(event)
            return
        try:
            prop_def = self.virtual_dat.properties[prop.id]
            name = prop_def.Name
        except KeyError:
            prop_def = None
            name = '0x%08X' % prop.id

        value = prop.ToStr()
        if prop_def is not None:
            from .SC4CurveEditor import edit_curve_property, is_curve_property
            from .SC4StructuredPropertyEditors import edit_structured_property, editor_kind
            # The curve editor is a more specific view of paired-Float32 data
            # (e.g. Population vs. Distance); let it win over the generic table.
            if editor_kind(prop, prop_def) and not is_curve_property(prop, prop_def):
                newValue = edit_structured_property(self, title, prop, prop_def)
                if newValue is None:
                    return
                newPropStr = CreateAPropFromString(prop_def, newValue)
                try:
                    newProp = Prop(newPropStr, False, self.exemplar)
                except Exception:
                    raise

                self.exemplar.props[idx - 3] = newProp
                self.exemplar.modified = True
                if newProp.id == 2297284496:
                    self._refresh_lot_editor_geometry()
                formatted = ConvertAPropToReadable(newProp, prop_def)
                listItems.SetItem(idx, 0, name)
                listItems.SetItem(idx, 1, '0x%08X' % newProp.id)
                listItems.SetItem(idx, 2, '%s' % Prop.format2String[newProp.typeValue])
                listItems.SetItem(idx, 3, '%d' % newProp.count)
                listItems.SetItem(idx, 4, '%s' % formatted)
                self.bSave.Enable(True)
                self.descriptor.name = self._safe_exemplar_name()
                self.parent.SetPageText(self.parent.currentPage, self.descriptor.name)
                self.parent.parent.listItems.Refresh()
                self.listProperties.DeleteAllItems()
                self.FillTheList()
                item = self.parent.parent.tree.GetSelection()
                try:
                    data = self.parent.parent.tree.GetItemData(item)
                except Exception:
                    data = None

                if data:
                    if data.__class__.__name__ == 'list':
                        self.parent.parent.FillItemsListModel(data)
                    elif data.__class__.__name__ == 'DictWrapper':
                        self.parent.parent.FillItemsList(data)
                return

            if is_curve_property(prop, prop_def):
                newValue = edit_curve_property(self, title, name, prop.values)
                if newValue is None:
                    return
                newPropStr = CreateAPropFromString(prop_def, newValue)
                try:
                    newProp = Prop(newPropStr, False, self.exemplar)
                except Exception:
                    raise

                self.exemplar.props[idx - 3] = newProp
                self.exemplar.modified = True
                if newProp.id == 2297284496:
                    self._refresh_lot_editor_geometry()
                formatted = ConvertAPropToReadable(newProp, prop_def)
                listItems.SetItem(idx, 0, name)
                listItems.SetItem(idx, 1, '0x%08X' % newProp.id)
                listItems.SetItem(idx, 2, '%s' % Prop.format2String[newProp.typeValue])
                listItems.SetItem(idx, 3, '%d' % newProp.count)
                listItems.SetItem(idx, 4, '%s' % formatted)
                self.bSave.Enable(True)
                self.descriptor.name = self._safe_exemplar_name()
                self.parent.SetPageText(self.parent.currentPage, self.descriptor.name)
                self.parent.parent.listItems.Refresh()
                self.listProperties.DeleteAllItems()
                self.FillTheList()
                item = self.parent.parent.tree.GetSelection()
                try:
                    data = self.parent.parent.tree.GetItemData(item)
                except Exception:
                    data = None

                if data:
                    if data.__class__.__name__ == 'list':
                        self.parent.parent.FillItemsListModel(data)
                    elif data.__class__.__name__ == 'DictWrapper':
                        self.parent.parent.FillItemsList(data)
                return

        msg = valuePropertyMsg % name
        dlg = wx.TextEntryDialog(self, msg, title, value)
        if dlg.ShowModal() == wx.ID_OK:
            newValue = dlg.GetValue()
            newPropStr = CreateAPropFromString(self.virtual_dat.properties[prop.id], newValue)
            try:
                newProp = Prop(newPropStr, False, self.exemplar)
            except Exception:
                dlg.Destroy()
                raise
                return

            self.exemplar.props[idx - 3] = newProp
            self.exemplar.modified = True
            if newProp.id == 2297284496:
                self._refresh_lot_editor_geometry()
            try:
                name = self.virtual_dat.properties[newProp.id].Name
                formatted = ConvertAPropToReadable(newProp, self.virtual_dat.properties[newProp.id])
            except KeyError:
                name = '0x%08X' % newProp.id
                formatted = newProp.ToStr()

            listItems.SetItem(idx, 0, name)
            listItems.SetItem(idx, 1, '0x%08X' % newProp.id)
            listItems.SetItem(idx, 2, '%s' % Prop.format2String[newProp.typeValue])
            listItems.SetItem(idx, 3, '%d' % newProp.count)
            listItems.SetItem(idx, 4, '%s' % formatted)
            self.bSave.Enable(True)
            self.descriptor.name = self._safe_exemplar_name()
            self.parent.SetPageText(self.parent.currentPage, self.descriptor.name)
            self.parent.parent.listItems.Refresh()
            self.listProperties.DeleteAllItems()
            self.FillTheList()
            item = self.parent.parent.tree.GetSelection()
            try:
                data = self.parent.parent.tree.GetItemData(item)
            except Exception:
                data = None

            if data:
                if data.__class__.__name__ == 'list':
                    self.parent.parent.FillItemsListModel(data)
                elif data.__class__.__name__ == 'DictWrapper':
                    self.parent.parent.FillItemsList(data)
        dlg.Destroy()
        return

    def _maxis_folder(self):
        try:
            return getattr(self.parent.parent, 'maxisFolder', None)
        except Exception:
            return None

    def InternalSave(self, fileName):
        if is_protected_archive(fileName, self._maxis_folder()):
            dlg = wx.MessageDialog(self, legacyFileErrorMsg % fileName, legacyFileErrorTitle,
                                   wx.OK | wx.ICON_INFORMATION)
            dlg.ShowModal()
            dlg.Destroy()
            return False
        entries = self.virtual_dat.GetAllEntriesFromFile(fileName)
        nbrOfLots = 0
        lotName = ''
        lotID = 0
        b2Remove = False
        oldFileName = fileName
        for entry in entries:
            entry.read_file(None, True, False)
            if entry.tgi[0] == 1697917002 and entry.tgi[1] == 2835075954:
                nbrOfLots += 1
                name_prop = entry.exemplar.GetProp(32) if getattr(entry, 'exemplar', None) else None
                lotName = name_prop[0] if (name_prop and len(name_prop) > 0) else ('0x%08X' % entry.tgi[2])
                lotID = entry.tgi[2]

        if os.path.splitext(fileName)[1] == '.SC4Lot' and nbrOfLots == 1:
            b2Remove = True
            oldFileName = fileName
            fileName = os.path.join(os.path.split(fileName)[0], lotName + '_%08x.SC4Lot' % lotID)
            if oldFileName == fileName:
                b2Remove = False
            for entry in entries:
                entry.fileName = fileName

        _write_entries_atomic(fileName, entries, bRecompress=False)
        if b2Remove:
            os.remove(oldFileName)
        return True

    def OnSaveTab(self, event):
        filename = self.exemplar.entry.fileName
        if is_protected_archive(filename, self._maxis_folder()):
            msg = LEXT21ReadOnlyBaseMsg if self.exemplar.IsT21() else (legacyFileErrorMsg % filename)
            title = LEXT21ReadOnlyBaseTitle if self.exemplar.IsT21() else legacyFileErrorTitle
            dlg = wx.MessageDialog(self, msg, title, wx.OK | wx.ICON_INFORMATION)
            dlg.ShowModal()
            dlg.Destroy()
            return
        if self.exemplar.IsT21():
            size = self.exemplar.GetProp(PROP_PATTERN_SIZE)
            if size and int(size[0]) == 0:
                if wx.MessageBox(LEXT21SizeZeroMsg, LEXT21SizeZeroTitle, wx.YES_NO | wx.ICON_WARNING, self) != wx.YES:
                    return
                self.exemplar.AddTextProp(CreateAProp(self.virtual_dat.properties[PROP_PATTERN_SIZE], [4]))
                self.listProperties.DeleteAllItems()
                self.FillTheList()
                ed = getattr(self, 'lotEditorWin', None)
                if ed is not None and bool(ed):
                    ed.RefreshT21State()
            self.exemplar.ReindexLotConfig(False)
        self.exemplar.entry.compressOnSave = self.cbCompressOnSave.GetValue()
        self.exemplar.Maj()
        if not self.InternalSave(self.exemplar.entry.fileName):
            return
        self.exemplar.modified = False
        self.bSave.Enable(False)
        # Reflect what actually happened -- e.g. content too small to shrink
        # via QFS stays uncompressed even if the box was ticked.
        self.cbCompressOnSave.SetValue(bool(self.exemplar.entry.compressed))
        IID = self.exemplar.entry.tgi[2]
        texEntry = self.virtual_dat.getEntry(2238569388, 1782082854, IID)
        if texEntry is not None:
            texEntry.content = texEntry.rawContent = None
        name_prop = self.exemplar.GetProp(32)
        if name_prop and len(name_prop) > 0 and str(name_prop[0]).strip():
            self.descriptor.name = name_prop[0]
        else:
            self.descriptor.name = t21_display_name(self.exemplar, self.exemplar.entry)
        if isinstance(self.descriptor, T21Desc):
            self.virtual_dat.RefreshT21Descriptor(self.descriptor, self.exemplar)
        self.parent.SetPageText(self.parent.currentPage, self.descriptor.name)
        self.parent.parent.listItems.Refresh()
        self.listProperties.DeleteAllItems()
        self.FillTheList()
        item = self.parent.parent.tree.GetSelection()
        try:
            data = self.parent.parent.tree.GetItemData(item)
        except Exception:
            data = None

        if data:
            if data.__class__.__name__ == 'list':
                self.parent.parent.FillItemsListModel(data)
            elif data.__class__.__name__ == 'DictWrapper':
                self.parent.parent.FillItemsList(data)
        return

    def OnCloseTab(self, event):
        self.UndoInCaseModified()
        self.parent.OnCloseTab(event)

    def OnRightClick(self, event):
        if not hasattr(self, 'popupID1'):
            self.popupID16 = wx.NewIdRef()
            self.popupID14 = wx.NewIdRef()
            self.popupID15 = wx.NewIdRef()
            self.popupID17 = wx.NewIdRef()
            self.popupID18 = wx.NewIdRef()
            self.popupID19 = wx.NewIdRef()
            self.popupID20 = wx.NewIdRef()
            self.popupID21 = wx.NewIdRef()
            self.popupID22 = wx.NewIdRef()
            self.popupID23 = wx.NewIdRef()
            self.popupID24 = wx.NewIdRef()
            self.popupID25 = wx.NewIdRef()
            self.popupID26 = wx.NewIdRef()
            self.popupID27 = wx.NewIdRef()
            self.popupID28 = wx.NewIdRef()
            self.popupID29 = wx.NewIdRef()
            self.popupID30 = wx.NewIdRef()
            self.popupID31 = wx.NewIdRef()
            self.popupID32 = wx.NewIdRef()
            self.popupID33 = wx.NewIdRef()
            self.popupID34 = wx.NewIdRef()
            self.popupID35 = wx.NewIdRef()
            self.popupID36 = wx.NewIdRef()
            self.popupID37 = wx.NewIdRef()
            self.popupID38 = wx.NewIdRef()  # Edit Transit Switches…
            self.popupID39 = wx.NewIdRef()  # Apply Transit Preset…
            self.popupID40 = wx.NewIdRef()
            self.popupID41 = wx.NewIdRef()
            self.popupID43 = wx.NewIdRef()
            self.popupID_t21_editor = wx.NewIdRef()
            self.popupID_t21_props = wx.NewIdRef()
            self.popupID_t21_copy = wx.NewIdRef()
            self.popupID1 = wx.NewIdRef()
            self.popupID2 = wx.NewIdRef()
            self.popupID3 = wx.NewIdRef()
            self.popupID4 = wx.NewIdRef()
            self.popupID5 = wx.NewIdRef()
            self.popupID6 = wx.NewIdRef()
            self.popupID7 = wx.NewIdRef()
            self.popupID8 = wx.NewIdRef()
            self.popupID9 = wx.NewIdRef()
            self.popupID10 = wx.NewIdRef()
            self.popupID11 = wx.NewIdRef()
            self.popupID12 = wx.NewIdRef()
            self.familyMenuIDs = []
            self.AddLangUVNK_IDs = [wx.NewIdRef() for i in offsetGID]
            for idP in self.AddLangUVNK_IDs:
                self.Bind(wx.EVT_MENU, self.OnAddLangUVNK, id=idP)

            self.AddLangIDK_IDs = [wx.NewIdRef() for i in offsetGID]
            for idP in self.AddLangIDK_IDs:
                self.Bind(wx.EVT_MENU, self.OnAddLangIDK, id=idP)

            self.Bind(wx.EVT_MENU, self.OnCopy, id=self.popupID1)
            self.Bind(wx.EVT_MENU, self.OnPaste, id=self.popupID2)
            self.Bind(wx.EVT_MENU, self.OnDelete, id=self.popupID3)
            self.Bind(wx.EVT_MENU, self.OnAddProperty, id=self.popupID4)
            self.Bind(wx.EVT_MENU, self.OnAddItemName, id=self.popupID5)
            self.Bind(wx.EVT_MENU, self.OnConvertToUVNK, id=self.popupID6)
            self.Bind(wx.EVT_MENU, self.OnAddDescription, id=self.popupID8)
            self.Bind(wx.EVT_MENU, self.OnConvertToIDK, id=self.popupID9)
            self.Bind(wx.EVT_MENU, self.OnRebuildProperties, id=self.popupID14)
            self.Bind(wx.EVT_MENU, self.OnRebuildOccupantSize, id=self.popupID16)
            self.Bind(wx.EVT_MENU, self.OnOpenLotWithBuilding, id=self.popupID17)
            self.Bind(wx.EVT_MENU, self.OnBuildingsFromLot, id=self.popupID18)
            self.Bind(wx.EVT_MENU, self.OnLotInfoDebug, id=self.popupID19)
            self.Bind(wx.EVT_MENU, self.OnAddToFamily, id=self.popupID25)
            self.Bind(wx.EVT_MENU, self.OnConvertToRKT0, id=self.popupID20)
            self.Bind(wx.EVT_MENU, self.OnConvertToRKT1, id=self.popupID21)
            self.Bind(wx.EVT_MENU, self.OnConvertToRKT4, id=self.popupID24)
            self.Bind(wx.EVT_MENU, self.OnConvertReward, id=self.popupID26)
            self.Bind(wx.EVT_MENU, self.OnDependenciesListing, id=self.popupID27)
            self.Bind(wx.EVT_MENU, self.OnCreateLot, id=self.popupID28)
            self.Bind(wx.EVT_MENU, self.OnCreatePlopLot, id=self.popupID29)
            self.Bind(wx.EVT_MENU, self.OnPlop2Grow, id=self.popupID30)
            self.Bind(wx.EVT_MENU, self.OnRecomputeStage, id=self.popupID31)
            self.Bind(wx.EVT_MENU, self.OnRemoveUVNK, id=self.popupID32)
            self.Bind(wx.EVT_MENU, self.OnRemoveUVNKTrans, id=self.popupID33)
            self.Bind(wx.EVT_MENU, self.OnTileset, id=self.popupID34)
            self.Bind(wx.EVT_MENU, self.OnCamStage, id=self.popupID37)
            self.Bind(wx.EVT_MENU, self.OnChangeIcon, id=self.popupID35)
            self.Bind(wx.EVT_MENU, self.OnOpenLotWithProp, id=self.popupID36)
            self.Bind(wx.EVT_MENU, self.OnEditTransitSwitches, id=self.popupID38)
            self.Bind(wx.EVT_MENU, self.OnApplyTransitPreset, id=self.popupID39)
            self.Bind(wx.EVT_MENU, self.OnEditBuildingSubmenus, id=self.popupID40)
            self.Bind(wx.EVT_MENU, self.OnPatchIntoSubmenu, id=self.popupID43)
            self.Bind(wx.EVT_MENU, self.OnConvertLotBuilding, id=self.popupID41)
            self.Bind(wx.EVT_MENU, self.OnOpenT21Editor, id=self.popupID_t21_editor)
            self.Bind(wx.EVT_MENU, self.OnEditT21Properties, id=self.popupID_t21_props)
            self.Bind(wx.EVT_MENU, self.OnCopyT21, id=self.popupID_t21_copy)
        menu = wx.Menu()
        if self.exemplar.GetProp(16)[0] == 16:
            menu.Append(self.selectLotObjectsID, popupPropertyMenuSelectLotObjects)
            menu.AppendSeparator()
        if bAdvancedUser:
            menu.Append(self.popupID1, popupPropertyMenuItem1)
            menu.Append(self.popupID2, popupPropertyMenuItem2)
            menu.Append(self.popupID3, popupPropertyMenuItem3)
            menu.Append(self.popupID4, popupPropertyMenuItem4)
        else:
            if self.SelectedPropForNonAdvanced():
                menu.Append(self.popupID1, popupPropertyMenuItem1)
            if len(self.parent.clipboard) > 0:
                menu.Append(self.popupID2, popupPropertyMenuItem2)
            if self.SelectedPropForNonAdvanced():
                menu.Append(self.popupID3, popupPropertyMenuItem3)
        bSep = False
        if IsFromCategory(self.virtual_dat.categories[2895100787], self.exemplar) and self.exemplar.GetProp(
                2319542937) is None:
            if not bSep:
                bSep = True
                menu.AppendSeparator()
            menu.Append(self.popupID6, popupPropertyMenuItem6)
        if IsFromCategory(self.virtual_dat.categories[210746660], self.exemplar) and self.exemplar.GetProp(
                2319542937) is None:
            if not bSep:
                bSep = True
                menu.AppendSeparator()
            menu.Append(self.popupID6, popupPropertyMenuItem6)
        if self.exemplar.GetProp(16)[0] == 30:
            bUVNK = True
            if self.exemplar.GetProp(2319542937) is None:
                bUVNK = False
            if self.exemplar.GetProp(2319542937) == [0, 0, 0]:
                bUVNK = False
            if self.exemplar.GetProp(2308635565) is None and not bUVNK:
                if not bSep:
                    bSep = True
                    menu.AppendSeparator()
                menu.Append(self.popupID5, popupPropertyMenuItem5)
            if not bUVNK:
                if not bSep:
                    bSep = True
                    menu.AppendSeparator()
                menu.Append(self.popupID6, popupPropertyMenuItem6)
        if self.exemplar.GetProp(2319542937) is not None:
            UVNK = self.exemplar.GetProp(2319542937)
            if UVNK[0] == 539399691:
                uvnks = [self.virtual_dat.getEntry(UVNK[0], UVNK[1] + i, UVNK[2]) for i in offsetGID]
                submenu = wx.Menu()
                bAddSub = False
                for i, uvnk in enumerate(uvnks):
                    if uvnk is None:
                        submenu.Append(self.AddLangUVNK_IDs[i], namedLang[i])
                        bAddSub = True

                if bAddSub:
                    if not bSep:
                        bSep = True
                        menu.AppendSeparator()
                    menu.Append(self.popupID7, popupPropertyMenuItem7, submenu)
        if IsFromCategory(self.virtual_dat.categories[3431971885], self.exemplar) and self.exemplar.GetProp(
                3928360329) and self.exemplar.GetProp(3928360329)[0] != 0:
            if self.exemplar.GetProp(2308635565) is None and self.exemplar.GetProp(2319542937) is None:
                if not bSep:
                    bSep = True
                    menu.AppendSeparator()
                menu.Append(self.popupID5, popupPropertyMenuItem5)
            if self.exemplar.GetProp(2308635565) is not None and self.exemplar.GetProp(2319542937) is None:
                if not bSep:
                    bSep = True
                    menu.AppendSeparator()
                menu.Append(self.popupID6, popupPropertyMenuItem6)
            if self.exemplar.GetProp(2317746857) is None and self.exemplar.GetProp(3393284789) is None:
                if not bSep:
                    bSep = True
                    menu.AppendSeparator()
                menu.Append(self.popupID8, popupPropertyMenuItem8)
            if self.exemplar.GetProp(2317746857) is not None and self.exemplar.GetProp(3393284789) is None:
                if not bSep:
                    bSep = True
                    menu.AppendSeparator()
                menu.Append(self.popupID9, popupPropertyMenuItem9)
            if self.exemplar.GetProp(3393284789) is not None:
                IDK = self.exemplar.GetProp(3393284789)
                if IDK[0] == 539399691:
                    idks = [self.virtual_dat.getEntry(IDK[0], IDK[1] + i, IDK[2]) for i in offsetGID]
                    submenu = wx.Menu()
                    bAddSub = False
                    for i, idk in enumerate(idks):
                        if idk is None:
                            submenu.Append(self.AddLangIDK_IDs[i], namedLang[i])
                            bAddSub = True

                    if bAddSub:
                        if not bSep:
                            bSep = True
                            menu.AppendSeparator()
                        menu.Append(self.popupID10, popupPropertyMenuItem10, submenu)
        if bAdvancedUser:
            if IsFromCategory(self.virtual_dat.categories[3431971885], self.exemplar):
                if not bSep:
                    bSep = True
                    menu.AppendSeparator()
                menu.Append(self.popupID26, popupPropertyMenuItem26)
            else:
                bSep = False
                propFamilies = self.exemplar.GetProp(662775920)
                if propFamilies:
                    if not bSep:
                        bSep = True
                        menu.AppendSeparator()
                    submenu = wx.Menu()
                    self.familyMenuIDs = [wx.NewIdRef() for _ in propFamilies]
                    for i, family in enumerate(propFamilies):
                        submenu.Append(self.familyMenuIDs[i], '0x%08X' % family)
                        self.Bind(wx.EVT_MENU, self.OnOpenFamily, id=self.familyMenuIDs[i])

                    menu.Append(self.popupID12, popupPropertyMenuItem12, submenu)
                if self.exemplar.GetProp(16)[0] == 2 or self.exemplar.GetProp(16)[0] == 30:
                    if self.exemplar.GetProp(662775920) is None:
                        if not bSep:
                            bSep = True
                            menu.AppendSeparator()
                        menu.Append(self.popupID25, popupPropertyMenuItem25)
        if self.exemplar.GetProp(16)[0] == 30:
            if not bSep:
                bSep = True
                menu.AppendSeparator()
            menu.Append(self.popupID36, popupPropertyMenuItem36)
        if self.exemplar.GetProp(16)[0] == 2:
            if not bSep:
                bSep = True
                menu.AppendSeparator()
            menu.Append(self.popupID17, popupPropertyMenuItem17)
            # These two actions are specifically about the open building. The
            # plugin-wide creation, batch patch, and tree tools live in the
            # main Submenus menu instead.
            menu.Append(self.popupID40, LEXBuildingSubmenuMenuItem)
            menu.Append(self.popupID43, LEXSubmenuPatchMenuItem)
            if self.virtual_dat.HasLotForBuilding(self.exemplar):
                menu.Append(self.popupID41, popupPropertyMenuItem41)
            if _can_create_growable_lot(
                    lambda category_id: IsFromCategory(self.virtual_dat.categories[category_id], self.exemplar),
                    self.exemplar.entry.tgi[0]):
                menu.Append(self.popupID28, popupPropertyMenuItem28)
            if IsFromCategory(self.virtual_dat.categories[3431971885], self.exemplar) and self.exemplar.entry.tgi[
                0] == 1697917002:
                menu.Append(self.popupID29, popupPropertyMenuItem29)
        if IsFromCategory(self.virtual_dat.categories[2895100787], self.exemplar):
            if not IsFromCategoryDesc(self.virtual_dat.categories[749358634], self.descriptor):
                if not IsFromCategoryDesc(self.virtual_dat.categories[2358230027], self.descriptor):
                    if not bSep:
                        bSep = True
                        menu.AppendSeparator()
                    menu.Append(self.popupID34, popupPropertyMenuItem34)
                if not bSep:
                    bSep = True
                    menu.AppendSeparator()
                menu.Append(self.popupID37, 'CAM Stage')
        bSep = False
        if self.exemplar.GetProp(662775824) is not None:
            if not bSep:
                bSep = True
                menu.AppendSeparator()
            menu.Append(self.popupID16, popupPropertyMenuItem16)
        bCategorized, includedCats = GetCategories(self.virtual_dat.rootCategory, self.descriptor)
        if bCategorized and len(includedCats) > 0:
            if not bSep:
                bSep = True
                menu.AppendSeparator()
            menu.Append(self.popupID14, popupPropertyMenuItem14 % includedCats[0][0])
        bSep = False
        if self.exemplar.GetProp(16)[0] not in (16, EXEMPLAR_TYPE_T21):
            if self.exemplar.GetProp(662775840) is None and self.exemplar.GetProp(662775843) is None:
                if not bSep:
                    bSep = True
                    menu.AppendSeparator()
                menu.Append(self.popupID20, popupPropertyMenuItem20)
            if self.exemplar.GetProp(662775841) is None and self.exemplar.GetProp(662775843) is None:
                if not bSep:
                    bSep = True
                    menu.AppendSeparator()
                menu.Append(self.popupID21, popupPropertyMenuItem21)
            if self.exemplar.GetProp(662775844) is None and self.exemplar.GetProp(662775843) is None:
                if not bSep:
                    bSep = True
                    menu.AppendSeparator()
                menu.Append(self.popupID24, popupPropertyMenuItem24)
        bSep = False
        if self.exemplar.GetProp(16)[0] == 16:
            if not bSep:
                bSep = True
                menu.AppendSeparator()
            menu.Append(self.popupID18, popupPropertyMenuItem18)
            menu.Append(self.popupID19, popupPropertyMenuItem19)
            menu.Append(self.popupID27, popupPropertyMenuItem27)
            bSep = False
            if len(_lot_building_rows(self.exemplar)) == 1:
                bSep = True
                menu.AppendSeparator()
                menu.Append(self.popupID41, popupPropertyMenuItem41)
            desc = self.virtual_dat.FindBuildingFromLot(self.exemplar)
            if desc:
                if desc.exemplar.entry.tgi[0] == 1697917002:
                    if desc in self.virtual_dat.categories[3431971885].descriptors:
                        if not bSep:
                            bSep = True
                            menu.AppendSeparator()
                        menu.Append(self.popupID30, popupPropertyMenuItem30)
                        menu.Append(self.popupID35, popupPropertyMenuItem35)
                    if desc in self.virtual_dat.categories[3540939231].descriptors:
                        if not bSep:
                            bSep = True
                            menu.AppendSeparator()
                        menu.Append(self.popupID30, popupPropertyMenuItem30)
                    if desc in self.virtual_dat.categories[2895100787].descriptors:
                        if not bSep:
                            bSep = True
                            menu.AppendSeparator()
                        menu.Append(self.popupID31, popupPropertyMenuItem31)
        # Transit Switch editor / Preset wizard: building exemplars only,
        # and only when Occupant Size is present (Volume is needed for any
        # eval-driven preset formula).
        if (self.exemplar.GetProp(16)[0] == 2
                and self.exemplar.GetProp(662775824) is not None):
            from . import SC4TransitPresets as _tp
            if _tp.has_transit_presets(self.virtual_dat):
                menu.AppendSeparator()
                menu.Append(self.popupID39, LEXTransitPresetMenuItem)
        if self.exemplar.GetProp(16)[0] == EXEMPLAR_TYPE_T21:
            menu.AppendSeparator()
            menu.Append(self.popupID_t21_editor, LEXT21VisualEditorMenuItem)
            menu.Append(self.popupID_t21_props, LEXT21PropertiesMenuItem)
            menu.Append(self.popupID_t21_copy, LEXT21CopyMenuItem)
        self.PopupMenu(menu)
        menu.Destroy()
        return

    def OnSelectLotObjectsExceptBuilding(self, event):
        """Select every lot-config object row except the type-0 building."""
        if self.exemplar.GetProp(16)[0] != 16:
            return
        rows = _non_building_lot_object_rows(self.exemplar.props)
        self.listProperties.Freeze()
        try:
            for row in range(self.listProperties.GetItemCount()):
                self.listProperties.Select(row, False)
            for row in rows:
                self.listProperties.Select(row)
            if rows:
                self.listProperties.Focus(rows[0])
        finally:
            self.listProperties.Thaw()
        self.listProperties.SetFocus()

    def OnShortcutCopyProperties(self, event):
        if bAdvancedUser or self.SelectedPropForNonAdvanced():
            self.OnCopy(event)

    def OnShortcutPasteProperties(self, event):
        if bAdvancedUser or self.parent.clipboard:
            self.OnPaste(event)

    def OnShortcutDeleteProperties(self, event):
        if bAdvancedUser or self.SelectedPropForNonAdvanced():
            self.OnDelete(event)

    def OnShortcutAddProperty(self, event):
        if bAdvancedUser:
            self.OnAddProperty(event)

    def OnEditTransitSwitches(self, event):
        from . import SC4TransitPresets as _tp
        from . import SC4TransitSwitchTools as _tsw
        switch_prop = self.exemplar.GetProp(_tsw.PROP_TRANSIT_SWITCH_POINT) or []
        cost_prop = self.exemplar.GetProp(_tsw.PROP_TRANSIT_SWITCH_ENTRY_COST)
        cap_prop = self.exemplar.GetProp(_tsw.PROP_TRANSIT_SWITCH_TRAFFIC_CAPACITY)
        cost_val = cost_prop[0] if cost_prop else None
        cap_val = cap_prop[0] if cap_prop else None

        dlg = wx.Dialog(self, -1, LEXTransitSwitchEditorTitle,
                        style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER)
        sizer = wx.BoxSizer(wx.VERTICAL)

        def _open_preset_wizard():
            wiz = _tp.PresetWizardDialog(
                dlg, self.virtual_dat, self.exemplar, self.parent.parent.GID)
            try:
                if wiz.ShowModal() == wx.ID_OK and wiz.GetAppliedCount() > 0:
                    # Repopulate the panel from the freshly-written props so
                    # the user sees what the preset emitted; they can still
                    # tweak rows before closing the outer dialog.
                    new_switch = self.exemplar.GetProp(_tsw.PROP_TRANSIT_SWITCH_POINT) or []
                    new_cost_prop = self.exemplar.GetProp(_tsw.PROP_TRANSIT_SWITCH_ENTRY_COST)
                    new_cap_prop = self.exemplar.GetProp(_tsw.PROP_TRANSIT_SWITCH_TRAFFIC_CAPACITY)
                    panel.set_state(
                        new_switch,
                        new_cost_prop[0] if new_cost_prop else None,
                        new_cap_prop[0] if new_cap_prop else None,
                    )
                    self.bSave.Enable(True)
            finally:
                wiz.Destroy()

        panel = _tsw.TSECTablePanel(dlg, on_apply_preset=_open_preset_wizard)
        panel.set_state(switch_prop, cost_val, cap_val)
        sizer.Add(panel, 1, wx.EXPAND | wx.ALL, 6)

        btns = wx.StdDialogButtonSizer()
        ok_btn = dialog_button(dlg, wx.ID_OK)
        ok_btn.SetDefault()
        cancel_btn = dialog_button(dlg, wx.ID_CANCEL)
        btns.AddButton(ok_btn)
        btns.AddButton(cancel_btn)
        btns.Realize()
        sizer.Add(btns, 0, wx.EXPAND | wx.ALL, 6)
        dlg.SetSizerAndFit(sizer)

        def _on_ok(_evt):
            if panel.validate():
                dlg.EndModal(wx.ID_OK)

        ok_btn.Bind(wx.EVT_BUTTON, _on_ok)

        try:
            if dlg.ShowModal() == wx.ID_OK:
                rows, cost, capacity = panel.get_state()
                self._write_transit_switch_props(rows, cost, capacity)
                self.listProperties.DeleteAllItems()
                self.FillTheList()
                self.bSave.Enable(True)
        finally:
            dlg.Destroy()

    def OnApplyTransitPreset(self, event):
        from . import SC4TransitPresets as _tp
        dlg = _tp.PresetWizardDialog(
            self, self.virtual_dat, self.exemplar, self.parent.parent.GID)
        try:
            if dlg.ShowModal() == wx.ID_OK and dlg.GetAppliedCount() > 0:
                self.listProperties.DeleteAllItems()
                self.FillTheList()
                self.bSave.Enable(True)
        finally:
            dlg.Destroy()

    def _write_transit_switch_props(self, rows, cost, capacity):
        """Commit the TSEC editor's three properties back to the exemplar.

        Empty TSEC rows remove the property entirely (so a building can be
        de-transit-enabled by clearing every row). Float fields with a blank
        value are likewise removed; otherwise written as Float32.
        """
        from . import SC4TransitSwitchTools as _tsw
        encoded = _tsw.encode_switch_array(rows)
        if encoded:
            values = ','.join('0x%02x' % b for b in encoded)
            line = CreateAPropFromString(
                self.virtual_dat.properties[_tsw.PROP_TRANSIT_SWITCH_POINT], values)
            self.exemplar.AddTextProp(line)
        else:
            self.exemplar.RemoveProp(_tsw.PROP_TRANSIT_SWITCH_POINT)
        for prop_id, value in (
            (_tsw.PROP_TRANSIT_SWITCH_ENTRY_COST, cost),
            (_tsw.PROP_TRANSIT_SWITCH_TRAFFIC_CAPACITY, capacity),
        ):
            if value is None:
                self.exemplar.RemoveProp(prop_id)
            else:
                line = CreateAPropFromString(
                    self.virtual_dat.properties[prop_id], str(float(value)))
                self.exemplar.AddTextProp(line)
        self.exemplar.modified = True

    def OnChangeIcon(self, event):
        IID = self.exemplar.entry.tgi[2]
        texEntry = VirtualDat.this.getEntry(2238569388, 1782082854, IID)
        img = None
        if texEntry is not None:
            try:
                if texEntry.content is None:
                    texEntry.read_file(None, True, True)
            except Exception:
                texEntry.read_file(None, True, True)

            cIO = io.BytesIO(texEntry.content)
            try:
                img = Image.open(cIO).convert('RGB')
            except Exception:
                pass

            cIO.close()
        dlg = SC4IconMakerDlg.IconDlg(self, img)
        if dlg.ShowModal() == wx.ID_OK:
            if dlg.image is not None:
                iconImage = dlg.image
                cIO = io.BytesIO()
                iconImage.save(cIO, 'PNG')
                strIcon = cIO.getvalue()
                IID = self.exemplar.entry.tgi[2]
                buffer = struct.pack('III', 2238569388, 1782082854, IID)
                buffer += struct.pack('II', 0, len(strIcon))
                iconEntry = SC4Entry(buffer, 0, self.exemplar.entry.fileName)
                iconEntry.content = iconEntry.rawContent = strIcon[:]
                self.virtual_dat.addEntries([iconEntry], None, False, False)
                cIO.close()
                self.bSave.Enable(True)
        dlg.Destroy()
        return

    def OnTileset(self, event):
        ogs = [8192, 8193, 8194, 8195]
        from .SC4OccupantGroupPicker import pick_occupant_groups

        finalOgs = pick_occupant_groups(
            self,
            self.virtual_dat,
            self.exemplar.GetProp(2854081430) or [],
            candidates=ogs,
            title=tilesetSelectorMsg,
            preserve_unlisted=True,
            allow_manual=False,
        )
        if finalOgs is not None:
            self._write_occupant_groups(finalOgs)

    def OnCamStage(self, event):
        lots = self.virtual_dat.FindAllLotsFromBuilding(self.exemplar)
        if IsFromCategory(self.virtual_dat.categories[747617173], self.exemplar):
            needed = 3049261992
            lowStage = 9
        if IsFromCategory(self.virtual_dat.categories[1821359013], self.exemplar):
            needed = 3049262000
            lowStage = 9
        if IsFromCategory(self.virtual_dat.categories[210746286], self.exemplar):
            needed = 3049262008
            lowStage = 9
        if IsFromCategory(self.virtual_dat.categories[2358229964], self.exemplar):
            needed = 3049261736
            lowStage = 9
        if IsFromCategory(self.virtual_dat.categories[210746332], self.exemplar):
            needed = 3049261744
            lowStage = 9
        if IsFromCategory(self.virtual_dat.categories[2895100907], self.exemplar):
            needed = 3049261752
            lowStage = 9
        if IsFromCategory(self.virtual_dat.categories[1821359093], self.exemplar):
            needed = 3049261760
            lowStage = 9
        if IsFromCategory(self.virtual_dat.categories[3431971841], self.exemplar):
            needed = 3049261768
            lowStage = 9
        if IsFromCategory(self.virtual_dat.categories[749358378], self.exemplar):
            needed = 3049262112
            lowStage = 1
        if IsFromCategory(self.virtual_dat.categories[747617303], self.exemplar):
            needed = 3049262760
            lowStage = 4
        if IsFromCategory(self.virtual_dat.categories[1820235835], self.exemplar):
            needed = 3049262768
            lowStage = 4
        if IsFromCategory(self.virtual_dat.categories[1821359580], self.exemplar):
            needed = 3049262776
            lowStage = 4
        stage_count = 10 if needed == 3049262112 else 7
        ogs = range(needed + 1, needed + stage_count + 1)
        currentOgs = self.exemplar.GetProp(2854081430) or []
        for lot in lots:
            stage = lot.exemplar.GetProp(662775863)[0]
            if stage >= lowStage:
                stage -= lowStage
                if stage < len(ogs):
                    currentOgs = list(currentOgs) + [ogs[stage]]
        from .SC4OccupantGroupPicker import pick_occupant_groups

        finalOgs = pick_occupant_groups(
            self,
            self.virtual_dat,
            currentOgs,
            candidates=ogs,
            title=camStageSelectorMsg,
            preserve_unlisted=True,
            force_include=() if needed == 3049262112 else (needed,),
            allow_manual=False,
        )
        if finalOgs is not None:
            self._write_occupant_groups(finalOgs)
            self.parent.parent.listItems.Refresh()

    def OnEditOccupantGroups(self, _event):
        from .SC4OccupantGroupPicker import pick_occupant_groups

        finalOgs = pick_occupant_groups(
            self,
            self.virtual_dat,
            self.exemplar.GetProp(2854081430) or [],
            title=LEXOccupantGroupPickerTitle,
            preserve_unlisted=True,
        )
        if finalOgs is not None:
            self._write_occupant_groups(finalOgs)

    def OnEditBuildingSubmenus(self, _event):
        from .SC4BuildingSubmenuPicker import pick_building_submenus
        from .SC4MenuScanner import PROP_BUILDING_SUBMENUS

        finalSubmenus = pick_building_submenus(
            self,
            self.virtual_dat,
            self.exemplar.GetProp(PROP_BUILDING_SUBMENUS) or [],
            title=LEXBuildingSubmenuPickerTitle,
            preserve_unlisted=True,
        )
        if finalSubmenus is not None:
            self._write_building_submenus(finalSubmenus)

    def _write_building_submenus(self, submenus):
        prop_id = 0xAA1DD399
        values = sorted(set(submenus))
        if values:
            prop = CreateAProp(self.virtual_dat.properties[prop_id], tuple(values))
            self.exemplar.AddTextProp(prop)
        else:
            self.exemplar.RemoveProp(prop_id)
            self.exemplar.modified = True
        self.listProperties.DeleteAllItems()
        self.FillTheList()
        self.bSave.Enable(True)
        self.descriptor.name = self._safe_exemplar_name()
        self.parent.SetPageText(self.parent.currentPage, self.descriptor.name)
        self.parent.parent.listItems.Refresh()

    def OnPatchIntoSubmenu(self, _event):
        """Patch items into a submenu, pre-selecting the exemplar on this page."""
        from .SC4SubmenuPatchDlg import PatchTarget

        seed = None
        exemplar_kind = self.exemplar.GetProp(16)[0]
        if exemplar_kind == 2:
            seed = PatchTarget("building", self.exemplar, self.descriptor.name)
        elif exemplar_kind == 15:
            seed = PatchTarget("flora", self.exemplar, self.descriptor.name)

        patch_into_submenu_flow(self, self.parent.parent, self.virtual_dat, seed=seed)

    def _write_occupant_groups(self, ogs):
        prop = CreateAProp(self.virtual_dat.properties[2854081430], tuple(sorted(set(ogs))))
        self.exemplar.AddTextProp(prop)
        self.listProperties.DeleteAllItems()
        self.FillTheList()
        self.bSave.Enable(True)
        self.descriptor.name = self._safe_exemplar_name()
        self.parent.SetPageText(self.parent.currentPage, self.descriptor.name)
        self.parent.parent.listItems.Refresh()

    def OnRemoveUVNK(self, event):
        pass

    def OnRemoveUVNKTrans(self, event):
        pass

    def OnRecomputeStage(self, event):
        descBuilding = self.virtual_dat.FindBuildingFromLot(self.exemplar)
        dlg = LotCreatorDlg(self, descBuilding.exemplar, self.virtual_dat, True, True, self.exemplar.GetProp(2297284496))
        if dlg.ShowModal() == wx.ID_OK:
            stage = int(dlg.stageCtrl.GetValue())
            newProp = CreateAProp(self.virtual_dat.properties[662775863], (stage,))
            self.exemplar.AddTextProp(newProp)
            purposes = {1: 'R', 2: 'CS', 3: 'CO', 7: 'IM', 6: 'ID', 8: 'IHT', 5: 'IR'}
            purpose = self.exemplar.GetProp(2297284502)[0]
            zoning = self.virtual_dat.ComputeZoning(purposes[purpose], descBuilding.exemplar.GetProp(662775824)[1])
            newProp = CreateAProp(self.virtual_dat.properties[2297284499], tuple(zoning))
            self.exemplar.AddTextProp(newProp)
            self.listProperties.DeleteAllItems()
            self.FillTheList()
            self.bSave.Enable(True)
            self.descriptor.name = self._safe_exemplar_name()
            self.parent.SetPageText(self.parent.currentPage, self.descriptor.name)
            self.parent.parent.listItems.Refresh()

    def OnPlop2Grow(self, event):
        lst = [
            'R$', 'R$$', 'R$$$', 'CS$', 'CS$$', 'CS$$$', 'CO$$', 'CO$$$', 'IA', 'ID Anchor', 'ID Mech', 'ID Out',
            'IM Anchor', 'IM Mech', 'IM Out', 'IHT Anchor', 'IHT Mech', 'IHT Out']
        name2Cat = {'R$': 747617173, 'R$$': 1821359013, 'R$$$': 210746286, 'CS$': 2358229964, 'CS$$': 210746332,
                    'CS$$$': 2895100907, 'CO$$': 1821359093, 'CO$$$': 3431971841, 'IA': 749358378,
                    'ID Anchor': 747617304, 'ID Mech': 747617305, 'ID Out': 747617306, 'IM Anchor': 1820235836,
                    'IM Mech': 1820235837, 'IM Out': 1820235838, 'IHT Anchor': 1821359581, 'IHT Mech': 1821359582,
                    'IHT Out': 1821359583}
        dlg1 = wx.SingleChoiceDialog(self, plopLotCategoryMsg,
                                     plopLotCategoryTitle, lst, wx.CHOICEDLG_STYLE)
        if dlg1.ShowModal() == wx.ID_OK:
            selected = dlg1.GetStringSelection()
            cat = name2Cat[selected]
            oldBuildingDesc = self.virtual_dat.FindBuildingFromLot(self.exemplar)
            rkt0 = oldBuildingDesc.exemplar.GetProp(662775840)
            rkt1 = oldBuildingDesc.exemplar.GetProp(662775841)
            rkt = rkt0
            if rkt is None:
                rkt = rkt1
            newBuildingDesc = self.parent.parent.CreateAnExamplar(oldBuildingDesc.exemplar.GetProp(32)[0] + '_GROW',
                                                                  rkt, oldBuildingDesc.exemplar.GetProp(662775824),
                                                                  self.virtual_dat.categories[cat],
                                                                  oldBuildingDesc.exemplar.GetProp(662775825))
            lotDimensions = self.exemplar.GetProp(2297284496)
            width = lotDimensions[0]
            depth = lotDimensions[1]
            stage, purpose, wealth = ComputeStagePurposeWealth(newBuildingDesc.exemplar.GetProp(662775860),
                                                               newBuildingDesc.exemplar.GetProp(2854081430),
                                                               lotDimensions[0], lotDimensions[1])
            IID = newBuildingDesc.exemplar.entry.tgi[2]
            fileNameBase = '%s%s%s_%sx%s_%s' % (purpose, '$' * (wealth + 1), stage, width, depth,
                                                newBuildingDesc.exemplar.GetProp(32)[0])
            buffer = struct.pack('III', 1697917002, 2835075954, IID)
            buffer += struct.pack('II', 0, 0)
            entry = SC4Entry(buffer, 0,
                             os.path.join(self.parent.parent.rootFolder, '%s_%08x.SC4Lot' % (fileNameBase, IID)))
            props = []
            purposes = {'R': 1, 'CS': 2, 'CO': 3, 'IM': 7, 'ID': 6, 'IHT': 8, 'IR': 5}

            def CopyPropOrDefault(propID, defaultValue):
                if self.exemplar.GetProp(propID) is None:
                    return defaultValue
                return self.exemplar.GetProp(propID)

            props.append(CreateAProp(self.virtual_dat.properties[16], (16,)))
            props.append(CreateAPropFromString(self.virtual_dat.properties[32], str(fileNameBase)))
            props.append(CreateAProp(self.virtual_dat.properties[662775863], (int(stage),)))
            props.append(CreateAProp(self.virtual_dat.properties[1246398704], CopyPropOrDefault(1246398704, (8,))))
            props.append(CreateAProp(self.virtual_dat.properties[2297284489], (2,)))
            props.append(CreateAProp(self.virtual_dat.properties[2297284496], (int(width), int(depth))))
            zoning = self.virtual_dat.ComputeZoning(purpose, newBuildingDesc.exemplar.GetProp(662775824)[1])
            props.append(CreateAProp(self.virtual_dat.properties[2297284499], tuple(zoning)))
            props.append(CreateAProp(self.virtual_dat.properties[2297284501], (wealth + 1,)))
            props.append(CreateAProp(self.virtual_dat.properties[2297284502], (purposes[purpose],)))
            props.append(CreateAProp(self.virtual_dat.properties[3420603383], (1,)))
            props.append(CreateAProp(self.virtual_dat.properties[1771767972], CopyPropOrDefault(1771767972, (0.0,))))
            props.append(CreateAProp(self.virtual_dat.properties[2297284498], CopyPropOrDefault(2297284498, (90.0,))))
            props.append(
                CreateAProp(self.virtual_dat.properties[2297284504], CopyPropOrDefault(2297284504, (3379372341,))))
            props.append(
                CreateAProp(self.virtual_dat.properties[2298271863], CopyPropOrDefault(2298271863, (2299228948,))))
            props.append(CreateAProp(self.virtual_dat.properties[3919251084], CopyPropOrDefault(3919251084, (90.0,))))
            converted_rows, _removed_te = _converted_lot_row_values(
                _lot_config_rows(self.exemplar), IID, False
            )
            for lcp, v in converted_rows:
                props.append(CreateAProp(self.virtual_dat.properties[lcp], v))

            props.sort(key=functools.cmp_to_key(lambda x, y: basic_cmp(x[2:2 + 8], y[2:2 + 8])))
            buffer = 'EQZT1###\r\n' + 'ParentCohort=Key:{0x00000000,0x00000000,0x00000000}\r\n' + 'PropCount=0x%08x\r\n' % len(
                props)
            buffer += '\r\n'.join(props)
            entry.content = entry.rawContent = buffer
            exemplar = SC4Exemplar(entry, self.virtual_dat)
            exemplar.entry = entry
            entry.exemplar = exemplar
            lotDescriptor = LotDesc(entry)
            entries = [entry]
            entry.exemplar.Maj()
            WriteADat(entry.fileName, entries, None, True)
            self.virtual_dat.addEntries(entries, None, False, False)
            self.parent.parent.tree.Recategorize(lotDescriptor, False)
            self.parent.AddNewDesc(lotDescriptor, self.virtual_dat, False)
            frame = LotEditorWin(self, -1, 'LotPreview ' + lotDescriptor.name, size=(800,
                                                                                     800))
            frame.Display(entry.exemplar, self.virtual_dat)
            frame.Show()
        dlg1.Destroy()
        return

    def OnUpdateIcon(self, image):
        iconImage = SC4IconMakerDlg.compose_lot_icon(image)
        cIO = io.BytesIO()
        iconImage.save(cIO, 'PNG')
        strIcon = cIO.getvalue()
        IID = self.exemplar.entry.tgi[2]
        buffer = struct.pack('III', 2238569388, 1782082854, IID)
        buffer += struct.pack('II', 0, len(strIcon))
        iconEntry = SC4Entry(buffer, 0, self.exemplar.entry.fileName)
        iconEntry.content = iconEntry.rawContent = strIcon[:]
        self.virtual_dat.addEntries([iconEntry], None, False, False)
        cIO.close()
        return iconImage

    def OnCreatePlopLot(self, event):
        dlg = LotCreatorDlg(self, self.exemplar, self.virtual_dat, False)
        if dlg.ShowModal() != wx.ID_OK:
            dlg.Destroy()
            return

        init = datetime.datetime(2005, 5, 5, 21, 24, 15)
        today = datetime.datetime.today()
        dt = today - init
        dt = dt.days * 24 * 3600 + dt.seconds
        first = random.randrange(0, 15)
        IID = first * 268435456 + (dt & 268435455)
        lotwidth = int(dlg.widthCtrl.GetValue())
        lotdepth = int(dlg.depthCtrl.GetValue())
        fileNameBase = 'PLOP_%sx%s_%s' % (lotwidth, lotdepth, self.exemplar.GetProp(32)[0])
        fileName = os.path.join(self.parent.parent.rootFolder, '%s_%08x.SC4Lot' % (fileNameBase, IID))

        buffer = struct.pack('III', 1697917002, 2835075954, IID)
        buffer += struct.pack('II', 0, 0)
        entry = SC4Entry(buffer, 0, fileName)

        def category_matches(category_id):
            return IsFromCategory(self.virtual_dat.categories[category_id], self.exemplar)

        stage, zoning, wealth_types = _plop_lot_configuration(category_matches)

        props = [
            CreateAProp(self.virtual_dat.properties[16], (16,)),
            CreateAPropFromString(self.virtual_dat.properties[32], str(fileNameBase)),
            CreateAProp(self.virtual_dat.properties[662775863], (stage,)),
            CreateAProp(self.virtual_dat.properties[1246398704], (8,)),
            CreateAProp(self.virtual_dat.properties[2297284489], (2,)),
            CreateAProp(self.virtual_dat.properties[2297284496], (lotwidth, lotdepth)),
            CreateAProp(self.virtual_dat.properties[2297284499], (zoning,)),
            CreateAProp(self.virtual_dat.properties[2297284501], wealth_types),
            CreateAProp(self.virtual_dat.properties[2297284502], (0,)),
            CreateAProp(self.virtual_dat.properties[3420603383], (1,)),
        ]

        currentID = 2297284864
        objID = dt & 16777215
        buildwidth = (self.exemplar.GetProp(662775824)[0] + 0.3) / 16.0
        builddepth = (self.exemplar.GetProp(662775824)[2] + 0.3) / 16.0
        posX = lotwidth / 2.0
        posY = lotdepth / 2.0
        xmin = posX - buildwidth / 2.0
        ymin = posY - builddepth / 2.0
        xmax = posX + buildwidth / 2.0
        ymax = posY + builddepth / 2.0
        posX = int(posX * 1048576)
        posY = int(posY * 1048576)
        xmin = int(xmin * 1048576)
        ymin = int(ymin * 1048576)
        xmax = int(xmax * 1048576)
        ymax = int(ymax * 1048576)

        families = self.exemplar.GetProp(662775920)
        buildingID = IID
        if families is not None:
            choices = [lotBuildingChoiceSelf] + ['Family %s' % hex2str(f) for f in families]
            family_dialog = wx.SingleChoiceDialog(
                self, lotBuildingChoiceMsg, lotCreationTitle, choices, wx.CHOICEDLG_STYLE
            )
            if family_dialog.ShowModal() != wx.ID_OK:
                family_dialog.Destroy()
                dlg.Destroy()
                return
            selected = family_dialog.GetStringSelection()
            if selected != lotBuildingChoiceSelf:
                buildingID = int(selected[7:], 16)
            family_dialog.Destroy()

        lot_object = [0, 0, 2, posX, 0, posY, xmin, ymin, xmax, ymax, 0, objID, buildingID]
        props.append(CreateAProp(self.virtual_dat.properties[currentID], lot_object))
        currentID += 1
        objID += 1

        baseTex = self.virtual_dat.baseTex[('None', 0)]
        for h in range(lotdepth):
            for w in range(lotwidth):
                lot_object = [
                    2, 0, 0, w * 1048576 + 524288, 0, h * 1048576 + 524288,
                    w * 1048576, h * 1048576, (w + 1) * 1048576, (h + 1) * 1048576,
                    0, objID, baseTex,
                ]
                props.append(CreateAProp(self.virtual_dat.properties[currentID], lot_object))
                currentID += 1
                objID += 1

        occupant_size = self.exemplar.GetProp(662775824)
        slope_scope = {
            'LotSizeX': lotwidth,
            'LotSizeY': lotdepth,
            'Width': occupant_size[0],
            'Depth': occupant_size[2],
            'Height': occupant_size[1],
        }
        MaxSlopeBeforeLotFoundation = eval(
            self.virtual_dat.MaxSlopeBeforeLotFoundation, globals(), slope_scope
        )
        MaxSlopeAllowed = eval(self.virtual_dat.MaxSlopeAllowed, globals(), slope_scope)
        if category_matches(_PLOP_LOT_SEAPORT_CATEGORY):
            MaxSlopeBeforeLotFoundation = 0

        props.extend([
            CreateAProp(self.virtual_dat.properties[1771767972], (0.0,)),
            CreateAProp(self.virtual_dat.properties[2297284498], (MaxSlopeBeforeLotFoundation,)),
            CreateAProp(self.virtual_dat.properties[2297284504], (3379372341,)),
            CreateAProp(self.virtual_dat.properties[2298271863], (2299228948,)),
            CreateAProp(self.virtual_dat.properties[3919251084], (MaxSlopeAllowed,)),
        ])
        props.sort(key=functools.cmp_to_key(lambda x, y: basic_cmp(x[2:2 + 8], y[2:2 + 8])))
        buffer = (
            'EQZT1###\r\n'
            'ParentCohort=Key:{0x00000000,0x00000000,0x00000000}\r\n'
            'PropCount=0x%08x\r\n' % len(props)
        )
        buffer += '\r\n'.join(props)
        entry.content = entry.rawContent = buffer
        exemplar = SC4Exemplar(entry, self.virtual_dat)
        exemplar.entry = entry
        entry.exemplar = exemplar
        descriptor = LotDesc(entry)

        copiedExamplarBuffer = self.exemplar.Rep()
        buffer = struct.pack('III', 1697917002, self.exemplar.entry.tgi[1], IID)
        buffer += struct.pack('II', 0, 0)
        descEntry = SC4Entry(buffer, 0, fileName)
        descEntry.content = descEntry.rawContent = copiedExamplarBuffer
        descExamplar = SC4Exemplar(descEntry, self.virtual_dat)
        descExamplar.entry = descEntry
        descEntry.exemplar = descExamplar
        descEntry.exemplar.AddTextProp(CreateAProp(self.virtual_dat.properties[1787239298], (IID,)))
        descEntry.exemplar.AddTextProp(CreateAProp(self.virtual_dat.properties[2317746872], (IID,)))
        descEntry.exemplar.AddTextProp(CreateAProp(self.virtual_dat.properties[3928360329], (IID,)))
        descEntry.exemplar.Maj()
        descDescriptor = BuildingDesc(descEntry)
        self.virtual_dat.addEntries([descEntry], None, False, False)
        self.parent.parent.tree.Recategorize(descDescriptor, False)

        frame = LotEditorWin(self, -1, 'LotPreview ' + descriptor.name, size=(800, 800))
        frame.Display(entry.exemplar, self.virtual_dat, True)
        frame.Show()
        frame.on_draw()
        frame.on_draw()
        image = frame.Save()
        frame.Close(True)
        iconImage = SC4IconMakerDlg.compose_lot_icon(image)
        cIO = io.BytesIO()
        iconImage.save(cIO, 'PNG')
        strIcon = cIO.getvalue()
        buffer = struct.pack('III', 2238569388, 1782082854, IID)
        buffer += struct.pack('II', 0, len(strIcon))
        iconEntry = SC4Entry(buffer, 0, fileName)
        iconEntry.content = iconEntry.rawContent = strIcon[:]
        cIO.close()

        entries = [entry, descEntry, iconEntry]
        UVNK = self.exemplar.GetProp(2319542937)
        if UVNK is not None and UVNK[0] == 539399691:
            descExamplar.AddTextProp(CreateAProp(
                self.virtual_dat.properties[2319542937],
                (UVNK[0], 1782082854, descExamplar.entry.tgi[2]),
            ))
            uvnks = [self.virtual_dat.getEntry(UVNK[0], UVNK[1] + i, UVNK[2]) for i in offsetGID]
            for uvnk in uvnks:
                if uvnk is not None:
                    uvnk.read_file(None, True, True)
                    try:
                        utxt = decode_sc4_text(uvnk.content[4:])
                    except UnicodeDecodeError:
                        utxt = uvnk.content.decode('utf-8', errors='replace')

                    uvnk.content = uvnk.rawContent = None
                    ltextEnt = self.DuplicateLTEXTEntry(
                        descEntry.exemplar,
                        utxt,
                        539399691,
                        1782082854 + uvnk.tgi[1] - UVNK[1],
                        descExamplar.entry.tgi[2],
                    )
                    entries.append(ltextEnt)

        IDK = self.exemplar.GetProp(3393284789)
        if IDK is not None:
            descExamplar.AddTextProp(CreateAProp(
                self.virtual_dat.properties[3393284789],
                (IDK[0], descExamplar.entry.tgi[1], descExamplar.entry.tgi[2]),
            ))
            idks = [self.virtual_dat.getEntry(IDK[0], IDK[1] + i, IDK[2]) for i in offsetGID]
            for idk in idks:
                if idk is not None:
                    idk.read_file(None, True, True)
                    try:
                        utxt = decode_sc4_text(idk.content[4:])
                    except UnicodeDecodeError:
                        utxt = idk.content.decode('utf-8', errors='replace')

                    idk.content = idk.rawContent = None
                    ltextEnt = self.DuplicateLTEXTEntry(
                        descEntry.exemplar,
                        utxt,
                        539399691,
                        descExamplar.entry.tgi[1] + idk.tgi[1] - IDK[1],
                        descExamplar.entry.tgi[2],
                    )
                    entries.append(ltextEnt)

        descEntry.exemplar.Maj()
        entry.exemplar.Maj()
        self.virtual_dat.addEntries(entries, None, False, False)
        self.parent.parent.tree.Recategorize(descriptor, False)
        virtualDAT = self.virtual_dat
        parent = self.parent
        dlg.Destroy()
        self.parent.CloseCurrentTab()
        descPage = parent.AddNewDesc(descDescriptor, virtualDAT, False)
        descPage.OnRebuildProperties(None)
        descPage.exemplar.Maj()
        descPage.bSave.Enable(False)
        descEntry.exemplar.Maj()
        entry.exemplar.Maj()
        WriteADat(entry.fileName, entries, None, True)
        parent.AddNewDesc(descriptor, virtualDAT, False)

    def OnCreateLot(self, event):
        dlg = LotCreatorDlg(self, self.exemplar, self.virtual_dat, True)
        if dlg.ShowModal() == wx.ID_OK:
            init = datetime.datetime(2005, 5, 5, 21, 24, 15)
            today = datetime.datetime.today()
            dt = today - init
            dt = dt.days * 24 * 3600 + dt.seconds
            first = random.randrange(0, 15)
            IID = first * 268435456 + (dt & 268435455)
            fileNameBase = '%s%s%s_%sx%s_%s' % (dlg.purpose, '$' * (dlg.wealth + 1), dlg.stageCtrl.GetValue(),
                                                dlg.widthCtrl.GetValue(), dlg.depthCtrl.GetValue(),
                                                self.exemplar.GetProp(32)[0])
            buffer = struct.pack('III', 1697917002, 2835075954, IID)
            buffer += struct.pack('II', 0, 0)
            entry = SC4Entry(buffer, 0,
                             os.path.join(self.parent.parent.rootFolder, '%s_%08x.SC4Lot' % (fileNameBase, IID)))
            purposes = {'R': 1, 'CS': 2, 'CO': 3, 'IM': 7, 'ID': 6, 'IHT': 8, 'IR': 5}
            props = []
            props.append(CreateAProp(self.virtual_dat.properties[16], (16,)))
            props.append(CreateAPropFromString(self.virtual_dat.properties[32], str(fileNameBase)))
            props.append(CreateAProp(self.virtual_dat.properties[662775863], (int(dlg.stageCtrl.GetValue()),)))
            props.append(CreateAProp(self.virtual_dat.properties[1246398704], (8,)))
            props.append(CreateAProp(self.virtual_dat.properties[2297284489], (2,)))
            props.append(CreateAProp(self.virtual_dat.properties[2297284496],
                                     (int(dlg.widthCtrl.GetValue()), int(dlg.depthCtrl.GetValue()))))
            zoning = self.virtual_dat.ComputeZoning(dlg.purpose, self.exemplar.GetProp(662775824)[1])
            props.append(CreateAProp(self.virtual_dat.properties[2297284499], tuple(zoning)))
            props.append(CreateAProp(self.virtual_dat.properties[2297284501], (dlg.wealth + 1,)))
            props.append(CreateAProp(self.virtual_dat.properties[2297284502], (purposes[dlg.purpose],)))
            props.append(CreateAProp(self.virtual_dat.properties[3420603383], (1,)))
            currentID = 2297284864
            objID = dt & 16777215
            lotwidth = int(dlg.widthCtrl.GetValue())
            lotdepth = int(dlg.depthCtrl.GetValue())
            buildwidth = self.exemplar.GetProp(662775824)[0] / 16.0
            builddepth = self.exemplar.GetProp(662775824)[2] / 16.0
            posX = lotwidth / 2.0
            posY = lotdepth / 2.0
            xmin = posX - buildwidth / 2.0
            ymin = posY - builddepth / 2.0
            xmax = posX + buildwidth / 2.0
            ymax = posY + builddepth / 2.0
            posX = int(posX * 1048576)
            posY = int(posY * 1048576)
            xmin = int(xmin * 1048576)
            ymin = int(ymin * 1048576)
            xmax = int(xmax * 1048576)
            ymax = int(ymax * 1048576)
            families = self.exemplar.GetProp(662775920)
            buildingID = self.exemplar.entry.tgi[2]
            if families is not None:
                lst = [
                          lotBuildingChoiceSelf] + ['Family %s' % hex2str(f) for f in families]
                dlg1 = wx.SingleChoiceDialog(self, lotBuildingChoiceMsg,
                                             lotCreationTitle, lst, wx.CHOICEDLG_STYLE)
                if dlg1.ShowModal() == wx.ID_OK:
                    selected = dlg1.GetStringSelection()
                    if selected != lotBuildingChoiceSelf:
                        buildingID = int(selected[7:], 16)
                    dlg1.Destroy()
                else:
                    return
            v = [
                0, 0, 2, posX, 0, posY, xmin, ymin, xmax, ymax, 0, objID, buildingID]
            props.append(CreateAProp(self.virtual_dat.properties[currentID], v))
            currentID += 1
            objID += 1
            baseTex = self.virtual_dat.baseTex[dlg.purpose, dlg.wealth]
            for h in range(0, lotdepth):
                for w in range(0, lotwidth):
                    v = [
                        2, 0, 0, w * 1048576 + 524288, 0, h * 1048576 + 524288, w * 1048576, h * 1048576,
                                 (w + 1) * 1048576, (h + 1) * 1048576, 0, objID, baseTex]
                    props.append(CreateAProp(self.virtual_dat.properties[currentID], v))
                    currentID += 1
                    objID += 1

            props.append(CreateAProp(self.virtual_dat.properties[1771767972], (0.0,)))
            LotSizeX = lotwidth
            LotSizeY = lotdepth
            Width = self.exemplar.GetProp(662775824)[0] + 0.3
            Depth = self.exemplar.GetProp(662775824)[2] + 0.3
            Height = self.exemplar.GetProp(662775824)[1]
            MaxSlopeBeforeLotFoundation = eval(self.virtual_dat.MaxSlopeBeforeLotFoundation)
            MaxSlopeAllowed = eval(self.virtual_dat.MaxSlopeAllowed)
            props.append(CreateAProp(self.virtual_dat.properties[2297284498], (MaxSlopeBeforeLotFoundation,)))
            props.append(CreateAProp(self.virtual_dat.properties[2297284504], (3379372341,)))
            props.append(CreateAProp(self.virtual_dat.properties[2298271863], (2299228948,)))
            props.append(CreateAProp(self.virtual_dat.properties[3919251084], (MaxSlopeAllowed,)))
            props.sort(key=functools.cmp_to_key(lambda x, y: basic_cmp(x[2:2 + 8], y[2:2 + 8])))
            buffer = 'EQZT1###\r\n' + 'ParentCohort=Key:{0x00000000,0x00000000,0x00000000}\r\n' + 'PropCount=0x%08x\r\n' % len(
                props)
            buffer += '\r\n'.join(props)
            entry.content = entry.rawContent = buffer
            exemplar = SC4Exemplar(entry, self.virtual_dat)
            exemplar.entry = entry
            entry.exemplar = exemplar
            descriptor = LotDesc(entry)
            entries = [entry]
            entry.exemplar.Maj()
            WriteADat(entry.fileName, entries, None, True)
            self.virtual_dat.addEntries(entries, None, False, False)
            self.parent.parent.tree.Recategorize(descriptor, False)
            self.parent.AddNewDesc(descriptor, self.virtual_dat, False)
            frame = LotEditorWin(self, -1, 'LotPreview ' + descriptor.name, size=(800,
                                                                                  800))
            frame.Display(entry.exemplar, self.virtual_dat)
            frame.Show()
        dlg.Destroy()
        return

    def OnDependenciesListing(self, event):
        dlg = DependenciesDlg(self.parent.parent, self.exemplar)
        dlg.ShowModal()
        dlg.Destroy()

    def OnLotInfoDebug(self, event):
        self.exemplar.ReindexLotConfig(True)
        frame = LotEditorWin(self, -1, 'LotPreview ' + self.descriptor.name, size=(800,
                                                                                   800))
        frame.Display(self.exemplar, self.virtual_dat)
        frame.Show()
        self.lotEditorWin = frame
        self.exemplar.modified = True
        self.bSave.Enable(True)

    def OnOpenT21Editor(self, event):
        if not self.exemplar.IsT21():
            return
        frame = LotEditorWin(self, -1, LEXT21EditorTitle + ' - ' + self.descriptor.name, size=(960, 820))
        frame.descPage = self
        frame.Display(self.exemplar, self.virtual_dat)
        frame.Show()
        self.lotEditorWin = frame

    def OnEditT21Properties(self, event):
        if not self.exemplar.IsT21():
            return
        from .T21PropertiesDlg import T21PropertiesDialog

        read_only = is_protected_archive(self.exemplar.entry.fileName, self._maxis_folder())
        dlg = T21PropertiesDialog(self, self.exemplar, self.virtual_dat, read_only=read_only)
        try:
            if dlg.ShowModal() == wx.ID_OK and not read_only:
                if dlg.apply_to_exemplar():
                    self.descriptor.name = self._safe_exemplar_name()
                    if isinstance(self.descriptor, T21Desc):
                        self.virtual_dat.RefreshT21Descriptor(self.descriptor, self.exemplar)
                    self.parent.SetPageText(self.parent.currentPage, self.descriptor.name)
                    self.listProperties.DeleteAllItems()
                    self.FillTheList()
                    self.MarkDirty()
                    self.parent.parent.listItems.Refresh()
                    ed = getattr(self, 'lotEditorWin', None)
                    if ed is not None and bool(ed):
                        ed.RefreshT21State()
        finally:
            dlg.Destroy()

    def _open_t21_desc_from_inspector(self, desc):
        self.parent.AddNewDesc(desc, self.virtual_dat, False)
        page = self.parent.GetPage(self.parent.GetSelection())
        frame = LotEditorWin(page, -1, LEXT21EditorTitle + ' - ' + desc.name, size=(960, 820))
        frame.descPage = page
        frame.Display(desc.exemplar, self.virtual_dat)
        frame.Show()
        page.lotEditorWin = frame
        return frame

    def _publish_new_t21_entry(self, entry, is_override=False):
        return publish_new_t21_entry(self.parent, self.virtual_dat, self._maxis_folder(), entry, is_override)

    def copy_t21(self, desc, modes=None):
        """Ask how to copy *desc*, write the copy, and open it. Returns the new descriptor or None."""
        from .T21ManagerDlg import COPY_COMPLEMENT, COPY_OVERRIDE, COPY_REMOVE, COPY_VARIANT, CopyT21Dlg

        maxis = self._maxis_folder()
        gid = desc.tgi[1]
        tgis = self.virtual_dat.TGIIndex
        dlg = CopyT21Dlg(
            self,
            name=desc.name,
            src_path=desc.fileName,
            src_protected=is_protected_archive(desc.fileName, maxis),
            plugins_dir=getattr(self.parent.parent, 'rootFolder', '') or os.getcwd(),
            stem=_safe_conversion_file_stem(desc.name),
            suggested_iid=allocate_unique_t21_iid(self.virtual_dat, gid),
            iid_in_use=lambda iid: (EXEMPLAR_TYPE_ID, gid, iid) in tgis,
            is_protected=lambda path: is_protected_archive(path, maxis),
            modes=modes or (COPY_OVERRIDE, COPY_VARIANT, COPY_REMOVE),
        )
        try:
            if dlg.ShowModal() != wx.ID_OK:
                return None
            mode, path, iid = dlg.mode, dlg.path, dlg.iid
        finally:
            dlg.Destroy()
        kwargs = dict(append_existing=os.path.exists(path), maxis_folder=maxis)
        try:
            if mode == COPY_OVERRIDE:
                entry, _ex = build_override_t21(desc.entry, self.virtual_dat, path, **kwargs)
            elif mode == COPY_REMOVE:
                entry, _ex = build_cancellation_t21(desc.entry, self.virtual_dat, path, **kwargs)
            elif mode == COPY_VARIANT:
                entry, _ex = build_variant_t21(desc.entry, self.virtual_dat, path, new_iid=iid, **kwargs)
            else:
                entry, _ex = build_complementary_t21(desc.entry, self.virtual_dat, path, new_iid=iid, **kwargs)
        except Exception as exc:
            logger.exception('Copying T21 %s to %s failed', desc.name, path)
            wx.MessageBox(str(exc), LEXT21CopyFailedTitle, wx.OK | wx.ICON_ERROR, self)
            return None
        return self._publish_new_t21_entry(entry, is_override=mode in (COPY_OVERRIDE, COPY_REMOVE))

    def OnCopyT21(self, event):
        if isinstance(self.descriptor, T21Desc):
            self.copy_t21(self.descriptor)

    def OnConvertReward(self, event):
        ogs = list(self.exemplar.GetProp(2854081430))
        ogs.append(5387)
        newOGS = CreateAPropFromString(self.virtual_dat.properties[2854081430], ','.join([hex2str(v) for v in ogs]))
        self.exemplar.AddTextProp(newOGS)
        cityEx = CreateAPropFromString(self.virtual_dat.properties[3928885131], hex2str(self.exemplar.entry.tgi[2]))
        self.exemplar.AddTextProp(cityEx)
        condBuilding = CreateAPropFromString(self.virtual_dat.properties[3929147896], 'True')
        self.exemplar.AddTextProp(condBuilding)
        h = random.randint(0, 15)
        iid = 268435455 & self.exemplar.entry.tgi[2]
        buffer = struct.pack('III', 3395543715, 1247710966, iid)
        newVal = '--#-package:%s# -- package signature'
        newVal = newVal % hex2str(iid)[2:]
        buffer += struct.pack('II', 0, 4 + len(newVal))
        luaEntry = SC4Entry(buffer, 0, self.exemplar.entry.fileName)
        buffer = newVal
        luaEntry.content = buffer
        luaEntry.Maj()
        self.virtual_dat.addEntries([luaEntry], None, False, False)
        self.listProperties.DeleteAllItems()
        self.FillTheList()
        self.bSave.Enable(True)
        self.parent.parent.tree.Recategorize(self.descriptor)
        return

    def OnConvertToRKT4(self, event):
        rkt0 = self.exemplar.GetProp(662775840)
        rkt1 = self.exemplar.GetProp(662775841)
        if rkt0 is not None:
            values = [
                0, 0, 0, 0, 662775840, rkt0[0], rkt0[1], rkt0[2]]
        elif rkt1 is not None:
            values = [
                0, 0, 0, 0, 662775841, rkt1[0], rkt1[1], rkt1[2]]
        else:
            logger.warning('No RKT4 or RKT1 property found')
        newPropStr = CreateAPropFromString(self.virtual_dat.properties[662775844],
                                           ','.join([hex2str(v) for v in values]))
        try:
            self.exemplar.AddTextProp(newPropStr)
            self.exemplar.RemoveProp(662775840)
            self.exemplar.RemoveProp(662775841)
        except Exception:
            raise
            return

        self.listProperties.DeleteAllItems()
        self.FillTheList()
        self.bSave.Enable(True)
        self.descriptor.name = self._safe_exemplar_name()
        self.parent.SetPageText(self.parent.currentPage, self.descriptor.name)
        self.parent.parent.listItems.Refresh()
        return

    def OnConvertToRKT0(self, event):
        rkt4 = self.exemplar.GetProp(662775844)
        rkt1 = self.exemplar.GetProp(662775841)
        values = []
        if rkt4 is not None:
            values = [
                rkt4[-3], rkt4[-2], rkt4[-1]]
        elif rkt1 is not None:
            values = [
                rkt1[0], rkt1[1], rkt1[2]]
        else:
            logger.warning('No RKT4 or RKT1 property found')
        newPropStr = CreateAPropFromString(self.virtual_dat.properties[662775840],
                                           ','.join([hex2str(v) for v in values]))
        try:
            self.exemplar.AddTextProp(newPropStr)
            self.exemplar.RemoveProp(662775844)
            self.exemplar.RemoveProp(662775841)
        except Exception:
            raise
            return

        self.listProperties.DeleteAllItems()
        self.FillTheList()
        self.bSave.Enable(True)
        self.descriptor.name = self._safe_exemplar_name()
        self.parent.SetPageText(self.parent.currentPage, self.descriptor.name)
        self.parent.parent.listItems.Refresh()
        return

    def OnConvertToRKT1(self, event):
        rkt0 = self.exemplar.GetProp(662775840)
        rkt4 = self.exemplar.GetProp(662775844)
        values = []
        if rkt4 is not None:
            values = [
                rkt4[-3], rkt4[-2], rkt4[-1]]
        elif rkt0 is not None:
            values = [
                rkt0[0], rkt0[1], rkt0[2]]
        else:
            logger.warning('No RKT4 or RKT0 property found')
        newPropStr = CreateAPropFromString(self.virtual_dat.properties[662775841],
                                           ','.join([hex2str(v) for v in values]))
        try:
            self.exemplar.AddTextProp(newPropStr)
            self.exemplar.RemoveProp(662775840)
            self.exemplar.RemoveProp(662775844)
        except Exception:
            raise
            return

        self.listProperties.DeleteAllItems()
        self.FillTheList()
        self.bSave.Enable(True)
        self.descriptor.name = self._safe_exemplar_name()
        self.parent.SetPageText(self.parent.currentPage, self.descriptor.name)
        self.parent.parent.listItems.Refresh()
        return

    def OnOpenLotWithBuilding(self, event):
        self.openedLots = []
        wx.BeginBusyCursor()
        if self.exemplar.GetProp(662775920) is not None:
            possibles = list(self.exemplar.GetProp(662775920)) + [self.exemplar.entry.tgi[2]]
        else:
            possibles = [
                self.exemplar.entry.tgi[2]]

        def UseThisIID(desc):
            for lcp in range(2297284864, 2297286143):
                values = desc.exemplar.GetProp(lcp)
                if values is None:
                    return False
                if values[0] == 0:
                    if values[12] in possibles:
                        return True

            return False

        descs = filter(UseThisIID, self.virtual_dat.categories[210091300].descriptors)
        for desc in descs:
            self.openedLots.append(self.parent.AddNewDesc(desc, self.virtual_dat, False))

        wx.EndBusyCursor()
        return

    def OnOpenLotWithProp(self, event):
        self.openedLots = []
        wx.BeginBusyCursor()
        if self.exemplar.GetProp(662775920) is not None:
            possibles = list(self.exemplar.GetProp(662775920)) + [self.exemplar.entry.tgi[2]]
        else:
            possibles = [
                self.exemplar.entry.tgi[2]]

        def UseThisIID(desc):
            for lcp in range(2297284864, 2297286143):
                values = desc.exemplar.GetProp(lcp)
                if values is None:
                    return False
                if values[0] == 1:
                    if values[12] in possibles:
                        return True

            return False

        descs = filter(UseThisIID, self.virtual_dat.categories[210091300].descriptors)
        for desc in descs:
            self.openedLots.append(self.parent.AddNewDesc(desc, self.virtual_dat, False))

        wx.EndBusyCursor()
        return

    def OnBuildingsFromLot(self, event):
        buildingID = None
        for lcp in range(2297284864, 2297286143):
            values = self.exemplar.GetProp(lcp)
            if values is None:
                break
            if values[0] == 0:
                buildingID = values[12]
                break

        if buildingID is None:
            return
        if buildingID in self.virtual_dat.categories:
            bOk = False
            for desc in self.virtual_dat.categories[buildingID].descriptors:
                if desc.exemplar.GetProp(16)[0] == 2:
                    bOk = True
                    self.parent.AddNewDesc(desc, self.virtual_dat, False)

            if bOk:
                return
        possibles = filter(lambda desc: desc.exemplar.entry.tgi[2] == buildingID,
                           self.virtual_dat.categories[210746197].descriptors)
        for desc in possibles:
            self.parent.AddNewDesc(desc, self.virtual_dat, False)

        return

    def OnRebuildProperties(self, event):
        bCategorized, includedCats = GetCategories(self.virtual_dat.rootCategory, self.descriptor)
        if not bCategorized or len(includedCats) == 0:
            return
        category = self.virtual_dat.categories[includedCats[0][1]]
        try:
            fillingDegree = self.exemplar.GetProp(662775825)[0]
        except Exception:
            fillingDegree = 0.5

        if event is not None:
            dlg = RecomputePreviewDialog(self, category, fillingDegree)
            try:
                dlg.CentreOnParent()
                if dlg.ShowModal() != wx.ID_OK:
                    return
                rows = dlg.SelectedRows()
            finally:
                dlg.Destroy()
            if not rows:
                return
            for row in rows:
                if row["status"] == recomputePreviewStatusRemove:
                    self.exemplar.RemoveProp(row["id"])
                elif row["line"]:
                    self.exemplar.AddTextProp(row["line"])
        else:
            scope = _recompute_scope(
                self.virtual_dat, self.exemplar, category,
                self.parent.parent.GID, fillingDegree)
            props = build_category_props_for_preset(
                self.virtual_dat, self.exemplar, category, scope)
            for prop in category.removeProperties.keys():
                self.exemplar.RemoveProp(prop)
            for prop in props:
                self.exemplar.AddTextProp(prop)

        self.listProperties.DeleteAllItems()
        self.FillTheList()
        self.bSave.Enable(True)
        self.descriptor.name = self._safe_exemplar_name()
        self.parent.SetPageText(self.parent.currentPage, self.descriptor.name)
        self.parent.parent.listItems.Refresh()
        self.OnOpenLotWithBuilding(event)
        if IsFromCategory(self.virtual_dat.categories[2895100787], self.exemplar):
            for p in self.openedLots:
                p.OnRecomputeStage(event)

        return

    def OnRebuildOccupantSize(self, event):
        if self.view:
            try:
                bbox = _model_occupant_bbox(self.view.viewingData[0])
                if bbox is None:
                    raise ValueError('No readable model mesh for Occupant Size rebuild')
                Height = height = round(bbox[1], 4)
                Width = width = round(clamp_to_tile(bbox[0]), 4)
                Depth = depth = round(clamp_to_tile(bbox[2]), 4)
            except Exception:
                logger.exception('Failed to rebuild Occupant Size from model')
                return None

            newPropStr = CreateAPropFromString(self.virtual_dat.properties[662775824],
                                               '%f,%f,%f' % (Width, Height, Depth))
            if not self.exemplar.AddTextProp(newPropStr):
                return None
            self.listProperties.DeleteAllItems()
            self.FillTheList()
            self.bSave.Enable(True)
            self.descriptor.name = self._safe_exemplar_name()
            self.parent.SetPageText(self.parent.currentPage, self.descriptor.name)
            self.parent.parent.listItems.Refresh()
        return None

    def OnOpenFamily(self, event):
        idMenu = event.GetId()
        familyIdx = self.familyMenuIDs.index(idMenu)
        family = self.exemplar.GetProp(662775920)[familyIdx]
        for desc in self.virtual_dat.categories[family].descriptors:
            self.parent.AddNewDesc(desc, self.virtual_dat, False)

    def OnConvertLotBuilding(self, event):
        """Run the clone/override wizard for an existing lot/building pair."""
        try:
            exemplar_type = self.exemplar.GetProp(16)[0]
            preferred_building = self.exemplar if exemplar_type == 2 else None
            if exemplar_type == 16:
                lot_descriptor = self.descriptor
            elif exemplar_type == 2:
                lots = self.virtual_dat.FindAllLotsFromBuilding(self.exemplar)
                if not lots:
                    raise ValueError(convertBuildingSourceNotFound)
                lot_descriptor = lots[0]
                if len(lots) > 1:
                    choices = [
                        '%s  [%s]' % (desc.name, _conversion_tgi_text(desc.exemplar.entry.tgi))
                        for desc in lots
                    ]
                    dialog = wx.SingleChoiceDialog(
                        self, convertBuildingSelectLotMessage, convertBuildingSelectLotTitle,
                        choices, wx.CHOICEDLG_STYLE,
                    )
                    try:
                        if dialog.ShowModal() != wx.ID_OK:
                            return
                        lot_descriptor = lots[dialog.GetSelection()]
                    finally:
                        dialog.Destroy()
            else:
                raise ValueError(convertBuildingSourceNotFound)

            lot_exemplar = lot_descriptor.exemplar
            building_rows = _lot_building_rows(lot_exemplar)
            if len(building_rows) != 1:
                raise ValueError(convertBuildingAmbiguousRow)
            candidates = _source_building_candidates(
                self.virtual_dat, lot_exemplar, preferred_building
            )
            if not candidates:
                raise ValueError(convertBuildingSourceNotFound)
            building_descriptor = candidates[0]
            if len(candidates) > 1:
                choices = [
                    '%s  [%s]' % (desc.name, _conversion_tgi_text(desc.exemplar.entry.tgi))
                    for desc in candidates
                ]
                dialog = wx.SingleChoiceDialog(
                    self, convertBuildingSelectFamilyMessage, convertBuildingSelectFamilyTitle,
                    choices, wx.CHOICEDLG_STYLE,
                )
                try:
                    if dialog.ShowModal() != wx.ID_OK:
                        return
                    building_descriptor = candidates[dialog.GetSelection()]
                finally:
                    dialog.Destroy()

            categories = list_convertible_categories(
                self.virtual_dat.categories.get(0x0C8FBB55)
            )
            if not categories:
                raise ValueError(convertBuildingNoCategories)
            default_name = building_descriptor.name
            wizard = ConvertLotBuildingDialog(
                self, categories,
                lot_descriptor.name, lot_exemplar.entry.tgi,
                building_descriptor.name, building_descriptor.exemplar.entry.tgi,
                default_name,
            )
            try:
                if wizard.ShowModal() != wx.ID_OK:
                    return
                selection = wizard.GetSelection()
            finally:
                wizard.Destroy()

            category = selection['category']
            target_kind = selection['target_kind']
            name = selection['name']
            override_mode = selection['mode'] == MODE_OVERRIDE
            lot_size = lot_exemplar.GetProp(0x88EDC790)
            if lot_size is None or len(lot_size) < 2:
                raise ValueError(convertBuildingMissingLotSize)

            if override_mode:
                building_tgi, lot_tgi = _conversion_pair_tgis(
                    building_descriptor.exemplar.entry.tgi,
                    lot_exemplar.entry.tgi,
                    self.parent.parent.GID, True,
                )
            else:
                prefixes = [
                    (_BUILDING_EXEMPLAR_TYPE, self.parent.parent.GID),
                    (_BUILDING_EXEMPLAR_TYPE, _LOT_EXEMPLAR_GROUP),
                    (_PNG_ICON_TYPE, _PIM_RESOURCE_GROUP),
                ]
                prefixes.extend(
                    (_LTEXT_TYPE, _PIM_RESOURCE_GROUP + offset) for offset in offsetGID
                )
                prefixes.extend(
                    (_LTEXT_TYPE, self.parent.parent.GID + offset) for offset in offsetGID
                )
                iid = _allocate_conversion_iid(self.virtual_dat, prefixes)
                building_tgi, lot_tgi = _conversion_pair_tgis(
                    building_descriptor.exemplar.entry.tgi,
                    lot_exemplar.entry.tgi,
                    self.parent.parent.GID, False, iid,
                )

            conversion_settings = config.load_conversion()
            template_key = (
                'OverrideLotBuildingFilename'
                if override_mode
                else 'ConvertedLotBuildingFilename'
            )
            stem = _conversion_filename_stem(
                conversion_settings[template_key],
                name=name,
                source=building_descriptor.name,
                category=category.Name,
                gid=self.parent.parent.GID,
                building_iid=building_tgi[2],
                lot_iid=lot_tgi[2],
            )
            if override_mode:
                output_directory = _override_output_directory(
                    self.parent.parent.rootFolder,
                    conversion_settings['OverrideOutputDirectory'],
                )
                file_name = _unused_output_path(output_directory, stem, '.dat')
            else:
                file_name = _unused_output_path(self.parent.parent.rootFolder, stem, '.SC4Lot')

            building_entry = _build_converted_building_entry(
                self.virtual_dat, building_descriptor.exemplar, category, name,
                building_tgi, lot_size, file_name, self.parent.parent.GID,
            )
            target_config = _conversion_lot_configuration(
                self.virtual_dat, building_entry.exemplar, category, lot_size
            )
            if target_config['kind'] != target_kind:
                raise ValueError(convertBuildingUnsupportedCategory)
            lot_entry, _removed_te = _build_converted_lot_entry(
                self.virtual_dat, lot_exemplar, building_tgi[2], target_config,
                name, lot_tgi, file_name, override_mode,
            )
            entries = [building_entry, lot_entry]
            entries.extend(_finish_building_text_resources(
                self.virtual_dat, building_descriptor.exemplar, building_entry,
                file_name, override_mode,
            ))

            if target_kind == 'ploppable':
                source_icon = building_descriptor.exemplar.GetProp(_BUILDING_ITEM_ICON)
                icon_iid = (
                    source_icon[0]
                    if override_mode and source_icon
                    else lot_tgi[2]
                )
                building_entry.exemplar.AddTextProp(CreateAProp(
                    self.virtual_dat.properties[0x6A871B82], (building_tgi[2],)
                ))
                building_entry.exemplar.AddTextProp(CreateAProp(
                    self.virtual_dat.properties[_BUILDING_ITEM_ICON], (icon_iid,)
                ))
                building_entry.exemplar.AddTextProp(CreateAProp(
                    self.virtual_dat.properties[_BUILDING_LOT_RESOURCE_KEY], (lot_tgi[2],)
                ))
                building_entry.exemplar.Maj()
                entries.append(_render_conversion_icon(
                    self, self.virtual_dat, lot_exemplar, file_name, icon_iid
                ))

            entries = _deduplicate_entries(entries)
            _write_entries_atomic(file_name, entries)

            if override_mode:
                _remove_descriptors_for_tgis(
                    self.virtual_dat, (building_tgi, lot_tgi)
                )
            self.virtual_dat.addEntries(entries, None, False, False)
            new_building_descriptor = BuildingDesc(building_entry)
            new_lot_descriptor = LotDesc(lot_entry)
            self.parent.parent.tree.Recategorize(new_building_descriptor, False, False)
            self.parent.parent.tree.Recategorize(new_lot_descriptor, False, True)
            if override_mode:
                # The source tabs may still hold descriptors for the original
                # entries with these same TGIs. Refresh them before normal tab
                # de-duplication can select the stale objects again.
                self.parent.RefreshOpenDescriptor(new_building_descriptor, self.virtual_dat)
                self.parent.RefreshOpenDescriptor(new_lot_descriptor, self.virtual_dat)
            self.parent.AddNewDesc(new_lot_descriptor, self.virtual_dat, False)
            frame = LotEditorWin(
                self, -1, 'LotPreview ' + new_lot_descriptor.name, size=(800, 800)
            )
            frame.Display(lot_entry.exemplar, self.virtual_dat)
            frame.Show()
            logger.info(
                'Converted lot "%s" with building "%s" to %s (%s), wrote %s',
                lot_descriptor.name, building_descriptor.name,
                category.Name, target_kind, file_name,
            )
            wx.MessageBox(
                convertBuildingSuccess % file_name,
                convertBuildingSuccessTitle, wx.OK | wx.ICON_INFORMATION, self,
            )
        except Exception as exc:
            logger.exception('Lot/building conversion failed')
            wx.MessageBox(
                str(exc), convertBuildingFailedTitle,
                wx.OK | wx.ICON_ERROR, self,
            )

    def DuplicateLTEXTEntry(self, exemplar, utxt, t, g, i):
        newVal = encode_sc4_text(utxt)
        buffer = struct.pack('III', t, g, i)
        buffer += struct.pack('II', 0, 4 + len(newVal))
        ltextEntry = SC4Entry(buffer, 0, exemplar.entry.fileName)
        buffer = struct.pack('H', len(utxt))
        buffer += struct.pack('H', 4096)
        buffer += newVal
        ltextEntry.content = buffer
        ltextEntry.Maj()
        self.virtual_dat.addEntries([ltextEntry], None, False, False)
        return ltextEntry

    def CreateLTEXTEntry(self, utxt, t, g, i, propid2add, propid2remove=0):
        newVal = encode_sc4_text(utxt)
        buffer = struct.pack('III', t, g, i)
        buffer += struct.pack('II', 0, 4 + len(newVal))
        ltextEntry = SC4Entry(buffer, 0, self.exemplar.entry.fileName)
        buffer = struct.pack('H', len(utxt))
        buffer += struct.pack('H', 4096)
        buffer += newVal
        ltextEntry.content = buffer
        ltextEntry.Maj()
        self.virtual_dat.addEntries([ltextEntry], None, False, False)
        self.exemplar.RemoveProp(propid2remove)
        if propid2add:
            newPropStr = CreateAPropFromString(self.virtual_dat.properties[propid2add],
                                               '0x%08X,0x%08X,0x%08X' % (t, g, i))
            self.exemplar.AddTextProp(newPropStr)
        self.InternalSave(ltextEntry.fileName)
        self.listProperties.DeleteAllItems()
        self.FillTheList()
        if propid2add:
            self.bSave.Enable(True)
        self.descriptor.name = self._safe_exemplar_name()
        self.parent.SetPageText(self.parent.currentPage, self.descriptor.name)
        self.parent.parent.listItems.Refresh()
        return

    def OnAddLangUVNK(self, event):
        idMenu = event.GetId()
        txt = self.exemplar.GetPropObject(32).rawdata
        utxt = decode_sc4_string_prop(txt)

        UVNK = self.exemplar.GetProp(2319542937)
        if UVNK:
            uvnks = [self.virtual_dat.getEntry(UVNK[0], UVNK[1] + i, UVNK[2]) for i in offsetGID]
            for i, uvnk in enumerate(uvnks):
                if uvnk:
                    uvnk.read_file(None, True, True)
                    try:
                        utxt = decode_sc4_text(uvnk.content[4:])
                    except UnicodeDecodeError:
                        utxt = uvnk.content.decode('utf-8', errors='replace')

                    break

        idx = self.AddLangUVNK_IDs.index(idMenu)
        self.CreateLTEXTEntry(utxt, 539399691, 1782082854 + offsetGID[idx], self.exemplar.entry.tgi[2], 0)
        return

    def OnConvertToUVNK(self, event):
        try:
            txt = self.exemplar.GetPropObject(2308635565).rawdata
        except Exception:
            txt = self.exemplar.GetPropObject(32).rawdata

        utxt = decode_sc4_string_prop(txt)

        if self.exemplar.GetProp(1788208387) and self.exemplar.GetProp(1788208387)[0]:
            newProp = CreateAProp(self.virtual_dat.properties[1788208387], (False,))
            self.exemplar.AddTextProp(newProp)
        self.CreateLTEXTEntry(utxt, 539399691, 1782082854, self.exemplar.entry.tgi[2], 2319542937, 2308635565)

    def OnAddLangIDK(self, event):
        idMenu = event.GetId()
        txt = self.exemplar.GetPropObject(32).rawdata
        utxt = decode_sc4_string_prop(txt)

        IDK = self.exemplar.GetProp(3393284789)
        if IDK:
            idks = [self.virtual_dat.getEntry(IDK[0], IDK[1] + i, IDK[2]) for i in offsetGID]
            for i, idk in enumerate(idks):
                if idk:
                    idk.read_file(None, True, True)
                    try:
                        utxt = decode_sc4_text(idk.content[4:])
                    except UnicodeDecodeError:
                        utxt = idk.content.decode('utf-8', errors='replace')

                    break

        idx = self.AddLangIDK_IDs.index(idMenu)
        self.CreateLTEXTEntry(utxt, 539399691, self.exemplar.entry.tgi[1] + offsetGID[idx], self.exemplar.entry.tgi[2],
                              0)
        return

    def OnConvertToIDK(self, event):
        txt = self.exemplar.GetPropObject(2317746857).rawdata
        utxt = decode_sc4_string_prop(txt)

        self.CreateLTEXTEntry(utxt, 539399691, self.exemplar.entry.tgi[1], self.exemplar.entry.tgi[2], 3393284789,
                              2317746857)

    def OnAddItemName(self, event):
        newPropStr = CreateAPropFromString(self.virtual_dat.properties[2308635565],
                                           self.exemplar.GetPropObject(32).rawdata)
        if not self.exemplar.AddTextProp(newPropStr):
            return None
        if self.exemplar.GetProp(1788208387) and self.exemplar.GetProp(1788208387)[0]:
            newProp = CreateAProp(self.virtual_dat.properties[1788208387], (False,))
            self.exemplar.AddTextProp(newProp)
        self.listProperties.DeleteAllItems()
        self.FillTheList()
        self.bSave.Enable(True)
        self.descriptor.name = self._safe_exemplar_name()
        self.parent.SetPageText(self.parent.currentPage, self.descriptor.name)
        self.parent.parent.listItems.Refresh()
        return None

    def OnAddDescription(self, event):
        try:
            txt = self.exemplar.GetPropObject(2308635565).rawdata
        except Exception:
            txt = self.exemplar.GetPropObject(32).rawdata

        newPropStr = CreateAPropFromString(self.virtual_dat.properties[2317746857], txt)
        if not self.exemplar.AddTextProp(newPropStr):
            return None
        self.listProperties.DeleteAllItems()
        self.FillTheList()
        self.bSave.Enable(True)
        self.descriptor.name = self._safe_exemplar_name()
        self.parent.SetPageText(self.parent.currentPage, self.descriptor.name)
        self.parent.parent.listItems.Refresh()
        return None

    def OnAddProperty(self, event):
        k = self.virtual_dat.properties.keys()
        choices = [self.virtual_dat.properties[idx].Name for idx in k]
        choices.sort(key=str.lower)
        dlg = wx.SingleChoiceDialog(self, addPropertyMsg, addPropertyTitle, choices, wx.CHOICEDLG_STYLE)
        if dlg.ShowModal() == wx.ID_OK:
            choose = dlg.GetStringSelection()
            propChoosen = None
            for id, v in self.virtual_dat.properties.items():
                if v.Name == choose:
                    propChoosen = id
                    break

            if propChoosen:
                msg = valuePropertyMsg % choose
                title = addPropertyTitle
                value = ''
                dlgVal = wx.TextEntryDialog(self, msg, title, value)
                if dlgVal.ShowModal() == wx.ID_OK:
                    newValue = dlgVal.GetValue()
                    newPropStr = CreateAPropFromString(self.virtual_dat.properties[propChoosen], newValue)
                    if not self.exemplar.AddTextProp(newPropStr):
                        dlgVal.Destroy()
                        dlg.Destroy()
                        return
                    self.listProperties.DeleteAllItems()
                    self.FillTheList()
                    self.bSave.Enable(True)
                    self.descriptor.name = self._safe_exemplar_name()
                    self.parent.SetPageText(self.parent.currentPage, self.descriptor.name)
                    self.parent.parent.tree.Recategorize(self.descriptor)
                    self.parent.parent.listItems.Refresh()
                dlgVal.Destroy()
        dlg.Destroy()
        return

    def SelectedPropForNonAdvanced(self):
        index = self.listProperties.GetFirstSelected()
        if index == -1:
            return False
        while index != -1:
            i = index - 3
            if i >= 0 and i < len(self.exemplar.props):
                prop = self.exemplar.props[i]
                if prop.id >= 2297284864 and prop.id < 2297286144:
                    if prop.values[0] == 0:
                        return False
                else:
                    return False
            index = self.listProperties.GetNextSelected(index)

        return True

    def OnCopy(self, event):
        self.parent.clipboard = []
        index = self.listProperties.GetFirstSelected()
        while index != -1:
            i = index - 3
            if i >= 0 and i < len(self.exemplar.props):
                self.parent.clipboard.append(self.exemplar.props[i].TextRep())
            index = self.listProperties.GetNextSelected(index)

    def OnPaste(self, event):
        prop2Add = []
        for line in self.parent.clipboard:
            id = int(line[2:2 + 8].lower(), 16)
            if id >= 2297284864 and id < 2297286144:
                prop2Add.append(line)
            else:
                self.exemplar.AddTextProp(line)

        if prop2Add != []:
            currentID = 2297284864
            for id in range(2297284864, 2297286144):
                values = self.exemplar.GetProp(id)
                if values is None:
                    currentID = id
                    break

            for prop in prop2Add:
                line = hex2str(currentID) + prop[10:]
                self.exemplar.AddTextProp(line)
                currentID += 1

            self.exemplar.ReindexLotConfig(True)
        if self.parent.clipboard != []:
            self.listProperties.DeleteAllItems()
            self.FillTheList()
            self.bSave.Enable(True)
            self.descriptor.name = self._safe_exemplar_name()
            self.parent.SetPageText(self.parent.currentPage, self.descriptor.name)
            self.parent.parent.tree.Recategorize(self.descriptor)
            self.parent.parent.listItems.Refresh()
        return

    def OnDelete(self, event):
        index = self.listProperties.GetFirstSelected()
        bRefill = False
        prop2Remove = []
        while index != -1:
            i = index - 3
            if i >= 0 and i < len(self.exemplar.props):
                prop2Remove.append(self.exemplar.props[i].id)
            index = self.listProperties.GetNextSelected(index)

        bNeedReindex = False
        for id in prop2Remove:
            if id >= 2297284864 and id < 2297286144:
                bNeedReindex = True
            self.exemplar.RemoveProp(id)

        if bNeedReindex:
            self.exemplar.ReindexLotConfig()
        if prop2Remove != []:
            self.listProperties.DeleteAllItems()
            self.FillTheList()
            self.bSave.Enable(True)
            self.descriptor.name = self._safe_exemplar_name()
            self.parent.SetPageText(self.parent.currentPage, self.descriptor.name)
            self.parent.parent.tree.Recategorize(self.descriptor)
            self.parent.parent.listItems.Refresh()


class SC4NoteBook(wx.Notebook):

    def __init__(self, parent, mainFrame):
        wx.Notebook.__init__(self, parent, -1, style=wx.BK_DEFAULT | wx.CLIP_CHILDREN | wx.TAB_TRAVERSAL)
        self.parent = mainFrame
        self.currentPage = None
        self.descriptors = []
        self.Bind(wx.EVT_NOTEBOOK_PAGE_CHANGED, self.OnPageChanged)
        self.Bind(wx.EVT_SET_FOCUS, self.OnFocus)
        self.Bind(wx.EVT_MIDDLE_DOWN, self.OnMiddleDown)
        self.Bind(wx.EVT_RIGHT_DOWN, self.OnRightDown)
        self.clipboard = []
        return

    def LoadPics(self, virtualDAT):
        if _env_true('SC4PIM_SKIP_NOTEBOOK_PICS'):
            return
        il = wx.ImageList(47, 37)
        for i, cat in virtualDAT.categories.items():
            icon_path = str(asset_path('icons', cat.imgName))
            img = wx.Image(icon_path)
            if not img.IsOk():
                logger.debug('Missing category icon: %s', icon_path)
                img = wx.Image(1, 1)
            cat.imgIdx = il.Add(img.ConvertToBitmap())

        self.AssignImageList(il)

    def OnPageChanged(self, event):
        newPage = event.GetSelection()
        self.RestorePage(newPage)
        event.Skip()

    def OnFocus(self, event):
        if self.currentPage is None:
            return
        self.ChangeSelection(self.currentPage)
        self.RestorePage(self.currentPage)
        event.Skip()
        return

    def _close_tab_at(self, index):
        if index < 0 or index >= self.GetPageCount():
            return
        page = self.GetPage(index)
        if page is not None and hasattr(page, 'OnCloseTab'):
            page.OnCloseTab(None)

    def OnMiddleDown(self, event):
        tab_idx, _flags = self.HitTest(event.GetPosition())
        if tab_idx != wx.NOT_FOUND:
            self._close_tab_at(tab_idx)
            return
        event.Skip()

    def OnRightDown(self, event):
        tab_idx, _flags = self.HitTest(event.GetPosition())
        if tab_idx == wx.NOT_FOUND:
            event.Skip()
            return
        menu = wx.Menu()
        close_item = menu.Append(wx.ID_ANY, 'Close Tab')
        close_others_item = menu.Append(wx.ID_ANY, 'Close Other Tabs')
        close_all_item = menu.Append(wx.ID_ANY, 'Close All Tabs')
        menu.AppendSeparator()
        save_all_item = menu.Append(wx.ID_ANY, 'Save All')
        close_others_item.Enable(self.GetPageCount() > 1)
        self.Bind(wx.EVT_MENU, lambda _e: self._close_tab_at(tab_idx), close_item)
        self.Bind(wx.EVT_MENU, lambda _e: self._close_other_tabs(tab_idx), close_others_item)
        self.Bind(wx.EVT_MENU, lambda _e: self._close_all_tabs(), close_all_item)
        self.Bind(wx.EVT_MENU, lambda _e: self._save_all_tabs(), save_all_item)
        self.PopupMenu(menu, event.GetPosition())
        menu.Destroy()

    def _close_other_tabs(self, keep_idx):
        for idx in range(self.GetPageCount() - 1, -1, -1):
            if idx != keep_idx:
                self._close_tab_at(idx)

    def _close_all_tabs(self):
        for idx in range(self.GetPageCount() - 1, -1, -1):
            self._close_tab_at(idx)

    def _save_all_tabs(self):
        for idx in range(self.GetPageCount()):
            page = self.GetPage(idx)
            if page is not None and hasattr(page, 'OnSaveTab'):
                page.OnSaveTab(None)

    def RestorePage(self, newPage):
        self.Freeze()
        self.parent.staticFileName.SetLabel(unknownRK)
        self.currentPage = newPage
        if hasattr(self.parent, 'viewer') and hasattr(self.parent.viewer, 's3d_mesh') and self.parent.viewer.s3d_mesh is not None:
            self.parent.viewer.s3d_mesh = None

        if self.parent.viewer.s3d_mesh is not None:
            self.parent.viewer.s3d_mesh.free_3d(self.parent.viewer.s3d_textures_holder)
            self.parent.viewer.s3d_mesh = None
            self.parent.viewer.refresh(False)
        descriptor = self.descriptors[newPage]
        exemplar = descriptor.exemplar
        rkt4 = exemplar.GetProp(662775844)
        if rkt4 is not None:
            choices = []
            for z in range(len(rkt4) // 8):
                choices.append(('Model #%d' % z, z))

            self.parent.SetModelStateChoices(choices, exemplar=exemplar)
        else:
            self.parent.SetModelStateChoices([], exemplar=exemplar)
        try:
            self.GetPage(newPage).RebuildViewer()
            view = self.GetPage(newPage).view
        except Exception:
            view = None

        if view:
            zoom = self.parent.cbZoom.GetClientData(self.parent.cbZoom.GetSelection())
            rot = self.parent.cbRotation.GetClientData(self.parent.cbRotation.GetSelection())
            state, night = self.parent._resolve_state()
            self.parent._apply_night_mode(night)

            if zoom == -1:
                nZoom = 0
            else:
                nZoom = zoom
            view.draw(self.parent.viewer, self.parent.staticFileName, zoom, rot, state)
            self.parent.currentModel = view
        else:
            self.parent.currentModel = None
            self.parent.staticFileName.SetLabel(unknownRK)
        self.Thaw()
        return

    def CloseCurrentTab(self):
        if self.GetCurrentPage() is None:
            return
        self.GetCurrentPage().UndoInCaseModified()
        self.GetCurrentPage().OnClose()
        del self.descriptors[self.currentPage]
        oldPage = self.currentPage
        if self.currentPage >= len(self.descriptors):
            self.currentPage = len(self.descriptors) - 1
            if self.currentPage == -1:
                self.currentPage = None
        self.DeletePage(oldPage)
        if self.currentPage is not None:
            self.ChangeSelection(self.currentPage)
            self.RestorePage(self.currentPage)
        self.Refresh(False)
        return

    def OnCloseTab(self, event):
        if self.GetCurrentPage() is None:
            return
        self.GetCurrentPage().UndoInCaseModified()
        self.GetCurrentPage().OnClose()
        del self.descriptors[self.currentPage]
        oldPage = self.currentPage
        if self.currentPage >= len(self.descriptors):
            self.currentPage = len(self.descriptors) - 1
            if self.currentPage == -1:
                self.currentPage = None
        self.DeletePage(oldPage)
        if self.currentPage is not None:
            self.ChangeSelection(self.currentPage)
            self.RestorePage(self.currentPage)
        self.Refresh(False)
        return

    def ReplaceCurrentPage(self, descriptor, virtualDAT):
        if self.parent.viewer.s3d_mesh is not None:
            self.parent.viewer.s3d_mesh.free_3d(self.parent.viewer.s3d_textures_holder)
            self.parent.viewer.s3d_mesh = None
            self.parent.viewer.refresh(False)
        for i, desc in enumerate(self.descriptors):
            if descriptor.exemplar.entry.tgi == desc.exemplar.entry.tgi:
                self.ChangeSelection(i)
                self.RestorePage(i)
                return

        self.Freeze()
        self.descriptors[self.currentPage] = descriptor
        panel = self.GetCurrentPage()
        self.SetPageText(self.currentPage, descriptor.name)
        panel.Change(descriptor)
        self.Thaw()
        return

    def RefreshOpenDescriptor(self, descriptor, virtualDAT):
        """Replace a stale open tab when *descriptor* is now authoritative.

        Override packages deliberately reuse TGIs. An existing tab therefore
        cannot be identified as current by TGI alone: it may still point at
        the superseded entry object even though VirtualDat has registered the
        new one. This refresh intentionally does not call ``Change`` because
        its undo path would reread and recategorize the superseded source.
        """
        tgi = descriptor.exemplar.entry.tgi
        if virtualDAT.getEntry(*tgi) is not descriptor.exemplar.entry:
            return False
        title = decode_unicode_escape(str(descriptor.name))
        for index, existing in enumerate(self.descriptors):
            if existing.exemplar.entry.tgi != tgi:
                continue
            if existing is descriptor:
                self.SetPageText(index, title)
                return True
            panel = self.GetPage(index)
            self.descriptors[index] = descriptor
            panel.listProperties.DeleteAllItems()
            panel.descriptor = descriptor
            panel.exemplar = descriptor.exemplar
            panel.virtual_dat = virtualDAT
            panel.FillTheList()
            panel.bSave.Enable(False)
            self.SetPageText(index, title)
            return True
        return False

    def AddNewDesc(self, descriptor, virtualDAT, bAdd):
        try:
            img = virtualDAT.categories[descriptor.cats[0]].imgIdx
        except Exception:
            img = virtualDAT.categories[4089082401].imgIdx

        if bAdd and len(self.descriptors):
            panel = self.GetCurrentPage()
            if not panel.exemplar.modified:
                self.ReplaceCurrentPage(descriptor, virtualDAT)
                self.SetPageImage(self.currentPage, img)
                return self.currentPage
        if self.parent.viewer.s3d_mesh is not None:
            self.parent.viewer.s3d_mesh.free_3d(self.parent.viewer.s3d_textures_holder)
            self.parent.viewer.s3d_mesh = None
            self.parent.viewer.refresh(False)
        for i, desc in enumerate(self.descriptors):
            if descriptor.exemplar.entry.tgi == desc.exemplar.entry.tgi:
                self.RefreshOpenDescriptor(descriptor, virtualDAT)
                # Keep the visible title synchronized even when the tab was
                # already refreshed earlier in the override commit path.
                self.SetPageText(i, decode_unicode_escape(str(descriptor.name)))
                self.ChangeSelection(i)
                self.RestorePage(i)
                self.SetPageImage(i, img)
                return self.GetPage(i)

        self.Freeze()
        page = NoteBookPanel(self, descriptor, virtualDAT)
        self.descriptors.append(descriptor)
        self.AddPage(page, decode_unicode_escape(str(descriptor.name)), True, img)
        self.ChangeSelection(self.GetPageCount() - 1)
        self.Thaw()
        return page


class ConfigureDialog(sc.SizedDialog):

    def __init__(self, parent):
        sc.SizedDialog.__init__(self, parent, -1, configurationDialogTitle,
                                style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER)
        UITheme.apply_app_icon(self)
        self.ReadConfig()
        pane = self.GetContentsPane()
        pane.SetSizerType('vertical')
        wx.StaticText(pane, -1, configurationDialogGID % parent.GID)
        self.maxisFolder = parent.maxisFolder
        self.rootFolder = parent.rootFolder
        self.listFolder = []
        rootPane = sc.SizedPanel(pane, -1)
        rootPane.SetSizerType('horizontal')
        rootPane.SetSizerProp('expand', True)
        root_lbl = wx.StaticText(rootPane, -1, configurationDialogPluginsRoot)
        root_lbl.SetSizerProp('valign', 'center')
        self.rootFolderCtrl = wx.TextCtrl(rootPane, -1, self.rootFolder, size=Size(520, -1))
        self.rootFolderCtrl.SetSizerProp('expand', True)
        self.rootFolderCtrl.SetSizerProp('proportion', 1)
        self.rootFolderCtrl.SetSizerProp('valign', 'center')
        self.bBrowseRoot = wx.Button(rootPane, -1, configurationDialogBrowse)
        set_button_icon(self.bBrowseRoot, "folder-open")
        self.bBrowseRoot.SetSizerProp('valign', 'center')
        self.bBrowseRoot.Bind(wx.EVT_BUTTON, self.OnBrowseRoot)
        self.game_folders = _existing_unique_paths([parent.maxisFolder] + getattr(parent, 'gameFolders', []))
        self._checked_paths = set()
        self._visible_folders = []
        self._build_folder_choices()
        self._checked_paths = {
            self._normalise_path(self.listFolder[i]) for i in self.to_check
        }
        self.folderSearch = wx.SearchCtrl(pane, -1)
        self.folderSearch.SetDescriptiveText(configurationDialogSearchHint)
        self.folderSearch.ShowCancelButton(True)
        self.folderSearch.SetSizerProp('expand', True)
        self.folderSearch.Bind(wx.EVT_TEXT, self.OnFilterFolders)
        self.folderSearch.Bind(wx.EVT_SEARCHCTRL_CANCEL_BTN, self.OnClearFolderFilter)
        self.lb1 = wx.CheckListBox(pane, -1, choices=[], style=wx.LB_SINGLE | wx.LB_HSCROLL, size=Size(700, 260))
        self.lb1.SetSizerProp('expand', True)
        self.lb1.SetSizerProp('proportion', 1)
        self.lb1.Bind(wx.EVT_CHECKLISTBOX, self.OnToggleFolder)
        self._apply_folder_filter()
        self.showAtStartup = wx.CheckBox(
            pane, -1, configurationDialogShowAtStartup
        )
        self.showAtStartup.SetValue(self.showFileConfigurationAtStartup)
        self.SetButtonSizer(dialog_button_sizer(self))
        self.Fit()
        self.SetMinSize(self.GetSize())
        self.CentreOnParent()
        self.Bind(wx.EVT_BUTTON, self.OnOK, id=wx.ID_OK)
        self.Bind(wx.EVT_BUTTON, self.OnCancel, id=wx.ID_CANCEL)

    def _build_folder_choices(self):
        self.listFolder = []
        self.to_check = []
        default_folders = []
        for game_folder in self.game_folders:
            default_folders.append((game_folder, False))
            default_folders.append((os.path.join(game_folder, 'Plugins'), True))
            default_folders.append((os.path.join(game_folder, 'plugins'), True))
        default_folders.append((self.rootFolder, True))
        seen_folders = set()
        for folder, recurse_by_default in default_folders:
            if not folder or not os.path.isdir(folder):
                continue
            normalised = self._normalise_path(folder)
            if normalised in seen_folders:
                continue
            seen_folders.add(normalised)
            self.listFolder.append(os.path.normpath(folder))
            if recurse_by_default or normalised in self.pathToScan:
                self.to_check.append(len(self.listFolder) - 1)
        if os.path.isdir(self.rootFolder):
            for root, dirs, files in os.walk(self.rootFolder):
                for folder in dirs:
                    path = os.path.join(self.rootFolder, folder)
                    normalised = self._normalise_path(path)
                    if normalised in seen_folders:
                        continue
                    seen_folders.add(normalised)
                    self.listFolder.append(os.path.normpath(path))
                    if normalised in self.pathToScan:
                        self.to_check.append(len(self.listFolder) - 1)
                break

    def _refresh_folder_list(self):
        previous_checked = set(self._checked_paths)
        self._build_folder_choices()
        self._checked_paths = {
            self._normalise_path(path)
            for i, path in enumerate(self.listFolder)
            if self._normalise_path(path) in previous_checked or i in self.to_check
        }
        self._apply_folder_filter()

    @staticmethod
    def _filter_folder_paths(folders, query):
        needle = (query or '').strip().lower()
        if not needle:
            return list(folders)
        return [path for path in folders if needle in path.lower()]

    def _apply_folder_filter(self):
        query = self.folderSearch.GetValue() if hasattr(self, 'folderSearch') else ''
        self._visible_folders = self._filter_folder_paths(self.listFolder, query)
        self.lb1.Set(self._visible_folders)
        for i, path in enumerate(self._visible_folders):
            if self._normalise_path(path) in self._checked_paths:
                self.lb1.Check(i)
        if self._visible_folders:
            self.lb1.SetSelection(0)

    def OnFilterFolders(self, event):
        self._apply_folder_filter()

    def OnClearFolderFilter(self, event):
        self.folderSearch.SetValue('')
        self._apply_folder_filter()

    def OnToggleFolder(self, event):
        index = event.GetInt()
        if 0 <= index < len(self._visible_folders):
            normalised = self._normalise_path(self._visible_folders[index])
            if self.lb1.IsChecked(index):
                self._checked_paths.add(normalised)
            else:
                self._checked_paths.discard(normalised)

    def OnBrowseRoot(self, event):
        dlg = wx.DirDialog(self, chooseFolderMsg, defaultPath=self.rootFolder, style=wx.DD_DEFAULT_STYLE | wx.DD_DIR_MUST_EXIST)
        if dlg.ShowModal() == wx.ID_OK:
            self.rootFolder = os.path.normpath(dlg.GetPath())
            self.rootFolderCtrl.SetValue(self.rootFolder)
            self._refresh_folder_list()
        dlg.Destroy()

    def OnOK(self, event):
        # Save configuration before closing
        self.OnSave(None)
        self.EndModal(wx.ID_OK)

    def OnCancel(self, event):
        self.EndModal(wx.ID_CANCEL)

    def ReadConfig(self):
        self.pathToScan = [
            self._normalise_path(path) for path, _recurse in config.load_folders()
        ]
        startup = config.load_startup()
        self.showFileConfigurationAtStartup = bool(
            startup['ShowFileConfigurationAtStartup']
        )

    @staticmethod
    def _normalise_path(path):
        return os.path.normcase(os.path.normpath(path))

    def OnSave(self, parent):
        root_folder = self.rootFolderCtrl.GetValue().strip()
        if root_folder:
            new_root = os.path.normpath(root_folder)
            if self._normalise_path(new_root) != self._normalise_path(self.rootFolder):
                self.rootFolder = new_root
                self._refresh_folder_list()
        if parent is not None:
            parent.rootFolder = self.rootFolder
        config.save_user_plugins_root(self.rootFolder)
        folders = []
        maxis_root = self._normalise_path(self.maxisFolder) if self.maxisFolder else ''
        plugins_root = self._normalise_path(self.rootFolder) if self.rootFolder else ''
        for path in self.listFolder:
            if path and self._normalise_path(path) in self._checked_paths:
                normalised = self._normalise_path(path)
                recurse = normalised not in (maxis_root, plugins_root)
                folders.append((path, recurse))
        config.save_folders(folders)
        config.save_startup({
            'ShowFileConfigurationAtStartup': bool(self.showAtStartup.GetValue()),
        })


class MainFrame(wx.Frame):

    def __init__(self):
        self._mw_settings = config.load_main_window()
        size = Size(int(self._mw_settings['Width']), int(self._mw_settings['Height']))
        override = override_label('new_properties.xml') or 'user override' if is_user_override('new_properties.xml') else ''
        wx.Frame.__init__(self, None, title='%s %s%s' % (
            appTitle, get_version(),
            ' [new_properties.xml: %s]' % override if override else '',
        ), size=size)
        UITheme.apply_app_icon(self)
        pos_x = int(self._mw_settings['X'])
        pos_y = int(self._mw_settings['Y'])
        if pos_x >= 0 and pos_y >= 0:
            self.SetPosition((pos_x, pos_y))
        # Initialize GID (Group ID) from Windows registry or generate new one.
        self.GID = _read_user_group_id_from_registry()
        if self.GID is None:
            init = datetime.datetime(2005, 5, 5, 21, 24, 15)
            today = datetime.datetime.today()
            dt = today - init
            dt = dt.days * 24 * 3600 + dt.seconds
            first = random.randrange(1, 15, 2)
            self.GID = first * 268435456 + (dt & 268435455)
        # Clamp to 32-bit unsigned: the GID is a 32-bit DBPF group id, and
        # struct 'L' is platform-width (8 bytes on 64-bit Unix).
        self.GID &= 0xFFFFFFFF

        menuBar = wx.MenuBar()
        menu1 = wx.Menu()
        self.configureMenuItem = menu1.Append(201, configurationDialogTitle + '...')
        self.languageMenu = wx.Menu()
        self._language_menu_codes = {}
        selected_language = str(config.load_settings().get('Language', translation_catalog.DEFAULT_LANGUAGE))
        available_language_codes = translation_catalog.available_languages()
        if selected_language not in available_language_codes:
            selected_language = translation_catalog.DEFAULT_LANGUAGE
        for code in available_language_codes:
            item_id = wx.NewIdRef()
            item = self.languageMenu.AppendRadioItem(item_id, translation_catalog.language_display_name(code))
            self._language_menu_codes[int(item_id)] = code
            item.Check(code == selected_language)
            self.Bind(wx.EVT_MENU, self.OnSelectLanguage, id=int(item_id))
        menu1.AppendSubMenu(self.languageMenu, languageMenuLabel)
        self.appearanceMenu = wx.Menu()
        self._appearance_menu_modes = {}
        selected_appearance = UITheme.appearance_mode()
        for mode, label in (
            ('system', appearanceSystemLabel),
            ('light', appearanceLightLabel),
            ('dark', appearanceDarkLabel),
        ):
            item_id = wx.NewIdRef()
            item = self.appearanceMenu.AppendRadioItem(item_id, label)
            self._appearance_menu_modes[int(item_id)] = mode
            item.Check(mode == selected_appearance)
            self.Bind(wx.EVT_MENU, self.OnSelectAppearance, id=int(item_id))
        menu1.AppendSubMenu(self.appearanceMenu, appearanceMenuLabel)
        self.confirmExitMenuItem = menu1.AppendCheckItem(wx.ID_ANY, menuConfirmExit)
        self.confirmExitMenuItem.Check(config.confirm_exit_enabled())
        self.Bind(wx.EVT_MENU, self.OnToggleConfirmExit, self.confirmExitMenuItem)
        menu1.AppendSeparator()
        menu1.Append(104, menuItem1_1)
        menuBar.Append(menu1, menuItem1)
        # Plugin-wide submenu tools need no open exemplar. Building-specific
        # membership actions remain on the building context menu.
        submenuMenu = wx.Menu()
        self.newSubmenuMenuItem = submenuMenu.Append(wx.ID_ANY, LEXNewSubmenuMenuItem)
        assignmentMenu = wx.Menu()
        self.exemplarBatchMenuItem = assignmentMenu.Append(
            wx.ID_ANY, LEXSubmenuExemplarBatchMenuItem)
        self.patchSubmenuMenuItem = assignmentMenu.Append(
            wx.ID_ANY, LEXSubmenuBatchPatchMenuItem)
        submenuMenu.AppendSubMenu(assignmentMenu, LEXSubmenuAssignMenuItem)
        submenuMenu.AppendSeparator()
        self.submenuTreeMenuItem = submenuMenu.Append(wx.ID_ANY, LEXSubmenuTreeMenuItem)
        menuBar.Append(submenuMenu, LEXSubmenuMenuTitle)
        t21Menu = wx.Menu()
        self.t21NewMenuItem = t21Menu.Append(wx.ID_ANY, LEXT21NewMenuItem)
        self.t21ConflictInspectorMenuItem = t21Menu.Append(wx.ID_ANY, LEXT21TilesMenuItem)
        menuBar.Append(t21Menu, LEXT21MenuTitle)
        helpMenu = wx.Menu()
        self.userGuideMenuItem = helpMenu.Append(wx.ID_HELP, 'User Guide...')
        helpMenu.AppendSeparator()
        self.aboutMenuItem = helpMenu.Append(wx.ID_ABOUT, aboutMenuItem)
        menuBar.Append(helpMenu, helpMenuTitle)
        self.SetMenuBar(menuBar)
        self.Bind(wx.EVT_MENU, self.OnQuit, id=104)
        self.Bind(wx.EVT_MENU, self.OnConfigure, id=201)
        self.Bind(wx.EVT_MENU, self.OnOpenUserGuide, self.userGuideMenuItem)
        self.Bind(wx.EVT_MENU, self.OnAbout, self.aboutMenuItem)
        self.Bind(wx.EVT_MENU, self.OnShowSubmenuTree, self.submenuTreeMenuItem)
        self.Bind(wx.EVT_MENU, self.OnNewSubmenu, self.newSubmenuMenuItem)
        self.Bind(wx.EVT_MENU, self.OnBatchEditSubmenuExemplars, self.exemplarBatchMenuItem)
        self.Bind(wx.EVT_MENU, self.OnPatchIntoSubmenu, self.patchSubmenuMenuItem)
        self.Bind(wx.EVT_MENU, self.OnOpenT21ConflictInspector, self.t21ConflictInspectorMenuItem)
        self.Bind(wx.EVT_MENU, lambda _e: self.new_t21(), self.t21NewMenuItem)
        # Every one of these reads the plugins index, so they stay off until
        # the scan has finished (see _set_core_ready).
        self._set_submenu_tools_enabled(False)
        splitter = wx.SplitterWindow(self, -1, style=wx.CLIP_CHILDREN | wx.SP_LIVE_UPDATE | wx.SP_3D)
        splitterHoriz = wx.SplitterWindow(splitter, -1, style=wx.CLIP_CHILDREN | wx.SP_LIVE_UPDATE | wx.SP_3D)
        self.splitter = splitter
        self.splitterHoriz = splitterHoriz
        rightUpPanel = wx.Panel(splitterHoriz)
        rightDownPanel = wx.Panel(splitterHoriz)
        leftPanel = wx.Panel(splitter)
        self.leftPanel = leftPanel
        self.currentModel = None
        self.listItemsCat = None
        # The tree node whose contents the list currently shows. Used to tell a
        # genuine navigation (clear the filter) from a transient re-selection
        # such as the one drag-and-drop triggers (keep the filter).
        self._current_list_node = None
        self.virtualDAT = VirtualDat(None)
        self.virtualDAT.getEntry(0, 0, 0)
        self.tree = MyTreeCtrl(self.virtualDAT, leftPanel, self,
                               style=wx.TR_HAS_BUTTONS | wx.TR_ROW_LINES | wx.TAB_TRAVERSAL, size=(400,
                                                                                                   400))
        if not _env_true('SC4PIM_SAFE_MODE'):
            self.tree.ExpandAll()
        self._saved_tree_expanded = self._mw_settings.get('TreeExpanded', [])
        self.treeSearch = wx.SearchCtrl(leftPanel, -1, style=wx.TE_PROCESS_ENTER)
        self.treeSearch.SetDescriptiveText(treeSearchHint)
        self.treeSearch.ShowCancelButton(True)
        self.treeSearch.Bind(wx.EVT_TEXT, self.OnTreeSearch)
        self.treeSearch.Bind(wx.EVT_TEXT_ENTER, self.OnTreeSearchNext)
        self.treeSearch.Bind(wx.EVT_SEARCHCTRL_SEARCH_BTN, self.OnTreeSearchNext)
        self.treeSearch.Bind(wx.EVT_SEARCHCTRL_CANCEL_BTN, self.OnTreeSearchCancel)
        self.bTreeExpand = icon_button(leftPanel, "fold-down", treeExpandAllTip)
        self.bTreeExpand.Bind(wx.EVT_BUTTON, lambda evt: self.tree.ExpandAll())
        self.bTreeCollapse = icon_button(leftPanel, "fold-up", treeCollapseAllTip)
        self.bTreeCollapse.Bind(wx.EVT_BUTTON, self.OnTreeCollapseAll)
        self.virtualDAT.tree = self.tree
        dt = treeDnD.DropTarget(self.tree, self.OnDrop, self.OnDropFile)
        self.tree.SetDropTarget(dt)
        self.Bind(wx.EVT_TREE_SEL_CHANGED, self.OnSelChanged, self.tree)
        if _env_true('SC4PIM_SKIP_VIEWER'):
            logger.info('Skipping viewer (SC4PIM_SKIP_VIEWER)')
            self.glCanvas = wx.Panel(leftPanel)
            self.s3dviewer = None
            self.atcviewer = None
            self.viewer = None
        else:
            self.glCanvas = MyCanvasBase(leftPanel)
            self.s3dviewer = S3DViewer(None, self.glCanvas)
            self.atcviewer = ATCViewer(None, self.glCanvas)
            ATCProxy.viewer = self.atcviewer
            ATC.viewer = self.atcviewer
            StandardModel.viewer = self.s3dviewer
            SC4Model.viewer = self.s3dviewer
            SC4ModelMesh.viewer = self.s3dviewer
            SC4Model1MeshPerZoom.viewer = self.s3dviewer
            self.viewer = self.atcviewer
        self.startupPreview = StartupPreviewPanel(leftPanel)
        self.glCanvas.Hide()
        self.cbZoom = wx.ComboBox(leftPanel, -1, viewerZoomBest, style=wx.CB_READONLY)
        choices = [(viewerZoomBest, -1), (viewerZoom1, 0), (viewerZoom2, 1), (viewerZoom3, 2), (viewerZoom4, 3),
                   (viewerZoom5, 4)]
        for ch in choices:
            self.cbZoom.Append(ch[0], ch[1])

        self.cbZoom.SetValue(viewerZoomBest)
        self.Bind(wx.EVT_COMBOBOX, self.EvtComboBoxZoom, self.cbZoom)
        self.cbRotation = wx.ComboBox(leftPanel, -1, viewerRotSouth, style=wx.CB_READONLY)
        choices = [(viewerRotSouth, 0), (viewerRotEast, 1), (viewerRotNorth, 2), (viewerRotWest, 3)]
        for ch in choices:
            self.cbRotation.Append(ch[0], ch[1])

        self.cbRotation.SetValue(viewerRotSouth)
        self.Bind(wx.EVT_COMBOBOX, self.EvtComboBoxRotation, self.cbRotation)
        self.cbStateChoice = wx.ComboBox(leftPanel, -1, viewerModel, style=wx.CB_READONLY)
        self.Bind(wx.EVT_COMBOBOX, self.EvtComboBoxState, self.cbStateChoice)
        self.SetModelStateChoices([])
        self.staticFileName = wx.StaticText(leftPanel, -1, '', style=wx.ST_ELLIPSIZE_MIDDLE)
        self.t21ScopeChoice = wx.Choice(
            rightUpPanel,
            choices=[
                LEXT21ScopeAll,
                LEXT21ScopeBaseGame,
                LEXT21ScopePlugins,
                LEXT21ScopeOverrides,
                LEXT21ScopeConflicts,
            ],
        )
        self.t21ScopeChoice.SetSelection(0)
        self.t21ScopeChoice.Bind(wx.EVT_CHOICE, self.OnT21ScopeChange)
        self.t21ScopeChoice.Hide()
        self.listSearch = wx.SearchCtrl(rightUpPanel, -1, style=wx.TE_PROCESS_ENTER)
        self.listSearch.SetDescriptiveText(listSearchHint)
        self.listSearch.ShowCancelButton(True)
        self.listSearch.Bind(wx.EVT_TEXT, self.OnListSearch)
        self.listSearch.Bind(wx.EVT_SEARCHCTRL_CANCEL_BTN, self.OnListSearchCancel)
        self.listCount = wx.StaticText(rightUpPanel, -1, '')
        self.listItems = VirtualListCtrl(rightUpPanel)
        self.listItems.on_filter_change = self._update_list_count
        self.listItems.InsertColumn(0, itemColumName)
        self.listItems.InsertColumn(1, itemColumFilename)
        self.listItems.SetColumnWidth(0, self._resource_name_col_width())
        self.listItems.Bind(wx.EVT_LIST_BEGIN_DRAG, self.OnBeginDrag)
        self.listItems.Bind(wx.EVT_LIST_COL_END_DRAG, self.OnListColResize)
        self.Bind(wx.EVT_LIST_ITEM_SELECTED, self.OnItemListSelected, self.listItems)
        self.Bind(wx.EVT_LIST_ITEM_ACTIVATED, self.OnItemListSelected, self.listItems)
        self.Bind(wx.EVT_LIST_ITEM_FOCUSED, self.OnItemListSelected, self.listItems)
        self.nb = SC4NoteBook(rightDownPanel, self)
        boxLeft = wx.BoxSizer(wx.VERTICAL)
        treeBar = wx.BoxSizer(wx.HORIZONTAL)
        treeBar.Add(self.treeSearch, 1, wx.ALIGN_CENTRE_VERTICAL | wx.RIGHT, 4)
        treeBar.Add(self.bTreeExpand, 0, wx.ALIGN_CENTRE_VERTICAL | wx.RIGHT, 2)
        treeBar.Add(self.bTreeCollapse, 0, wx.ALIGN_CENTRE_VERTICAL, 0)
        boxLeft.Add(treeBar, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.TOP, 5)
        boxLeft.Add(self.tree, 1, wx.ALL | wx.EXPAND, 5)
        boxLeft.Add(self.startupPreview, 0, wx.ALL | wx.CENTRE, 5)
        boxLeft.Add(self.glCanvas, 0, wx.ALL | wx.CENTRE, 5)
        hsizer = wx.BoxSizer(wx.HORIZONTAL)
        hsizer.Add(self.cbZoom, 1, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 4)
        hsizer.Add(self.cbRotation, 1, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 4)
        hsizer.Add(self.cbStateChoice, 1, wx.ALIGN_CENTER_VERTICAL)
        boxLeft.Add(hsizer, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 5)
        boxLeft.Add(self.staticFileName, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 5)
        leftPanel.SetSizer(boxLeft)
        boxRight = wx.BoxSizer(wx.VERTICAL)
        listBar = wx.BoxSizer(wx.HORIZONTAL)
        listBar.Add(self.t21ScopeChoice, 0, wx.ALIGN_CENTRE_VERTICAL | wx.RIGHT, 6)
        listBar.Add(self.listSearch, 1, wx.ALIGN_CENTRE_VERTICAL | wx.RIGHT, 6)
        listBar.Add(self.listCount, 0, wx.ALIGN_CENTRE_VERTICAL)
        boxRight.Add(listBar, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.TOP, 5)
        boxRight.Add(self.listItems, 1, wx.ALL | wx.GROW, 5)
        rightUpPanel.SetSizer(boxRight)
        boxRight = wx.BoxSizer(wx.VERTICAL)
        boxRight.Add(self.nb, 1, wx.ALL | wx.EXPAND, 5)
        rightDownPanel.SetSizer(boxRight)
        splitterHoriz.SplitHorizontally(rightUpPanel, rightDownPanel, int(self._mw_settings['ListSash']))
        splitterHoriz.SetMinimumPaneSize(200)
        splitter.SplitVertically(leftPanel, splitterHoriz, int(self._mw_settings['TreeSash']))
        splitter.SetMinimumPaneSize(300)
        self.startupPanel = StartupPanel(self, loadingDialogMsg)
        root_sizer = wx.BoxSizer(wx.VERTICAL)
        root_sizer.Add(self.startupPanel, 0, wx.EXPAND)
        root_sizer.Add(splitter, 1, wx.EXPAND)
        self.SetSizer(root_sizer)
        splitter.Enable(False)
        if self._mw_settings.get('Maximized'):
            self.Maximize(True)
        if not _env_true('SC4PIM_SAFE_MODE'):
            self.nb.LoadPics(self.virtualDAT)
        self.Bind(wx.EVT_CLOSE, self.OnCloseWindow)
        self._bind_global_shortcuts()
        self.bLoaded = True
        self._startup_started = False
        self._startup_waiting_for_configuration = False
        self._startup_steps = None
        self._startup_timer = None
        return

    def _bind_global_shortcuts(self):
        self._shortcut_focus_list_search_id = wx.NewIdRef()
        self._shortcut_focus_tree_search_id = wx.NewIdRef()
        self._shortcut_save_tab_id = wx.NewIdRef()
        self._shortcut_close_tab_id = wx.NewIdRef()
        self._shortcut_quit_id = wx.NewIdRef()
        self.Bind(wx.EVT_MENU, self.OnShortcutFocusListSearch, id=self._shortcut_focus_list_search_id)
        self.Bind(wx.EVT_MENU, self.OnShortcutFocusTreeSearch, id=self._shortcut_focus_tree_search_id)
        self.Bind(wx.EVT_MENU, self.OnShortcutSaveTab, id=self._shortcut_save_tab_id)
        self.Bind(wx.EVT_MENU, self.OnShortcutCloseTab, id=self._shortcut_close_tab_id)
        self.Bind(wx.EVT_MENU, self.OnQuit, id=self._shortcut_quit_id)
        self.SetAcceleratorTable(wx.AcceleratorTable([
            (wx.ACCEL_CTRL, ord('F'), int(self._shortcut_focus_list_search_id)),
            (wx.ACCEL_CTRL | wx.ACCEL_SHIFT, ord('F'), int(self._shortcut_focus_tree_search_id)),
            (wx.ACCEL_CTRL, ord('S'), int(self._shortcut_save_tab_id)),
            (wx.ACCEL_CTRL, ord('W'), int(self._shortcut_close_tab_id)),
            (wx.ACCEL_CTRL, ord('Q'), int(self._shortcut_quit_id)),
        ]))

    def OnShortcutFocusListSearch(self, event):
        if hasattr(self, 'listSearch') and self.listSearch.IsShownOnScreen():
            self.listSearch.SetFocus()
            self.listSearch.SelectAll()

    def OnShortcutFocusTreeSearch(self, event):
        if hasattr(self, 'treeSearch') and self.treeSearch.IsShownOnScreen():
            self.treeSearch.SetFocus()
            self.treeSearch.SelectAll()

    def OnShortcutSaveTab(self, event):
        page = self.nb.GetCurrentPage() if hasattr(self, 'nb') else None
        if page is not None and hasattr(page, 'OnSaveTab'):
            page.OnSaveTab(None)

    def OnShortcutCloseTab(self, event):
        page = self.nb.GetCurrentPage() if hasattr(self, 'nb') else None
        if page is not None and hasattr(page, 'OnCloseTab'):
            page.OnCloseTab(None)

    def StartStartup(self):
        """Begin configuration and data loading after the frame is visible."""
        if self._startup_started:
            return
        self._startup_started = True
        self.startupPanel.StartPulse()
        self.startupPanel.SetStatus(startupPreparingWorkspace, '')
        if not self.PreLoadDatas():
            self._startup_waiting_for_configuration = True
            self.startupPanel.StopPulse()
            self.startupPanel.SetStatus(startupPaused, startupOpenConfiguration)
            return
        if _env_true('SC4PIM_SKIP_LOAD'):
            self._set_core_ready()
            self._finish_startup()
            return
        self.LoadDatas()

    def OnToggleConfirmExit(self, event):
        config.save_confirm_exit(self.confirmExitMenuItem.IsChecked())

    def _has_unsaved_tabs(self):
        for index in range(self.nb.GetPageCount()):
            page = self.nb.GetPage(index)
            if getattr(getattr(page, 'exemplar', None), 'modified', False):
                return True
        return False

    def OnCloseWindow(self, event):
        if config.confirm_exit_enabled():
            msg = quitMsg
        elif self._has_unsaved_tabs():
            # Unsaved work still warns even with the routine prompt turned off.
            msg = quitUnsavedMsg
        else:
            msg = None
        if msg is not None:
            dlg = wx.MessageDialog(self, msg, appTitle, wx.YES_NO | wx.YES_DEFAULT | wx.ICON_INFORMATION)
            res = dlg.ShowModal()
            dlg.Destroy()
            if res == wx.ID_NO:
                event.Veto()
                return
        self._save_main_window_state()
        self.Destroy()
        sys.exit(0)

    def _save_main_window_state(self):
        """Persist window geometry, sash positions and column widths."""
        try:
            settings = dict(self._mw_settings)
            settings['Maximized'] = bool(self.IsMaximized())
            if not self.IsMaximized():
                width, height = self.GetSize()
                pos_x, pos_y = self.GetPosition()
                settings.update(Width=int(width), Height=int(height),
                                X=int(pos_x), Y=int(pos_y))
            settings['TreeSash'] = int(self.splitter.GetSashPosition())
            settings['TreeExpanded'] = self.tree.GetExpandedKeys()
            settings['ListSash'] = int(self.splitterHoriz.GetSashPosition())
            if self.listItems.GetColumnCount() >= 3:
                settings['ColName'] = int(self.listItems.GetColumnWidth(0))
                settings['ColTGI'] = int(self.listItems.GetColumnWidth(1))
                settings['ColFile'] = int(self.listItems.GetColumnWidth(2))
            page = self.nb.GetCurrentPage() if hasattr(self, 'nb') else None
            prop_list = getattr(page, 'listProperties', None)
            if prop_list is not None and prop_list.GetColumnCount() >= 4:
                settings['PropColName'] = int(prop_list.GetColumnWidth(0))
                settings['PropColNameValue'] = int(prop_list.GetColumnWidth(1))
                settings['PropColType'] = int(prop_list.GetColumnWidth(2))
                settings['PropColRep'] = int(prop_list.GetColumnWidth(3))
            config.save_main_window(settings)
        except Exception:
            logger.exception('Failed to save main window state')

    def OnOpenUserGuide(self, event):
        wx.LaunchDefaultBrowser('https://caspervg.github.io/SC4PIM-X/')

    def OnAbout(self, event):
        import wx.adv

        info = wx.adv.AboutDialogInfo()
        info.SetName(appTitle)
        info.SetVersion(get_version())
        info.SetDescription(aboutDescription)
        info.SetWebSite('https://caspervg.github.io/SC4PIM-X/', 'User Guide')
        bundle = UITheme.app_icon_bundle()
        if bundle is not None:
            info.SetIcon(bundle.GetIcon(wx.Size(64, 64)))
        wx.adv.AboutBox(info, self)

    def OnConfigure(self, event):
        global _preload_config_result
        dlg = ConfigureDialog(self)
        if dlg.ShowModal() == wx.ID_OK:
            dlg.OnSave(self)
            if self._startup_waiting_for_configuration:
                self._startup_waiting_for_configuration = False
                _preload_config_result = True
                self.startupPanel.StartPulse()
                self.LoadDatas()
        dlg.Destroy()

    def OnSelectLanguage(self, event):
        code = self._language_menu_codes.get(event.GetId())
        if code is None:
            return
        current = str(config.load_settings().get('Language', translation_catalog.DEFAULT_LANGUAGE))
        if code == current:
            return
        config.save_language(code)
        dlg = wx.MessageDialog(self, languageRestartMessage, languageMenuLabel.replace('&', ''),
                               wx.OK | wx.ICON_INFORMATION)
        dlg.ShowModal()
        dlg.Destroy()

    def OnSelectAppearance(self, event):
        mode = self._appearance_menu_modes.get(event.GetId())
        if mode is None:
            return
        current = UITheme.appearance_mode()
        if mode == current:
            return
        config.save_appearance(mode)
        dlg = wx.MessageDialog(self, appearanceRestartMessage, appearanceMenuLabel.replace('&', ''),
                               wx.OK | wx.ICON_INFORMATION)
        dlg.ShowModal()
        dlg.Destroy()

    def OnQuit(self, event):
        self.OnCloseWindow(event)

    def OnDrop(self, data, item):
        if data < 0 or data >= len(self.listItems.list_datas):
            return
        what = self.listItems.list_datas[data]
        category = self.tree.GetItemData(item)
        bbox = (8, 1, 8)
        try:
            bbox = _model_occupant_bbox(what.sc4Model) or bbox
        except Exception:
            logger.exception('Failed to read dropped model bounds for %s', getattr(what, 'name', what))

        self.CreateAnExamplar(what.name, (1523640343, what.sc4Model.GID, what.sc4Model.IID), bbox, category)

    def CreateAnExamplar(self, whatName, whatRTK, bbox, category, fd=None):
        fileNameBase = whatName
        dlg = wx.TextEntryDialog(self, descCreationDialogMsg, descCreationDialogTitle, whatName)
        if dlg.ShowModal() == wx.ID_OK:
            fileNameBase = dlg.GetValue()
            dlg.Destroy()
        else:
            dlg.Destroy()
            return
        init = datetime.datetime(2005, 5, 5, 21, 24, 15)
        today = datetime.datetime.today()
        dt = today - init
        dt = dt.days * 24 * 3600 + dt.seconds
        first = random.randrange(1, 15, 2)
        IID = first * 268435456 + (dt & 268435455)
        buffer = struct.pack('III', 1697917002, self.GID, IID)
        buffer += struct.pack('II', 0, 0)
        if IsAChild(category, 3431971885):
            descFileName = '%s-0x%08x-0x%08x-0x%08x._LooseDesc' % (fileNameBase, 1697917002, self.GID, IID)
        else:
            descFileName = '%s-0x%08x-0x%08x-0x%08x.SC4Desc' % (fileNameBase, 1697917002, self.GID, IID)
        entry = SC4Entry(buffer, 0, os.path.join(self.rootFolder, descFileName))
        props = []
        Height = height = round(bbox[1], 4)
        Width = width = round(clamp_to_tile(bbox[0]), 4)
        Depth = depth = round(clamp_to_tile(bbox[2]), 4)
        LotSizeX = 1
        LotSizeY = 1
        if fd is None:
            fillingDegree = 0.5
        else:
            fillingDegree = fd[0]
        Volume = volume = Height * Width * Depth * fillingDegree
        exemplarName = str(fileNameBase)
        props.append(CreateAPropFromString(self.virtualDAT.properties[32], str(fileNameBase)))
        initcat = category
        cat = category
        variablesName = []
        variables = []
        while 1:
            for variable, what in cat.code:
                if variable not in variablesName:
                    variablesName.append(variable)
                    variables.append((variable, '(' + what + ')'))

            if cat.parent is not None:
                cat = cat.parent
            else:
                break

        del variablesName
        propCreated = []
        while 1:
            for prop2CreatID in category.evalProperties.keys():
                if prop2CreatID in propCreated:
                    pass
                else:
                    propCreated.append(prop2CreatID)
                    codetxt = category.evalProperties[prop2CreatID]
                    try:
                        while 1:
                            codetxt2 = codetxt
                            for variable, what in variables:
                                codetxt = codetxt.replace(variable, what)

                            if codetxt == codetxt2:
                                break

                        values = eval(codetxt)
                    except Exception:
                        logger.exception('Error evaluating category formula: %s\n  variables: %s',
                                         codetxt, variables)
                        raise

                    prop2CreatValue = []
                    if not isinstance(values, tuple):
                        values = (
                            values,)
                    for v in values:
                        if self.virtualDAT.properties[prop2CreatID].Type == 'Float32':
                            prop2CreatValue.append(str(v))
                        elif self.virtualDAT.properties[prop2CreatID].Type == 'Sint64':
                            prop2CreatValue.append(hex2str(v, 64))
                        elif self.virtualDAT.properties[prop2CreatID].Type[-2:] == '32':
                            prop2CreatValue.append(hex2str(v, 32))
                        else:
                            prop2CreatValue.append(hex2str(v, 8))

                    props.append(
                        CreateAPropFromString(self.virtualDAT.properties[prop2CreatID], ','.join(prop2CreatValue)))

            for prop2CreatID in category.programProperties.keys():
                if prop2CreatID in propCreated:
                    pass
                else:
                    propCreated.append(prop2CreatID)
                    prop2CreatValue = category.programProperties[prop2CreatID]
                    props.append(CreateAPropFromString(self.virtualDAT.properties[prop2CreatID],
                                                       str(prop2CreatValue.replace('IID', '0x%08X' % IID).replace('GID',
                                                                                                                  '0x%08X' % self.GID).replace(
                                                           'exemplarName', exemplarName))))

            for prop2CreatID in category.setProperties.keys():
                if prop2CreatID in propCreated:
                    pass
                else:
                    propCreated.append(prop2CreatID)
                    prop2CreatValue = category.setProperties[prop2CreatID]
                    props.append(CreateAPropFromString(self.virtualDAT.properties[prop2CreatID], str(prop2CreatValue)))

            for prop2CreatID in category.factorProperties.keys():
                if prop2CreatID in propCreated:
                    pass
                else:
                    propCreated.append(prop2CreatID)
                    factors = category.factorProperties[prop2CreatID]
                    prop2CreatValue = []
                    for factor in factors:
                        v = factor * volume
                        v = Clamp(self.virtualDAT.properties[prop2CreatID], v)
                        if self.virtualDAT.properties[prop2CreatID].Type == 'Float32':
                            prop2CreatValue.append(str(v))
                        elif self.virtualDAT.properties[prop2CreatID].Type == 'Sint64':
                            prop2CreatValue.append(hex2str(v, 64))
                        elif self.virtualDAT.properties[prop2CreatID].Type[:-2] == 32:
                            prop2CreatValue.append(hex2str(v, 32))
                        else:
                            prop2CreatValue.append(hex2str(v, 8))

                    props.append(
                        CreateAPropFromString(self.virtualDAT.properties[prop2CreatID], ','.join(prop2CreatValue)))

            for prop2CreatID in category.pairedFactorProperties.keys():
                if prop2CreatID in propCreated:
                    pass
                else:
                    propCreated.append(prop2CreatID)
                    factors = category.pairedFactorProperties[prop2CreatID]
                    prop2CreatValue = []
                    for factor in factors:
                        v = factor[1] * volume
                        v = Clamp(self.virtualDAT.properties[prop2CreatID], v)
                        if self.virtualDAT.properties[prop2CreatID].Type == 'Float32':
                            prop2CreatValue.append(factor[0])
                            prop2CreatValue.append(str(v))
                        elif self.virtualDAT.properties[prop2CreatID].Type == 'Sint64':
                            prop2CreatValue.append(factor[0])
                            prop2CreatValue.append(hex2str(v, 64))
                        elif self.virtualDAT.properties[prop2CreatID].Type[:-2] == 32:
                            prop2CreatValue.append(factor[0])
                            prop2CreatValue.append(hex2str(v, 32))
                        else:
                            prop2CreatValue.append(factor[0])
                            prop2CreatValue.append(hex2str(v, 8))

                    props.append(
                        CreateAPropFromString(self.virtualDAT.properties[prop2CreatID], ','.join(prop2CreatValue)))

            if category.parent is not None:
                category = category.parent
            else:
                break

        if 662775824 not in propCreated:
            props.append(CreateAProp(self.virtualDAT.properties[662775824], (Width, Height, Depth)))
        try:
            whatRTK = tuple(whatRTK)
        except Exception:
            logger.error('Failed to convert whatRTK: %r', whatRTK)
            raise

        if whatRTK in self.virtualDAT.standardModelsDict:
            if 662775841 not in propCreated:
                props.append(CreateAProp(self.virtualDAT.properties[662775841], whatRTK))
        elif 662775840 not in propCreated:
            props.append(CreateAProp(self.virtualDAT.properties[662775840], whatRTK))
        props.sort(key=functools.cmp_to_key(lambda x, y: basic_cmp(x[2:2 + 8], y[2:2 + 8])))
        props = [p for p in props if str(p[2:2 + 8].upper()) not in initcat.removeProperties.values()]
        buffer = 'EQZT1###\r\n' + 'ParentCohort=Key:{0x00000000,0x00000000,0x00000000}\r\n' + 'PropCount=0x%08x\r\n' % len(
            props)
        buffer += '\r\n'.join(props)
        entry.content = entry.rawContent = buffer
        exemplar = SC4Exemplar(entry, self.virtualDAT)
        exemplar.entry = entry
        entry.exemplar = exemplar
        data = descriptor = BuildingDesc(entry)
        self.FillPropList(data, False)
        entries = [entry]
        if exemplar.GetProp(2319542937) is not None:
            tgi = exemplar.GetProp(2319542937)
            if tgi != [0, 0, 0]:
                txt = u'Name of the building' + exemplarName
                encoded_txt = encode_sc4_text(txt)
                buffer = struct.pack('III', tgi[0], tgi[1], tgi[2])
                buffer += struct.pack('II', 0, 4 + len(encoded_txt))
                entry2 = SC4Entry(buffer, 0, os.path.join(self.rootFolder, descFileName))
                buffer = struct.pack('H', len(txt))
                buffer += struct.pack('H', 4096)
                buffer += encoded_txt
                entry2.content = entry2.rawContent = buffer
                entries.append(entry2)
        if exemplar.GetProp(3393284789) is not None:
            tgi = exemplar.GetProp(3393284789)
            if tgi != [0, 0, 0]:
                txt = u'Description of the building' + v
                encoded_txt = encode_sc4_text(txt)
                buffer = struct.pack('III', tgi[0], tgi[1], tgi[2])
                buffer += struct.pack('II', 0, 4 + len(encoded_txt))
                entry2 = SC4Entry(buffer, 0, os.path.join(self.rootFolder, descFileName))
                buffer = struct.pack('H', len(txt))
                buffer += struct.pack('H', 4096)
                buffer += encoded_txt
                entry2.content = entry2.rawContent = buffer
                entries.append(entry2)
        entry.exemplar.Maj()
        WriteADat(entry.fileName, entries, None, True)
        self.virtualDAT.addEntries(entries, None, False, False)
        Categorize(self.virtualDAT.rootCategory, descriptor)
        desc = descriptor
        return descriptor

    def OnDropFile(self, filenames, item):
        return None

    def OnBeginDrag(self, event):
        idx = event.GetIndex()
        # idx is a row in the (possibly filtered) displayed list; OnDrop
        # resolves it the same way.
        if not isinstance(self.listItemsCat, list) or idx < 0 or idx >= len(self.listItems.list_datas):
            return
        what = self.listItems.list_datas[idx]
        bOk = False
        if what.__class__ == StandardModel:
            bOk = True
        if bOk:
            # Must run inside the mouse event that started the drag: wxOSX hands
            # the current NSEvent to the drag session, so a deferred (CallAfter)
            # call finds no mouse event and the drag silently never starts.
            dd = treeDnD.DropData()
            dd.setObject(idx)
            comp = wx.DataObjectComposite()
            comp.Add(dd)
            dropSource = wx.DropSource(self)
            dropSource.SetData(comp)
            dropSource.DoDragDrop(wx.Drag_AllowMove)

    def PreLoadDatas(self):
        global _preload_config_result
        if _preload_config_result is not None:
            return _preload_config_result
        logger.debug('Preloading startup configuration')
        self.pathToScan = []
        registry_folder = _read_sc4_install_folder_from_registry()
        self.gameFolders = _existing_unique_paths([registry_folder] + _common_sc4_install_folders())
        self.maxisFolder = self.gameFolders[0] if self.gameFolders else ''
        self.maxisPluginsFolder = os.path.join(self.maxisFolder, 'Plugins') if self.maxisFolder else ''
        self.mydocs = wx.StandardPaths.Get().GetDocumentsDir()
        default_root = os.path.join(self.mydocs, 'SimCity 4', 'Plugins')
        try:
            self.rootFolder = os.path.normpath(config.load_user_plugins_root(default_root))
        except Exception:
            logger.exception('Could not read local configuration')
            self.rootFolder = os.path.normpath(default_root)
        try:
            configured_folders = config.load_folders()
        except Exception:
            logger.exception('Could not read startup configuration')
            configured_folders = []
        show_file_configuration = config.should_show_file_configuration()
        if configured_folders and self.rootFolder and not show_file_configuration:
            self.pathToScan = configured_folders
            _preload_config_result = True
            logger.debug('Using saved startup configuration')
            _exit_after('preload:ok')
            return _preload_config_result

        # Configuration is an onboarding/recovery step, not a mandatory stop
        # on every launch. The regular Configuration command remains available
        # after startup for intentional changes.
        logger.debug('Showing configuration dialog')
        dlg = ConfigureDialog(parent=self)
        if dlg.ShowModal() == wx.ID_OK:
            dlg.OnSave(self)
            dlg.Destroy()
            _preload_config_result = True
            logger.debug('Startup configuration accepted')
            _exit_after('preload:ok')
            return _preload_config_result
        dlg.Destroy()
        _preload_config_result = False
        logger.debug('Startup configuration cancelled')
        _exit_after('preload:cancel')
        return _preload_config_result

    def LoadDatas(self):
        """Kick off data loading on a background thread and return immediately.

        DBPF files are parsed in parallel by a worker thread pool; the merge,
        finalize and tree-population steps are marshalled back onto the GUI
        thread. The progress dialog stays animated throughout.
        """
        logger.debug('Loading application data')
        self.configureMenuItem.Enable(False)
        safe_mode = _env_true('SC4PIM_SAFE_MODE')
        if safe_mode:
            logger.debug('Safe mode enabled')
        if _env_true('SC4PIM_SKIP_DAT_SCAN'):
            self.pathToScan = []
        try:
            self.pathToScan = config.load_folders()
        except Exception:
            logger.exception('Could not load plugin scan folders from config.toml')
            self.pathToScan = []
        logger.debug('Configured plugin scan folders: %d', len(self.pathToScan))

        # Build the ordered job list on the GUI thread (registry access etc.).
        # Each job is ('file', name, bStandard) or ('folder', name, recurse).
        jobs = [('file', str(asset_path('dbpf', 'cohorts.dat')), True)]
        for path, recurse in self.pathToScan:
            if path == self.maxisFolder:
                logger.debug('Queuing Maxis install data from %s', self.maxisFolder)
                for name in ('simcity_1.dat', 'simcity_2.dat', 'simcity_3.dat',
                             'simcity_4.dat', 'simcity_5.dat', 'ep1.dat'):
                    jobs.append(('file', os.path.join(self.maxisFolder, name), False))
                jobs.append(('file', os.path.join(self.maxisFolder, 'sound.dat'), False))
                jobs.append(('file', os.path.join(self.maxisFolder,
                                                  self._maxis_locale_file()), False))
            else:
                normalised = os.path.normcase(os.path.normpath(path))
                plugins_root = os.path.normcase(os.path.normpath(self.rootFolder))
                if normalised == plugins_root:
                    recurse = False
                jobs.append(('folder', path, recurse))

        logger.debug('Starting data load in main window')
        dlg = self.startupPanel
        dlg.SetStatus(loadingDialogMsg, '')
        start = time.time()
        logger.debug('Starting background loader thread')
        loader = threading.Thread(target=self._load_worker,
                                  args=(dlg, jobs, start, safe_mode),
                                  name='sc4-loader-main', daemon=True)
        loader.start()

    def _maxis_locale_file(self):
        """Return the relative path of the Maxis locale DAT for the OS language."""
        try:
            if HAS_WIN32:
                maxisKey = win32api.RegOpenKeyEx(win32con.HKEY_LOCAL_MACHINE,
                                                 'SOFTWARE\\Maxis\\SimCity 4\\1.0')
                language = win32api.RegQueryValueEx(maxisKey, 'Language')[0]
            else:
                language = 1  # Default to English
        except Exception:
            language = 1  # Default to English if registry read fails
        paths = {1: 'English', 2: 'French', 3: 'German', 4: 'Italian', 5: 'Spanish',
                 6: 'Swedish', 7: 'Finnish', 8: 'Dutch', 9: 'Danish', 10: 'Portgese',
                 11: 'Czech', 12: 'Hebrew', 13: 'Greek', 14: 'Japanese', 15: 'Korean',
                 16: 'Russian', 17: 'SChinese', 18: 'TChinese', 19: 'UKEnglsh',
                 20: 'Polish', 21: 'Thai', 22: 'Norwgian'}
        return os.path.join(paths.get(language, 'English'), 'simcitylocale.dat')

    def _load_worker(self, dlg, jobs, start, safe_mode):
        """Background thread: expand folders, parse DBPF files, merge entries."""
        try:
            file_list = []  # ordered (fileName, bStandard)
            for job in jobs:
                if job[0] == 'file':
                    _, fileName, bStandard = job
                    if os.path.exists(fileName):
                        file_list.append((fileName, bStandard))
                    else:
                        logger.debug('Skipping missing file %s', fileName)
                else:
                    _, folderName, recurse = job
                    dlg.SetStatus(startupScanningFolder % folderName,
                                  startupBuildingFileList)
                    try:
                        for f in self.virtualDAT.gather_container_files(folderName, recurse):
                            file_list.append((f, False))
                    except Exception:
                        logger.warning('Could not scan folder %s', folderName, exc_info=True)

            def _progress(done, total, fileName):
                if done % 15 == 0 or done == total:
                    dlg.SetStatus(startupLoadingPlugins % (done, total),
                                  os.path.basename(fileName),
                                  progress=(done, total))

            self.virtualDAT.load_files_parallel(file_list, progress_cb=_progress)
        except Exception:
            logger.exception('Background loader thread failed')
        finally:
            # Hand finalization back to the GUI thread regardless of outcome.
            wx.CallAfter(self._load_finalize, dlg, start, safe_mode)

    def _load_finalize(self, dlg, start, safe_mode):
        """Start incremental GUI-thread finalization."""
        self._startup_steps = self._load_finalize_steps(dlg, start, safe_mode)
        self._advance_startup()

    def _advance_startup(self):
        """Run startup batches for one time slice, then yield back to wx."""
        if not self:
            return
        deadline = time.perf_counter() + _STARTUP_TIMESLICE_SECONDS
        while True:
            try:
                next(self._startup_steps)
            except StopIteration:
                self._startup_steps = None
                self._startup_timer = None
                if not getattr(self, '_background_preview_active', False):
                    self._finish_startup()
                return
            except Exception:
                logger.exception('Data finalization failed')
                self._startup_steps = None
                self._startup_timer = None
                self.startupPanel.StopPulse()
                self.startupPanel.SetStatus(startupFailed, startupLogDetails)
                self.configureMenuItem.Enable(True)
                return
            if time.perf_counter() >= deadline:
                break

        # Pump pending OS paint/timer/input events periodically before re-queuing
        # so Windows does not starve WM_PAINT / WM_TIMER behind wx.CallAfter,
        # without paying Yield() + EVT_IDLE overhead on every 10 ms slice.
        app = wx.GetApp()
        if app is not None:
            now = time.perf_counter()
            if now - getattr(self, '_last_ui_yield', 0.0) >= 0.08:
                self._last_ui_yield = now
                app.Yield(True)
        if not self:
            return
        self._startup_timer = None
        wx.CallAfter(self._advance_startup)

    def _load_finalize_steps(self, dlg, start, safe_mode):
        """Yield after bounded finalization and optional-preview work batches."""
        dlg.SetStatus(startupFinalizing, '')
        logger.debug('Finalizing loaded data')
        if not _env_true('SC4PIM_SKIP_FINALIZE'):
            yield from self.virtualDAT.FinalizeIncremental(dlg)
        else:
            logger.debug('Skipping data finalization')

        logger.debug('Loading texture image lists')
        if not safe_mode and not _env_true('SC4PIM_SKIP_TEXTURE_IMAGES'):
            self.texLoader = ImageListLoaderTexture(self.virtualDAT)
            self.texLoader.Start()
        else:
            logger.debug('Skipping texture image loading')

        from .SC4PathPicker import SC4PathImageBuilder, populate_sc4path_cache
        sc4path_entries = getattr(self.virtualDAT, 'sc4path_entries', None) or []
        missing_path_items = getattr(self.virtualDAT, 'missing_sc4path_pictures', None) or []
        if sc4path_entries:
            # Parsing thousands of SC4Path entries can dominate warm startup
            # even when every thumbnail PNG is already cached. Keep startup to
            # catalog + missing-thumbnail work; the picker fills metadata on
            # demand and reuses this table for the session.
            self.virtualDAT.sc4path_metadata = {}
            logger.debug('Deferred SC4Path metadata for %d entries (%d need thumbs)',
                         len(sc4path_entries), len(missing_path_items))

        logger.debug('Loading prop image list')
        if not safe_mode and not _env_true('SC4PIM_SKIP_PROP_IMAGES'):
            self.propLoader = ImageListLoaderProps(self.virtualDAT)
            self.propLoader.Start()
        else:
            logger.debug('Skipping prop image loading')

        self.tree.RefreshCounts()
        self.tree.ApplyExpandedKeys(self._saved_tree_expanded)
        self.tree.EnsureVisible(self.tree.standard_models_item)
        if not _env_true('SC4PIM_SKIP_TREE_SELECT'):
            self.tree.SelectItem(self.tree.standard_models_item)
        else:
            logger.debug('Skipping initial tree selection')
        self.tree.EnsureVisible(self.tree.root)
        InfoEx()
        if not safe_mode and not _env_true('SC4PIM_SKIP_REFRESH_TIMER'):
            self.t2 = wx.CallLater(500, self.RefreshEvent)

        skip_previews = safe_mode or _env_true('SC4PIM_SKIP_MISSING_PICS')
        missing_models = self.virtualDAT.missing_pictures or []
        missing_atcs = getattr(self.virtualDAT, 'missing_atc_pictures', None) or []
        has_background_work = bool(
            not skip_previews and (missing_models or missing_atcs or missing_path_items)
        )
        logger.debug('Core workspace ready in %.3fs', time.time() - start)
        self._set_core_ready(background_work=has_background_work)
        yield

        if has_background_work and missing_models:
            logger.debug('Generating %d missing model pictures', len(missing_models))
            builder = ImageDBBuilder(self.startupPreview)
            self.startupPreview.AttachPreview(builder, startupModelThumbnails)
            try:
                total_models = len(missing_models)
                dlg.SetStatus(startupGeneratingModelPreviews,
                              startupModelProgress % (0, total_models))
                dlg.SetProgress(0, total_models)
                last_ui_update = 0.0
                slice_start = time.perf_counter()
                prefetch_ahead = 4
                for p_idx in range(min(prefetch_ahead, total_models)):
                    builder.Prefetch(missing_models[p_idx])
                for index, data in enumerate(missing_models, 1):
                    next_p = index - 1 + prefetch_ahead
                    if next_p < total_models:
                        builder.Prefetch(missing_models[next_p])
                    now = time.perf_counter()
                    should_present = (now - last_ui_update >= 0.08) or (index == total_models)
                    if should_present:
                        last_ui_update = now
                        dlg.SetStatus(startupGeneratingModelPreviews,
                                      startupModelProgress % (index, total_models),
                                      progress=(index, total_models))
                    try:
                        builder.Draw(data, present=should_present, async_save=True)
                    except Exception:
                        logger.exception('Could not generate thumbnail for model %s', data[0])
                    dlg.Increment()
                    if time.perf_counter() - slice_start >= 0.05:
                        yield
                        slice_start = time.perf_counter()
                builder.flush_saves()
            finally:
                builder.flush_saves()
                self.startupPreview.ClearPreview(destroy_embedded=True)

        if has_background_work and (missing_atcs or missing_path_items):
            self._background_preview_active = True
            worker = threading.Thread(
                target=self._run_background_preview_caches,
                args=(dlg, start, missing_atcs, missing_path_items),
                name='sc4-preview-cache',
                daemon=True,
            )
            worker.start()
            return

        self._log_load_complete(start)

    def _log_load_complete(self, start):
        logger.debug(
            'LoadDatas completed in %.3fs with %d entries, %d standard models, %d textures',
            time.time() - start,
            len(self.virtualDAT.allEntries),
            len(self.virtualDAT.standardModels),
            len(self.virtualDAT.allTextures))

    def _show_atc_preview(self, file_path, iid):
        if not self or not os.path.exists(file_path):
            return
        bitmap = wx.Bitmap(file_path, wx.BITMAP_TYPE_JPEG)
        if bitmap.IsOk():
            self.startupPreview.ShowBitmapPreview('0x%08X' % iid, bitmap)

    def _show_path_preview(self, preview, item, width, height, rgb_bytes):
        if not self:
            return
        bmp = wx.Bitmap.FromBuffer(width, height, rgb_bytes)
        if bmp.IsOk():
            preview.Show(item, bmp)

    def _update_sc4path_metadata(self, batch):
        if not self:
            return
        self.virtualDAT.sc4path_metadata.update(batch)

    def _cleanup_path_preview(self, preview):
        if not self:
            return
        preview.Destroy()
        self.startupPreview.ClearPreview()

    def _finish_background_previews(self, start):
        self._background_preview_active = False
        if not self:
            return
        self._log_load_complete(start)
        self._finish_startup()

    def _run_background_preview_caches(self, dlg, start, missing_atcs, missing_path_items):
        """Generate ATC and SC4Path thumbnails off the GUI thread."""
        from concurrent.futures import ThreadPoolExecutor, wait, FIRST_COMPLETED

        try:
            if missing_atcs and self:
                logger.debug('Generating %d missing ATC thumbnails', len(missing_atcs))
                total_atcs = len(missing_atcs)
                dlg.SetStatus(startupGeneratingAnimatedPropPreviews,
                              startupPropProgress % (0, total_atcs))
                dlg.SetProgress(0, total_atcs)
                workers = min(8, os.cpu_count() or 4)
                completed = 0
                last_ui_update = 0.0
                with ThreadPoolExecutor(max_workers=workers, thread_name_prefix='sc4-atc-thumb') as pool:
                    pending = {}
                    atc_iter = iter(missing_atcs)
                    for _ in range(workers * 4):
                        nxt = next(atc_iter, None)
                        if nxt is None:
                            break
                        file_name, atc = nxt
                        pending[pool.submit(_generate_atc_thumbnail, self.virtualDAT, atc, file_name)] = (file_name, atc)

                    while pending and self:
                        done, _ = wait(pending, timeout=0.05, return_when=FIRST_COMPLETED)
                        latest_atc = None
                        for fut in done:
                            file_name, atc = pending.pop(fut)
                            completed += 1
                            try:
                                fut.result()
                                latest_atc = (file_name, atc)
                            except Exception:
                                logger.exception("Could not generate ATC thumbnail for 0x%08X-0x%08X",
                                                 atc.tgi[1], atc.tgi[2])
                            dlg.Increment()
                            nxt = next(atc_iter, None)
                            if nxt is not None:
                                nf, na = nxt
                                pending[pool.submit(_generate_atc_thumbnail, self.virtualDAT, na, nf)] = (nf, na)
                        now = time.perf_counter()
                        if done and (now - last_ui_update >= 0.08 or completed == total_atcs):
                            last_ui_update = now
                            dlg.SetStatus(startupGeneratingAnimatedPropPreviews,
                                          startupPropProgress % (completed, total_atcs))
                            dlg.SetProgress(completed, total_atcs)
                            if latest_atc is not None:
                                lf, la = latest_atc
                                wx.CallAfter(self._show_atc_preview, lf, la.tgi[2])

            if missing_path_items and self:
                from .SC4PathPicker import SC4PathImageBuilder, populate_sc4path_cache_worker
                from .paths import sc4path_thumb_dir

                sc4path_thumb_dir().mkdir(parents=True, exist_ok=True)
                preview_holder = []
                ready_event = threading.Event()

                def _create_preview():
                    if self:
                        preview_holder.append(SC4PathImageBuilder(self.startupPreview))
                    ready_event.set()

                wx.CallAfter(_create_preview)
                ready_event.wait(timeout=5.0)
                preview = preview_holder[0] if preview_holder else None
                total_paths = len(missing_path_items)
                dlg.SetStatus(startupGeneratingPathPreviews,
                              startupPathProgress % (0, total_paths))
                dlg.SetProgress(0, total_paths)
                workers = min(8, os.cpu_count() or 4)
                completed = 0
                last_ui_update = 0.0
                pending_meta = {}
                try:
                    with ThreadPoolExecutor(max_workers=workers, thread_name_prefix='sc4-path-thumb') as pool:
                        pending = {}
                        items_iter = iter(missing_path_items)
                        window = workers * 4
                        for _ in range(window):
                            nxt = next(items_iter, None)
                            if nxt is None:
                                break
                            png_path, item = nxt
                            pending[pool.submit(populate_sc4path_cache_worker, item, png_path)] = item

                        while pending and self:
                            done, _ = wait(pending, timeout=0.05, return_when=FIRST_COMPLETED)
                            latest_preview = None
                            for fut in done:
                                item = pending.pop(fut)
                                completed += 1
                                try:
                                    metadata, pil_img = fut.result()
                                    pending_meta[item.iid] = metadata
                                    if pil_img is not None:
                                        latest_preview = (item, pil_img)
                                except Exception:
                                    logger.exception("Could not render SC4Path 0x%08X", item.iid)
                                dlg.Increment()
                                nxt = next(items_iter, None)
                                if nxt is not None:
                                    png_path, next_item = nxt
                                    pending[pool.submit(populate_sc4path_cache_worker, next_item, png_path)] = next_item
                            now = time.perf_counter()
                            if done and (now - last_ui_update >= 0.08 or completed == total_paths):
                                last_ui_update = now
                                if pending_meta:
                                    wx.CallAfter(self._update_sc4path_metadata, pending_meta)
                                    pending_meta = {}
                                dlg.SetStatus(startupGeneratingPathPreviews,
                                              startupPathProgress % (completed, total_paths))
                                dlg.SetProgress(completed, total_paths)
                                if latest_preview is not None and preview is not None:
                                    p_item, pil_img = latest_preview
                                    wx.CallAfter(
                                        self._show_path_preview,
                                        preview,
                                        p_item,
                                        pil_img.width,
                                        pil_img.height,
                                        pil_img.tobytes(),
                                    )
                    if pending_meta:
                        wx.CallAfter(self._update_sc4path_metadata, pending_meta)
                finally:
                    if preview is not None:
                        wx.CallAfter(self._cleanup_path_preview, preview)
        except Exception:
            logger.exception('Background preview cache generation failed')
        finally:
            wx.CallAfter(self._finish_background_previews, start)

    def _set_submenu_tools_enabled(self, enabled):
        for item in (self.submenuTreeMenuItem, self.newSubmenuMenuItem,
                     self.exemplarBatchMenuItem, self.patchSubmenuMenuItem,
                     self.t21ConflictInspectorMenuItem, self.t21NewMenuItem):
            item.Enable(enabled)

    def new_t21(self, tile_id=None):
        """Ask for a tile, a name and a file, write a new T21 there, and open it in the T21 Editor.
        Returns the editor or None."""
        from .T21ManagerDlg import COPY_NEW, CopyT21Dlg, NetworkTilePickerDlg

        vdat = self.virtualDAT
        if tile_id is None:
            dlg = NetworkTilePickerDlg(self, vdat)
            try:
                if dlg.ShowModal() != wx.ID_OK or dlg.selected_tile_id is None:
                    return None
                tile_id = dlg.selected_tile_id
            finally:
                dlg.Destroy()
        # Piece LTEXTs are often hover sentences, so they make poor default names.
        default_name = "T21 0x%08X" % tile_id
        maxis = getattr(self, 'maxisFolder', None)
        dlg = CopyT21Dlg(
            self,
            name=default_name,
            src_path="",
            src_protected=False,
            plugins_dir=getattr(self, 'rootFolder', '') or os.getcwd(),
            stem=_safe_conversion_file_stem(default_name),
            suggested_iid=allocate_unique_t21_iid(vdat, T21_GROUP_ID),
            iid_in_use=lambda iid: (EXEMPLAR_TYPE_ID, T21_GROUP_ID, iid) in vdat.TGIIndex,
            is_protected=lambda path: is_protected_archive(path, maxis),
            modes=(COPY_NEW,),
        )
        try:
            if dlg.ShowModal() != wx.ID_OK:
                return None
            path, iid, name = dlg.path, dlg.iid, dlg.name
        finally:
            dlg.Destroy()
        try:
            entry, _ex = build_new_t21([tile_id], vdat, path, name=name, new_iid=iid,
                                       append_existing=os.path.exists(path), maxis_folder=maxis)
        except Exception as exc:
            logger.exception('Writing a new T21 to %s failed', path)
            wx.MessageBox(str(exc), LEXT21NewTitle, wx.OK | wx.ICON_ERROR, self)
            return None
        publish_new_t21_entry(self.nb, vdat, maxis, entry)
        page = self.nb.GetPage(self.nb.GetSelection())
        page.OnOpenT21Editor(None)
        return page.lotEditorWin

    def OnOpenT21ConflictInspector(self, _event):
        from .T21ManagerDlg import ConflictInspectorDlg

        def _open_desc(desc):
            self.nb.AddNewDesc(desc, self.virtualDAT, False)
            page = self.nb.GetPage(self.nb.GetSelection())
            frame = LotEditorWin(page, -1, LEXT21EditorTitle + ' - ' + desc.name, size=(960, 820))
            frame.descPage = page
            frame.Display(desc.exemplar, self.virtualDAT)
            frame.Show()
            page.lotEditorWin = frame

        def _copy(desc):
            page = self.nb.AddNewDesc(desc, self.virtualDAT, False)
            return page.copy_t21(desc)

        dlg = ConflictInspectorDlg(self, self.virtualDAT, on_open_t21=_open_desc, on_copy=_copy)
        try:
            dlg.ShowModal()
        finally:
            dlg.Destroy()

    def OnT21ScopeChange(self, _event):
        idx = self.t21ScopeChoice.GetSelection()
        if idx == 1:
            self.listItems.scope_filter = lambda d: isinstance(d, T21Desc) and d.is_base_game
        elif idx == 2:
            self.listItems.scope_filter = lambda d: isinstance(d, T21Desc) and not d.is_base_game
        elif idx == 3:
            self.listItems.scope_filter = lambda d: isinstance(d, T21Desc) and (d.is_override or d.is_shadowed)
        elif idx == 4:
            self.listItems.scope_filter = lambda d: isinstance(d, T21Desc) and bool(t21_problems(d))
        else:
            self.listItems.scope_filter = None
        if _event is not None:
            self.listItems._refilter()

    def OnShowSubmenuTree(self, _event):
        open_submenu_tree_view(self, self.virtualDAT)

    def OnNewSubmenu(self, _event):
        create_submenu_flow(self, self, self.virtualDAT)

    def OnBatchEditSubmenuExemplars(self, _event):
        exemplar_into_submenu_flow(self, self.virtualDAT)

    def OnPatchIntoSubmenu(self, _event):
        patch_into_submenu_flow(self, self, self.virtualDAT)

    def _set_core_ready(self, background_work=False):
        self.splitter.Enable(True)
        self.configureMenuItem.Enable(True)
        self._set_submenu_tools_enabled(True)
        self.startupPanel.SetReady(background_work=background_work)
        if not background_work:
            self._show_main_viewer()

    def _finish_startup(self):
        self.startupPanel.StopPulse()
        self.startupPreview.ClearPreview(destroy_embedded=True)
        self._show_main_viewer()
        self.splitter.Enable(True)
        loader = getattr(self, 'texLoader', None)
        if loader is not None and not loader.done:
            # The Lot Editor texture lists are still loading: keep the bar and show their progress.
            loader.on_progress = self._show_texture_progress
            loader.on_done = self._hide_startup_panel
            self._show_texture_progress(loader.added, loader.total)
        else:
            self._hide_startup_panel()
        _exit_after('loaddatas:done')

    def _show_texture_progress(self, added, total):
        self.startupPanel.SetStatus(startupLoadingTextures, startupTextureProgress % (added, total),
                                    progress=(added, total))

    def _hide_startup_panel(self):
        if not self:
            return
        self.startupPanel.Hide()
        self.Layout()

    def _show_main_viewer(self):
        if self.startupPreview.IsShown():
            self.startupPreview.Hide()
            self.glCanvas.Show()
            self.leftPanel.Layout()

    def RefreshEvent(self):
        if not hasattr(self, 'viewer') or not hasattr(self.viewer, 's3d_mesh'):
            return
        if self.currentModel is not None:
            zoom = self.cbZoom.GetClientData(self.cbZoom.GetSelection())
            rot = self.cbRotation.GetClientData(self.cbRotation.GetSelection())
            if zoom == -1:
                nZoom = 0
            else:
                nZoom = zoom
            if self.currentModel.__class__ == ATC:
                self.currentModel.draw(self.viewer, self.staticFileName, zoom, rot)
            else:
                state, night = self._resolve_state()
                self._apply_night_mode(night)
                self.currentModel.draw(self.viewer, self.staticFileName, zoom, rot, state)
            self.t2.Restart(100)
            return
        self.t2.Restart(500)
        return

    def EvtComboBoxState(self, evt):
        zoom = self.cbZoom.GetClientData(self.cbZoom.GetSelection())
        rot = self.cbRotation.GetClientData(self.cbRotation.GetSelection())
        state, night = self._resolve_state()
        self._apply_night_mode(night)

        if zoom == -1:
            nZoom = 0
        else:
            nZoom = zoom
        if self.currentModel:
            # State change can swap to a mesh with a different frame count;
            # reset so we don't briefly index past the new range.
            for attr in ('currentFrame', '_lastFrameTime'):
                if hasattr(self.currentModel, attr):
                    setattr(self.currentModel, attr, 0 if attr == 'currentFrame' else None)
            self.currentModel.draw(self.viewer, self.staticFileName, zoom, rot, state)

    def EvtComboBoxRotation(self, evt):
        zoom = self.cbZoom.GetClientData(self.cbZoom.GetSelection())
        rot = self.cbRotation.GetClientData(self.cbRotation.GetSelection())
        state, night = self._resolve_state()
        self._apply_night_mode(night)

        if zoom == -1:
            nZoom = 0
        else:
            nZoom = zoom
        if self.currentModel:
            self.currentModel.draw(self.viewer, self.staticFileName, zoom, rot, state)

    def EvtComboBoxZoom(self, evt):
        zoom = self.cbZoom.GetClientData(self.cbZoom.GetSelection())
        rot = self.cbRotation.GetClientData(self.cbRotation.GetSelection())
        state, night = self._resolve_state()
        self._apply_night_mode(night)

        if zoom == -1:
            nZoom = 0
        else:
            nZoom = zoom
        if self.currentModel:
            self.currentModel.draw(self.viewer, self.staticFileName, zoom, rot, state)

    def RefreshItemsList(self):
        if self.backupCat is not None:
            self.FillItemsList(self.tree.virtual_dat.categories[self.backupCat])
        return

    def _resource_name_col_width(self):
        return max(int(self._mw_settings.get('ColName', 240)), 240)

    def FillItemsList(self, cat):
        self.backupCat = cat.ID
        self.listItemsCat = cat
        if cat.ID == T21_CATEGORY_ID:
            if not self.t21ScopeChoice.IsShown():
                self.t21ScopeChoice.Show()
                self.t21ScopeChoice.GetParent().Layout()
            self.listItems.ClearAll()
            # Few columns: Windows draws every visible cell on each scroll step, and NAM has about 15,000 T21s.
            layout = (
                ('name', itemColumName, self._resource_name_col_width()),
                ('tile_id', LEXT21ColTileId, 110),
                ('zones', LEXT21ColZones, 160),
                ('wealth', LEXT21ColWealth, 95),
                ('file', itemColumFilename, int(self._mw_settings['ColFile'])),
            )
            for col, (_key, label, width) in enumerate(layout):
                self.listItems.InsertColumn(col, label)
                self.listItems.SetColumnWidth(col, width)
            self.listItems.columns = [key for key, _label, _width in layout]
            self.listItems.fill_last_column = False
            self.listItems.SetColumnLabels([label for _key, label, _width in layout])
            self.listItems.SetThumbnailProvider(None)
            self.OnT21ScopeChange(None)
            self.listItems.SetData(cat.descriptors)
            return

        if self.t21ScopeChoice.IsShown():
            self.t21ScopeChoice.Hide()
            self.t21ScopeChoice.GetParent().Layout()
        self.listItems.scope_filter = None
        self.listItems.fill_last_column = True
        if self.listItems.GetColumnCount() == 4 and self.listItems.columns == ['name', 'tgi', 'file', 'date']:
            self.listItems.DeleteAllItems()
        else:
            self.listItems.ClearAll()
            self.listItems.InsertColumn(0, itemColumName)
            self.listItems.InsertColumn(1, itemColumTGI)
            self.listItems.InsertColumn(2, itemColumFilename)
            self.listItems.InsertColumn(3, itemColumDate)
            self.listItems.SetColumnWidth(0, self._resource_name_col_width())
            self.listItems.SetColumnWidth(1, int(self._mw_settings['ColTGI']))
            self.listItems.SetColumnWidth(2, int(self._mw_settings['ColFile']))
        self.listItems.columns = ['name', 'tgi', 'file', 'date']
        self.listItems.SetColumnLabels([itemColumName, itemColumTGI, itemColumFilename, itemColumDate])
        self.listItems.SetThumbnailProvider(None)
        cat.descriptors.sort(
            key=functools.cmp_to_key(
                lambda d1, d2: basic_cmp(
                    (d2.entry if isinstance(d2, T21Desc) else d2.exemplar.entry).dateUpdated,
                    (d1.entry if isinstance(d1, T21Desc) else d1.exemplar.entry).dateUpdated,
                )
            )
        )
        self.listItems.SetData(cat.descriptors)

    def FillItemsListModel(self, what):
        self.backupCat = None
        self.listItems.fill_last_column = True
        self.listItemsCat = what
        if self.listItems.GetColumnCount() == 2:
            self.listItems.DeleteAllItems()
        else:
            self.listItems.ClearAll()
            self.listItems.InsertColumn(0, itemColumName)
            self.listItems.InsertColumn(1, itemColumFilename)
        self.listItems.SetColumnWidth(0, self._resource_name_col_width())
        self.listItems.columns = ['name', 'file']
        self.listItems.SetColumnLabels([itemColumName, itemColumFilename])
        # Only the BAT Models section has rendered thumbnails in the image DB;
        # other model lists would just show empty space, so skip thumbnails.
        is_bat_models = what is self.virtualDAT.standardModels
        self.listItems.SetThumbnailProvider(self._model_thumb_path if is_bat_models else None)
        self.listItems.SetData(what)
        return

    def _update_list_count(self):
        """Refresh the '<shown> of <total>' label next to the list filter."""
        shown = len(self.listItems.list_datas)
        total = len(self.listItems.all_datas)
        if shown == total:
            self.listCount.SetLabel(listCountAll % total)
        else:
            self.listCount.SetLabel(listFilterCount % (shown, total))
        sizer = self.listCount.GetContainingSizer()
        if sizer is not None:
            sizer.Layout()

    def OnListColResize(self, event):
        """Capture a user column-drag so it survives a column rebuild + close."""
        event.Skip()
        wx.CallAfter(self._capture_list_col_widths)

    def _capture_list_col_widths(self):
        count = self.listItems.GetColumnCount()
        if count >= 1:
            self._mw_settings['ColName'] = int(self.listItems.GetColumnWidth(0))
        if count >= 3:
            self._mw_settings['ColTGI'] = int(self.listItems.GetColumnWidth(1))
            self._mw_settings['ColFile'] = int(self.listItems.GetColumnWidth(2))

    def OnListSearch(self, event):
        self.listItems.SetFilter(self.listSearch.GetValue())

    def OnListSearchCancel(self, event):
        self.listSearch.SetValue('')
        self.listItems.SetFocus()

    @staticmethod
    def _model_thumb_path(data):
        """Thumbnail JPG path for a model row in the resource list, or None."""
        model = getattr(data, 'sc4Model', None)
        if model is None:
            return None
        try:
            return image_db_path('%s-%s.jpg' % (hex2str(model.GID), hex2str(model.IID)))
        except Exception:
            return None

    def SetModelStateChoices(self, choices, exemplar=None):
        self.cbStateChoice.Clear()
        self._currentPreviewExemplar = exemplar
        if choices:
            for label, data in choices:
                self.cbStateChoice.Append(label, data)
        else:
            self.cbStateChoice.Append(viewerModel, 0)
        # Track the state index to render under night lighting (exemplar
        # property 0x49C9C93C). _resolve_state() reads this when "Night" is
        # selected; defaults to 0 when the property is absent / zero.
        self._currentNightState = night_state_for(exemplar)
        self.cbStateChoice.Append(viewerNight, 'night')
        self.cbStateChoice.SetSelection(0)
        return

    def _resolve_state(self):
        """Return (state_index, night_mode) for the current cbStateChoice
        selection. The 'Night' entry is encoded with the client-data string
        ``'night'``; everything else is a plain integer index."""
        sel = self.cbStateChoice.GetSelection()
        if sel < 0:
            return 0, False
        try:
            raw = self.cbStateChoice.GetClientData(sel)
        except Exception:
            return 0, False
        if raw == 'night':
            return int(getattr(self, '_currentNightState', 0) or 0), True
        try:
            return int(raw), False
        except (TypeError, ValueError):
            return 0, False

    def _apply_night_mode(self, night):
        """Push the night-lighting flag to the active viewer's texture holder
        so the next bind composites accordingly. Forces a canvas refresh when
        the mode actually flipped, because the subsequent model.draw() call
        early-returns in S3D.initialize when the mesh has not changed and so
        on its own does not trigger a repaint."""
        viewer = getattr(self, 'viewer', None)
        if viewer is None:
            return
        holder = getattr(viewer, 's3d_textures_holder', None)
        if holder is None:
            return
        try:
            holder_changed = holder.SetNightMode(night)
            set_night_mode = getattr(viewer, 'set_night_mode', None)
            lighting_changed = bool(set_night_mode(night)) if callable(set_night_mode) else False
            set_prelit = getattr(viewer, 'set_prelit', None)
            if callable(set_prelit):
                lighting_changed = bool(
                    set_prelit(model_is_prelit(getattr(self, '_currentPreviewExemplar', None)))
                ) or lighting_changed
        except Exception:
            logger.exception('Failed to set night-light mode on model viewer')
            return
        if holder_changed or lighting_changed:
            try:
                viewer.refresh(False)
            except Exception:
                pass

    def FillPropList(self, descriptor, bAdd):
        exemplar = descriptor.exemplar
        rkt4 = exemplar.GetProp(662775844)
        if rkt4 is not None:
            choices = []
            for z in range(len(rkt4) // 8):
                choices.append(('Model #%d' % z, z))

            self.SetModelStateChoices(choices, exemplar=exemplar)
        else:
            self.SetModelStateChoices([], exemplar=exemplar)
        self.nb.AddNewDesc(descriptor, self.virtualDAT, bAdd)
        return

    def OnItemListSelected(self, event):
        # Once the core workspace is available, explicit user interaction
        # takes precedence over the optional startup-preview feed.
        if self.splitter.IsEnabled():
            self._show_main_viewer()
        item = event.GetItem()
        idx = event.GetIndex()
        if self.viewer is not None and self.viewer.s3d_mesh is not None:
            self.viewer.s3d_mesh.free_3d(self.viewer.s3d_textures_holder)
            self.viewer.s3d_mesh = None
            self.viewer.refresh(False)
        # The list may be filtered, so resolve the row through the displayed
        # list_datas rather than indexing the (unfiltered) category.
        if idx < 0 or idx >= len(self.listItems.list_datas):
            return
        row = self.listItems.list_datas[idx]
        if self.listItemsCat is not None:
            if self.listItemsCat.__class__.__name__ == 'list':
                self.SetModelStateChoices([])
                data = row.sc4Model
                zoom = self.cbZoom.GetClientData(self.cbZoom.GetSelection())
                rot = self.cbRotation.GetClientData(self.cbRotation.GetSelection())
                self.viewer = data.__class__.viewer
                self.viewer.init_gl()
                self.viewer.s3d_mesh = None
                self.viewer.refresh(False)
                self.staticFileName.SetLabel(row.fileName)
                data.draw(self.viewer, self.staticFileName, zoom, rot)
                self.currentModel = data
            elif self.listItemsCat.__class__.__name__ == 'DictWrapper':
                self.FillPropList(row, not wx.GetKeyState(wx.WXK_CONTROL))
        return

    def OnTreeSearch(self, event):
        self.tree.FindCategory(self.treeSearch.GetValue(), after_selection=False)

    def OnTreeSearchNext(self, event):
        self.tree.FindCategory(self.treeSearch.GetValue(), after_selection=True)

    def OnTreeSearchCancel(self, event):
        self.treeSearch.SetValue('')
        self.tree.SetFocus()

    def OnTreeCollapseAll(self, event):
        self.tree.CollapseAll()
        self.tree.Expand(self.tree.root)

    def OnSelChanged(self, event):
        logger.debug('Tree selection changed: %s', event)
        item = event.GetItem()
        tree = event.GetEventObject()
        try:
            data = tree.GetItemData(item)
        except Exception:
            data = None

        # Navigating to a *different* node starts with a clean (unfiltered)
        # list. A re-selection of the same node -- e.g. the UnselectAll/restore
        # that drag-and-drop performs -- must keep the active filter so the
        # dropped row still resolves to the model the user was dragging.
        if data is not None and data is not self._current_list_node:
            self.listSearch.ChangeValue('')
            self.listItems.filter_text = ''
        if data is not None:
            self._current_list_node = data
        if data:
            if data.__class__.__name__ == 'list':
                self.FillItemsListModel(data)
                if self.viewer is not None and self.viewer.s3d_mesh is not None:
                    self.viewer.s3d_mesh.free_3d(self.viewer.s3d_textures_holder)
                    self.viewer.s3d_mesh = None
                    self.viewer.refresh(False)
            if data.__class__.__name__ == 'DictWrapper':
                self.FillItemsList(data)
                if self.viewer is not None and self.viewer.s3d_mesh is not None:
                    self.viewer.s3d_mesh.free_3d(self.viewer.s3d_textures_holder)
                    self.viewer.s3d_mesh = None
                    self.viewer.refresh(False)
        else:
            self.listItemsCat = None
            self.listItems.SetData([])
            if self.viewer is not None and self.viewer.s3d_mesh is not None:
                self.viewer.s3d_mesh.free_3d(self.viewer.s3d_textures_holder)
                self.viewer.s3d_mesh = None
                self.viewer.refresh(False)
            self.currentModel = None
        return


class App(wx.App):

    def OnInit(self):
        appearance = {
            'light': wx.App.Appearance.Light,
            'dark': wx.App.Appearance.Dark,
        }.get(UITheme.appearance_mode(), wx.App.Appearance.System)
        appearance_result = self.SetAppearance(appearance)
        if appearance_result != wx.App.AppearanceResult.Ok:
            logger.warning("Unable to enable the system application appearance: %s", appearance_result)
        frame = MainFrame()
        self.SetTopWindow(frame)
        frame.Show()
        wx.CallAfter(frame.StartStartup)
        return True

    def OnExceptionInMainLoop(self):
        logger.exception('Unhandled exception in wx main loop')
        return True


def _generate_atc_thumbnail(virtual_dat, atc, dest_path):
    """Crop frame 0 from the ATC's source FSH and save it as small + large
    thumbnails so the asset browser can resolve <gid>-<iid>.jpg for the prop.
    """
    atc.read_file()
    if atc.fsh_tgi is None or atc.avp_iids is None or atc.avp_tid is None:
        return
    # Highest-detail zoom carries the largest frame. Earlier zooms are often 0.
    avp_iid = next((i for i in reversed(atc.avp_iids) if i), 0)
    if not avp_iid:
        return
    avp_entry = virtual_dat.getEntry(atc.avp_tid, atc.avp_gid, avp_iid)
    fsh_entry = virtual_dat.getEntry(atc.fsh_tgi[0], atc.fsh_tgi[1], atc.fsh_tgi[2])
    if avp_entry is None or fsh_entry is None:
        return
    avp = AVP(avp_entry, 256)
    if not avp.chunks:
        return
    plane, (x_start, y_start), (w, h), _hotspot = avp.chunks[0]
    if w <= 0 or h <= 0:
        return
    fsh_entry.read_file(None, True, True)
    try:
        nbrLayers, trueAlpha, img, alpha, size = FSHConverter.decodeFSH(fsh_entry.content)
    finally:
        fsh_entry.content = None
        fsh_entry.rawContent = None
    layer_pixels = size[0] * size[1]

    layer_cache = {}

    def get_layer(fplane):
        lp = fplane if 0 <= fplane < nbrLayers else 0
        cached = layer_cache.get(lp)
        if cached is not None:
            return cached
        rgb_start = lp * layer_pixels * 3
        layer = Image.frombytes('RGB', size, img[rgb_start:rgb_start + layer_pixels * 3])
        if trueAlpha:
            # Match the mid-gray background of S3D thumbnails (rendered against
            # glClearColor(0.5, 0.5, 0.5)) for a consistent asset-browser look.
            a_start = lp * layer_pixels
            blank = Image.new('RGB', size, (128, 128, 128))
            alpha_layer = Image.frombytes('L', size, alpha[a_start:a_start + layer_pixels])
            layer = Image.composite(layer, blank, alpha_layer)
        layer_cache[lp] = layer
        return layer

    def crop_frame(fx, fy, fplane):
        """Crop one animation frame (fx, fy, w, h) from FSH layer ``fplane``.

        Each frame is tiled within an FSH layer; frame 0 lives on the AVP
        chunk's "plane" and later frames may walk onto further layers. decodeFSH
        returns every equal-sized layer concatenated, so slice the plane's layer
        rather than always using layer 0 -- the live renderer does the same
        (ATCReader.draw_le feeds the chunk plane to SetCurrentTex as the GL
        layer). Cropping layer 0 with a higher-zoom frame size is what tiled
        several grid cells into one image (the "whole framesheet" thumbnail).
        """
        # AVP coordinates are pixel coordinates within the layer. Clamp to the
        # layer bounds so a malformed AVP can't crop out of range.
        cx0 = max(0, min(size[0], fx))
        cy0 = max(0, min(size[1], fy))
        cx1 = max(cx0, min(size[0], fx + w))
        cy1 = max(cy0, min(size[1], fy + h))
        if cx1 <= cx0 or cy1 <= cy0:
            return None
        return get_layer(fplane).crop((cx0, cy0, cx1, cy1))

    cropped = crop_frame(x_start, y_start, plane)
    if cropped is None:
        return
    head, name = os.path.split(dest_path)
    large_dir = head + 'Large'
    os.makedirs(large_dir, exist_ok=True)
    large_frame0 = cropped.resize((128, 128), Image.BICUBIC)
    large_frame0.save(os.path.join(large_dir, name))
    cropped.resize((64, 64), Image.BICUBIC).save(dest_path)

    # Animated props additionally get a looping GIF next to the large thumbnail,
    # so the asset browser can play a preview on hover/selection. Frames walk the
    # sheet exactly like the live renderer (ATCReader.draw_le, rotation 0): step
    # +w across the layer, wrap a row by +h, wrap onto the next layer at the
    # bottom. The frame duration matches the live viewer and LE asset grid.
    num_frames = min(int(getattr(atc, 'num_frames', 1) or 1), _ATC_GIF_MAX_FRAMES)
    if num_frames > 1:
        frames = [large_frame0]
        fx, fy, fplane = x_start, y_start, plane
        for _ in range(1, num_frames):
            fx += w
            if fx + w > size[0]:
                fx = 0
                fy += h
                if fy + h > size[1]:
                    fy = 0
                    fplane += 1
            frame = crop_frame(fx, fy, fplane)
            if frame is None:
                break
            frames.append(frame.resize((128, 128), Image.BICUBIC))
        if len(frames) > 1:
            gif_path = os.path.join(large_dir, os.path.splitext(name)[0] + '.gif')
            p_frames = [
                f.quantize(colors=256, method=Image.Quantize.FASTOCTREE, dither=Image.Dither.NONE)
                for f in frames
            ]
            p_frames[0].save(
                gif_path, save_all=True, append_images=p_frames[1:],
                duration=ATC_PREVIEW_FRAME_MS, loop=0, disposal=2, optimize=False,
            )


def main() -> None:
    configure_logging()
    logger.info('SC4PIM-X %s starting', get_version())
    if is_user_override('new_properties.xml'):
        np_path = user_data_path('new_properties.xml')
        logger.info('new_properties.xml: custom override loaded from %s (DisplayName: %s)',
                    np_path, override_label('new_properties.xml') or '<not set>')
    else:
        logger.info('new_properties.xml: bundled default')
    _enable_high_dpi()
    _enable_faulthandler()
    image_db = image_db_dir()
    image_db_large = image_db_dir(large=True)
    image_db.mkdir(parents=True, exist_ok=True)
    image_db_large.mkdir(parents=True, exist_ok=True)

    blank = Image.new('RGB', (64, 64), 8355711)
    blank.save(image_db / '0xbadb57f1-0x00000000.jpg')
    blank.save(image_db / '0x00000000-0x00000000.jpg')
    blank = Image.new('RGB', (128, 128), 8355711)
    blank.save(image_db_large / '0xbadb57f1-0x00000000.jpg')
    blank.save(image_db_large / '0x00000000-0x00000000.jpg')
    prog = App()
    prog.MainLoop()


if __name__ == "__main__":
    main()
