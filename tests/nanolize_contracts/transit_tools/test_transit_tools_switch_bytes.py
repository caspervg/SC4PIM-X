import pytest

from sc4pimx import SC4TransitSwitchTools as tsw


def row_fields(row):
    return (row.art, row.edges, row.frm, row.to, row.expert, row.as_bytes())


def test_property_ids():
    assert tsw.PROP_TRANSIT_SWITCH_POINT == 0xE90E25A1
    assert tsw.PROP_TRANSIT_SWITCH_ENTRY_COST == 0xE90E25A2
    assert tsw.PROP_TRANSIT_SWITCH_TRAFFIC_CAPACITY == 0xE90E25A3


def test_decode_splits_rows_and_round_trips():
    values = [0x81, 0xF0, 0x00, 0x02, 0x82, 0x00, 0x08, 0x08]
    rows = tsw.decode_switch_array(values)

    assert [row_fields(row) for row in rows] == [
        (0x81, 0xF0, 0, 2, False, (0x81, 0xF0, 0, 2)),
        (0x82, 0x00, 8, 8, False, (0x82, 0x00, 8, 8)),
    ]
    assert tsw.encode_switch_array(rows) == values
    assert tsw.encode_switch_array(reversed(rows)) == values[4:] + values[:4]


def test_decode_and_encode_of_nothing():
    assert tsw.decode_switch_array([]) == []
    assert tsw.encode_switch_array([]) == []


@pytest.mark.parametrize(
    "row",
    [
        (0x80, 0xF0, 0, 0),
        (0x83, 0xF0, 0, 0),
        (0x81, 0x08, 0, 0),
        (0x81, 0xF1, 0, 0),
        (0x81, 0xF0, 9, 0),
        (0x81, 0xF0, 0, 9),
    ],
)
def test_unrecognised_byte_marks_row_expert_and_keeps_it(row):
    rows = tsw.decode_switch_array(row)

    assert [r.expert for r in rows] == [True]
    assert tsw.encode_switch_array(rows) == list(row)


def test_decode_masks_to_bytes_and_drops_a_trailing_partial_row():
    rows = tsw.decode_switch_array(iter([0x181, 0x1A0, 0x101, -255, 0x82, 0xF0, 0x00]))

    assert [row_fields(row) for row in rows] == [(0x81, 0xA0, 1, 1, False, (0x81, 0xA0, 1, 1))]
    assert tsw.decode_switch_array([0x81, 0xF0, 0x00]) == []


def test_format_switch_bytes():
    assert tsw.format_switch_bytes([]) == ""
    assert tsw.format_switch_bytes([0x81]) == "0x81"
    assert tsw.format_switch_bytes(iter([0, 10, 255, 0x1AB, -1])) == "0x00,0x0A,0xFF,0xAB,0xFF"


@pytest.mark.parametrize(
    "text, expected",
    [
        ("", []),
        (" \n\t ", []),
        (",;, ", []),
        ("0x00,0xff,0XAB,10", [0, 255, 0xAB, 0x10]),
        ("81;f0\t00\n02,82 A0,,05 ; 05,", [0x81, 0xF0, 0, 2, 0x82, 0xA0, 5, 5]),
    ],
)
def test_parse_switch_text(text, expected):
    assert tsw.parse_switch_bytes_text(text) == expected


@pytest.mark.parametrize(
    "text, message",
    [
        ("81,F0,zz,00", "Invalid byte token: zz"),
        ("81,F0,100,00", "Byte value must be between 0x00 and 0xFF: 100"),
        ("81,F0,-1,00", "Byte value must be between 0x00 and 0xFF: -1"),
        ("81", "Byte count must be a multiple of 4."),
        ("81 F0 00 00 82", "Byte count must be a multiple of 4."),
    ],
)
def test_parse_switch_text_rejects(text, message):
    with pytest.raises(ValueError) as caught:
        tsw.parse_switch_bytes_text(text)

    assert str(caught.value) == message
