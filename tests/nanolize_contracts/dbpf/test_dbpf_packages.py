import struct

import pytest

from sc4pimx.SC4Data import make_ltext_entry
from sc4pimx.SC4DatTools import (
    DatFile,
    SC4Entry,
    WriteADat,
    snapshot_entry_content,
    write_entries_atomic,
)

PNG = (0x856DDBAC, 0x6A386D26, 0x00000001)
OTHER = (0x856DDBAC, 0x6A386D26, 0x00000002)
LTEXT = (0x2026960B, 0x00000010, 0x00000020)


def new_entry(tgi, body, file_name):
    entry = SC4Entry(struct.pack("<IIIII", tgi[0], tgi[1], tgi[2], 0, len(body)), 0, file_name)
    entry.content = entry.rawContent = body
    return entry


def build(path, bodies, recompress=False):
    WriteADat(str(path), [new_entry(tgi, body, str(path)) for tgi, body in bodies], None, recompress)


def load(path):
    return {entry.tgi: entry for entry in DatFile(str(path), None, False).entries}


def stored(entry):
    """The bytes of the entry, decompressed."""
    return snapshot_entry_content(entry)


def test_a_written_package_has_the_dbpf_layout(tmp_path):
    path = tmp_path / "a.dat"
    build(path, [(PNG, b"abc"), (OTHER, b"defgh")])

    data = path.read_bytes()
    assert data[:4] == b"DBPF"
    assert struct.unpack_from("<II", data, 4) == (1, 0)
    index_type, count, position, length = struct.unpack_from("<IIII", data, 32)
    assert (index_type, count, position, length) == (7, 2, 104, 40)
    assert data[96:104] == b"abcdefgh"
    assert data[104:] == (
        struct.pack("<IIIII", *PNG, 96, 3) + struct.pack("<IIIII", *OTHER, 99, 5)
    )


def test_loading_keeps_order_and_tgi_and_reads_bodies_on_demand(tmp_path):
    path = tmp_path / "a.SC4Lot"
    build(path, [(OTHER, b"second"), (PNG, b"first")])

    entries = DatFile(str(path), None, False).entries

    assert [e.tgi for e in entries] == [OTHER, PNG]
    png = entries[1]
    assert png.TGI == {"t": PNG[0], "g": PNG[1], "i": PNG[2]}
    assert png.IsItThisTGI(PNG) is True
    assert png.IsItThisTGI(OTHER) is False
    assert png.fileName == str(path)
    assert png.rawContent is None
    assert png.read_file(None, True, True) is True
    assert png.content == b"first"
    assert png.read_file(None, True, True) is False


def test_an_empty_package_loads_with_no_entries(tmp_path):
    path = tmp_path / "empty.SC4Desc"
    build(path, [])

    assert path.stat().st_size == 96
    assert list(DatFile(str(path), None, False).entries) == []


def test_recompressing_shrinks_a_dirty_entry_and_adds_a_directory(tmp_path):
    path = tmp_path / "a.dat"
    big = b"abcd" * 500
    small = b"abcd" * 100  # not worth compressing on a whole-package write
    entries = [new_entry(PNG, big, str(path)), new_entry(OTHER, small, str(path))]
    for entry in entries:
        entry.dirty = True

    WriteADat(str(path), entries, None, True)

    assert path.stat().st_size < len(big)
    loaded = load(path)
    directory = (0xE86B1EEF, 0xE86B1EEF, 0x286B1F03)
    assert set(loaded) == {PNG, OTHER, directory}
    assert loaded[PNG].compressed is True
    assert loaded[OTHER].compressed is False
    assert stored(loaded[PNG]) == big
    assert stored(loaded[OTHER]) == small
    loaded[PNG].read_file(None, True, True)
    assert loaded[PNG].compressed is True
    assert loaded[PNG].content == big

    # rewriting what was loaded keeps one directory and the compression
    WriteADat(str(path), list(loaded.values()), None, False)
    again = load(path)
    assert set(again) == {PNG, OTHER, directory}
    assert again[PNG].compressed is True
    assert stored(again[PNG]) == big


def test_without_recompression_nothing_is_compressed(tmp_path):
    path = tmp_path / "a.dat"
    big = b"abcd" * 500
    entry = new_entry(PNG, big, str(path))
    entry.dirty = True

    WriteADat(str(path), [entry], None, False)

    loaded = load(path)
    assert set(loaded) == {PNG}
    assert loaded[PNG].compressed is False
    assert stored(loaded[PNG]) == big


@pytest.mark.parametrize("on_save, compressed", [(None, False), (True, True), (False, False)])
def test_maj_marks_the_entry_dirty_and_follows_compress_on_save(on_save, compressed):
    body = b"ab" * 40  # far below the whole-package threshold
    entry = new_entry(PNG, b"old", "a.dat")
    entry.compressOnSave = on_save
    entry.content = body

    entry.Maj()

    assert entry.dirty is True
    assert entry.compressed is compressed
    assert entry.lenContent == 80
    if compressed:
        assert entry.filesize < 80
    else:
        assert entry.rawContent == body
        assert entry.filesize == 80


def test_snapshot_reads_without_changing_the_entry(tmp_path):
    path = tmp_path / "a.dat"
    build(path, [(PNG, b"payload")])
    entry = load(path)[PNG]

    assert snapshot_entry_content(entry) == b"payload"
    assert entry.rawContent is None
    assert snapshot_entry_content(None) is None
    path.unlink()
    assert snapshot_entry_content(entry) is None


def test_atomic_write_replaces_the_file_and_leaves_no_temporary(tmp_path):
    path = tmp_path / "a.dat"
    path.write_bytes(b"previous")

    write_entries_atomic(str(path), [new_entry(PNG, b"new", "elsewhere.dat")])

    assert stored(load(path)[PNG]) == b"new"
    assert [p.name for p in tmp_path.iterdir()] == ["a.dat"]


def test_a_failed_atomic_write_leaves_the_file_unchanged(tmp_path):
    path = tmp_path / "a.dat"
    # OTHER carries the QFS signature over a broken stream, so its body cannot be read
    build(path, [(PNG, b"keep me"), (OTHER, struct.pack("<I", 9) + b"\x10\xfb\xff\xff\xff")])
    before = path.read_bytes()
    with pytest.raises(OSError):
        write_entries_atomic(str(path), [load(path)[OTHER]])

    assert path.read_bytes() == before
    assert [p.name for p in tmp_path.iterdir()] == ["a.dat"]


class Log:
    def __init__(self):
        self.errors = []
        self.increments = 0

    def LogError(self, message):
        self.errors.append(message)

    def Increment(self):
        self.increments += 1


def test_a_file_that_is_not_dbpf_loads_empty_and_is_reported(tmp_path):
    path = tmp_path / "bad.dat"
    path.write_bytes(b"not a package" * 10)
    log = Log()

    package = DatFile(str(path), log, False)

    assert list(package.entries) == []
    assert log.errors == ["Not a valid SC4 file : %s" % path, "error in file: %s" % path]
    assert list(DatFile(str(path), None, False).entries) == []


def test_a_missing_file_is_reported(tmp_path):
    path = tmp_path / "absent.dat"
    log = Log()

    assert list(DatFile(str(path), log, False).entries) == []
    assert log.errors == ["error in file: %s" % path]


def test_the_progress_object_is_stepped_once_per_index_record(tmp_path):
    path = tmp_path / "a.dat"
    build(path, [(PNG, b"a"), (OTHER, b"b")])
    log = Log()

    DatFile(str(path), log, False)

    assert log.increments == 2
    assert log.errors == []


def test_a_repeated_tgi_in_one_file_keeps_the_first(tmp_path):
    path = tmp_path / "a.dat"
    build(path, [(PNG, b"first"), (PNG, b"second")])

    entries = DatFile(str(path), None, False).entries

    assert len(entries) == 1
    assert stored(entries[0]) == b"first"


def test_make_ltext_entry_builds_a_savable_text_resource(tmp_path):
    path = tmp_path / "a.dat"
    entry = make_ltext_entry(*LTEXT, "Caf\u00e9", str(path))

    body = b"\x04\x00\x00\x10" + "Caf\u00e9".encode("utf-16-le")
    assert entry.tgi == LTEXT
    assert entry.content == body
    assert entry.dirty is True
    write_entries_atomic(str(path), [entry])
    loaded = load(path)[LTEXT]
    loaded.read_file(None, True, True)
    assert loaded.content == body
    assert make_ltext_entry(*LTEXT, "", "b.dat").content == b"\x00\x00\x00\x10"
