from types import SimpleNamespace

from sc4pimx import SC4T21Sim as S
from sc4pimx.SC4T21Data import T21Config, lot_to_world, t21_view_rotation, view_rotation, world_to_lot


class FakeDesc(T21Config):
    is_shadowed = False

    def __init__(self, iid, **kw):
        super().__init__(**kw)
        self.tgi = (0x6534284A, 0x89AC5643, iid)


class FakeDat:
    def __init__(self, descs):
        self.t21TileIndex = {}
        self.entries = {}
        for d in descs:
            self.entries[d.tgi] = SimpleNamespace(tgi=d.tgi)
            for t in d.tile_ids:
                self.t21TileIndex.setdefault(t, []).append(d)

    def FindT21sByTileId(self, tile_id):
        return list(self.t21TileIndex.get(tile_id, ()))

    def getEntry(self, t, g, i):
        return self.entries.get((t, g, i))


def test_frames():
    # Game positions of lot point (x, z) = (2, 5) in the city cell (game-rules.md, Position, Height and Facing).
    assert [lot_to_world(2, 5, r, False) for r in range(4)] == [(14, 11), (5, 14), (2, 5), (11, 2)]
    # A flipped tile mirrors east-west.
    assert [lot_to_world(2, 5, r, True) for r in range(4)] == [(2, 11), (11, 14), (14, 5), (5, 2)]
    for r in range(4):
        for lx, lz in ((1, 2), (15, 3), (8, 8)):
            # A flipped tile at R is the mirrored lot frame at -R: what the editor shows.
            assert lot_to_world(16 - lx, lz, view_rotation(r, True), False) == lot_to_world(lx, lz, r, True)
            for f in (False, True):
                assert world_to_lot(*lot_to_world(lx, lz, r, f), r, f) == (lx, lz)
        for f in (False, True):
            v = view_rotation(r, f)
            assert S.cell_texture_flag(v, f, v) == (0x80000000 if f else 0)
    assert S.view_to_view(0, 0, 2, 1, 0, 2) == (16, 0)  # R2 lot frame is the world frame
    assert t21_view_rotation(0, 1, True) == 3 and t21_view_rotation(0, 1) == 1


def test_resolve_picks_and_reasons():
    tile = 0x4B00
    every = dict(tile_ids=(tile,), zones=(5,), wealths=(2,))
    odd = FakeDesc(1, pattern=(0x0A, 0x0A, 0x0A, 0x0A), **every)  # columns 1 and 3
    plain = FakeDesc(2, **every)
    dat = FakeDat([odd, plain])
    world = S.build_world("run", tile, 0, False, (5, 2), (5, 2))  # along z, at world x = 0
    res = world.resolve(dat)
    assert res[(0, 0)].zone == 5 and res[(0, 0)].wealth == 2
    assert res[(0, 0)].candidates == [plain] and res[(0, 0)].pick is plain
    world.origin = (1, 0)
    assert world.resolve(dat)[(0, 0)].candidates == [odd, plain]
    # The pick is random, but the same for the same seed.
    picks = set()
    for seed in range(20):
        world.seed = seed
        pick = world.resolve(dat)[(0, 0)].pick
        assert world.resolve(dat)[(0, 0)].pick is pick
        picks.add(pick)
    assert picks == {odd, plain}

    # The edited copy of plain is on column 0 only, so at world x = 1 the game can pick only odd.
    edited = T21Config(tile_ids=(tile,), pattern=(0x01, 0x01, 0x01, 0x01), zones=(5,), wealths=(2,))
    assert world.resolve(dat, live=(dat.entries[plain.tgi], edited))[(0, 0)].candidates == [odd]
    world.origin = (0, 0)
    assert world.resolve(dat, live=(dat.entries[plain.tgi], edited))[(0, 0)].candidates == [edited]
    # A shadowed copy with the same TGI does not replace the copy that the game loads.
    shadowed = SimpleNamespace(tgi=plain.tgi)
    assert world.resolve(dat, live=(shadowed, edited))[(0, 0)].candidates == [plain]

    assert edited.why_not_at(1, 0, 5, 2, 0, False) == [("pattern", (1, 0))]
    assert edited.why_not_at(0, 0, 4, 1, 0, False) == [("zone", 4), ("wealth", 1)]
    rules = T21Config(tile_ids=(tile,), zones=(5,), wealths=(2,), rotations=0b0101, flips=2, max_slope=10.0)
    assert rules.why_not_at(0, 0, 5, 2, 1, True, 12.0) == [("rotation", 1), ("flip", True), ("slope", 12.0)]

    assert S.build_world("piece", tile, 0, False, (0, 0), (0, 0), ()) is None
    assert S.variation_for(5, 2) == 5 and S.variation_for(0, 0) == 0


def test_layouts_follow_the_tile():
    run = S.build_world("run", 0x4B00, 1, False, (1, 1), (4, 2))
    assert sorted(run.network) == [(x, 0) for x in range(-2, 3)]  # R1 runs east-west
    assert run.zones[(0, -1)] == (1, 1) and run.zones[(0, 1)] == (4, 2)

    ave = S.build_world("avenue", S.AVENUE_STRAIGHT, 0, False, (1, 3), (1, 1))
    assert ave.network[(1, 0)].rotation == 2 and ave.network[(0, 0)].rotation == 0  # median east at R0
    assert all(S.AVENUE in c.nets for c in ave.network.values())
    # The median turns with the tile: south at R1, north at R3, west for a flipped tile at R0.
    for rot, flipped, side in ((1, False, (0, 1)), (3, False, (0, -1)), (0, True, (-1, 0))):
        turned = S.build_world("avenue", S.AVENUE_STRAIGHT, rot, flipped, (1, 3), (1, 1))
        assert turned.network[side].rotation == (rot + 2) & 3
        assert (-side[0], -side[1]) not in turned.network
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


def test_t21_engine_does_not_load_the_lot_editor_or_opengl():
    import os
    import subprocess
    import sys
    from pathlib import Path

    import sc4pimx

    code = (
        "import sys\n"
        "from sc4pimx import NetworkTileResolver, SC4T21Sim\n"
        "SC4T21Sim.cell_texture_flag(1, True, 2)\n"
        "print(sorted(m for m in ('OpenGL', 'sc4pimx.SC4Data', 'sc4pimx.SC4LotPreview') if m in sys.modules))\n"
    )
    env = dict(os.environ, PYTHONPATH=str(Path(sc4pimx.__file__).parents[1]))
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, env=env, check=True)
    assert out.stdout.strip() == "[]"


def test_reasons_read_the_zone_and_wealth_labels():
    from sc4pimx.SC4T21Labels import why_not_text

    cfg = T21Config(tile_ids=(0x4B00,), pattern=(0x01, 0, 0, 0), zones=(5,), wealths=(3,), rotations=0b0001,
                    flips=1, min_slope=5.0, max_slope=20.0)
    reasons = cfg.why_not_at(1, 0, 15, 2, 1, False)
    assert [why_not_text(r) for r in reasons] == [
        "pattern off at (1, 0)", "zone Plopped not listed", "wealth $$ not listed", "rotation 1 masked", "unflipped",
        "slope 0 out of range"]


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



def test_a_t21_that_fails_only_on_slope_has_a_reason():
    cfg = T21Config(tile_ids=(0x4B00,), zones=(5,), wealths=(2,), min_slope=5.0, max_slope=20.0)
    assert not cfg.applies_at(0, 0, 5, 2, 0, False)
    assert cfg.why_not_at(0, 0, 5, 2, 0, False) == [("slope", 0.0)]
    assert cfg.applies_at(0, 0, 5, 2, 0, False, slope=10.0)
    assert cfg.why_not_at(0, 0, 5, 2, 0, False, slope=10.0) == []


def test_lots_of_the_other_zones_have_no_wealth():
    from sc4pimx.SC4T21Data import ZONES

    assert [z.code for z in ZONES if z.wealthless] == list(range(10, 16))
    world = S.build_world("single", 0x4B00, 0, False, (10, 0), (10, 0))  # military on all sides
    world.paint_zone((-1, 0), 2, 3)
    assert world.resolve(FakeDat([]))[(0, 0)].wealth == 0


def test_every_layout_has_its_own_label():
    from sc4pimx.SC4T21Labels import layout_label

    labels = [layout_label(k) for k in S.LAYOUTS]
    assert all(labels) and len(set(labels)) == len(S.LAYOUTS)
    assert layout_label("piece") == "Puzzle piece"
