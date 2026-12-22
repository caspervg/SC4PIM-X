from types import SimpleNamespace

import pytest

from sc4pimx.SC4TransitPresets import apply_overrides, has_transit_presets

SWITCH = 0xE90E25A1
COST = 0xE90E25A2
CAPACITY = 0xE90E25A3


def catalogue():
    def prop(prop_id, name, kind, count):
        return SimpleNamespace(ID=prop_id, Name=name, Type=kind, Count=count)

    return SimpleNamespace(properties={
        SWITCH: prop(SWITCH, "Switch", "Uint8", -4),
        COST: prop(COST, "Cost", "Float32", 1),
        CAPACITY: prop(CAPACITY, "Capacity", "Float32", 1),
    })


def switch_line(*rows):
    values = [byte for row in rows for byte in row]
    body = ",".join("0x%02x" % byte for byte in values)
    return '0xe90e25a1:{"Switch"}=Uint8:%d:(%s)' % (len(values), body)


COST_LINE = '0xe90e25a2:{"Cost"}=Float32:0:(0.3)'
CAPACITY_LINE = '0xe90e25a3:{"Capacity"}=Float32:0:(500)'
OTHER_LINE = '0xaa1dd396:{"OccupantGroups"}=Uint32:1:(0x00001301)'
ROWS = (
    (0x81, 0xF0, 0, 0),
    (0x81, 0xF0, 7, 0),
    (0x81, 0xF0, 7, 7),
    (0x82, 0xF0, 7, 7),
    (0x81, 0xF0, 1, 1),
)


def test_shipped_registry_has_presets():
    assert has_transit_presets(catalogue()) is True


def test_without_overrides_the_lines_are_returned_unchanged():
    lines = [OTHER_LINE, switch_line(*ROWS), COST_LINE, "not a property line", CAPACITY_LINE]
    given = list(lines)

    assert apply_overrides(catalogue(), given, None, False, None, None) == lines
    assert apply_overrides(catalogue(), [], None, False, None, None) == []
    assert given == lines


@pytest.mark.parametrize("mask", [0x50, 0xA0])
def test_orientation_rewrites_only_the_through_network_rows(mask):
    result = apply_overrides(catalogue(), [switch_line(*ROWS), COST_LINE], mask, False, None, None)

    assert result == [
        switch_line(ROWS[0], ROWS[1], (0x81, mask, 7, 7), (0x82, mask, 7, 7), ROWS[4]),
        COST_LINE,
    ]


def test_orientation_without_through_traffic_keeps_the_rows():
    line = switch_line((0x81, 0xF0, 0, 0), (0x81, 0xF0, 2, 0))

    assert apply_overrides(catalogue(), [line], 0x50, False, None, None) == [line]


def test_subway_walk_rows_are_added_once():
    line = switch_line((0x81, 0xF0, 2, 0))
    expected = switch_line((0x81, 0xF0, 2, 0), (0x81, 0xF0, 6, 0), (0x82, 0xF0, 0, 6))

    once = apply_overrides(catalogue(), [line], None, True, None, None)
    twice = apply_overrides(catalogue(), once, None, True, None, None)

    assert once == [expected]
    assert twice == [expected]


def test_only_the_missing_subway_direction_is_added():
    line = switch_line((0x81, 0xA0, 0, 6))

    assert apply_overrides(catalogue(), [line], None, True, None, None) == [
        switch_line((0x81, 0xA0, 0, 6), (0x82, 0xF0, 0, 6))]


def test_switch_overrides_do_not_invent_a_switch_line():
    assert apply_overrides(catalogue(), [OTHER_LINE], 0x50, True, None, None) == [OTHER_LINE]


def test_cost_and_capacity_replace_existing_lines_in_place():
    result = apply_overrides(
        catalogue(), [CAPACITY_LINE, OTHER_LINE, COST_LINE], None, False, 0.0, 1200)

    assert result == [
        '0xe90e25a3:{"Capacity"}=Float32:0:(1200.0)',
        OTHER_LINE,
        '0xe90e25a2:{"Cost"}=Float32:0:(0.0)',
    ]


def test_cost_and_capacity_are_appended_when_missing():
    assert apply_overrides(catalogue(), [OTHER_LINE], None, False, 0.5, None) == [
        OTHER_LINE, '0xe90e25a2:{"Cost"}=Float32:0:(0.5)']
    assert apply_overrides(catalogue(), [], None, False, None, 0) == [
        '0xe90e25a3:{"Capacity"}=Float32:0:(0.0)']
