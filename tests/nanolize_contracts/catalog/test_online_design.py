import json
import sqlite3
import threading

import pytest

from sc4pimx import catalog_db
from sc4pimx.DependencyCatalog import CatalogLookupResult, DependencyCatalogClient
from sc4pimx.paths import catalog_db_path

SG_TGI = "0x6534284a, 0xcf94dbb8, 0x10f5333f"
PEG_TGI = "0x6534284a, 0xc977c536, 0x2a7ccda2"
ONE_ROW = ((SG_TGI, 1, "SG_Prop_PickupTruck_Small03"),)
SG = (0x6534284A, 0xCF94DBB8, 0x10F5333F)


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


def online_client(tmp_path, body, **settings):
    """A client whose BaseUrl is made of files: both endpoints answer *body*."""
    base = tmp_path / "online"
    (base / "api").mkdir(parents=True)
    for name in ("search", "iid"):
        (base / "api" / name).write_text(body, encoding="utf-8")
    return DependencyCatalogClient(dict({"Enabled": True, "BaseUrl": base.as_uri() + "/"}, **settings))


def download_url(tmp_path):
    source = build_catalog(tmp_path / "source.db")
    conn = sqlite3.connect(str(source))
    conn.execute("CREATE TABLE Padding (data BLOB)")
    conn.execute("INSERT INTO Padding VALUES (zeroblob(1200000))")
    conn.commit()
    conn.close()
    return source.as_uri()


@pytest.mark.parametrize(
    "body",
    [
        json.dumps({"value": [{"Package": "a"}, 5, "text", None, {"Package": "b"}], "Count": 5}),
        json.dumps([{"Package": "a"}, [], {"Package": "b"}]),
    ],
)
def test_online_answer_keeps_the_objects_of_the_list(tmp_path, body):
    client = online_client(tmp_path, body)
    expected = CatalogLookupResult("ok", [{"Package": "a"}, {"Package": "b"}])

    assert client.search_tgi(SG) == expected
    assert client.search_iid(0x10F5333F) == expected


@pytest.mark.parametrize("body", ["{}", '{"value": "none"}', "7", "<html>", ""])
def test_online_answer_of_the_wrong_shape_is_an_error(tmp_path, body):
    client = online_client(tmp_path, body)

    assert client.search_tgi(SG) == CatalogLookupResult("error", [])
    assert client.search_iids([1]) == {1: CatalogLookupResult("error", [])}


def test_online_batches_are_split_by_the_instance_of_each_match(tmp_path):
    sg = {"Package": "sg", "TGI": SG_TGI}
    peg = {"Package": "peg", "TGI": PEG_TGI}
    unusable = [{"Package": "no tgi"}, {"TGI": "0x1, 0x2"}, {"TGI": "#, #, #"}]
    client = online_client(tmp_path, json.dumps([peg, sg] + unusable), IidBatchSize=2)

    results = client.search_iids([0x10F5333F, 1, 2, 0x2A7CCDA2, 3])

    assert results == {
        0x10F5333F: CatalogLookupResult("ok", [sg]),
        1: CatalogLookupResult("ok", []),
        2: CatalogLookupResult("ok", []),
        0x2A7CCDA2: CatalogLookupResult("ok", [peg]),
        3: CatalogLookupResult("ok", []),
    }


def test_missing_local_database_falls_back_online(tmp_path):
    client = online_client(tmp_path, '[{"Package": "from-api"}]', UseLocalDatabase=True)

    with client:
        assert not client.local_available
        assert client.has_source
        assert client.search_tgi(SG) == CatalogLookupResult("ok", [{"Package": "from-api"}])


def test_unreachable_catalog_is_an_error_each_time(tmp_path):
    client = DependencyCatalogClient({"Enabled": True, "BaseUrl": (tmp_path / "gone").as_uri()})

    assert client.search_tgi(SG) == CatalogLookupResult("error", [])
    assert client.search_tgi(SG) == CatalogLookupResult("error", [])


def test_download_creates_the_data_directory_and_reports_bytes(tmp_path):
    url = download_url(tmp_path)
    size = (tmp_path / "source.db").stat().st_size
    seen = []
    assert not catalog_db_path().parent.exists()

    assert catalog_db.download_database(url, progress=lambda *args: seen.append(args)) == "ok"

    assert seen[-1] == ("index", 0, 0)
    assert seen[-2] == ("download", size, size)
    assert {entry[0] for entry in seen[:-1]} == {"download"}
    assert catalog_db_path().is_file()
    assert not catalog_db.part_path().exists()
    assert not catalog_db.staging_path().exists()


def test_download_works_again_after_a_failure_and_ends_the_cooldown(tmp_path):
    catalog_db.clear_download_failure()
    wanted = {"UseLocalDatabase": True}
    try:
        assert catalog_db.download_database((tmp_path / "gone.db").as_uri()) == "error"
        assert catalog_db.refresh_reason(wanted) == ""

        assert catalog_db.download_database(download_url(tmp_path)) == "ok"
        catalog_db_path().unlink()
        assert catalog_db.refresh_reason(wanted) == "missing"
    finally:
        catalog_db.clear_download_failure()


def test_cancelled_download_starts_no_cooldown_and_can_be_repeated(tmp_path):
    catalog_db.clear_download_failure()
    url = download_url(tmp_path)
    cancel = threading.Event()
    cancel.set()
    seen = []

    status = catalog_db.download_database(url, progress=lambda *args: seen.append(args), cancel=cancel)

    assert status == "cancelled"
    assert seen == []
    assert not catalog_db_path().exists()
    assert not catalog_db.part_path().exists()
    assert catalog_db.refresh_reason({"UseLocalDatabase": True}) == "missing"
    assert catalog_db.download_database(url, cancel=threading.Event()) == "ok"


def test_tgi_and_iid_lookups_ask_their_own_endpoints(tmp_path):
    client = online_client(tmp_path, "[]")
    api = tmp_path / "online" / "api"
    (api / "search").write_text('[{"Package": "by-tgi"}]', encoding="utf-8")
    (api / "iid").write_text('[{"Package": "by-iid"}]', encoding="utf-8")

    assert client.search_tgi(SG) == CatalogLookupResult("ok", [{"Package": "by-tgi"}])
    assert client.search_iid(0x10F5333F) == CatalogLookupResult("ok", [{"Package": "by-iid"}])


def test_local_database_that_is_not_asked_for_is_passed_over(tmp_path):
    build_catalog(catalog_db_path())
    client = online_client(tmp_path, '[{"Package": "from-api"}]', UseLocalDatabase=False)

    assert client.search_tgi(SG) == CatalogLookupResult("ok", [{"Package": "from-api"}])


def test_disabled_client_answers_nothing_from_the_online_catalog(tmp_path):
    client = online_client(tmp_path, '[{"Package": "from-api"}]', Enabled=False)

    result = client.search_iid(0x10F5333F)

    assert result.status == "disabled"
    assert result.matches == []
