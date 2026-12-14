from sc4pimx import SC4NetworkRules as R

RUL0 = """
;comment
[HighwayIntersectionInfo_0x00000002]
CopyFrom = 0x1
Rotate = 1

[HighwayIntersectionInfo_0x00000001]
CellLayout=.....
CellLayout=.AB<.
CellLayout=.c...
CellLayout=..^..
CheckType = A - road:0x02000200
CheckType = B - road:0x02000200 rail:0x00020002
CheckType = c - road:0x00020000 check
AutoTileBase = 0x5C000000

[highwayintersectioninfo_0x00000001]
AutoTileBase = 0x11111111

[HighwayIntersectionInfo_0x00000003]
CopyFrom = 2junk
Transpose = 1

[Ordering]
RotationRing = 1, 2, 0x3 ; comment, 4
"""

RUL1 = """
[RoadRailIntersectionSolutions]
x = 0x02000200,0x00020002,0x5D300000,1,0
"""


def test_rul0_layout_copyfrom_and_transforms():
    rul0 = R.parse_rul0(RUL0)
    base = rul0.rules[1]
    assert base.auto_tile_base == 0x5C000000  # first section of a name wins
    assert base.cells == {(-1, 0): (0x000, 0), (0, 0): (0x100, 0)}
    assert base.symbols[(-1, 1)] == "c"
    assert rul0.rings == [[1, 2, 3]]

    turned = rul0.rules[2]  # CopyFrom 1 then a clockwise quarter turn: (x, z) -> (-z, x)
    assert turned.cells == {(0, -1): (0x000, 1), (0, 0): (0x100, 1)}
    assert turned.check_types["A"].nets[0].edges == 0x00020002

    flipped = rul0.rules[3]  # decimal CopyFrom "2junk" -> 2, then Transpose
    assert flipped.cells == {(-1, 0): (0x000, 2 | R.FLIP), (0, 0): (0x100, 2 | R.FLIP)}


def test_place_rule_solves_stubs():
    rul0, rul1 = R.parse_rul0(RUL0), R.parse_rul1(RUL1)
    cells = {(c.x, c.z): c for c in R.place_rule(rul0.rules[1], 10, 20, rul1)}
    assert cells[(9, 20)].tile_id == 0x5C000000 and cells[(9, 20)].from_piece
    assert cells[(10, 20)].tile_id == 0x5C000100
    assert cells[(9, 21)].tile_id is None and not cells[(9, 21)].from_piece
    assert R.solve_crossing(rul1, R.CheckNet(1, 0x00020002), R.CheckNet(0, 0x02000200)) == (0x5D300000, 1, False)
    assert R.solve_single(R.CheckNet(0, 0x00020002)) == (0x00004B00, 1, False)
    assert R.turn(0x80, 1) == 0x83 and R.turn(0x03, 2) == 0x01


def test_next_in_ring_cycles_and_wraps():
    rul0 = R.parse_rul0("[Ordering]\nRotationRing = BB14, 1BB14, BB64 ;loop\n")
    assert R.next_in_ring(rul0, 0xBB14) == 0x1BB14
    assert R.next_in_ring(rul0, 0xBB64) == 0xBB14
    assert R.next_in_ring(rul0, 0x1234) is None


def test_piece_name_is_the_first_text_line_and_survives_an_unreadable_ltext():
    from types import SimpleNamespace

    from sc4pimx.textutil import encode_sc4_text

    def entry(text):
        return SimpleNamespace(content=b"\x00\x00\x00\x10" + encode_sc4_text(text))

    def broken_read(*_args):
        raise OSError("file is gone")

    entries = {1: entry("\n  Diagonal Road  \nUse it on a slope"), 2: SimpleNamespace(content=None, read_file=broken_read)}
    vdat = SimpleNamespace(getEntry=lambda t, g, i: entries.get(i) if (t, g) == (R.LTEXT_TYPE, R.PIECE_NAME_GROUP) else None)

    assert R.piece_name(vdat, R.Rule(1, place_query_id=1)) == "Diagonal Road"
    assert R.piece_name(vdat, R.Rule(2, place_query_id=2)) == ""
    assert R.piece_name(vdat, R.Rule(3, place_query_id=3)) == ""
    assert R.piece_name(vdat, R.Rule(4)) == ""


def _rul_dat(texts):
    """A VirtualDat stand-in with RUL entries: instance -> text, or None for an entry that cannot be read."""
    from types import SimpleNamespace

    def entry(text):
        if text is None:
            def broken_read(*_args):
                raise OSError("file is gone")
            return SimpleNamespace(content=None, fileName="gone.dat", read_file=broken_read)
        return SimpleNamespace(content=text.encode("latin-1"), read_file=lambda *_args: None)

    entries = {i: entry(t) for i, t in texts.items()}
    return SimpleNamespace(getEntry=lambda t, g, i: entries.get(i) if (t, g) == (R.RUL_TYPE, R.RUL_GROUP) else None)


def test_rul_files_that_cannot_be_read_give_no_rules():
    vdat = _rul_dat({R.RUL0_IID: None, R.RUL1_IID: None})
    assert R.load_rul_text(vdat, R.RUL0_IID) is None
    assert R.load_network_rules(vdat) == (None, {}, {})


def test_edges_turn_clockwise_and_transpose_across_the_diagonal():
    # Edge bytes are W, N, E, S from the low byte.
    assert R.rotate_edges(0x00000002, 1) == 0x00000200  # W -> N
    assert R.rotate_edges(0x02000000, 1) == 0x00000002  # S -> W
    assert R.rotate_edges(0x04030201, 2) == 0x02010403
    assert R.transpose_edges(0x04030201) == 0x03040102  # W <-> N, E <-> S
    assert R.transpose_rotflip(0x01) == 0x82 and R.transpose_rotflip(0x82) == 0x01


def test_rotate_and_transpose_also_turn_the_edge_masks():
    rul0 = R.parse_rul0(
        "[HighwayIntersectionInfo_0x1]\nCellLayout=A<\nCellLayout=^.\n"
        "CheckType = A - road:0x00000200,0x0000FF00\nAutoTileBase = 0x5C000000\n"
        "[HighwayIntersectionInfo_0x2]\nCopyFrom = 0x1\nRotate = 1\n"
        "[HighwayIntersectionInfo_0x3]\nCopyFrom = 0x1\nTranspose = 1\n"
    )
    turned = rul0.rules[2].check_types["A"].nets[0]  # N -> E
    assert (turned.edges, turned.mask) == (0x00020000, 0x00FF0000)
    transposed = rul0.rules[3].check_types["A"].nets[0]  # N -> W
    assert (transposed.edges, transposed.mask) == (0x00000002, 0x000000FF)


def test_translate_moves_the_cells_and_the_stubs():
    rul0 = R.parse_rul0(RUL0 + "\n[HighwayIntersectionInfo_0x00000004]\nCopyFrom = 0x1\nTranslate = 2, -1\n")
    moved = rul0.rules[4]
    assert moved.cells == {(1, -1): (0x000, 0), (2, -1): (0x100, 0)}
    assert moved.symbols == {(1, -1): "A", (2, -1): "B", (1, 0): "c"}


def test_optional_cells_are_stubs_not_part_of_the_piece():
    rul0 = R.parse_rul0(
        "[HighwayIntersectionInfo_0x1]\nCellLayout=Ao<\nCellLayout=^..\n"
        "CheckType = A - road:0x02000200\nCheckType = o - road:0x00020002 optional\nAutoTileBase = 0x5C000000\n"
    )
    rule = rul0.rules[1]
    assert rule.check_types["o"].optional and not rule.check_types["o"].occupied
    assert rule.cells == {(0, 0): (0x000, 0)}
    assert rule.symbols == {(0, 0): "A", (1, 0): "o"}
    stub = next(c for c in R.place_rule(rule, 0, 0) if (c.x, c.z) == (1, 0))
    assert not stub.from_piece and stub.tile_id == 0x00004B00 and stub.rotation == 1


def test_a_flex_piece_lays_its_tiles_from_the_stubs():
    def rule(base):
        return R.Rule(1, cells={(0, 0): (0x000, 0)}, symbols={(0, 0): "A", (1, 0): "b"}, auto_tile_base=base,
                      check_types={"A": R.CheckType([R.CheckNet(0, 0x02000200)]),
                                   "b": R.CheckType([R.CheckNet(0, 0x00020002)], check=True)})

    plain = {(c.x, c.z): c for c in R.place_rule(rule(0x5C000000), 0, 0)}
    assert plain[(0, 0)].tile_id == 0x5C000000 and plain[(0, 0)].from_piece
    # A flex piece has no static tile: the game lays the tile of each cell from its edges.
    flex = {(c.x, c.z): c for c in R.place_rule(rule(R.FLEX_AUTO_TILE_BASE), 0, 0)}
    assert (flex[(0, 0)].tile_id, flex[(0, 0)].rotation, flex[(0, 0)].from_piece) == (0x00004B00, 0, False)
    assert (flex[(1, 0)].tile_id, flex[(1, 0)].rotation) == (0x00004B00, 1)


def test_the_tile_index_lists_the_pieces_that_lay_each_tile():
    rul0, rul1, index = R.load_network_rules(_rul_dat({R.RUL0_IID: RUL0, R.RUL1_IID: RUL1}))
    assert sorted(rul0.rules) == [1, 2, 3]
    assert rul1["roadrail"] == [(0x02000200, 0x00020002, 0x5D300000, 1, False)]
    assert index == {0x5C000000: [1, 2, 3], 0x5C000100: [1, 2, 3]}
