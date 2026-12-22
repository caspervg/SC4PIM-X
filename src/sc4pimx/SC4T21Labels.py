"""Translated labels of the T21 rules."""
from __future__ import annotations

from typing import Sequence, Tuple

from . import SC4T21Data as T
from . import translation as tr

# The rule columns of the T21 list, in the order of the summary.
RULE_KEYS = ('rot', 'flip', 'zones', 'wealth', 'size')
_PROBLEM_KEYS = {
    T.PROBLEM_TILE_ZERO: 'LEXT21ProblemTileZero',
    T.PROBLEM_SIZE_ZERO: 'LEXT21SimSizeZero',
    T.PROBLEM_SIZE_LARGE: 'LEXT21ProblemSizeLarge',
    T.PROBLEM_SHADOWED: 'LEXT21ProblemShadowed',
    T.PROBLEM_NO_ZONES: 'LEXT21ProblemNoZones',
    T.PROBLEM_NO_WEALTHS: 'LEXT21ProblemNoWealths',
    T.PROBLEM_NO_ROTATIONS: 'LEXT21ProblemNoRotations',
    T.PROBLEM_EMPTY_PATTERN: 'LEXT21ProblemEmptyPattern',
    T.PROBLEM_EMPTY_SLOPE: 'LEXT21ProblemEmptySlope',
}
_STATUS_KEYS = {
    T.STATUS_BASE_OVERRIDDEN: 'LEXT21BadgeBaseOverridden',
    T.STATUS_BASE: 'LEXT21BadgeBase',
    T.STATUS_SHADOWED: 'LEXT21BadgeShadowed',
    T.STATUS_OVERRIDE: 'LEXT21BadgeOverride',
    T.STATUS_PLUGIN: 'LEXT21BadgePlugin',
}


def _item(labels: Sequence[str], index: int) -> str:
    return labels[index] if 0 <= index < len(labels) else str(index)


def zone_code(zone: int) -> str:
    return _item(tr.LEXT21ZoneCodes, zone)


def zone_label(zone: int) -> str:
    return _item(tr.LEXT21ZoneLabels, zone)


def wealth_label(wealth: int) -> str:
    return _item(tr.LEXT21WealthNames, wealth)


def flip_label(value: int, short: bool = False) -> str:
    if value not in T.FLIP_VALUES:
        return str(value)
    return (tr.LEXT21FlipShort if short else tr.LEXT21FlipNames)[T.FLIP_VALUES.index(value)]


def rotations_text(mask: int) -> str:
    return ''.join(map(str, T.allowed_rotations(mask))) or '-'


def rule_text(cfg, key: str) -> str:
    """Text of the T21 list column *key*."""
    if key == 'rot':
        return rotations_text(cfg.rotations)
    if key == 'flip':
        return flip_label(cfg.flips, short=True)
    if key == 'zones':
        if set(cfg.zones) >= set(T.ALL_ZONES):
            return tr.LEXT21ColumnAll
        return ' '.join(zone_code(z) for z in sorted(set(cfg.zones)))
    if key == 'wealth':
        if set(cfg.wealths) >= set(T.ALL_WEALTHS):
            return tr.LEXT21ColumnAll
        return ','.join(wealth_label(w) for w in sorted(set(cfg.wealths)))
    if key == 'size':
        return '%dx%d' % (cfg.pattern_size, cfg.pattern_size)
    raise KeyError(key)


def rules_summary(cfg) -> str:
    """All rule columns, so that a search finds the text they show."""
    return ' '.join(rule_text(cfg, key) for key in RULE_KEYS)


def problem_text(code: str) -> str:
    return getattr(tr, _PROBLEM_KEYS[code])


def status_label(desc) -> str:
    return getattr(tr, _STATUS_KEYS[desc.status])


def layout_label(layout: str) -> str:
    """Label of a SC4T21Sim.LAYOUTS key."""
    return getattr(tr, 'LEXT21SimLayout' + {'single': 'Single', 'run': 'Run', 'avenue': 'Avenue', 'block': 'Block',
                                            'piece': 'Piece'}[layout])


def why_not_text(reason: Tuple[str, object]) -> str:
    """Text of a T21Config.why_not_at reason."""
    kind, value = reason
    if kind == 'flip':
        return tr.LEXT21WhyFlip[bool(value)]
    if kind == 'zone':
        value = zone_code(value)
    elif kind == 'wealth':
        value = wealth_label(value)
    keys = {'pattern': 'Pattern', 'zone': 'Zone', 'wealth': 'Wealth', 'rotation': 'Rotation', 'slope': 'Slope'}
    return getattr(tr, 'LEXT21Why' + keys[kind]) % value
