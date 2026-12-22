"""Transit switch presets of transit_switch_presets.toml, chosen by base network, placement and options."""
from __future__ import annotations

import tomllib
from dataclasses import dataclass
from functools import lru_cache
from typing import Iterable, Optional

from . import TransitData as td
from .paths import data_file_path
from .translation import *

REGISTRY_FILENAME = "transit_switch_presets.toml"
PLACEMENT_LABELS = {
    "proximity": LEXTransitPresetOrientationProximity,
    "on_top_we": LEXTransitPresetOrientationOnTopWE,
    "on_top_ns": LEXTransitPresetOrientationOnTopNS,
}
PLACEMENT_IDS = tuple(PLACEMENT_LABELS)

_NS, _WE = td.EDGE_BIT_NORTH | td.EDGE_BIT_SOUTH, td.EDGE_BIT_WEST | td.EDGE_BIT_EAST
# Names accepted in the four columns of a transit row.
_ROW_NAMES = (
    ("art", {"outside_in": td.ART_OUTSIDE_TO_INSIDE, "inside_out": td.ART_INSIDE_TO_OUTSIDE}),
    ("edges", {"all": td.EDGE_BITS_ALL, "we": _WE, "ew": _WE, "ns": _NS, "sn": _NS, "north": td.EDGE_BIT_NORTH,
               "east": td.EDGE_BIT_EAST, "south": td.EDGE_BIT_SOUTH, "west": td.EDGE_BIT_WEST}),
)
_TRAVEL_NAMES = {"walk": td.TRAVEL_WALK, "car": td.TRAVEL_CAR, "bus": td.TRAVEL_BUS, "train": td.TRAVEL_TRAIN,
                 "passenger_train": td.TRAVEL_TRAIN, "freight_truck": td.TRAVEL_FREIGHT_TRUCK,
                 "freight_train": td.TRAVEL_FREIGHT_TRAIN, "subway": td.TRAVEL_SUBWAY,
                 "el_train": td.TRAVEL_EL_TRAIN, "elevated_rail": td.TRAVEL_EL_TRAIN,
                 "monorail": td.TRAVEL_MONORAIL}
_ROW_NAMES += (("from", _TRAVEL_NAMES), ("to", _TRAVEL_NAMES))


@dataclass(frozen=True)
class RegistryPreset:
    id: str
    base: str
    placement: str
    options: tuple[str, ...]
    category_id: int
    switches: tuple[int, ...]
    blank_prop_ids: tuple[int, ...] = ()
    note: str = ""

    @property
    def key(self) -> tuple[str, str, tuple[str, ...]]:
        return (self.base, self.placement, normalize_options(self.options))


@dataclass(frozen=True)
class RegistryBase:
    id: str
    label: str
    placements: tuple[str, ...]
    options: tuple[str, ...]
    note: str = ""


@dataclass(frozen=True)
class RegistryOption:
    id: str
    label: str


@dataclass(frozen=True)
class RegistryInference:
    base: str
    requires: tuple[frozenset[int], ...]


@dataclass(frozen=True)
class RegistryRowset:
    id: str
    rows: tuple[td.SwitchRow, ...]


@dataclass(frozen=True)
class Registry:
    bases: tuple[RegistryBase, ...]
    options: tuple[RegistryOption, ...]
    inference: tuple[RegistryInference, ...]
    rowsets: tuple[RegistryRowset, ...]
    presets: tuple[RegistryPreset, ...]

    @property
    def bases_by_id(self) -> dict[str, RegistryBase]:
        return {base.id: base for base in self.bases}

    @property
    def options_by_id(self) -> dict[str, RegistryOption]:
        return {option.id: option for option in self.options}

    @property
    def rowsets_by_id(self) -> dict[str, RegistryRowset]:
        return {rowset.id: rowset for rowset in self.rowsets}

    @property
    def presets_by_key(self) -> dict[tuple[str, str, tuple[str, ...]], RegistryPreset]:
        return {preset.key: preset for preset in self.presets}


def normalize_options(options: Iterable[str]) -> tuple[str, ...]:
    return tuple(sorted(filter(None, (str(option).strip() for option in options))))


def label_for_base(base: str) -> str:
    found = load_registry().bases_by_id.get(base)
    return found.label if found and found.label else base


def label_for_placement(placement: str) -> str:
    return PLACEMENT_LABELS.get(placement, placement)


def label_for_option(option: str) -> str:
    found = load_registry().options_by_id.get(option)
    return found.label if found and found.label else option


def option_ids() -> tuple[str, ...]:
    return tuple(option.id for option in load_registry().options)


def allowed_options_for_base(base: str) -> tuple[str, ...]:
    found = load_registry().bases_by_id.get(base)
    return found.options if found else ()


def note_for_base(base: str) -> str:
    found = load_registry().bases_by_id.get(base)
    return found.note if found else ""


def allowed_placements_for_base(base: str) -> tuple[str, ...]:
    found = load_registry().bases_by_id.get(base)
    return found.placements if found else ()


def parse_switch_bytes(value: str) -> tuple[int, ...]:
    out = [int(token, 0) & 0xFF for token in map(str.strip, str(value).split(",")) if token]
    if len(out) % td.SWITCH_ROW_SIZE:
        raise ValueError("switch byte count is not a multiple of %d" % td.SWITCH_ROW_SIZE)
    expert = [td.row_hex(row) for row in td.decode_switch_array(out) if row.expert]
    if expert:
        raise ValueError("switch row uses unrecognised bytes: %s" % ", ".join(expert))
    return tuple(out)


def _value_from(table, value, field_name):
    if isinstance(value, int):
        return value
    key = str(value).strip().lower()
    if key in table:
        return table[key]
    try:
        return int(key, 0)
    except ValueError as exc:
        raise ValueError("unknown transit row %s %r" % (field_name, value)) from exc


def parse_row(value) -> td.SwitchRow:
    if not isinstance(value, (list, tuple)) or len(value) != 4:
        raise ValueError("transit row must be [art, edges, from, to], got %r" % (value,))
    row = td.SwitchRow(*(_value_from(table, item, name) for (name, table), item in zip(_ROW_NAMES, value)))
    if td.decode_switch_array(row.as_bytes())[0].expert:
        raise ValueError("transit row uses unrecognised bytes: %s" % td.row_hex(row))
    return row


def _compile_switches(item, rowsets):
    rows = []
    for rowset_id in map(str, item.get("rowsets", [])):
        if rowset_id not in rowsets:
            raise ValueError("preset %s references unknown rowset %s" % (item.get("id"), rowset_id))
        rows += rowsets[rowset_id].rows
    rows += map(parse_row, item.get("rows", []))
    if rows:
        return tuple(td.encode_switch_array(rows))
    if "switches" in item:
        return parse_switch_bytes(str(item["switches"]))
    raise ValueError("preset %s must define rowsets, rows, or switches" % item.get("id"))


def _parse_int(value):
    return value if isinstance(value, int) else int(str(value).strip(), 0)


def parse_prop_ids(values: Iterable) -> tuple[int, ...]:
    return tuple(dict.fromkeys(_parse_int(value) & 0xFFFFFFFF for value in values or ()))


@lru_cache(maxsize=1)
def load_registry() -> Registry:
    path = data_file_path(REGISTRY_FILENAME)
    raw = {}
    if path.exists():
        with open(path, "rb") as stream:
            raw = tomllib.load(stream)

    options = {}
    for item in raw.get("option", []):
        option = RegistryOption(str(item["id"]), str(item.get("label", "")).strip())
        if not option.id:
            raise ValueError("transit preset option without an id")
        if option.id in options:
            raise ValueError("duplicate transit preset option %r" % option.id)
        options[option.id] = option

    bases = {}
    for item in raw.get("base", []):
        base = RegistryBase(str(item["id"]), str(item.get("label", "")).strip(),
                            tuple(map(str, item.get("placements", []))),
                            normalize_options(item.get("options", [])), str(item.get("note", "")).strip())
        if base.id in bases:
            raise ValueError("duplicate transit preset base %r" % base.id)
        for kind, values, known in (("placement", base.placements, PLACEMENT_IDS), ("option", base.options, options)):
            unknown = [value for value in values if value not in known]
            if unknown:
                raise ValueError("unknown %s(s) %r for %s" % (kind, unknown, base.id))
        bases[base.id] = base

    inference = []
    for item in raw.get("inference", []):
        rule = RegistryInference(str(item["base"]), tuple(
            frozenset(_parse_int(value) & 0xFFFFFFFF for value in group) for group in item.get("requires", [])))
        if rule.base not in bases:
            raise ValueError("inference rule references unknown base %r" % rule.base)
        if not rule.requires or not all(rule.requires):
            raise ValueError("inference rule for %s needs non-empty requires lists" % rule.base)
        inference.append(rule)

    rowsets = {}
    for item in raw.get("rowset", []):
        rowset = RegistryRowset(str(item["id"]), tuple(map(parse_row, item.get("rows", []))))
        if rowset.id in rowsets:
            raise ValueError("duplicate transit rowset %r" % rowset.id)
        if not rowset.rows:
            raise ValueError("transit rowset %s has no rows" % rowset.id)
        rowsets[rowset.id] = rowset

    presets = {}
    for item in raw.get("preset", []):
        preset = RegistryPreset(
            str(item["id"]), str(item["base"]), str(item["placement"]),
            normalize_options(item.get("options", [])), _parse_int(item["category_id"]),
            _compile_switches(item, rowsets), parse_prop_ids(item.get("blank_props", [])),
            str(item.get("note", "")).strip())
        base = bases.get(preset.base)
        if base is None:
            raise ValueError("preset %s references base %s without a [[base]] definition" % (preset.id, preset.base))
        if preset.placement not in PLACEMENT_IDS:
            raise ValueError("unknown transit preset placement %r in %s" % (preset.placement, preset.id))
        unknown = [option for option in preset.options if option not in options]
        if unknown:
            raise ValueError("unknown transit preset option(s) %r in %s" % (unknown, preset.id))
        invalid = [option for option in preset.options if option not in base.options]
        if invalid:
            raise ValueError("option(s) %r are not allowed for %s" % (invalid, preset.base))
        if preset.placement not in base.placements:
            raise ValueError("placement %s is not allowed for %s" % (preset.placement, preset.base))
        if preset.key in presets:
            raise ValueError("duplicate transit preset key %r" % (preset.key,))
        presets[preset.key] = preset
    return Registry(tuple(bases.values()), tuple(options.values()), tuple(inference), tuple(rowsets.values()),
                    tuple(presets.values()))


def find_preset(base: str, placement: str, options: Iterable[str]) -> Optional[RegistryPreset]:
    return load_registry().presets_by_key.get((base, placement, normalize_options(options)))


def bases_with_presets() -> tuple[str, ...]:
    return tuple(base.id for base in load_registry().bases)


def infer_base_from_occupant_groups(
    occupant_groups: Iterable[int],
    allowed_bases: Optional[Iterable[str]] = None,
) -> Optional[str]:
    """First inference rule whose every requires list intersects the groups."""
    groups = {int(group) & 0xFFFFFFFF for group in occupant_groups or ()}
    registry = load_registry()
    allowed = set(registry.bases_by_id) if allowed_bases is None else set(map(str, allowed_bases))
    if not groups:
        return None
    return next((rule.base for rule in registry.inference
                 if rule.base in allowed and all(groups & required for required in rule.requires)), None)
