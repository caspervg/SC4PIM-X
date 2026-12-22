import struct

import pytest

from sc4pimx import QFS
from sc4pimx import SC4NetworkRules as R
from sc4pimx.SC4DatTools import SC4Entry

PIECE = """\
[HighwayIntersectionInfo_0x1]
CellLayout=AB+.<
CellLayout=c...
CellLayout=^...
CheckType = A - road:0x02000200
CheckType = B - road:0x02000200,0x0000FF00 rail:0x00020002
CheckType = c - avenue:0x00020000 check
AutoTileBase = 0x5C000000
PlaceQueryID = 0x1234ABCD
Piece = 0.0, 0.0, 0, 0, 0x5D000000
PreviewEffect = preview_road
"""


def section_text(number, *lines):
    return "[HighwayIntersectionInfo_%s]\n%s\n" % (number, "\n".join(lines))
LTEXT_TYPE = 0x2026960B
RUL1 = {"roadrail": [(0x02000200, 0x00020002, 0x5D300000, 1, True)]}


def test_constants_name_the_networks_and_the_rul_files():
    assert (R.RUL_TYPE, R.RUL_GROUP) == (0x0A5BCF4B, 0xAA5BCF57)
    assert (R.RUL0_IID, R.RUL1_IID) == (0x10000000, 0x10000001)
    assert R.PIECE_NAME_GROUP == 0x2A592FD1
    assert (R.FLEX_AUTO_TILE_BASE, R.FLIP) == (0x55387000, 0x80)
    names = ["road", "rail", "highway", "street", "pipe", "powerline", "avenue",
             "subway", "lightrail", "monorail", "onewayroad", "dirtroad", "groundhighway"]
    assert R.NET_INDEX == {name: number for number, name in enumerate(names)}
    assert R.AVENUE == 6
    assert R.BASE_STRAIGHT == {0: 0x00004B00, 1: 0x5D540000, 3: 0x05004B00, 8: 0x08031500,
                               9: 0x0D031500, 10: 0x09004B00, 11: 0x57000000}


@pytest.mark.parametrize("rotflip, turns, expected", [
    (0, 0, 0), (0, 1, 1), (3, 1, 0), (0, -1, 3), (1, 6, 3),
    (0x80, 1, 0x83), (0x81, 1, 0x80), (0x83, -1, 0x80), (0x82, 4, 0x82),
])
def test_turn_counts_flipped_tiles_the_other_way(rotflip, turns, expected):
    assert R.turn(rotflip, turns) == expected


@pytest.mark.parametrize("rotflip, expected", [
    (0, 0x81), (1, 0x82), (2, 0x83), (3, 0x80), (0x80, 3), (0x81, 0), (0x82, 1), (0x83, 2),
])
def test_transpose_rotflip_toggles_the_flip(rotflip, expected):
    assert R.transpose_rotflip(rotflip) == expected


@pytest.mark.parametrize("turns, expected", [
    (0, 0x04030201), (1, 0x03020104), (2, 0x02010403), (3, 0x01040302),
    (4, 0x04030201), (-1, 0x01040302), (5, 0x03020104),
])
def test_rotate_edges_moves_the_bytes_clockwise(turns, expected):
    assert R.rotate_edges(0x04030201, turns) == expected


def test_transpose_edges_swaps_west_with_north_and_east_with_south():
    assert R.transpose_edges(0) == 0
    assert R.transpose_edges(0xFFFFFFFF) == 0xFFFFFFFF
    assert R.transpose_edges(0x04030201) == 0x03040102


def test_parse_rul0_reads_every_key_of_a_piece():
    rule = R.parse_rul0(PIECE).rules[1]

    assert rule.id == 1
    assert rule.auto_tile_base == 0x5C000000
    assert rule.place_query_id == 0x1234ABCD
    assert rule.piece_model == 0x5D000000
    assert rule.preview_effect == "preview_road"
    # The column of "^" and the row of "<" are the cursor cell. "c" is a check cell: a stub.
    assert rule.cells == {(0, 0): (0x000, 0), (1, 0): (0x100, 0), (2, 0): (0x200, 0)}
    assert rule.symbols == {(0, 0): "A", (1, 0): "B", (0, 1): "c"}
    assert [(n.net, n.edges, n.mask) for n in rule.check_types["B"].nets] == [
        (0, 0x02000200, 0x0000FF00), (1, 0x00020002, 0xFFFFFFFF)]
    assert rule.nets_at((0, 0)) == [0]
    assert rule.nets_at((1, 0)) == [0, 1]
    assert rule.nets_at((0, 1)) == [6]
    assert rule.nets_at((2, 0)) == []  # a "+" cell has no letter
    assert rule.nets_at((9, 9)) == []
    assert [(rule.check_types[s].check, rule.check_types[s].optional, rule.check_types[s].occupied)
            for s in "ABc"] == [(False, False, True), (False, False, True), (True, False, False)]


def test_parse_rul0_of_text_without_pieces_is_empty():
    for text in ("", "; only a comment\n", "[Other]\nA=1\n"):
        rul0 = R.parse_rul0(text)
        assert (rul0.rules, rul0.rings, rul0.add_types) == ({}, [], [])


def test_parse_rul0_applies_copyfrom_and_transforms_in_file_order():
    text = (
        section_text("0x1", "CellLayout=AB<", "CellLayout=^..", "CheckType = A - road:0x00000200",
                 "CheckType = B - rail:0x00000002")
        + section_text("0x2", "CopyFrom = 0x1", "Translate = 1, 2", "Rotate = 1")
        + section_text("0x3", "CopyFrom = 0x1", "Rotate = 1", "Translate = 1, 2")
        + section_text("0x4", "CopyFrom = 0x1", "Transpose = 0", "Translate = 5")
        + section_text("0x5", "CopyFrom = 0x99")
        + section_text("0x6", "CopyFrom = 0x1", "CheckType = A - street:0x00000200")
        + section_text("0x7", "CopyFrom = 0x1", "CellLayout=A<", "CellLayout=^",
                   "CheckType = A - street:0x00000200")
    )
    rules = R.parse_rul0(text).rules

    assert sorted(rules) == [1, 2, 3, 4, 5, 6, 7]
    assert rules[2].cells == {(-2, 1): (0x000, 1), (-2, 2): (0x100, 1)}
    assert rules[3].cells == {(1, 2): (0x000, 1), (1, 3): (0x100, 1)}
    assert rules[4].cells == rules[1].cells  # "Transpose = 0" and a Translate with one number change nothing
    assert (rules[5].id, rules[5].cells, rules[5].check_types) == (5, {}, {})
    # Without a CellLayout the CheckTypes add to the copied ones; with one they replace them.
    assert sorted(rules[6].check_types) == ["A", "B"]
    assert rules[6].nets_at((0, 0)) == [3]
    assert sorted(rules[7].check_types) == ["A"]
    assert rules[7].symbols == {(0, 0): "A"}
    # The source of the copies does not change.
    assert rules[1].cells == {(0, 0): (0x000, 0), (1, 0): (0x100, 0)}
    assert rules[1].nets_at((0, 0)) == [0]


def test_parse_rul0_reads_the_ordering_lists():
    rul0 = R.parse_rul0(
        "[ordering]\nRotationRing = 0x1, 2,  0X3 ; 4, 5\nAddTypes = A, zz, 123456789, B\n"
        "RotationRing = 7\nUnknown = 9\n[Ordering]\nRotationRing = 8\n"
    )

    assert rul0.rings == [[1, 2, 3], [7]]
    assert rul0.add_types == [[0xA, 0xB]]


def test_clone_is_independent_of_its_source():
    rule = R.parse_rul0(PIECE).rules[1]
    same = rule.clone()
    other = rule.clone(42)

    assert (same.id, other.id) == (1, 42)
    assert (other.auto_tile_base, other.place_query_id, other.piece_model, other.preview_effect) == (
        0x5C000000, 0x1234ABCD, 0x5D000000, "preview_road")

    other.rotate(1)
    other.translate(3, 3)
    other.check_types["A"].nets[0].net = 5

    assert rule.cells == {(0, 0): (0x000, 0), (1, 0): (0x100, 0), (2, 0): (0x200, 0)}
    assert rule.symbols == {(0, 0): "A", (1, 0): "B", (0, 1): "c"}
    assert rule.check_types["A"].nets[0].net == 0
    assert rule.check_types["B"].nets[0].edges == 0x02000200


def test_rule_transforms_in_sequence():
    rule = R.Rule(1, check_types={"A": R.CheckType([R.CheckNet(0, 0x00000002, 0x000000FF)])})
    rule.set_layout(["A+<", "^"])
    assert rule.cells == {(0, 0): (0x000, 0), (1, 0): (0x100, 0)}

    rule.translate(1, 2)
    assert rule.cells == {(1, 2): (0x000, 0), (2, 2): (0x100, 0)}
    assert rule.symbols == {(1, 2): "A"}

    rule.rotate(1)
    assert rule.cells == {(-2, 1): (0x000, 1), (-2, 2): (0x100, 1)}
    assert rule.symbols == {(-2, 1): "A"}
    assert (rule.check_types["A"].nets[0].edges, rule.check_types["A"].nets[0].mask) == (0x00000200, 0x0000FF00)

    rule.rotate(-1)
    assert rule.cells == {(1, 2): (0x000, 0), (2, 2): (0x100, 0)}
    assert rule.check_types["A"].nets[0].edges == 0x00000002

    rule.transpose()
    assert rule.cells == {(2, 1): (0x000, 0x81), (2, 2): (0x100, 0x81)}
    assert rule.symbols == {(2, 1): "A"}
    assert rule.check_types["A"].nets[0].edges == 0x00000200

    rule.transpose()
    assert rule.cells == {(1, 2): (0x000, 0), (2, 2): (0x100, 0)}


def test_set_layout_numbers_the_tiles_from_the_top_left_occupied_cell():
    rule = R.Rule(1, check_types={"a": R.CheckType([R.CheckNet(0, 0)], optional=True)})

    rule.set_layout(["a.....", "..+...", "...++<", "...^"])

    assert rule.cells == {(-1, -1): (0x000, 0), (0, 0): (0x110, 0), (1, 0): (0x210, 0)}
    assert rule.symbols == {(-3, -2): "a"}  # an optional cell does not count for the tile numbers

    rule.set_layout([])
    assert (rule.cells, rule.symbols) == ({}, {})


def test_rotated_returns_a_turned_copy():
    rule = R.parse_rul0(PIECE).rules[1]

    turned = R.rotated(rule, 1)

    assert turned.cells == {(0, 0): (0x000, 1), (0, 1): (0x100, 1), (0, 2): (0x200, 1)}
    assert rule.cells == {(0, 0): (0x000, 0), (1, 0): (0x100, 0), (2, 0): (0x200, 0)}
    assert R.rotated(rule, 0).cells == rule.cells


def test_parse_rul1_reads_the_solutions_of_each_pair_of_networks():
    text = (
        ";c\n[RoadRailIntersectionSolutions]\n"
        "x = 0x02000200,0x00020002,0x5D300000,1,0\n"
        "y = 1,2,3,7,5 ,extra\n"
        "short = 1,2,3,4\n"
        "[roadrailintersectionsolutions]\nz = 9,9,9,9,9\n"
        "[StreetStreetIntersectionSolutions]\n[Other]\na = 1,2,3,0,0\n"
    )

    assert R.parse_rul1(text) == {
        "roadrail": [(0x02000200, 0x00020002, 0x5D300000, 1, False), (1, 2, 3, 3, True)],
        "streetstreet": [],
    }
    assert R.parse_rul1("") == {}


class Plugins:
    """The loaded entries, as far as the network rules ask for them."""

    def __init__(self, *entries):
        self.by_tgi = {entry.tgi: entry for entry in entries}

    def getEntry(self, t, g, i):
        return self.by_tgi.get((t, g, i))

    def GetNetworkRules(self):
        return R.load_network_rules(self)

    def GetTilePieceNames(self):
        return R.load_tile_piece_names(self)


def file_entry(tmp_path, tgi, data, name):
    path = tmp_path / name
    path.write_bytes(b"pad!" + data)
    return SC4Entry(struct.pack("IIIII", *tgi, 4, len(data)), 0, str(path))


def missing_file_entry(tmp_path, tgi):
    return SC4Entry(struct.pack("IIIII", *tgi, 0, 8), 0, str(tmp_path / "gone.dat"))


def ltext_entry(tmp_path, iid, text):
    data = b"\x00\x00\x00\x10" + text.encode("utf-16-le")
    return file_entry(tmp_path, (LTEXT_TYPE, 0x2A592FD1, iid), data, "text%d.dat" % iid)


def rul_entry(tmp_path, iid, text):
    return file_entry(tmp_path, (0x0A5BCF4B, 0xAA5BCF57, iid), text.encode("latin-1"), "rul%X.dat" % iid)


def test_solve_crossing_finds_the_tile_in_either_order():
    road, rail = R.CheckNet(0, 0x02000200), R.CheckNet(1, 0x00020002)

    assert R.solve_crossing(RUL1, road, rail) == (0x5D300000, 1, True)
    assert R.solve_crossing(RUL1, rail, road) == (0x5D300000, 1, True)
    assert R.solve_crossing(RUL1, road, R.CheckNet(1, 0x02000200)) is None
    assert R.solve_crossing(RUL1, road, R.CheckNet(-1, 0x00020002)) is None
    assert R.solve_crossing(RUL1, R.CheckNet(13, 0x00020002), road) is None
    assert R.solve_crossing({}, road, rail) is None


@pytest.mark.parametrize("net, edges, expected", [
    (0, 0x02000200, (0x00004B00, 0, False)),
    (0, 0x00020002, (0x00004B00, 1, False)),
    (11, 0x02000200, (0x57000000, 0, False)),
    (1, 0x00020002, (0x5D540000, 1, False)),
    (0, 0x00000202, None),  # a corner
    (0, 0x02020202, None),  # a crossing
    (0, 0x01000100, None),
    (0, 0, None),
    (2, 0x02000200, None),  # highway has no single straight tile
    (-1, 0x02000200, None),
])
def test_solve_single_knows_only_straight_tiles(net, edges, expected):
    assert R.solve_single(R.CheckNet(net, edges)) == expected


def cell_rows(placed):
    return sorted((c.x, c.z, c.tile_id, c.rotation, c.flipped, c.nets, c.from_piece) for c in placed)


def test_place_rule_lays_the_piece_and_solves_its_stubs():
    rule = R.Rule(
        1,
        cells={(0, 0): (0x000, 0x82), (1, 0): (0x100, 3)},
        symbols={(0, 0): "A", (0, 1): "x", (1, 1): "s", (2, 1): "u"},
        check_types={
            "A": R.CheckType([R.CheckNet(0, 0x02000200)]),
            "x": R.CheckType([R.CheckNet(0, 0x02000200), R.CheckNet(1, 0x00020002)], check=True),
            "s": R.CheckType([R.CheckNet(0, 0x00020002)], optional=True),
            "u": R.CheckType([R.CheckNet(4, 0x00020002)], check=True),
        },
        auto_tile_base=0x5C000000,
    )

    assert cell_rows(R.place_rule(rule, 10, -20, RUL1)) == [
        (10, -20, 0x5C000000, 2, True, [0], True),
        (10, -19, 0x5D300000, 1, True, [0, 1], False),
        (11, -20, 0x5C000100, 3, False, [], True),
        (11, -19, 0x00004B00, 1, False, [0], False),
        (12, -19, None, 0, False, [4], False),
    ]
    # Without RUL1 a crossing stub has no tile; without AutoTileBase the piece cells have none.
    rule.auto_tile_base = None
    assert [(c.x, c.z, c.tile_id) for c in sorted(R.place_rule(rule, 0, 0), key=lambda c: (c.x, c.z))] == [
        (0, 0, None), (0, 1, None), (1, 0, None), (1, 1, 0x00004B00), (2, 1, None)]
    assert R.place_rule(R.Rule(2), 5, 5) == []


def test_place_rule_keeps_the_static_tile_of_a_flex_piece_with_one_symbol():
    rule = R.Rule(1, cells={(0, 0): (0x000, 0)}, symbols={(0, 0): "A"}, auto_tile_base=R.FLEX_AUTO_TILE_BASE,
                  check_types={"A": R.CheckType([R.CheckNet(0, 0x02000200)])})

    assert cell_rows(R.place_rule(rule, 1, 2)) == [(1, 2, 0x55387000, 0, False, [0], True)]


def test_next_in_ring_uses_the_first_ring_that_has_the_piece():
    rul0 = R.parse_rul0("[Ordering]\nRotationRing = 1, 2, 3\nRotationRing = 3, 4\nRotationRing = 5\n")

    assert [R.next_in_ring(rul0, n) for n in (1, 2, 3, 4, 5, 6)] == [2, 3, 1, 3, 5, None]
    assert R.next_in_ring(R.parse_rul0(""), 1) is None


def test_piece_name_reads_the_first_line_of_the_ltext(tmp_path):
    plugins = Plugins(ltext_entry(tmp_path, 1, "\r\n  Diagonal Road  \r\nSecond line"), ltext_entry(tmp_path, 2, "  \n "),
                      missing_file_entry(tmp_path, (LTEXT_TYPE, 0x2A592FD1, 3)))

    assert R.piece_name(plugins, R.Rule(7, place_query_id=1)) == "Diagonal Road"
    assert R.piece_name(plugins, R.Rule(7, place_query_id=2)) == ""
    assert R.piece_name(plugins, R.Rule(7, place_query_id=3)) == ""
    assert R.piece_name(plugins, R.Rule(7, place_query_id=4)) == ""
    assert R.piece_name(plugins, R.Rule(7)) == ""


def test_load_rul_text_reads_plain_and_compressed_files(tmp_path):
    text = "[Ordering]\nRotationRing = 1, 2\n; caf\xe9 " + "road " * 40
    stream = QFS.encode(text.encode("latin-1"))
    packed = struct.pack("<I", len(stream) + 4) + stream
    plain = rul_entry(tmp_path, 0x10000000, text)
    compressed = file_entry(tmp_path, (0x0A5BCF4B, 0xAA5BCF57, 0x10000001), packed, "packed.dat")
    plugins = Plugins(plain, compressed)

    assert R.load_rul_text(plugins, 0x10000000) == text
    assert R.load_rul_text(plugins, 0x10000001) == text
    assert R.load_rul_text(plugins, 0x10000002) is None
    assert R.load_rul_text(Plugins(missing_file_entry(tmp_path, (0x0A5BCF4B, 0xAA5BCF57, 0x10000000))),
                           0x10000000) is None


def test_load_network_rules_indexes_the_tiles_of_each_piece(tmp_path):
    rul0_text = (
        "[HighwayIntersectionInfo_0x1]\nCellLayout=++<\nCellLayout=^\nAutoTileBase = 0x5C000000\n"
        "PlaceQueryID = 0x1\n"
        "[HighwayIntersectionInfo_0x2]\nCellLayout=+<\nCellLayout=^\nAutoTileBase = 0x5C000000\n"
        "PlaceQueryID = 0x2\n"
        "[HighwayIntersectionInfo_0x3]\nCellLayout=+<\nCellLayout=^\nAutoTileBase = 0x5C000000\n"
        "PlaceQueryID = 0x1\n"
        "[HighwayIntersectionInfo_0x4]\nCellLayout=+<\nCellLayout=^\nAutoTileBase = 0x5D000000\n"
        "[HighwayIntersectionInfo_0x5]\nCellLayout=+<\nCellLayout=^\nPlaceQueryID = 0x2\n"
    )
    rul1_text = "[RoadRailIntersectionSolutions]\na = 1,2,3,0,0\n"
    plugins = Plugins(rul_entry(tmp_path, 0x10000000, rul0_text), rul_entry(tmp_path, 0x10000001, rul1_text),
                      ltext_entry(tmp_path, 1, "Cross"), ltext_entry(tmp_path, 2, "Bend"))

    rul0, rul1, index = R.load_network_rules(plugins)

    assert sorted(rul0.rules) == [1, 2, 3, 4, 5]
    assert rul1 == {"roadrail": [(1, 2, 3, 0, False)]}
    assert index == {0x5C000000: [1, 2, 3], 0x5C000100: [1], 0x5D000000: [4]}

    names = {0x5C000000: ["Cross", "Bend"], 0x5C000100: ["Cross"], 0x5D000000: []}
    assert R.load_tile_piece_names(plugins) == names
    assert R.tile_piece_names(plugins) == names


def test_load_network_rules_without_rul_files_gives_no_rules(tmp_path):
    assert R.load_network_rules(Plugins()) == (None, {}, {})
    assert R.load_tile_piece_names(Plugins()) == {}
    only_rul1 = Plugins(rul_entry(tmp_path, 0x10000001, "[RoadRoadIntersectionSolutions]\na = 1,2,3,0,1\n"))
    assert R.load_network_rules(only_rul1) == (None, {"roadroad": [(1, 2, 3, 0, True)]}, {})
