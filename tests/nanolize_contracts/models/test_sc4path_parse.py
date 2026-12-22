"""parse_sc4path, its records, and the tile-to-lot coordinate transforms."""
import sys

import pytest

from sc4pimx.SC4PathReader import (
    SC4PATH_GIDS,
    SC4PATH_MODEL_GID,
    SC4PATH_TEXTURE_GID,
    SC4PATH_TYPE,
    TRANSPORT_LABELS,
    TRANSPORT_TYPES,
    SC4PathFile,
    SC4PathParseError,
    SC4PathPoint,
    SC4PathSegment,
    SC4StopPoint,
    parse_sc4path,
    point_to_lot_2d,
    point_to_lot_3d,
    rotate_local_point,
)


def lines(*values):
    return "\n".join(values) + "\n"


def one_path(entry_side, exit_side, start, end, version="1.0"):
    counts = ("1", "0") if version == "1.0" else ("1", "0", "0")
    return lines("SC4PATHS", version, *counts, "1", "1", str(entry_side), str(exit_side), "2", start, end)


FULL = lines(
    "SC4PATHS", "1.2", "1", "1", "0x10",
    "-- first note",
    "",
    "--  Car_3_1  ",
    "1", "4", "3", "1", "1", "2",
    " 2.5 , -8 , 0 ",
    "2.5,8,1.5",
    "-- stop_car",
    "2", "1", "0", "1", "255",
    "-1.5,7.25,0.5",
)

EXPECTED = SC4PathFile(
    version="1.2",
    normal_count=1,
    stop_count=1,
    terrain_key=16,
    paths=(SC4PathSegment(
        name="Car_3_1", comments=("first note", "Car_3_1"), transport=1, path_number=4,
        entry_side=3, exit_side=1, junction_key=1,
        points=(SC4PathPoint(2.5, -8.0, 0.0, 15), SC4PathPoint(2.5, 8.0, 1.5, 16)),
        line_no=9,
    ),),
    stops=(SC4StopPoint(
        name="stop_car", comments=("stop_car",), drive_side=2, transport=1, path_number=0,
        entry_side=1, exit_side=255, point=SC4PathPoint(-1.5, 7.25, 0.5, 23), line_no=18,
    ),),
    warnings=(),
)


@pytest.mark.parametrize("data", [
    FULL,
    FULL.encode("ascii"),
    FULL.replace("\n", "\r\n"),
    FULL.replace("\n", "\r").encode("ascii"),
])
def test_every_field_is_read_from_text_or_bytes_with_any_line_ending(data):
    path_file = parse_sc4path(data)

    assert path_file == EXPECTED
    assert path_file.has_paths is True


def test_bytes_are_latin_1_and_the_header_ignores_case():
    path_file = parse_sc4path(b"sc4Paths\n1.0\n1\n0\n-- caf\xe9\n1\n0\n255\n255\n1\n0,0,0\n")

    assert path_file.paths[0].name == "caf\xe9"


@pytest.mark.parametrize("data", [
    lines("SC4PATHS", "1.0", "0", "5"),
    lines("SC4PATHS", "1.1", "0", "0", "5"),
    lines("SC4PATHS", "1.2", "-1", "-2", "5"),
])
def test_a_file_without_paths(data):
    path_file = parse_sc4path(data)

    assert path_file.paths == ()
    assert path_file.stops == ()
    assert path_file.terrain_key == 5
    assert path_file.warnings == ()
    assert path_file.has_paths is False


def test_version_1_0_has_no_stop_count_and_no_junction_key():
    path_file = parse_sc4path(one_path(3, 1, "0,-8,0", "0,8,0"))

    assert (path_file.version, path_file.stop_count, path_file.terrain_key) == ("1.0", 0, 0)
    assert path_file.paths[0].junction_key == 0
    assert path_file.paths[0].name == ""
    assert path_file.paths[0].comments == ()


def test_stops_alone_count_as_paths():
    path_file = parse_sc4path(lines("SC4PATHS", "1.1", "0", "1", "0", "1", "2", "3", "0", "2", "0,0,0"))

    assert path_file.has_paths is True
    assert path_file.stops[0].transport == 2


def test_an_unsupported_version_is_read_like_1_1_with_a_warning():
    path_file = parse_sc4path(lines("SC4PATHS", "2.0", "0", "0", "0"))

    assert path_file.version == "2.0"
    assert path_file.warnings == ("Line 2: unsupported SC4Path version 2.0",)


@pytest.mark.parametrize("data, message", [
    ("", "Missing SC4PATHS header"),
    ("-- only a comment\n\n", "Missing SC4PATHS header"),
    ("\nNOTPATHS\n", "Line 2: expected SC4PATHS header"),
    ("SC4PATHS\n", "Missing path version"),
    ("SC4PATHS\n1.0\n", "Missing normal path count"),
    ("SC4PATHS\n1.1\n0\n", "Missing stop path count"),
    ("SC4PATHS\n1.0\n0\n", "Missing terrain variance key"),
    ("SC4PATHS\n1.0\nmany\n0\n", "Line 3: invalid normal path count: many"),
    ("SC4PATHS\n1.0\n1\n0\n", "Missing transport type"),
    ("SC4PATHS\n1.0\n1\n0\ncar\n", "Line 5: invalid transport type: car"),
    ("SC4PATHS\n1.0\n1\n0\n1\n0\n3\n1\n1\n", "Missing path point"),
    ("SC4PATHS\n1.0\n1\n0\n1\n0\n3\n1\n1\n1,2\n", "Line 10: invalid coordinate: 1,2"),
    ("SC4PATHS\n1.0\n1\n0\n1\n0\n3\n1\n1\n1,2,z\n", "Line 10: invalid coordinate: 1,2,z"),
    ("SC4PATHS\n1.1\n0\n1\n0\nleft\n", "Line 6: invalid stop drive side: left"),
    ("SC4PATHS\n1.1\n0\n1\n0\n1\n1\n0\n1\n255\n", "Missing stop point"),
])
def test_a_broken_file_raises_with_the_place(data, message):
    with pytest.raises(SC4PathParseError) as error:
        parse_sc4path(data)

    assert str(error.value) == message
    assert isinstance(error.value, ValueError)


@pytest.mark.parametrize("side, inside, outside, edge", [
    (0, "-7.7,0,0", "-7.6,0,0", "x = -8"),
    (1, "0,7.7,0", "0,7.6,0", "y = +8"),
    (2, "7.7,0,0", "7.6,0,0", "x = +8"),
    (3, "0,-7.7,0", "0,-7.6,0", "y = -8"),
])
def test_ends_must_lie_within_the_tolerance_of_their_edge(side, inside, outside, edge):
    assert parse_sc4path(one_path(side, side, inside, inside)).warnings == ()
    assert parse_sc4path(one_path(side, side, outside, outside)).warnings == (
        "Line 10: Entry point does not touch %s edge" % edge,
        "Line 11: Exit point does not touch %s edge" % edge,
    )


def test_side_255_is_not_checked_and_unknown_sides_are_reported():
    assert parse_sc4path(one_path(255, 255, "0,0,0", "0,0,0")).warnings == ()
    assert parse_sc4path(one_path(4, 9, "0,0,0", "0,0,0")).warnings == (
        "Line 5: unknown entry side 4",
        "Line 5: unknown exit side 9",
    )


def test_warnings_for_extra_values_empty_paths_and_repeated_zero_numbers():
    empty = ("1", "0", "3", "1", "0")
    other_number = ("1", "1", "3", "1", "0")
    path_file = parse_sc4path(lines(
        "SC4PATHS", "1.0", "4", "0", *empty, *empty, *other_number, *other_number, "-- note", "99", "100"))

    assert path_file.warnings == (
        "Line 26: extra value after expected paths: 99",
        "Line 5: path has no plotting points",
        "Line 10: path has no plotting points",
        "Line 15: path has no plotting points",
        "Line 20: path has no plotting points",
        "Line 10: duplicate zero path number for transport 1 entry 3 exit 1",
    )
    assert len(path_file.paths) == 4


def test_type_group_and_transport_constants():
    assert SC4PATH_TYPE == 0x296678F7
    assert SC4PATH_MODEL_GID == 0xA966883F
    assert SC4PATH_TEXTURE_GID == 0x69668828
    assert SC4PATH_GIDS == (0xA966883F, 0x69668828)
    labels = ("Car", "Sim", "Train", "Subway", "Unused", "Elevated train", "Monorail")
    assert TRANSPORT_TYPES == tuple(enumerate(labels, 1))
    assert TRANSPORT_LABELS == dict(enumerate(labels, 1))


@pytest.mark.parametrize("orientation, x, y", [
    (0, -2.0, -5.0),
    (1, 5.0, -2.0),
    (2, 2.0, 5.0),
    (3, -5.0, 2.0),
    (4, -2.0, -5.0),
    (7, -5.0, 2.0),
    (-1, -5.0, 2.0),
])
def test_points_turn_clockwise_with_the_orientation(orientation, x, y):
    point = SC4PathPoint(2.0, -5.0, 3.5, 12)

    assert rotate_local_point(point, orientation) == SC4PathPoint(x, y, 3.5, 12)
    assert point_to_lot_2d(2, 3, orientation, point) == pytest.approx((40.0 + x, 56.0 + y))
    assert point_to_lot_3d(2, 3, orientation, point) == pytest.approx((40.0 + x, 3.65, 56.0 + y))
    assert point_to_lot_3d(2, 3, orientation, point, lift=0.0) == pytest.approx((40.0 + x, 3.5, 56.0 + y))
    assert point_to_lot_3d(0, 0, orientation, point, 1.0) == pytest.approx((8.0 + x, 4.5, 8.0 + y))


def test_parsing_does_not_import_wx():
    assert parse_sc4path(FULL) == EXPECTED

    # wx may be loaded already, so import afresh with wx made unimportable.
    def ours(name):
        return name.split(".")[0] in ("wx", "sc4pimx")

    saved = {name: module for name, module in sys.modules.items() if ours(name)}
    for name in saved:
        del sys.modules[name]
    sys.modules["wx"] = None  # "import wx" now raises ImportError
    try:
        from sc4pimx.SC4PathReader import parse_sc4path as fresh_parse

        assert [path.name for path in fresh_parse(FULL).paths] == ["Car_3_1"]
    finally:
        for name in [name for name in sys.modules if ours(name)]:
            del sys.modules[name]
        sys.modules.update(saved)
