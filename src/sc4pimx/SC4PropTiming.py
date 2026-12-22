"""Prop time-of-day and simulator-date rules."""
from __future__ import annotations

import datetime
from dataclasses import dataclass

PROP_TIME_OF_DAY = 0x4A149631
PROP_DATE_START = 0xCA7515CC
PROP_DATE_DURATION = 0x4A764564
PROP_DATE_INTERVAL = 0x0A751675
PROP_RANDOM_CHANCE = 0x4A751AD5

MAIN_SIMULATOR_TGI = (0x6534284A, 0xE7E2C2DB, 0xE9590E52)
NIGHT_BEGIN = 0x09B73421
NIGHT_END = 0x09B73422
# Hours of the Maxis Main Simulator exemplar, used when the loaded one gives none.
MAXIS_NIGHT_BEGIN = 20
MAXIS_NIGHT_END = 1


@dataclass(frozen=True)
class PropTemporalState:
    active: bool
    has_time_rule: bool = False
    has_date_rule: bool = False
    time_active: bool = True
    date_active: bool = True
    random_chance: int | None = None


def _values(exemplar, prop_id):
    if exemplar is None:
        return None
    try:
        return exemplar.GetProp(prop_id)
    except Exception:
        return None


def _first(exemplar, prop_id):
    values = _values(exemplar, prop_id)
    return values[0] if values else None


def is_wrapped_range(value, start, end, modulus):
    """value in the half-open [start, end), which may wrap."""
    value, start, end = (float(x) % modulus for x in (value, start, end))
    return (value - start) % modulus < (end - start) % modulus


def is_night(minutes, begin=MAXIS_NIGHT_BEGIN, end=MAXIS_NIGHT_END):
    """The game's test on whole hours."""
    return is_wrapped_range((int(minutes) // 60) % 24, int(begin), int(end), 24)


def effective_night_hours(virtual_dat):
    """(begin, end) night hours of the winning Main Simulator exemplar."""
    hours = [MAXIS_NIGHT_BEGIN, MAXIS_NIGHT_END]
    if virtual_dat is None:
        return tuple(hours)
    entry = exemplar = None
    temporary = False
    try:
        entry = virtual_dat.getEntry(*MAIN_SIMULATOR_TGI)
        exemplar = getattr(entry, 'exemplar', None) if entry is not None else None
        if entry is not None and exemplar is None:
            # The loader releases this exemplar; parse it here and release it again.
            from .SC4DatTools import SC4Exemplar

            entry.read_file(None, True, True)
            exemplar = SC4Exemplar(entry, virtual_dat)
            temporary = True
        for i, prop_id in enumerate((NIGHT_BEGIN, NIGHT_END)):
            raw = _first(exemplar, prop_id)
            if raw is not None and 0 <= int(raw) < 24:
                hours[i] = int(raw)
    except Exception:
        pass
    finally:
        if temporary:
            try:
                exemplar.free()
            except Exception:
                pass
            entry.rawContent = entry.content = None
    return tuple(hours)


def _date_rule(exemplar, preview_date):
    """(has a rule, active). A partial or malformed schedule stays active."""
    try:
        start, duration, interval = (exemplar.GetProp(p) for p in
                                     (PROP_DATE_START, PROP_DATE_DURATION, PROP_DATE_INTERVAL))
    except Exception:
        return False, True
    if not (start or duration or interval):
        return False, True
    if not start or len(start) < 2 or not duration:
        return True, True
    try:
        # Month and day only: one non-leap ring, so December spans reach into January.
        first = datetime.date(1, int(start[0]), int(start[1]))
        active_days = int(duration[0])
        current = datetime.date(1, preview_date.month, preview_date.day)
    except (TypeError, ValueError, IndexError, OverflowError):
        return True, True
    if active_days <= 0:
        return True, True
    elapsed = (current - first).days % 365
    try:
        repeat = int(interval[0]) if interval else 0
    except (TypeError, ValueError, IndexError):
        repeat = 0
    return True, (elapsed % repeat if repeat > 0 else elapsed) < active_days


def prop_temporal_state(exemplar, preview_date, minutes):
    """Time and date visibility of a prop. The random chance is reported, not rolled."""
    hours = _values(exemplar, PROP_TIME_OF_DAY)
    has_time = bool(hours and len(hours) >= 2)
    time_active = True
    if has_time:
        start, end = float(hours[0]), float(hours[1])
        if start or end:
            time_active = is_wrapped_range(float(minutes) / 60.0, start, end, 24.0)
    if not isinstance(preview_date, datetime.date):
        preview_date = datetime.date(1, 1, 1)
    has_date, date_active = _date_rule(exemplar, preview_date)
    chance = _first(exemplar, PROP_RANDOM_CHANCE)
    try:
        chance = max(0, min(100, int(chance))) if chance is not None else None
    except (TypeError, ValueError):
        chance = None
    return PropTemporalState(time_active and date_active, has_time, has_date, time_active, date_active, chance)


def _rules_unmet(state):
    return (state.has_time_rule or state.has_date_rule) and not state.active


def timer_hides_prop(state, state_count):
    """A prop with one model state disappears while its timer rules are off."""
    return state_count < 2 and _rules_unmet(state)


def timer_state_index(state, state_count):
    """State 1 is the dormant model, shown while any timer rule is unmet."""
    return 1 if state_count >= 2 and _rules_unmet(state) else 0


def clamp_date(month, day):
    """The preview date in a non-leap year, with month and day clamped."""
    month = max(1, min(12, int(month)))
    last = (31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31)[month - 1]
    return datetime.date(1, month, max(1, min(last, int(day))))
