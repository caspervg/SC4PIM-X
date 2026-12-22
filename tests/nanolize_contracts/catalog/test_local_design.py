import os
import sqlite3
import time

import pytest

from sc4pimx import catalog_db
from sc4pimx.DependencyCatalog import (
    DEFAULT_TIMEOUT_SECONDS,
    CatalogLookupResult,
    DependencyCatalogClient,
    format_catalog_match,
)
from sc4pimx.paths import catalog_db_path

SG_TGI = "0x6534284a, 0xcf94dbb8, 0x10f5333f"
ONE_ROW = ((SG_TGI, 1, "SG_Prop_PickupTruck_Small03"),)
SG = (0x6534284A, 0xCF94DBB8, 0x10F5333F)
SG_ROW = {
    "Package": "bsc:mega-props-sg-vol01",
    "TGI": SG_TGI,
    "Category": "Prop",
    "ExemplarName": "SG_Prop_PickupTruck_Small03",
    "FileName": "BSC MEGA Props - SG Vol01 v4.dat",
    "Subfolder": "100-props-textures",
    "Websites": "https://example.test/sg",
    "Author": "SG",
}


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


def test_default_timeouts():
    assert DEFAULT_TIMEOUT_SECONDS == 15.0
    assert catalog_db.DEFAULT_DOWNLOAD_TIMEOUT_SECONDS == 60.0


def test_tgi_text_is_lowercase_padded_and_masked_to_32_bits():
    assert catalog_db.format_tgi_text((0, 1, 0xABCDEF)) == "0x00000000, 0x00000001, 0x00abcdef"
    assert catalog_db.format_tgi_text([-1, 0xFFFFFFFF, 0x100000002]) == "0xffffffff, 0xffffffff, 0x00000002"


@pytest.mark.parametrize(
    "match, text",
    [
        ({"Package": " peg:247-mod ", "FileName": " peg247.dat "}, "catalog: peg:247-mod (peg247.dat)"),
        ({"Package": "peg:247-mod", "FileName": None}, "catalog: peg:247-mod"),
        ({"FileName": "peg247.dat"}, "catalog: peg247.dat"),
        ({"Package": "  ", "FileName": ""}, ""),
        ({}, ""),
    ],
)
def test_format_catalog_match_uses_the_parts_it_has(match, text):
    assert format_catalog_match(match) == text


def test_lookup_result_holds_status_and_matches():
    result = CatalogLookupResult("ok", [{"Package": "a"}])

    assert result.status == "ok"
    assert result.matches == [{"Package": "a"}]
    assert result == CatalogLookupResult("ok", [{"Package": "a"}])
    assert result != CatalogLookupResult("error", [{"Package": "a"}])


def test_paths_of_a_download_lie_beside_the_database():
    database = catalog_db_path()

    assert catalog_db.staging_path() == database.parent / "Catalog.db.new"
    assert catalog_db.part_path() == database.parent / "Catalog.db.part"


def test_rows_carry_the_values_of_the_joined_tables(tmp_path):
    path = build_catalog(tmp_path / "other.db")

    with catalog_db.open_database(path) as db:
        assert db.search_tgi(SG) == [SG_ROW]
        assert db.search_iids([0x10F5333F]) == [SG_ROW]


def test_open_database_accepts_a_path_with_uri_characters(tmp_path):
    path = build_catalog(tmp_path / "a#b c.db")

    with catalog_db.open_database(str(path)) as db:
        assert db.search_tgi(SG) == [SG_ROW]


def test_open_database_rejects_a_catalog_without_tgis(tmp_path):
    path = build_catalog(tmp_path / "empty.db", [])

    assert catalog_db.open_database(path) is None


def test_open_database_leaves_the_file_time_alone(tmp_path):
    path = build_catalog(tmp_path / "Catalog.db")
    os.utime(path, (1000000, 1000000))

    with catalog_db.open_database(path) as db:
        db.search_iids([0x10F5333F])

    assert path.stat().st_mtime == 1000000


def test_search_iids_finds_ids_far_down_a_long_request(tmp_path):
    path = build_catalog(tmp_path / "Catalog.db")

    with catalog_db.open_database(path) as db:
        assert db.search_iids(list(range(1200)) + [0x10F5333F]) == [SG_ROW]
        assert db.search_iids(iid for iid in [0x10F5333F]) == [SG_ROW]


def test_open_database_promotes_a_staged_download_first():
    build_catalog(catalog_db.staging_path())

    with catalog_db.open_database() as db:
        assert db.search_tgi(SG) == [SG_ROW]

    assert catalog_db_path().is_file()
    assert not catalog_db.staging_path().exists()


def test_open_database_of_an_explicit_path_promotes_nothing(tmp_path):
    staged = build_catalog(catalog_db.staging_path())

    assert catalog_db.open_database(tmp_path / "absent.db") is None
    assert staged.is_file()
    assert not catalog_db_path().exists()


def test_promote_staged_without_a_download_does_nothing():
    assert catalog_db.promote_staged() is False
    assert not catalog_db_path().exists()


@pytest.mark.parametrize(
    "settings, age_days, reason",
    [
        ({}, 13.0, ""),
        ({}, 15.0, "stale"),
        ({"RefreshIntervalDays": "3"}, 2.0, ""),
        ({"RefreshIntervalDays": "3"}, 4.0, "stale"),
        ({"RefreshIntervalDays": "soon"}, 13.0, ""),
        ({"RefreshIntervalDays": None}, 15.0, "stale"),
        ({"RefreshIntervalDays": -1}, 400.0, ""),
    ],
)
def test_refresh_reason_compares_the_file_age_with_the_interval(settings, age_days, reason):
    catalog_db.clear_download_failure()
    path = build_catalog(catalog_db_path())
    stamp = time.time() - age_days * 86400.0
    os.utime(path, (stamp, stamp))

    assert catalog_db.refresh_reason(dict(settings, UseLocalDatabase=True)) == reason


def test_refresh_reason_is_empty_unless_the_local_database_is_wanted():
    catalog_db.clear_download_failure()

    assert catalog_db.refresh_reason({}) == ""
    assert catalog_db.refresh_reason({"UseLocalDatabase": True}) == "missing"


@pytest.mark.parametrize("tgi", [None, ()])
def test_lookup_of_nothing_is_disabled(tgi):
    build_catalog(catalog_db_path())
    client = DependencyCatalogClient({"Enabled": True, "UseLocalDatabase": True})

    with client:
        assert client.search_tgi(tgi) == CatalogLookupResult("disabled", [])
        assert client.search_iid(None) == CatalogLookupResult("disabled", [])
        assert client.search_iids([]) == {}
        assert client.search_iids([None]) == {}


def test_client_is_disabled_unless_enabled():
    build_catalog(catalog_db_path())

    with DependencyCatalogClient({"UseLocalDatabase": True}) as client:
        assert client.search_tgi(SG) == CatalogLookupResult("disabled", [])
        assert client.search_iid(0x10F5333F) == CatalogLookupResult("disabled", [])
        assert client.search_iids([2, None, 1, 2]) == {
            2: CatalogLookupResult("disabled", []),
            1: CatalogLookupResult("disabled", []),
        }


def test_client_answers_from_the_local_database():
    build_catalog(catalog_db_path())

    with DependencyCatalogClient({"Enabled": True, "UseLocalDatabase": True}) as client:
        assert client.search_tgi(SG) == CatalogLookupResult("ok", [SG_ROW])
        assert client.search_iid(0x10F5333F) == CatalogLookupResult("ok", [SG_ROW])
        assert client.search_iid(0) == CatalogLookupResult("ok", [])
        assert client.search_iids([0x10F5333F, 7, 0x10F5333F]) == {
            0x10F5333F: CatalogLookupResult("ok", [SG_ROW]),
            7: CatalogLookupResult("ok", []),
        }


def test_client_ignores_the_local_database_unless_asked():
    build_catalog(catalog_db_path())

    with DependencyCatalogClient({"Enabled": True}) as client:
        assert not client.local_available
        assert not client.has_source
        assert client.search_tgi(SG) == CatalogLookupResult("disabled", [])


@pytest.mark.parametrize("base_url, has_source", [("", False), ("   ", False), (" / ", False), ("x", True)])
def test_has_source_follows_the_base_url(base_url, has_source):
    client = DependencyCatalogClient({"BaseUrl": base_url})

    assert client.has_source == has_source


def test_client_opens_the_database_on_first_use():
    client = DependencyCatalogClient({"Enabled": True, "UseLocalDatabase": True})
    build_catalog(catalog_db_path())

    with client:
        assert client.local_available
        assert client.has_source


def test_client_looks_for_the_database_only_once():
    with DependencyCatalogClient({"Enabled": True, "UseLocalDatabase": True}) as client:
        assert not client.local_available
        build_catalog(catalog_db_path())

        assert not client.local_available
        assert client.search_tgi(SG) == CatalogLookupResult("disabled", [])


def test_closed_client_no_longer_uses_the_database():
    build_catalog(catalog_db_path())
    client = DependencyCatalogClient({"Enabled": True, "UseLocalDatabase": True})
    assert client.search_tgi(SG).status == "ok"

    client.close()
    client.close()

    assert not client.local_available
    assert client.search_tgi(SG) == CatalogLookupResult("disabled", [])


def test_leaving_the_with_block_closes_and_keeps_the_exception():
    build_catalog(catalog_db_path())
    client = DependencyCatalogClient({"Enabled": True, "UseLocalDatabase": True})

    with pytest.raises(KeyError):
        with client:
            assert client.local_available
            raise KeyError("boom")

    assert not client.local_available


def test_unusable_url_is_reported_as_an_error_not_raised():
    client = DependencyCatalogClient(
        {
            "Enabled": True,
            "BaseUrl": "not-a-url",
            "TimeoutSeconds": "soon",
            "IidBatchSize": "many",
        }
    )

    assert client.search_tgi(SG) == CatalogLookupResult("error", [])
    assert client.search_iid(0x10F5333F) == CatalogLookupResult("error", [])
    assert client.search_iids([1, 2]) == {
        1: CatalogLookupResult("error", []),
        2: CatalogLookupResult("error", []),
    }
