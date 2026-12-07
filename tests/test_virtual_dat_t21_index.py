"""Unit tests for the T21 index and the network caches of VirtualDat."""

import logging
import struct

from conftest import make_exemplar_entry, make_vdat

from sc4pimx.NetworkTileResolver import NetworkTileResolver
from sc4pimx.SC4DatTools import SC4Entry
from sc4pimx.SC4NetworkRules import RUL_TYPE
from sc4pimx.SC4T21Data import (
    EXEMPLAR_TYPE_ID,
    EXEMPLAR_TYPE_T21,
    PROP_EXEMPLAR_NAME,
    PROP_EXEMPLAR_TYPE,
    PROP_NETWORK_TILE_ID,
    T21_CATEGORY_ID,
    T21_GROUP_ID,
)


def _t21_entry(vdat, iid, file_name="mod.dat", tile_id=0x4B00):
    entry, _ex = make_exemplar_entry(
        vdat,
        (EXEMPLAR_TYPE_ID, T21_GROUP_ID, iid),
        [(PROP_EXEMPLAR_TYPE, [EXEMPLAR_TYPE_T21]), (PROP_EXEMPLAR_NAME, ["T21"]), (PROP_NETWORK_TILE_ID, [tile_id])],
        file_name=file_name,
    )
    return entry


def _plain_entry(tgi, file_name):
    return SC4Entry(struct.pack("IIIII", tgi[0], tgi[1], tgi[2], 0, 0), 0, file_name)


def test_add_t21_entry_lists_an_entry_once():
    vdat = make_vdat()
    entry = _t21_entry(vdat, 0x1001)
    vdat.addEntries([entry], None, False, False)
    desc = vdat.AddT21Entry(entry, release_exemplar=False)
    assert vdat.AddT21Entry(entry, release_exemplar=False) is desc
    vdat.RegisterT21Descriptor(desc)
    assert vdat.t21Descriptors == [desc]
    assert vdat.t21TileIndex == {0x4B00: [desc]}
    assert vdat.categories[T21_CATEGORY_ID].descriptors.count(desc) == 1
    assert desc.cats == [T21_CATEGORY_ID]

    other, _ex = make_exemplar_entry(vdat, (EXEMPLAR_TYPE_ID, 1, 2), [(PROP_EXEMPLAR_TYPE, [2])])
    assert vdat.AddT21Entry(other) is None
    assert vdat.t21Descriptors == [desc]


def test_a_t21_change_drops_the_tile_list_of_the_resolver():
    # The tile list counts the T21s of each tile, so it must not outlive a T21 change.
    vdat = make_vdat()
    resolver = vdat._networkTileResolver = NetworkTileResolver(vdat)
    entry = _t21_entry(vdat, 0x1002)
    resolver._browse_list = ["stale"]
    resolver._tile_exemplars[1] = "kept"
    desc = vdat.AddT21Entry(entry, release_exemplar=False)
    assert resolver._browse_list is None
    assert resolver._tile_exemplars == {1: "kept"}
    for change in (vdat.RefreshT21Descriptor, vdat.UnregisterT21Descriptor):
        resolver._browse_list = ["stale"]
        change(desc)
        assert resolver._browse_list is None


def test_remove_entry_keeps_the_tgi_index_right():
    vdat = make_vdat(read_properties=False)
    entries = [_plain_entry((0x1234, 1, iid), "a.dat") for iid in range(4)]
    vdat.addEntries(entries, None, False, False)
    vdat.cohorts.append(entries[1])
    resolver = vdat._networkTileResolver = NetworkTileResolver(vdat)
    resolver._tile_exemplars[1] = "stale"

    vdat.RemoveEntry(entries[1])

    assert vdat.cohorts == []
    assert vdat.allEntries == [entries[0], entries[2], entries[3]]
    assert vdat.getEntry(*entries[1].tgi) is None
    for entry in vdat.allEntries:
        assert vdat.getEntry(*entry.tgi) is entry
    assert resolver._tile_exemplars == {}


def test_only_a_rul_or_ltext_change_drops_the_network_rules():
    vdat = make_vdat(read_properties=False)
    rules, names = object(), {}
    vdat._network_rules, vdat._tile_piece_names = rules, names
    vdat.addEntries([_plain_entry((EXEMPLAR_TYPE_ID, 1, 1), "a.dat")], None, False, False)
    assert vdat.HasNetworkRules()
    assert vdat.GetNetworkRules() is rules
    assert vdat.GetTilePieceNames() is names
    vdat.addEntries([_plain_entry((RUL_TYPE, 0xA5BCF4B, 0x10000000), "rul.dat")], None, False, False)
    assert not vdat.HasNetworkRules()
    assert vdat._tile_piece_names is None


def test_overridden_entries_of_every_type_stay_with_their_file():
    # A save of a.dat writes every entry of a.dat, also the ones that b.dat overrides.
    vdat = make_vdat(read_properties=False)
    ex_tgi, other_tgi = (EXEMPLAR_TYPE_ID, 1, 1), (0x1234, 1, 1)
    old_ex, old_other = _plain_entry(ex_tgi, "a.dat"), _plain_entry(other_tgi, "a.dat")
    vdat.addEntries([old_ex, old_other], None, False, False)
    vdat.addEntries([_plain_entry(ex_tgi, "b.dat"), _plain_entry(other_tgi, "b.dat")], None, False, False)
    assert vdat.shadowed == {ex_tgi: ["a.dat"], other_tgi: ["a.dat"]}
    assert vdat.shadowed_entries == {ex_tgi: [old_ex], other_tgi: [old_other]}
    assert set(map(id, vdat.LoadedEntriesOfFile("a.dat"))) == {id(old_ex), id(old_other)}


def test_index_shadowed_t21s_lists_each_file_once_and_warns_on_a_bad_file(caplog):
    vdat = make_vdat()
    old = _t21_entry(vdat, 0x1003, file_name="old.dat")
    new = _t21_entry(vdat, 0x1003, file_name="new.dat")
    vdat.addEntries([old], None, False, False)
    vdat.addEntries([new], None, False, False)
    vdat.AddT21Entry(new, release_exemplar=False)
    # The same file loaded again gives a second entry for the same T21.
    again = _t21_entry(vdat, 0x1003, file_name="old.dat")
    vdat.shadowed_entries[old.tgi].append(again)
    vdat.IndexShadowedT21s()
    vdat.IndexShadowedT21s()
    assert [d.fileName for d in vdat.t21ShadowedDescriptors] == ["old.dat"]

    missing = _plain_entry(old.tgi, "missing.dat")
    vdat.shadowed_entries[old.tgi].append(missing)
    with caplog.at_level(logging.WARNING):
        vdat.IndexShadowedT21s()
    assert any(r.levelno == logging.WARNING and "missing.dat" in r.getMessage() for r in caplog.records)
