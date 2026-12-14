from sc4pimx import SC4T21Sim as S
from sc4pimx.SC4T21Data import T21Config, t21_view_rotation


class FakeDesc(T21Config):
    is_shadowed = False

    def __init__(self, iid, **kw):
        super().__init__(**kw)
        self.tgi = (0x6534284A, 0x89AC5643, iid)


class FakeDat:
    def __init__(self, descs):
        self.t21TileIndex = {}
        for d in descs:
            for t in d.tile_ids:
                self.t21TileIndex.setdefault(t, []).append(d)


def test_frames():
    for r in range(4):
        for lx, lz in ((1, 2), (15, 3), (8, 8)):
            # A flipped tile at R is the mirrored lot frame at -R: what the editor shows.
            assert S.lot_to_world(16 - lx, lz, S.view_rotation(r, True), False) == S.lot_to_world(lx, lz, r, True)
            assert S.world_to_lot(*S.lot_to_world(lx, lz, r, True), r, True) == (lx, lz)
        for f in (False, True):
            v = S.view_rotation(r, f)
            assert S.cell_texture_flag(v, f, v) == (0x80000000 if f else 0)
    assert S.view_to_view(0, 0, 2, 1, 0, 2) == (16, 0)  # R2 lot frame is the world frame
    assert t21_view_rotation(0, 1, True) == 3 and t21_view_rotation(0, 1) == 1


def test_resolve_picks_and_reasons():
    tile = 0x4B00
    every = dict(tile_ids=(tile,), zones=(5,), wealths=(2,))
    odd = FakeDesc(1, pattern=(0x0A, 0x0A, 0x0A, 0x0A), **every)  # columns 1 and 3
    plain = FakeDesc(2, **every)
    world = S.build_world("run", tile, 0, False, (5, 2), (5, 2))
    res = world.resolve(FakeDat([odd, plain]))
    assert res[(0, 0)].zone == 5 and res[(0, 0)].wealth == 2
    assert res[(0, 0)].candidates == [plain]
    world.origin = (1, 0)
    assert len(world.resolve(FakeDat([odd, plain]))[(0, 0)].candidates) == 2

    live = T21Config(tile_ids=(tile,), zones=(5,), wealths=(3,))
    res = world.resolve(FakeDat([odd, plain]), live=(plain.tgi, live))
    assert res[(0, 0)].candidates == [odd]
    assert S.why_not(live, 1, 0, 5, 2, 0, False) == ["wealth $$ not listed"]
    steep = T21Config(tile_ids=(tile,), zones=(5,), wealths=(2,), min_slope=2.0, max_slope=10.0)
    assert S.why_not(steep, 1, 0, 5, 2, 0, False) == ["needs slope 2-10"]

    assert S.build_world("piece", tile, 0, False, (0, 0), (0, 0), ()) is None
    assert S.variation_for(5, 2) == 5 and S.variation_for(0, 0) == 0


def test_layouts_follow_the_tile():
    run = S.build_world("run", 0x4B00, 1, False, (1, 1), (4, 2))
    assert sorted(run.network) == [(x, 0) for x in range(-2, 3)]  # R1 runs east-west
    assert run.zones[(0, -1)] == (1, 1) and run.zones[(0, 1)] == (4, 2)

    ave = S.build_world("avenue", S.AVENUE_STRAIGHT, 0, False, (1, 3), (1, 1))
    assert ave.network[(1, 0)].rotation == 2 and ave.network[(0, 0)].rotation == 0  # median east at R0
    assert all(S.AVENUE in c.nets for c in ave.network.values())
    # Majority zone/wealth floods the whole avenue: west lots are $$$, east lots $.
    res = ave.resolve(FakeDat([]))
    assert len({(r.zone, r.wealth) for r in res.values()}) == 1
    assert S.default_layout(S.AVENUE_STRAIGHT) == "avenue" and S.default_layout(0x4B00) == "run"


def test_piece_centres_on_the_anchor_cell_when_a_tile_repeats():
    from sc4pimx.SC4NetworkRules import PlacedCell

    cells = [PlacedCell(x, 0, 0x4B00, 0, False, [], True) for x in range(3)] + [PlacedCell(3, 0, 0x4C00, 0, False, [], True)]
    first = S.build_world("piece", 0x4B00, 0, False, (1, 1), (1, 1), cells)
    third = S.build_world("piece", 0x4B00, 0, False, (1, 1), (1, 1), cells, anchor=(2, 0))
    assert first.anchor == (0, 0) and (3, 0) in first.network
    assert third.anchor == (2, 0) and (1, 0) in third.network and (-2, 0) in third.network


def test_shifted_world_keeps_the_zones_of_each_cell():
    world = S.build_world("avenue", S.AVENUE_STRAIGHT, 0, False, (1, 3), (9, 2))
    before = {c: (world.network.get(c), world.zones.get(c)) for c in set(world.network) | set(world.zones)}
    world.shift(-1, 0)
    assert {(x + 1, z): v for (x, z), v in
            ((c, (world.network.get(c), world.zones.get(c))) for c in set(world.network) | set(world.zones))} == before


def test_a_park_next_to_the_road_counts_as_a_lot_without_wealth():
    world = S.build_world("single", 0x4B00, 0, False, (15, 0), (1, 3))  # park west, R-L $$$ on the other sides
    assert world.resolve(FakeDat([]))[(0, 0)].wealth == 3
    world.paint_zone((0, -1), 15, 0)  # parks north and south too: three lots without wealth beat one $$$
    world.paint_zone((0, 1), 15, 0)
    assert world.resolve(FakeDat([]))[(0, 0)].wealth == 0
    world = S.build_world("single", 0x4B00, 0, False, (1, 0), (1, 0))  # zoned, nothing grown
    assert world.resolve(FakeDat([]))[(0, 0)].wealth == 0


def test_avenue_run_skips_unzoned_cells_and_no_wealth():
    assert S.run_majority([0, 0, 0, 6], 16) == 6
    assert S.run_majority([2, 1, 1, 2], 16) == 1  # ties go to the lower value
    assert S.run_majority([0, 0], 4) == 0


def test_under_texture_follows_the_game_table():
    under_texture_for = S.under_texture_for
    assert len(S.UNDER_TEXTURE) == 64
    assert under_texture_for(0, 0) == 0  # no lot: no sidewalk
    assert under_texture_for(1, 1) == 0x08100000  # R-L $: worn
    assert under_texture_for(1, 0) == 0x08200000  # a lot without wealth: plain
    assert under_texture_for(6, 3) == 0x08300000  # C-H $$$
    assert under_texture_for(7, 2) == 0x08400000  # agriculture: dirt
    assert under_texture_for(8, 3) == 0x08200000  # I-M has no high-wealth paving
    assert under_texture_for(14, 0) == 0x08400000  # landfill: dirt
    # A rail tile without road gets dirt next to any zone, and nothing next to no zone.
    assert under_texture_for(6, 3, rail_only=True) == 0x08400000
    assert under_texture_for(0, 0, rail_only=True) == 0


def test_rail_only_tiles():
    road, rail, street = (S.NET_INDEX[n] for n in ("road", "rail", "street"))
    assert S.is_rail_only((rail,), None)
    assert not S.is_rail_only((rail, street), None)
    assert not S.is_rail_only((road,), None)
    assert S.is_rail_only((), S.RAIL_TILE_EXEMPLAR_GROUP)
    assert not S.is_rail_only((), None)
    assert not S.is_rail_only((road,), S.RAIL_TILE_EXEMPLAR_GROUP)  # the RUL0 networks win


def test_block_layout_pairs_avenue_halves():
    side = (1, 1)
    road = S.build_world("block", 0x00004B00, 1, False, side, side)
    assert len(road.network) == 16 and {(c.rotation, c.nets) for c in road.network.values()} == {(1, ())}
    for rot, flipped in ((0, False), (1, True), (3, False)):
        block = S.build_world("block", S.AVENUE_STRAIGHT, rot, flipped, side, side).network
        avenue = S.build_world("avenue", S.AVENUE_STRAIGHT, rot, flipped, side, side).network
        assert len(block) == 16 and all(c.nets == (S.AVENUE,) for c in block.values())
        # The other half sits where the avenue layout puts it, so each median faces a median.
        partner = next(xz for xz, c in avenue.items() if c.rotation != rot and abs(xz[0]) + abs(xz[1]) == 1)
        assert block[partner].rotation == (rot + 2) & 3 and block[(0, 0)].rotation == rot
        assert sum(c.rotation == rot for c in block.values()) == 8
    # The halves meet at their medians, not at the sidewalks with the Sim paths.
    assert S.build_world("avenue", S.AVENUE_STRAIGHT, 0, False, side, side).network[(1, 0)].rotation == 2
    assert S.build_world("avenue", S.AVENUE_STRAIGHT, 0, True, side, side).network[(-1, 0)].rotation == 2


def test_sim_state_defaults_for_a_t21():
    cfg = T21Config(tile_ids=(0x00004B00,), rotations=0b1100, flips=1, zones=(0, 5), wealths=(0, 2),
                    pattern=(0, 0x04, 0, 0), pattern_size=4)
    state = S.T21SimState.for_t21(cfg)
    assert (state.rotation, state.flipped, state.layout) == (2, True, "run")
    assert state.origin == [2, 1]  # the first active pattern cell
    assert state.sides == [(5, 2), (5, 2)]  # Maxis T21s list "None" first
    assert S.T21SimState.for_t21(T21Config(tile_ids=(0x1234,), zones=(), wealths=())).sides == [(1, 1), (1, 1)]


def test_sim_state_moved_to_a_neighbour_keeps_the_world():
    from types import SimpleNamespace

    state = S.T21SimState(rotation=1, flipped=True, on=True, layout="piece", origin=[11, 0], seed=3,
                          piece=(0x500, 2), anchor=((0x500, 2), (1, 0)))
    assert state.world_base(0x4B00) == (0x4B00, 1, True, (1, 0), (0, 0))
    cell = SimpleNamespace(dx=1, dz=-1, tile=0x5D540000, rotation=3, flipped=False)
    moved = state.moved_to(cell, 0x4B00)
    assert (moved.tile_id, moved.rotation, moved.flipped, moved.on) == (0x5D540000, 3, False, True)
    assert (moved.layout, moved.piece, moved.seed) == ("piece", (0x500, 2), 3)
    assert moved.origin == [0, 11]
    assert moved.base == (0x4B00, 1, True, (1, 0), (1, -1))
    assert moved.world_base(0) == moved.base
    # A second step adds to the offset of the first one.
    assert moved.moved_to(cell, 0x5D540000).base[4] == (2, -2)
    assert moved.sides is not state.sides


def test_editor_switches_to_a_neighbour_in_place(monkeypatch):
    from types import SimpleNamespace

    import wx

    from sc4pimx.SC4LotPreview import LotEditorWin

    def t21(iid, modified=False):
        ex = SimpleNamespace(entry=SimpleNamespace(tgi=(0x6534284A, 0x89AC5643, iid)), modified=modified)
        return SimpleNamespace(exemplar=ex, name="T21 %X" % iid, fileName="C:/Plugins/b.dat", is_shadowed=False)

    a, b = t21(1, modified=True), t21(2)
    calls = []
    nb = SimpleNamespace(descriptors=[a], currentPage=None, FindPage=lambda p: 0, ChangeSelection=calls.append,
                         ReplaceCurrentPage=lambda d, v: nb.descriptors.__setitem__(0, d), RestorePage=calls.append)
    page = SimpleNamespace(parent=nb, descriptor=a, _maxis_folder=lambda: "C:/Maxis", OnSaveTab=calls.append,
                           bSave=SimpleNamespace(Enable=calls.append))
    state = S.T21SimState(on=True, seed=3, layout="piece", piece=(0x500, 0))
    editor = SimpleNamespace(descPage=page, exemplar=a.exemplar, virtualDAT=None, _t21_state=state,
                             _t21_tid=lambda: 0x4B00, SetTitle=calls.append,
                             Display=lambda ex, vdat: calls.append(ex),
                             t21_adopt_neighbourhood=lambda st: calls.append(st))
    cell = SimpleNamespace(live=False, pick=b, dx=1, dz=0, tile=0x5D540000, rotation=1, flipped=False)

    monkeypatch.setattr(wx, "MessageBox", lambda *a, **k: wx.CANCEL)
    LotEditorWin._t21_switch_to(editor, SimpleNamespace(**{**vars(cell), "pick": a}))
    assert len(calls) == 1 and calls[0].tile_id == cell.tile  # the same T21: only the view moves
    calls.clear()
    LotEditorWin._t21_switch_to(editor, cell)
    assert calls == [] and nb.descriptors == [a]  # Cancel keeps the unsaved T21

    monkeypatch.setattr(wx, "MessageBox", lambda *a, **k: wx.NO)  # discard the edits
    LotEditorWin._t21_switch_to(editor, cell)
    assert nb.descriptors == [b] and b.exemplar in calls
    assert calls[-1] == state.moved_to(cell, 0x4B00)  # the same world, seen from the neighbour
    assert (calls[-1].on, calls[-1].seed) == (True, 3)
