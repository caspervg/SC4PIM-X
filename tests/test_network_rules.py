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
