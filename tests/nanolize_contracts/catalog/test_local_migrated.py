import os
import sqlite3
import time

import pytest

from sc4pimx import catalog_db
from sc4pimx.paths import catalog_db_path

SG_TGI = "0x6534284a, 0xcf94dbb8, 0x10f5333f"
PEG_TGI = "0x6534284a, 0xc977c536, 0x2a7ccda2"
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


@pytest.fixture
def catalog():
    return build_catalog(catalog_db_path())


def test_search_tgi_returns_api_shaped_keys(catalog):
    with catalog_db.open_database() as db:
        matches = db.search_tgi((0x6534284A, 0xCF94DBB8, 0x10F5333F))

    assert len(matches) == 1
    assert set(matches[0]) == {
        "Package",
        "TGI",
        "Category",
        "ExemplarName",
        "FileName",
        "Subfolder",
        "Websites",
        "Author",
    }
    assert matches[0]["Package"] == "bsc:mega-props-sg-vol01"
    assert matches[0]["Category"] == "Prop"
    assert matches[0]["FileName"] == "BSC MEGA Props - SG Vol01 v4.dat"


def test_search_tgi_normalises_uppercase_input(catalog):
    assert catalog_db.format_tgi_text((0x6534284A, 0xCF94DBB8, 0x10F5333F)) == SG_TGI
    with catalog_db.open_database() as db:
        assert db.search_tgi((0x6534284A, 0xCF94DBB8, 0x10F5333F))
        assert db.search_tgi((0x6534284A, 0x00000000, 0x10F5333F)) == []


def test_search_iids_matches_last_eight_characters():
    build_catalog(
        catalog_db_path(),
        [
            (SG_TGI, 1, "SG_Prop_PickupTruck_Small03"),
            (PEG_TGI, 1, "Effect_SmallFountainB"),
        ],
    )

    with catalog_db.open_database() as db:
        matches = db.search_iids([0x10F5333F, 0x2A7CCDA2, 0xDEADBEEF])

    assert {match["TGI"] for match in matches} == {SG_TGI, PEG_TGI}


def test_search_iids_with_no_matches_returns_empty(catalog):
    with catalog_db.open_database() as db:
        assert db.search_iids([0xDEADBEEF]) == []
        assert db.search_iids([]) == []


def test_open_database_returns_none_when_missing():
    assert catalog_db.open_database() is None


def test_open_database_returns_none_on_corrupt_file():
    db_path = catalog_db_path()
    db_path.parent.mkdir(parents=True)
    db_path.write_bytes(b"not a database")

    assert catalog_db.open_database() is None


def test_open_database_returns_none_on_missing_table():
    db_path = build_catalog(catalog_db_path())
    conn = sqlite3.connect(str(db_path))
    conn.execute("DROP TABLE TGICategories")
    conn.commit()
    conn.close()

    assert catalog_db.open_database() is None


def test_wildcard_tgi_rows_are_accepted():
    build_catalog(
        catalog_db_path(),
        [
            ("#, 0x96a006b0, 0x000001ca", 1, "Family entry"),
            (SG_TGI, 1, "SG_Prop_PickupTruck_Small03"),
        ],
    )

    with catalog_db.open_database() as db:
        assert db is not None
        assert db.search_iids([0x000001CA])[0]["ExemplarName"] == "Family entry"


def test_open_database_returns_none_on_unexpected_tgi_format():
    build_catalog(catalog_db_path(), [("6534284A/CF94DBB8/10F5333F", 1, "x")])

    assert catalog_db.open_database() is None


def test_promote_staged_moves_new_over_db(catalog):
    catalog_db.staging_path().write_bytes(b"fresh")

    assert catalog_db.promote_staged() is True
    assert catalog.read_bytes() == b"fresh"
    assert not catalog_db.staging_path().exists()
    assert catalog_db.promote_staged() is False


def set_age_days(path, days):
    stamp = time.time() - days * 86400.0
    os.utime(path, (stamp, stamp))


def test_refresh_reason(catalog):
    catalog_db.clear_download_failure()
    settings = {"UseLocalDatabase": True, "RefreshIntervalDays": 14}
    set_age_days(catalog, 1.0)
    assert catalog_db.refresh_reason(settings) == ""

    set_age_days(catalog, 20.0)
    assert catalog_db.refresh_reason(settings) == "stale"

    assert catalog_db.refresh_reason({"UseLocalDatabase": False}) == ""
    assert catalog_db.refresh_reason({"UseLocalDatabase": True, "RefreshIntervalDays": 0}) == ""


def test_refresh_reason_missing_and_cooldown():
    catalog_db.clear_download_failure()
    catalog_db_path().parent.mkdir(parents=True)
    settings = {"UseLocalDatabase": True}

    assert catalog_db.refresh_reason(settings) == "missing"

    # A staged download counts as present: it is promoted on the next open.
    catalog_db.staging_path().write_bytes(b"x")
    assert catalog_db.refresh_reason(settings) == ""
    catalog_db.staging_path().unlink()

    catalog_db.note_download_failure()
    try:
        assert catalog_db.refresh_reason(settings) == ""
    finally:
        catalog_db.clear_download_failure()
    assert catalog_db.refresh_reason(settings) == "missing"
