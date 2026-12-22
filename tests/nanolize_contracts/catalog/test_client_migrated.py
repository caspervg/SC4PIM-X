import json
import sqlite3

import pytest

from sc4pimx.DependencyCatalog import DependencyCatalogClient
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


def online(tmp_path, items=({"Package": "from-api", "TGI": SG_TGI},)):
    """A BaseUrl of files, answering both endpoints with *items*."""
    base = tmp_path / "online"
    (base / "api").mkdir(parents=True)
    for name in ("search", "iid"):
        (base / "api" / name).write_text(json.dumps(list(items)), encoding="utf-8")
    return base.as_uri()


def local_client(base_url, **settings):
    base = {"Enabled": True, "BaseUrl": base_url, "UseLocalDatabase": True}
    base.update(settings)
    return DependencyCatalogClient(base)


def test_catalog_client_accepts_bare_list_response(tmp_path):
    client = DependencyCatalogClient(
        {
            "Enabled": True,
            "BaseUrl": online(
                tmp_path,
                [
                    {
                        "Package": "bsc:textures-vol02",
                        "FileName": "BSC Textures Vol02.dat",
                    }
                ],
            ),
        }
    )

    result = client.search_tgi((0x7AB50E44, 0x0986135E, 0x35042000))

    assert result.status == "ok"
    assert result.matches[0]["Package"] == "bsc:textures-vol02"


def test_local_database_is_used_instead_of_the_api(tmp_path):
    build_catalog(catalog_db_path())

    with local_client(online(tmp_path)) as client:
        result = client.search_tgi((0x6534284A, 0xCF94DBB8, 0x10F5333F))

    assert result.status == "ok"
    assert result.matches[0]["Package"] == "bsc:mega-props-sg-vol01"


def test_failed_local_query_falls_back_to_the_api(tmp_path):
    db_path = build_catalog(catalog_db_path())

    with local_client(online(tmp_path)) as client:
        assert client.local_available
        # The database breaks after it was opened, so the query cannot run.
        conn = sqlite3.connect(str(db_path))
        conn.execute("DROP TABLE TGICategories")
        conn.commit()
        conn.close()

        result = client.search_tgi((0x6534284A, 0xCF94DBB8, 0x10F5333F))

    assert result.status == "ok"
    assert result.matches[0]["Package"] == "from-api"


def test_empty_local_result_is_authoritative(tmp_path):
    build_catalog(catalog_db_path())

    with local_client(online(tmp_path)) as client:
        result = client.search_tgi((0x6534284A, 0x00000000, 0x10F5333F))

    assert result.status == "ok"
    assert result.matches == []


def test_local_database_works_without_a_base_url():
    build_catalog(catalog_db_path())

    with local_client("") as client:
        assert client.has_source
        assert client.search_tgi((0x6534284A, 0xCF94DBB8, 0x10F5333F)).matches


def test_without_a_base_url_or_local_database_lookups_are_disabled():
    with local_client("") as client:
        assert not client.has_source
        assert client.search_tgi((0x6534284A, 0xCF94DBB8, 0x10F5333F)).status == "disabled"
        assert client.search_iids([0x10F5333F])[0x10F5333F].status == "disabled"


def test_local_search_iids_splits_matches_in_one_query(tmp_path):
    build_catalog(catalog_db_path())
    conn = sqlite3.connect(str(catalog_db_path()))
    conn.executescript("""
        INSERT INTO Packages VALUES (2, 'peg:247-mod', '', '', 'PEG');
        INSERT INTO Files VALUES (2, 'peg247.dat');
        INSERT INTO PackageFiles VALUES (2, 2);
        INSERT INTO TGIs (FileId, TGI, Category, Name)
            VALUES (2, '0x6534284a, 0xc977c536, 0x2a7ccda2', 1, 'Effect_SmallFountainB');
    """)
    conn.close()

    with local_client(online(tmp_path), IidBatchSize=1) as client:
        results = client.search_iids([0x10F5333F, 0x2A7CCDA2, 0xDEADBEEF])

    assert results[0x10F5333F].matches[0]["Package"] == "bsc:mega-props-sg-vol01"
    assert results[0x2A7CCDA2].matches[0]["Package"] == "peg:247-mod"
    assert results[0xDEADBEEF].matches == []
