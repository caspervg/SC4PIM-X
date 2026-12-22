import json
import logging
import os
import sqlite3
import time

from sc4pimx import catalog_db
from sc4pimx.DependencyCatalog import DependencyCatalogClient, format_catalog_match
from sc4pimx.paths import catalog_db_path

SG = (0x6534284A, 0xCF94DBB8, 0x10F5333F)


def build_catalog(path, tgi_rows=(("0x6534284a, 0xcf94dbb8, 0x10f5333f", 1, "SG"),)):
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


def use_folder(tmp_path):
    saved = {name: os.environ.get(name) for name in ("APPDATA", "HOME")}
    os.environ["APPDATA"] = str(tmp_path / "appdata")
    os.environ["HOME"] = str(tmp_path / "home")
    catalog_db.clear_download_failure()
    logging.disable(logging.CRITICAL)
    return saved


def restore(saved):
    catalog_db.clear_download_failure()
    logging.disable(logging.NOTSET)
    for name, value in saved.items():
        if value is None:
            os.environ.pop(name, None)
        else:
            os.environ[name] = value


def shown(result):
    return (result.status, [sorted((key, str(value)) for key, value in row.items()) for row in result.matches])


def scenario_wildcard_and_uncategorised_rows(tmp_path):
    saved = use_folder(tmp_path)
    try:
        path = build_catalog(
            tmp_path / "c.db",
            [
                ("#, 0x96a006b0, 0x000001ca", None, None),
                ("0x6534284a, #, 0x000001ca", 9, "unknown category"),
            ],
        )
        with catalog_db.open_database(path) as db:
            return sorted(repr(sorted(row.items())) for row in db.search_iids([0x1CA]))
    finally:
        restore(saved)


def scenario_probe_of_various_broken_files(tmp_path):
    saved = use_folder(tmp_path)
    try:
        (tmp_path / "zero.db").write_bytes(b"")
        (tmp_path / "text.db").write_bytes(b"<html>not found</html>" * 100)
        (tmp_path / "folder.db").mkdir()
        build_catalog(tmp_path / "upper.db", [("0x6534284A, 0xCF94DBB8, 0x10F5333F", 1, "x")])
        build_catalog(tmp_path / "column.db")
        conn = sqlite3.connect(str(tmp_path / "column.db"))
        conn.execute("ALTER TABLE Packages DROP COLUMN Author")
        conn.commit()
        conn.close()
        names = ("zero.db", "text.db", "folder.db", "upper.db", "column.db")
        return [(name, catalog_db.open_database(tmp_path / name) is None) for name in names]
    finally:
        restore(saved)


def scenario_database_handle_used_after_close(tmp_path):
    saved = use_folder(tmp_path)
    try:
        db = catalog_db.open_database(build_catalog(tmp_path / "c.db"))
        db.close()
        db.close()
        return [db.search_tgi(SG), db.search_iids([0x10F5333F]), db.search_iids([])]
    finally:
        restore(saved)


def scenario_database_breaks_between_queries(tmp_path):
    saved = use_folder(tmp_path)
    try:
        build_catalog(catalog_db_path())
        with DependencyCatalogClient({"Enabled": True, "UseLocalDatabase": True}) as client:
            seen = [shown(client.search_tgi(SG))[0]]
            conn = sqlite3.connect(str(catalog_db_path()))
            conn.execute("ALTER TABLE TGICategories RENAME TO Gone")
            conn.commit()
            seen.append(shown(client.search_tgi(SG)))
            conn.execute("ALTER TABLE Gone RENAME TO TGICategories")
            conn.commit()
            conn.close()
            seen.append(shown(client.search_tgi(SG)))
            seen.append((client.local_available, client.has_source))
        return seen
    finally:
        restore(saved)


def scenario_promotion_replaces_an_older_database(tmp_path):
    saved = use_folder(tmp_path)
    try:
        build_catalog(catalog_db_path(), [("0x00000001, 0x00000002, 0x00000003", 1, "old")])
        build_catalog(catalog_db.staging_path(), [("0x00000001, 0x00000002, 0x00000003", 1, "new")])
        stamp = time.time() - 100 * 86400.0
        os.utime(catalog_db_path(), (stamp, stamp))
        settings = {"UseLocalDatabase": True}
        before = catalog_db.refresh_reason(settings)
        with catalog_db.open_database() as db:
            name = db.search_tgi((1, 2, 3))[0]["ExemplarName"]
        return [before, name, catalog_db.refresh_reason(settings), catalog_db.promote_staged()]
    finally:
        restore(saved)


def scenario_cooldown_with_a_stale_database(tmp_path):
    saved = use_folder(tmp_path)
    try:
        path = build_catalog(catalog_db_path())
        os.utime(path, (1000000, 1000000))
        settings = {"UseLocalDatabase": True}
        seen = [catalog_db.refresh_reason(settings)]
        catalog_db.note_download_failure()
        seen.append(catalog_db.refresh_reason(settings))
        catalog_db.note_download_failure()
        catalog_db.clear_download_failure()
        seen.append(catalog_db.refresh_reason(settings))
        return seen
    finally:
        restore(saved)


def scenario_match_values_that_are_not_text():
    return [
        format_catalog_match({"Package": 12, "FileName": 0}),
        format_catalog_match({"Package": None, "FileName": 3.5}),
        format_catalog_match({"Package": "a (b)", "FileName": "c\nd"}),
    ]


def scenario_iids_given_as_text_and_repeated(tmp_path):
    saved = use_folder(tmp_path)
    try:
        build_catalog(catalog_db_path())
        iid = 0x10F5333F
        with DependencyCatalogClient({"Enabled": True, "UseLocalDatabase": True}) as client:
            results = client.search_iids([str(iid), iid, None, "7"])
        return [(key, shown(value)[0], len(value.matches)) for key, value in results.items()]
    finally:
        restore(saved)


def scenario_online_answers_with_numbers_and_nested_values(tmp_path):
    saved = use_folder(tmp_path)
    try:
        base = tmp_path / "online"
        (base / "api").mkdir(parents=True)
        body = json.dumps(
            {"value": [{"TGI": "0x1,0x2,0x3", "n": 1}, {"TGI": " 1 , 2 , 3 "}, {"TGI": "0x1, 0x2, zz"}, {"TGI": None}]}
        )
        (base / "api" / "iid").write_text(body, encoding="utf-8")
        client = DependencyCatalogClient({"Enabled": True, "BaseUrl": "  " + base.as_uri() + "//  "})
        results = client.search_iids([3])
        return [shown(results[3]), shown(client.search_iid(3))]
    finally:
        restore(saved)
