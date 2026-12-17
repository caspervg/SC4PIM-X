"""Labels of the T21 rules, from the language files. No wx, so the tests use it without a window."""

from __future__ import annotations

from typing import Sequence, Tuple

from . import SC4T21Data as T
from . import translation as tr
from .SC4T21Data import ALL_WEALTHS, ALL_ZONES, FLIP_VALUES, allowed_rotations

# The rule columns of the T21 list, in the order of the summary.
RULE_KEYS = ("rot", "flip", "zones", "wealth", "size")

_PROBLEM_KEYS = {
    T.PROBLEM_TILE_ZERO: "LEXT21ProblemTileZero",
    T.PROBLEM_SIZE_ZERO: "LEXT21SimSizeZero",
    T.PROBLEM_SIZE_LARGE: "LEXT21ProblemSizeLarge",
    T.PROBLEM_SHADOWED: "LEXT21ProblemShadowed",
    T.PROBLEM_NO_ZONES: "LEXT21ProblemNoZones",
    T.PROBLEM_NO_WEALTHS: "LEXT21ProblemNoWealths",
    T.PROBLEM_NO_ROTATIONS: "LEXT21ProblemNoRotations",
    T.PROBLEM_EMPTY_PATTERN: "LEXT21ProblemEmptyPattern",
    T.PROBLEM_EMPTY_SLOPE: "LEXT21ProblemEmptySlope",
}
_LAYOUT_KEYS = {
    "single": "LEXT21SimLayoutSingle",
    "run": "LEXT21SimLayoutRun",
    "avenue": "LEXT21SimLayoutAvenue",
    "block": "LEXT21SimLayoutBlock",
    "piece": "LEXT21SimLayoutPiece",
}
_STATUS_KEYS = {
    T.STATUS_BASE_OVERRIDDEN: "LEXT21BadgeBaseOverridden",
    T.STATUS_BASE: "LEXT21BadgeBase",
    T.STATUS_SHADOWED: "LEXT21BadgeShadowed",
    T.STATUS_OVERRIDE: "LEXT21BadgeOverride",
    T.STATUS_PLUGIN: "LEXT21BadgePlugin",
}


def _item(labels: Sequence[str], index: int) -> str:
    return labels[index] if 0 <= index < len(labels) else str(index)


def zone_code(zone: int) -> str:
    """Short zone name, for example R-L."""
    return _item(tr.LEXT21ZoneCodes, zone)


def zone_label(zone: int) -> str:
    """Zone name in its group, for example Low in Residential."""
    return _item(tr.LEXT21ZoneLabels, zone)


def wealth_label(wealth: int) -> str:
    return _item(tr.LEXT21WealthNames, wealth)


def flip_label(value: int, short: bool = False) -> str:
    """Label of a 0xCC3E4755 value."""
    if value not in FLIP_VALUES:
        return str(value)
    return (tr.LEXT21FlipShort if short else tr.LEXT21FlipNames)[FLIP_VALUES.index(value)]


def rotations_text(mask: int) -> str:
    return "".join(str(r) for r in allowed_rotations(mask)) or "-"


def rule_text(cfg, key: str) -> str:
    """Text of one rule of *cfg*, as the T21 list column *key* shows it."""
    if key == "rot":
        return rotations_text(cfg.rotations)
    if key == "flip":
        return flip_label(cfg.flips, short=True)
    if key == "zones":
        if set(cfg.zones) >= set(ALL_ZONES):
            return tr.LEXT21ColumnAll
        return " ".join(zone_code(z) for z in sorted(set(cfg.zones)))
    if key == "wealth":
        if set(cfg.wealths) >= set(ALL_WEALTHS):
            return tr.LEXT21ColumnAll
        return ",".join(wealth_label(w) for w in sorted(set(cfg.wealths)))
    if key == "size":
        return "%dx%d" % (cfg.pattern_size, cfg.pattern_size)
    raise KeyError(key)


def rules_summary(cfg) -> str:
    """The rule columns in one line, so the search finds the text that the columns show."""
    return " ".join(rule_text(cfg, k) for k in RULE_KEYS)


def problem_text(code: str) -> str:
    """Text of a PROBLEM_* code from SC4T21Data.t21_problems."""
    return getattr(tr, _PROBLEM_KEYS[code])


def status_label(desc) -> str:
    """Badge of a T21Desc: Base, Plugin, Override and so on."""
    return getattr(tr, _STATUS_KEYS[desc.status])


def layout_label(layout: str) -> str:
    """Label of a SC4T21Sim.LAYOUTS key."""
    return getattr(tr, _LAYOUT_KEYS[layout])


def why_not_text(reason: Tuple[str, object]) -> str:
    """Text of a reason from T21Config.why_not_at."""
    kind, value = reason
    if kind == "pattern":
        return tr.LEXT21WhyPattern % value
    if kind == "zone":
        return tr.LEXT21WhyZone % zone_code(value)
    if kind == "wealth":
        return tr.LEXT21WhyWealth % wealth_label(value)
    if kind == "rotation":
        return tr.LEXT21WhyRotation % value
    if kind == "flip":
        return tr.LEXT21WhyFlip[bool(value)]
    if kind == "slope":
        return tr.LEXT21WhySlope % value
    raise KeyError(kind)
