import pytest

from sc4pimx import SC4TransitLotTools as tlt
from sc4pimx.SC4PathReader import SC4PathFile, SC4PathPoint, SC4PathSegment, point_to_lot_2d


def test_constants():
    assert tlt.TRANSIT_OBJECT_TYPE == 7
    assert tlt.DEFAULT_TRANSIT_SETTINGS == {
        "network": 0, "rotation": 0, "rep14": 0, "direction_mask": 0x00020002, "rep16": 0}
    assert tlt.ROTATION_CHOICES == [(0, "N"), (1, "E"), (2, "S"), (3, "W")]


@pytest.mark.parametrize("flag", range(4))
def test_rotation_label_names_the_edge_a_rotated_path_end_reaches(flag):
    # Tile-local lot coordinates (+y South) of each edge midpoint.
    edge_at = {(8, 0): "N", (16, 8): "E", (8, 16): "S", (0, 8): "W"}
    x, y = point_to_lot_2d(0, 0, flag, SC4PathPoint(0.0, -8.0, 0.0))

    assert dict(tlt.ROTATION_CHOICES)[flag] == edge_at[(round(x), round(y))]


def test_is_transit_object():
    assert tlt.is_transit_object([7]) is True
    assert tlt.is_transit_object([4, 7]) is False
    assert not tlt.is_transit_object([])
    assert not tlt.is_transit_object(None)


def test_ensure_transit_values_pads_the_given_list_once():
    values = [7, 1, 2]

    assert tlt.ensure_transit_values(values) == [7, 1, 2] + [0] * 13
    assert values == [7, 1, 2] + [0] * 13
    assert tlt.ensure_transit_values(values) == [7, 1, 2] + [0] * 13


def test_ensure_transit_values_leaves_other_lists_alone():
    other = [1, 2, 3]
    longer = [7] + list(range(1, 18))

    assert tlt.ensure_transit_values(other) == [1, 2, 3]
    assert other == [1, 2, 3]
    assert tlt.ensure_transit_values(longer) == [7] + list(range(1, 18))
    assert tlt.ensure_transit_values([]) == []


def test_tile_quad():
    assert tlt.tile_quad(0, 0) == [0, 0, 16, 16]
    assert tlt.tile_quad(2, 3) == [32, 48, 48, 64]
    assert tlt.tile_quad(1.9, "4") == [16, 64, 32, 80]


def test_make_transit_values_with_defaults():
    values = tlt.make_transit_values(0x1234, 1, 2)

    assert values == [
        7, 0, 0, 24 * 65536, 0, 40 * 65536,
        16 * 65536, 32 * 65536, 32 * 65536, 48 * 65536,
        0, 0x1234, 0, 0, 0x00020002, 0]
    assert tlt.quad_for_values(values) == [16.0, 32.0, 32.0, 48.0]


def test_make_transit_values_with_settings():
    settings = {"rotation": 0x13, "network": 8, "rep14": 5, "direction_mask": 0x02000200, "rep16": 9}

    values = tlt.make_transit_values(5, 0, 0, settings)

    assert values[2] == 3
    assert values[11:] == [5, 8, 5, 0x02000200, 9]
    assert settings["rotation"] == 0x13


def test_missing_settings_fall_back_to_the_defaults():
    assert tlt.make_transit_values(5, 0, 0, {}) == tlt.make_transit_values(5, 0, 0)


def test_negative_tile_is_stored_unsigned_and_read_back_signed():
    values = tlt.make_transit_values(1, -1, -2)

    assert values[6:10] == [0xFFF00000, 0xFFE00000, 0, 0xFFF00000]
    assert tlt.quad_for_values(values) == [-16.0, -32.0, 0.0, -16.0]
    assert tlt.cached_transit(values)[:2] == [-1, -2]


def test_cached_transit():
    settings = {"rotation": 2, "network": 8, "rep14": 5, "direction_mask": 0x02000200, "rep16": 9}
    values = tlt.make_transit_values(77, 3, 4, settings)

    assert tlt.cached_transit(values) == [3, 4, 2, (8, 0), 0x02000200, 77, 5, 9]


def test_cached_transit_of_a_short_list_does_not_change_it():
    values = [7, 0, 1, 24 * 65536, 0, 8 * 65536]

    assert tlt.cached_transit(values) == [1, 0, 1, (0, 0), 0, 0, 0, 0]
    assert values == [7, 0, 1, 24 * 65536, 0, 8 * 65536]


def test_remove_cached_transit_removes_every_match_and_nothing_else():
    keep = tlt.cached_transit(tlt.make_transit_values(2, 0, 0))
    short = [0, 0, 0, (0, 0), 0]
    gone = tlt.cached_transit(tlt.make_transit_values(1, 0, 0))
    cache = [gone, keep, short, list(gone)]

    tlt.remove_cached_transit(cache, 1)
    assert cache == [keep, short]

    tlt.remove_cached_transit(cache, 1)
    assert cache == [keep, short]

    empty = []
    tlt.remove_cached_transit(empty, 1)
    assert empty == []


@pytest.mark.parametrize(
    "value, text",
    [(0, "0x00000000"), (0xAB, "0x000000AB"), (0xFFFFFFFF, "0xFFFFFFFF"),
     (-1, "0xFFFFFFFF"), (0x100000001, "0x00000001")],
)
def test_format_hex32(value, text):
    assert tlt.format_hex32(value) == text


def test_mask_and_network_labels():
    assert tlt.mask_label(0) == "Parking lot"
    assert tlt.mask_label(0x02000200) == "North-south"
    assert tlt.mask_label(0x02020202) == "4-way intersection"
    assert tlt.mask_label(0x12345678) == "0x12345678"
    assert tlt.network_label(0) == "Road"
    assert tlt.network_label(12) == "Ground highway"
    assert tlt.network_label(13) == "Network 13"


def tex_with(info):
    return [0, 0, 0, (0, 0), 0, 1, 0, 0, info]


def two_path_file(warnings=()):
    segment = SC4PathSegment(
        name="", comments=(), transport=1, path_number=0, entry_side=255,
        exit_side=255, junction_key=0, points=())
    return SC4PathFile(
        version="1.2", normal_count=2, stop_count=0, terrain_key=0,
        paths=(segment, segment), warnings=warnings)


def test_transit_path_status_without_path_information():
    assert tlt.transit_path_status([]) == ""
    assert tlt.transit_path_status(tex_with(None)[:8]) == ""
    assert tlt.transit_path_status(tex_with("text")) == ""
    assert tlt.transit_path_status(tex_with({})) == ""
    assert tlt.transit_path_status(tex_with({"iid": 0})) == "No SC4Path ID"


def test_transit_path_status_of_a_path_id():
    assert tlt.transit_path_status(tex_with({"iid": 0x1234})) == "SC4Path 0x00001234: missing"
    assert tlt.transit_path_status(tex_with({"iid": 0x1234, "error": "bad"})) == "SC4Path 0x00001234: bad"
    assert tlt.transit_path_status(
        tex_with({"iid": 0x1234, "path_file": two_path_file()})) == "SC4Path 0x00001234: 2 paths, 0 stops"
    assert tlt.transit_path_status(
        tex_with({"iid": 1, "path_file": two_path_file(("a",))})) == "SC4Path 0x00000001: 2 paths, 0 stops (1 warning)"
    assert tlt.transit_path_status(
        tex_with({"iid": 1, "path_file": two_path_file(("a", "b"))})) == "SC4Path 0x00000001: 2 paths, 0 stops (2 warnings)"
