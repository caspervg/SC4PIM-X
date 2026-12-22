import os

from sc4pimx.SC4VirtualDat import DatFileCache


def source(tmp_path, name="a.dat", body=b"0123456789"):
    path = tmp_path / name
    path.write_bytes(body)
    return str(path)


def test_an_unknown_file_is_a_miss(tmp_path):
    with DatFileCache(str(tmp_path / "cache.sqlite")) as cache:
        assert cache.stats() == (0, 0, 0)
        assert cache.lookup(source(tmp_path)) is None
        assert cache.lookup(str(tmp_path / "absent.dat")) is None
        assert cache.stats() == (0, 2, 0)


def test_a_stored_blob_is_read_at_the_next_open_and_a_bad_one_is_counted(tmp_path):
    db = str(tmp_path / "cache.sqlite")
    path = source(tmp_path)
    cache = DatFileCache(db).open()
    cache.queue_store(path, b"not a cache blob")
    cache.flush()
    cache.flush()
    assert cache.lookup(path) is None
    assert cache.stats() == (0, 1, 0)  # the lookups use what was there at open
    cache.close()
    cache.close()

    with DatFileCache(db).open() as again:
        assert again.lookup(path) is None
        assert again.stats() == (0, 0, 1)


def test_close_writes_what_was_queued_and_a_changed_file_is_stale(tmp_path):
    db = str(tmp_path / "cache.sqlite")
    path = source(tmp_path)
    with DatFileCache(db) as cache:
        cache.queue_store(path, b"blob")

    with open(path, "ab") as handle:
        handle.write(b"more")

    with DatFileCache(db) as again:
        assert again.lookup(path) is None
        assert again.stats() == (0, 1, 0)


def test_given_file_stats_are_used_instead_of_the_file(tmp_path):
    db = str(tmp_path / "cache.sqlite")
    path = str(tmp_path / "never_written.dat")
    key = os.path.normcase(os.path.abspath(path))
    with DatFileCache(db, stat_cache={key: (111, 222)}) as cache:
        cache.queue_store(path, b"blob")

    with DatFileCache(db, stat_cache={key: (111, 222)}) as same:
        assert same.lookup(path) is None
        assert same.stats() == (0, 0, 1)  # found and fresh, then unreadable
    with DatFileCache(db, stat_cache={key: (111, 223)}) as changed:
        assert changed.lookup(path) is None
        assert changed.stats() == (0, 1, 0)


def test_a_missing_file_is_not_stored(tmp_path):
    db = str(tmp_path / "cache.sqlite")
    path = str(tmp_path / "absent.dat")
    with DatFileCache(db) as cache:
        cache.queue_store(path, b"blob")

    source(tmp_path, "absent.dat")
    with DatFileCache(db) as again:
        assert again.lookup(path) is None
        assert again.stats() == (0, 1, 0)
