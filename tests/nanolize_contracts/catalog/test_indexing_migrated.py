import sqlite3

import pytest

from sc4pimx import catalog_db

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


def test_queries_still_work_when_indexing_fails(tmp_path):
    source = build_catalog(tmp_path / "source.db")
    conn = sqlite3.connect(str(source))
    conn.execute("CREATE TABLE Padding (data BLOB)")
    conn.execute("INSERT INTO Padding VALUES (zeroblob(1200000))")
    conn.commit()
    conn.close()

    def progress(phase, done, total):
        # The download is about to be indexed: make it read-only, so that
        # writing the indexes fails with "attempt to write a readonly database".
        if phase == "index":
            catalog_db.part_path().chmod(0o444)

    assert catalog_db.download_database(source.as_uri(), progress=progress) == "ok"

    with catalog_db.open_database() as db:
        assert db.search_tgi((0x6534284A, 0xCF94DBB8, 0x10F5333F))
