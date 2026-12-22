import logging
import struct

import pytest

from sc4pimx.NetworkTileResolver import (
    NETWORK_TILE_EXEMPLAR_GROUP,
    RAIL_TILE_EXEMPLAR_GROUP,
    NetworkTileAsset,
    NetworkTileResolver,
    load_sc4path_info,
)
from sc4pimx.SC4DatTools import SC4Entry
from sc4pimx.SC4T21Sim import AVENUE

EXEMPLAR = 0x6534284A
FSH = 0x7AB50E44
FSH_GROUP = 0x1ABE787D
SC4PATH = 0x296678F7
ROAD_GROUP = 0x2821ED93
RKT0, RKT1, RKT4 = 0x27812820, 0x27812821, 0x27812824
TILE = 0x5D540000
PATH_TEXT = b"SC4PATHS\n1.1\n0\n0\n0\n"


class Plugins:
    """The loaded entries, as far as the tile resolver asks for them."""

    def __init__(self, *entries):
        self.allEntries = []
        self.by_tgi = {}
        self.t21TileIndex = {}
        self.add(*entries)

    def add(self, *entries):
        for entry in entries:
            self.allEntries.append(entry)
            self.by_tgi[entry.tgi] = entry

    def getEntry(self, t, g, i):
        return self.by_tgi.get((t, g, i))


def make_entry(tgi, data=None, file_name="tiles.dat"):
    entry = SC4Entry(struct.pack("IIIII", *tgi, 0, len(data or b"")), 0, file_name)
    if data is not None:
        entry.content = entry.rawContent = data
    return entry


def fsh_texture_entry(iid, group=FSH_GROUP, file_name="tiles.dat"):
    return make_entry((FSH, group, iid), file_name=file_name)


def binary_exemplar(iid, props=(), group=ROAD_GROUP, file_name="tiles.dat"):
    """A binary exemplar; *props* is a list of (property ID, Uint32 values)."""
    body = b"EQZB1###" + struct.pack("<IIII", 0, 0, 0, len(props))
    for prop_id, values in props:
        body += struct.pack("<IHHBHH", prop_id, 0x300, 0x80, 0, len(values), 0)
        body += struct.pack("<%dI" % len(values), *values)
    return make_entry((EXEMPLAR, group, iid), body, file_name)


def test_constants_of_the_tile_groups():
    assert NETWORK_TILE_EXEMPLAR_GROUP == 0xA8434037
    assert RAIL_TILE_EXEMPLAR_GROUP == 0xE8347989
    assert AVENUE == 6


def test_a_tile_without_resources_is_missing():
    asset = NetworkTileResolver(Plugins()).resolve(TILE)

    assert (asset.tile_id, asset.kind, asset.label, asset.source_file) == (TILE, "missing", "0x5D540000", "")
    assert asset.fsh_entries == {}
    assert asset.available_variations == ()
    assert asset.tile_exemplar_entry is None
    assert asset.s3d_rkt is None
    assert asset.sc4path_info == {"iid": TILE, "path_file": None, "entry": None, "error": "missing"}
    assert asset.best_fsh_entry() is None
    assert asset.drawn_variation(3) == 0


def test_the_tile_id_is_taken_as_32_bits():
    resolver = NetworkTileResolver(Plugins(fsh_texture_entry(0xFFFFFFF0)))

    assert resolver.resolve(-16).tile_id == 0xFFFFFFF0
    assert resolver.resolve(-16).kind == "fsh"
    assert resolver.resolve(0x1FFFFFFF0).label == "0xFFFFFFF0 (tiles.dat)"


def test_an_fsh_tile_lists_its_zooms_and_wealth_variations():
    entries = {(var, zoom): fsh_texture_entry(TILE + 0x10 * var + zoom, file_name="/plugins/nam/roads.dat")
               for var, zoom in [(0, 0), (0, 4), (2, 3), (7, 1), (8, 0)]}
    asset = NetworkTileResolver(Plugins(*entries.values())).resolve(TILE)

    assert asset.kind == "fsh"
    assert asset.available_variations == (0, 2, 7)
    assert {key: entry.tgi[2] for key, entry in asset.fsh_entries.items()} == {
        (0, 0): TILE, (0, 4): TILE + 4, (2, 3): TILE + 0x23, (7, 1): TILE + 0x71}
    assert asset.source_file == "/plugins/nam/roads.dat"
    assert asset.label == "0x5D540000 (roads.dat)"
    assert [asset.drawn_variation(v) for v in (0, 1, 2, 7, 8)] == [0, 0, 2, 7, 0]


def test_the_network_fsh_group_wins_over_other_groups():
    plugins = Plugins(fsh_texture_entry(TILE, 0x1111, "first.dat"), fsh_texture_entry(TILE, FSH_GROUP, "network.dat"),
                      fsh_texture_entry(TILE, 0x2222, "last.dat"), fsh_texture_entry(TILE + 1, 0x1111, "first.dat"),
                      fsh_texture_entry(TILE + 1, 0x2222, "last.dat"))

    entries = NetworkTileResolver(plugins).resolve(TILE).fsh_entries

    assert entries[(0, 0)].fileName == "network.dat"
    assert entries[(0, 1)].fileName == "first.dat"


@pytest.mark.parametrize("group", [
    0xA8434037, 0x2821ED93, 0xA92A02EA, 0xCBE084CB, 0xCB730FAC,
    0xEBE084D1, 0x6BE08658, 0xE8347989, 0x2B79DFFB, 0xEBE084C2,
])
def test_an_exemplar_of_each_network_group_gives_the_model(group):
    tile = binary_exemplar(TILE, [(RKT1, [1, 2, 3])], group=group, file_name="models.dat")
    plugins = Plugins(fsh_texture_entry(TILE), fsh_texture_entry(TILE + 0x10), tile)

    asset = NetworkTileResolver(plugins).resolve(TILE)

    assert asset.kind == "s3d"
    assert asset.s3d_rkt == (RKT1, (1, 2, 3))
    assert asset.tile_exemplar_entry.tgi == (EXEMPLAR, group, TILE)
    assert asset.available_variations == (0,)  # a model has no wealth variations
    assert asset.source_file == "models.dat"


def test_an_exemplar_of_another_group_is_not_a_tile_exemplar():
    plugins = Plugins(binary_exemplar(TILE, [(RKT1, [1, 2, 3])], group=0x12345678))

    asset = NetworkTileResolver(plugins).resolve(TILE)

    assert (asset.kind, asset.s3d_rkt, asset.tile_exemplar_entry) == ("missing", None, None)


@pytest.mark.parametrize("props, expected", [
    ([(RKT1, [1, 2, 3])], (RKT1, (1, 2, 3))),
    ([(RKT1, [1, 2])], None),
    ([(RKT4, list(range(8)))], (RKT4, tuple(range(8)))),
    ([(RKT4, list(range(7)))], None),
    ([(RKT0, [4, 5, 6]), (RKT1, [1, 2, 3])], (RKT0, (4, 5, 6))),
    ([(0x20, [7])], None),
])
def test_only_a_complete_model_property_makes_a_model_tile(props, expected):
    asset = NetworkTileResolver(Plugins(fsh_texture_entry(TILE), binary_exemplar(TILE, props, file_name="ex.dat"))).resolve(TILE)

    assert asset.s3d_rkt == expected
    assert asset.kind == ("s3d" if expected else "fsh")
    assert asset.source_file == "ex.dat"


def test_a_broken_tile_exemplar_warns_once(caplog):
    plugins = Plugins(fsh_texture_entry(TILE), make_entry((EXEMPLAR, ROAD_GROUP, TILE), b"EQZB1###", "broken.dat"))
    resolver = NetworkTileResolver(plugins)

    with caplog.at_level(logging.WARNING, logger="sc4pimx.NetworkTileResolver"):
        assert resolver.resolve(TILE).kind == "fsh"
        resolver.invalidate()
        assert resolver.resolve(TILE).kind == "fsh"

    warnings = [r.getMessage() for r in caplog.records
                if r.levelno == logging.WARNING and r.name == "sc4pimx.NetworkTileResolver"]
    assert len(warnings) == 1
    assert "0x5D540000" in warnings[0] and "broken.dat" in warnings[0]


def test_a_resolved_tile_stays_until_invalidate():
    plugins = Plugins()
    resolver = NetworkTileResolver(plugins)
    assert resolver.resolve(TILE).kind == "missing"

    plugins.add(fsh_texture_entry(TILE))
    assert resolver.resolve(TILE).kind == "missing"
    resolver.invalidate_t21_counts()  # drops the tile list only
    assert resolver.resolve(TILE).kind == "missing"
    resolver.invalidate()
    assert resolver.resolve(TILE).kind == "fsh"
    resolver.invalidate()
    resolver.invalidate()
    assert resolver.resolve(TILE).kind == "fsh"


@pytest.mark.parametrize("zooms, preferred, expected", [
    ([0, 2, 4], 2, 2),
    ([0, 1, 4], 3, 1),  # the closest lower zoom comes before a higher one
    ([3, 4], 1, 3),
    ([0], 4, 0),
    ([4], 0, 4),
])
def test_best_fsh_entry_picks_the_closest_zoom(zooms, preferred, expected):
    entries = {(0, z): fsh_texture_entry(TILE + z) for z in zooms}
    asset = NetworkTileAsset(tile_id=TILE, kind="fsh", fsh_entries=entries, available_variations=(0,))

    assert asset.best_fsh_entry(preferred_zoom=preferred).tgi[2] == TILE + expected


def test_best_fsh_entry_falls_back_to_variation_0():
    entries = {(0, 4): fsh_texture_entry(TILE + 4), (0, 3): fsh_texture_entry(TILE + 3), (1, 0): fsh_texture_entry(TILE + 0x10)}
    asset = NetworkTileAsset(tile_id=TILE, kind="fsh", fsh_entries=entries, available_variations=(0, 1))

    assert asset.best_fsh_entry().tgi[2] == TILE + 4
    assert asset.best_fsh_entry(variation=1).tgi[2] == TILE + 0x10  # its own zoom wins over variation 0
    assert asset.best_fsh_entry(variation=2, preferred_zoom=3).tgi[2] == TILE + 3


@pytest.mark.parametrize("variations, wealths, expected", [
    ((0, 1, 2, 3), (1, 2, 3), 3),
    ((0, 1, 2), (3, 2, 1), 2),
    ((0, 1), (1,), 1),
    ((0, 1), (3,), 0),
    ((0, 4), (4,), 0),
    ((2, 5), (1,), 2),
    ((), (1, 2, 3), 0),
    ((0, 3), (), 0),
])
def test_suggest_variation_for_t21_prefers_the_highest_wealth(variations, wealths, expected):
    asset = NetworkTileAsset(tile_id=TILE, kind="fsh", available_variations=variations)

    assert NetworkTileResolver.suggest_variation_for_t21(asset, wealths) == expected


def test_load_sc4path_info_looks_in_the_sc4path_groups_then_the_fallback():
    model = make_entry((SC4PATH, 0xA966883F, 5), PATH_TEXT)
    texture = make_entry((SC4PATH, 0x69668828, 5), PATH_TEXT)
    other = make_entry((SC4PATH, 0x1111, 6), PATH_TEXT)
    plugins = Plugins(model, texture, other)

    info = load_sc4path_info(plugins, 5)
    assert sorted(info) == ["entry", "error", "iid", "path_file"]
    assert (info["iid"], info["error"], info["path_file"].version) == (5, "", "1.1")
    assert info["entry"].tgi == model.tgi
    assert load_sc4path_info(Plugins(texture), 5)["entry"].tgi == texture.tgi
    assert load_sc4path_info(plugins, 6)["error"] == "missing"
    assert load_sc4path_info(plugins, 6, {6: other})["error"] == ""
    assert load_sc4path_info(plugins, 7, {6: other}) == {
        "iid": 7, "path_file": None, "entry": None, "error": "missing"}
    assert load_sc4path_info(plugins, -1)["iid"] == 0xFFFFFFFF


def test_load_sc4path_info_reports_a_bad_entry(tmp_path):
    bad = make_entry((SC4PATH, 0xA966883F, 1), b"NOTPATHS\n1.1\n")
    gone = make_entry((SC4PATH, 0xA966883F, 2), file_name=str(tmp_path / "gone.dat"))
    plugins = Plugins(bad, gone)

    parsed = load_sc4path_info(plugins, 1)
    assert parsed["error"] == "parse error: Line 1: expected SC4PATHS header"
    assert parsed["path_file"] is None and parsed["entry"].tgi == bad.tgi

    unread = load_sc4path_info(plugins, 2)
    assert unread["error"] == "unreadable"
    assert unread["path_file"] is None and unread["entry"].tgi == gone.tgi


def test_resolve_finds_the_paths_of_a_tile_in_any_group():
    plugins = Plugins(make_entry((SC4PATH, 0x1111, TILE), PATH_TEXT))

    asset = NetworkTileResolver(plugins).resolve(TILE)

    assert asset.sc4path_info["error"] == ""
    assert asset.sc4path_info["path_file"].version == "1.1"
    assert asset.kind == "missing"
