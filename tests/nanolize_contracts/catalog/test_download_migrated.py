import sqlite3
import threading

import pytest

from sc4pimx import catalog_db
from sc4pimx.paths import catalog_db_path

SG_TGI = "0x6534284a, 0xcf94dbb8, 0x10f5333f"
ONE_ROW = ((SG_TGI, 1, "SG_Prop_PickupTruck_Small03"),)


def build_catalog(path, tgi_rows=ONE_ROW):
    """Minimal stand-in for the upstream Catalog.db schema."""
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path))
    conn.executescript("""
        CREATE TABLE Packages (Id INTEGER PRIMARY KEY, Name TEXT, Subfolder TEXT, Websites TEXT, Author TEXT);
        CREATE TABLE Files (Id INTEGER PRIMARY KEY, Name TEXT);
        CREATE TABLE PackageFiles (PackageId INTEGER, FileId INTEGER);
        CREATE TABLE TGIs (Id INTEGER PRIMARY KEY, FileId INTEGER, TGI TEXT, Category INTEGER, Name TEXT);
        CREATE TABLE TGICategories (Id INTEGER PRIMARY KEY, Name TEXT);
        INSERT INTO Packages VALUES (1, 'bsc:mega-props-sg-vol01', '100-props-textures', 'https://example.test/sg', 'SG');
        INSERT INTO Files VALUES (1, 'BSC MEGA Props - SG Vol01 v4.dat');
        INSERT INTO PackageFiles VALUES (1, 1);
        INSERT INTO TGICategories VALUES (1, 'Prop');
    """)
    conn.executemany("INSERT INTO TGIs (FileId, TGI, Category, Name) VALUES (1, ?, ?, ?)", tgi_rows)
    conn.commit()
    conn.close()
    return path


@pytest.fixture(autouse=True)
def user_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("APPDATA", str(tmp_path / "appdata"))
    monkeypatch.setenv("HOME", str(tmp_path / "home"))


def padded_catalog_bytes(tmp_path):
    """A catalog big enough to be a plausible download (over 1 MiB)."""
    source = build_catalog(tmp_path / "source.db")
    conn = sqlite3.connect(str(source))
    conn.execute("CREATE TABLE Padding (data BLOB)")
    conn.execute("INSERT INTO Padding VALUES (zeroblob(1200000))")
    conn.commit()
    conn.close()
    return source.read_bytes()


def served(tmp_path, data):
    """*data* as a file: URL, so that no network is needed."""
    path = tmp_path / "served.db"
    path.write_bytes(data)
    return path.as_uri()


def existing_database():
    target = catalog_db_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(b"existing database")
    return target


def test_download_writes_database_and_reports_progress(tmp_path):
    payload = padded_catalog_bytes(tmp_path)
    target = catalog_db_path()
    seen = []

    status = catalog_db.download_database(
        served(tmp_path, payload),
        progress=lambda phase, done, total: seen.append((phase, done, total)),
    )

    assert status == "ok"
    # Not byte-equal to the payload: indexes are added before promotion.
    assert target.stat().st_size >= len(payload)
    assert not catalog_db.part_path().exists()

    downloads = [entry for entry in seen if entry[0] == "download"]
    assert [entry[1] for entry in downloads] == sorted(entry[1] for entry in downloads)
    assert downloads[-1][1] == len(payload)
    assert all(entry[2] == len(payload) for entry in downloads)
    assert ("index", 0, 0) in seen


def test_downloaded_database_is_queryable(tmp_path):
    url = served(tmp_path, padded_catalog_bytes(tmp_path))

    assert catalog_db.download_database(url) == "ok"

    with catalog_db.open_database() as db:
        assert db.search_iids([0x10F5333F])


def test_build_indexes_speeds_up_lookups_without_changing_results(tmp_path):
    payload = padded_catalog_bytes(tmp_path)
    with catalog_db.open_database(tmp_path / "source.db") as db:
        before = db.search_iids([0x10F5333F])
    assert catalog_db.download_database(served(tmp_path, payload)) == "ok"
    with catalog_db.open_database() as db:
        after = db.search_iids([0x10F5333F])

    assert before == after


def test_cancel_leaves_existing_database_untouched(tmp_path):
    url = served(tmp_path, padded_catalog_bytes(tmp_path))
    target = existing_database()
    cancel = threading.Event()

    status = catalog_db.download_database(
        url,
        progress=lambda phase, done, total: cancel.set(),
        cancel=cancel,
    )

    assert status == "cancelled"
    assert target.read_bytes() == b"existing database"
    assert not catalog_db.part_path().exists()


def test_network_error_preserves_existing_database(tmp_path):
    target = existing_database()
    try:
        assert catalog_db.download_database((tmp_path / "unreachable.db").as_uri()) == "error"
        assert target.read_bytes() == b"existing database"
        # An offline user should not be asked again on the next lookup run.
        assert catalog_db.refresh_reason({"UseLocalDatabase": True}) == ""
    finally:
        catalog_db.clear_download_failure()


def test_implausible_size_is_rejected(tmp_path):
    target = catalog_db_path()
    try:
        assert catalog_db.download_database(served(tmp_path, b"<html>404</html>")) == "error"
        assert not target.exists()
    finally:
        catalog_db.clear_download_failure()


def test_non_catalog_payload_is_rejected(tmp_path):
    target = catalog_db_path()
    # Repeated so that it is large enough to reach the check of its content.
    url = served(tmp_path, b"not a database at all" * 60000)
    try:
        assert catalog_db.download_database(url) == "error"
        assert not target.exists()
        assert not catalog_db.staging_path().exists()
    finally:
        catalog_db.clear_download_failure()


def test_concurrent_download_reports_busy(tmp_path):
    url = served(tmp_path, padded_catalog_bytes(tmp_path))
    second = []

    def second_download():
        second.append(catalog_db.download_database(url))

    def progress(phase, done, total):
        if phase == "index":
            worker = threading.Thread(target=second_download, daemon=True)
            worker.start()
            worker.join(20)

    assert catalog_db.download_database(url, progress=progress) == "ok"
    assert second == ["busy"]
