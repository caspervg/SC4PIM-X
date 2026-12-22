"""The SC4Path catalog built from real DBPF entries, and lazy loading of its items."""
import struct

from sc4pimx.SC4DatTools import SC4Entry
from sc4pimx.SC4PathReader import (
    SC4PATH_MODEL_GID,
    SC4PATH_TEXTURE_GID,
    SC4PATH_TYPE,
    SC4PathCatalogItem,
    SC4PathFile,
    list_sc4path_entries,
    load_catalog_item,
)

CONTENT = (b"SC4PATHS\n1.1\n1\n1\n0\n"
           b"1\n0\n255\n255\n1\n0,0,0\n"
           b"1\n6\n0\n255\n255\n0,0,0\n")


class Dat:
    def __init__(self, *entries):
        self.allEntries = list(entries)


def entry_for(path, content=CONTENT, iid=0x5000, gid=SC4PATH_MODEL_GID, type_id=SC4PATH_TYPE):
    path.write_bytes(content)
    return SC4Entry(struct.pack("<5I", type_id, gid, iid, 0, len(content)), 0, str(path))


def test_listing_keeps_path_entries_once_sorted_by_instance_then_group(tmp_path):
    high = entry_for(tmp_path / "a.dat", iid=9, gid=SC4PATH_TEXTURE_GID)
    model = entry_for(tmp_path / "b.dat", iid=2, gid=SC4PATH_MODEL_GID)
    texture = entry_for(tmp_path / "c.dat", iid=2, gid=SC4PATH_TEXTURE_GID)
    repeat = entry_for(tmp_path / "d.dat", iid=2, gid=SC4PATH_MODEL_GID)
    other_type = entry_for(tmp_path / "e.dat", type_id=0x12345678)
    other_group = entry_for(tmp_path / "f.dat", gid=0x12345678)

    items = list_sc4path_entries(Dat(high, model, other_type, texture, repeat, other_group))

    assert [(item.iid, item.gid) for item in items] == [
        (2, SC4PATH_TEXTURE_GID), (2, SC4PATH_MODEL_GID), (9, SC4PATH_TEXTURE_GID)]
    assert [item.entry for item in items] == [texture, model, high]
    assert [item.file_name for item in items] == [texture.fileName, model.fileName, high.fileName]
    # Nothing is read while listing.
    assert [(item.path_file, item.error) for item in items] == [(None, "")] * 3
    assert model.rawContent is None


def test_listing_an_empty_or_unloaded_dat_gives_nothing():
    assert list_sc4path_entries(Dat()) == []
    assert list_sc4path_entries(object()) == []


def test_hex_iid_is_eight_digits_of_the_low_32_bits():
    assert SC4PathCatalogItem(iid=0, gid=0).hex_iid == "0x00000000"
    assert SC4PathCatalogItem(iid=0xABC, gid=0).hex_iid == "0x00000ABC"
    assert SC4PathCatalogItem(iid=0xFFFFFFFF, gid=0).hex_iid == "0xFFFFFFFF"
    assert SC4PathCatalogItem(iid=0x100000001, gid=0).hex_iid == "0x00000001"


def test_a_new_item_has_no_transports_and_a_file_without_paths_neither():
    item = SC4PathCatalogItem(iid=1, gid=2)

    assert (item.file_name, item.entry, item.path_file, item.error) == ("", None, None, "")
    assert item.transports == set()
    item.path_file = SC4PathFile("1.0", 0, 0, 0)
    assert item.transports == set()
    assert item.path_file.has_paths is False


def test_loading_parses_once_and_releases_the_entry_bytes(tmp_path):
    path = tmp_path / "paths.dat"
    entry = entry_for(path)
    item = list_sc4path_entries(Dat(entry))[0]

    assert load_catalog_item(item) == item

    parsed = item.path_file
    assert item.error == ""
    assert item.transports == {1, 6}
    assert parsed.has_paths is True
    assert entry.content is None
    assert entry.rawContent is None
    path.unlink()
    assert load_catalog_item(item) == item
    assert item.path_file == parsed
    assert item.error == ""


def test_loading_without_an_entry_is_missing():
    item = SC4PathCatalogItem(iid=1, gid=2)

    assert load_catalog_item(item) == item
    assert load_catalog_item(item).error == "missing"
    assert item.path_file is None
    assert item.transports == set()


def test_a_parse_error_is_recorded_and_not_retried(tmp_path):
    path = tmp_path / "paths.dat"
    entry = entry_for(path, b"NOTPATHS\n".ljust(len(CONTENT), b"\n"))
    item = SC4PathCatalogItem(iid=1, gid=2, entry=entry)

    load_catalog_item(item)

    assert item.error == "parse error: Line 1: expected SC4PATHS header"
    assert item.path_file is None
    assert entry.content is None
    assert entry.rawContent is None
    path.write_bytes(CONTENT)
    load_catalog_item(item)
    assert item.error == "parse error: Line 1: expected SC4PATHS header"
    assert item.path_file is None


def test_an_entry_that_cannot_be_read_is_a_load_error(tmp_path):
    path = tmp_path / "paths.dat"
    entry = entry_for(path)
    path.unlink()
    item = SC4PathCatalogItem(iid=1, gid=2, entry=entry)

    assert load_catalog_item(item) == item

    assert item.error.startswith("load error: ")
    assert item.path_file is None
    assert entry.content is None
    assert entry.rawContent is None
