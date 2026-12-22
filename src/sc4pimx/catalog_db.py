"""Local SQLite copy of the SC4 Prop & Texture Catalog (github.com/noah-severyn/SC4PropTextureCatalog, MIT).

A download is validated and indexed as .part, renamed to .new, then promoted over Catalog.db; indexing comes first
because os.replace keeps the mtime that staleness is derived from, and promotion is retried on open because
Windows cannot rename onto an open file.
"""
import logging
import os
import re
import sqlite3
import threading
import time
from email.utils import formatdate
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from .config import DEFAULT_DEPENDENCY_CATALOG
from .paths import catalog_db_path, ensure_user_data_dir

logger = logging.getLogger(__name__)

DEFAULT_DATABASE_URL = DEFAULT_DEPENDENCY_CATALOG["DatabaseUrl"]
DEFAULT_REFRESH_INTERVAL_DAYS = DEFAULT_DEPENDENCY_CATALOG["RefreshIntervalDays"]
DEFAULT_DOWNLOAD_TIMEOUT_SECONDS = 60.0

_CHUNK_BYTES = 256 * 1024
# Outside these bounds a download is a redirect or error page, not the database.
_MIN_PLAUSIBLE_BYTES = 1 * 1024 * 1024
_MAX_PLAUSIBLE_BYTES = 200 * 1024 * 1024
_SQL_PARAM_CHUNK = 500  # below SQLite's old limit of 999 variables
FAILURE_COOLDOWN_SECONDS = 3600.0

REQUIRED_TABLES = ("Packages", "PackageFiles", "Files", "TGIs", "TGICategories")
# TGIs.TGI is lowercase text; "#" is the catalog's wildcard.
_TGI_TEXT_RE = re.compile(r"^(0x[0-9a-f]{8}|#), (0x[0-9a-f]{8}|#), (0x[0-9a-f]{8}|#)$")

_SELECT = """
SELECT Packages.Name AS Package, TGIs.TGI AS TGI, TGICategories.Name AS Category, TGIs.Name AS ExemplarName,
       Files.Name AS FileName, Packages.Subfolder AS Subfolder, Packages.Websites AS Websites,
       Packages.Author AS Author
FROM TGIs
JOIN Files ON Files.Id = TGIs.FileId
JOIN PackageFiles ON PackageFiles.FileId = Files.Id
JOIN Packages ON Packages.Id = PackageFiles.PackageId
LEFT JOIN TGICategories ON TGICategories.Id = TGIs.Category
"""

_download_lock = threading.Lock()
_failed_until = 0.0  # time.monotonic()


def database_path() -> Path:
    return catalog_db_path()


def staging_path() -> Path:
    return database_path().with_suffix(".db.new")


def part_path() -> Path:
    return database_path().with_suffix(".db.part")


def _mtime(path: Path):
    try:
        return path.stat().st_mtime
    except OSError:
        return None


def promote_staged() -> bool:
    staged = staging_path()
    if not staged.is_file():
        return False
    try:
        os.replace(staged, database_path())
    except OSError as exc:
        logger.debug("Catalog database still in use, promotion deferred: %s", exc)
        return False
    logger.info("Catalog database updated from %s", staged.name)
    return True


def note_download_failure() -> None:
    global _failed_until
    _failed_until = time.monotonic() + FAILURE_COOLDOWN_SECONDS


def clear_download_failure() -> None:
    global _failed_until
    _failed_until = 0.0


def refresh_reason(settings) -> str:
    """'', 'missing' or 'stale'."""
    if not settings.get("UseLocalDatabase", False) or time.monotonic() < _failed_until:
        return ""
    if not database_path().is_file():
        # A staged download is promoted on the next open.
        return "" if staging_path().is_file() else "missing"
    try:
        interval = float(settings.get("RefreshIntervalDays", DEFAULT_REFRESH_INTERVAL_DAYS))
    except (TypeError, ValueError):
        interval = DEFAULT_REFRESH_INTERVAL_DAYS
    mtime = _mtime(database_path())
    if interval <= 0 or mtime is None:
        return ""
    return "stale" if max(0.0, (time.time() - mtime) / 86400.0) > interval else ""


def format_tgi_text(tgi) -> str:
    return "0x%08x, 0x%08x, 0x%08x" % tuple(int(part) & 0xFFFFFFFF for part in tgi)


class LocalCatalogDatabase:
    """Read-only catalog handle. Queries return None, never raise; the first failure retires the handle."""

    def __init__(self, db_path):
        self.db_path = str(db_path)
        self._conn = None
        self._lock = threading.Lock()
        self._dead = False

    def open(self):
        """self, or None when the file is not a usable catalog."""
        try:
            # mode=ro leaves the mtime alone and creates no -wal/-shm files.
            path = self.db_path.replace("?", "%3f").replace("#", "%23")
            self._conn = sqlite3.connect("file:%s?mode=ro" % path, uri=True, check_same_thread=False, timeout=5.0)
        except sqlite3.DatabaseError as exc:
            logger.warning("Could not open catalog database %s: %s", self.db_path, exc)
            return None
        self._conn.row_factory = sqlite3.Row
        for pragma in ("query_only=1", "cache_size=-32000", "mmap_size=268435456"):
            try:
                self._conn.execute("PRAGMA %s" % pragma)
            except sqlite3.DatabaseError:
                logger.debug("Could not set PRAGMA %s on the catalog database", pragma)
        if not self._probe():
            self.close()
            return None
        return self

    def _probe(self) -> bool:
        try:
            names = {row[0] for row in self._conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
            missing = [table for table in REQUIRED_TABLES if table not in names]
            if missing:
                logger.warning("Catalog database is missing table(s): %s", ", ".join(missing))
                return False
            self._conn.execute(_SELECT + " WHERE TGIs.TGI = ? LIMIT 1", ("",)).fetchall()
            sample = [str(row[0] or "") for row in self._conn.execute("SELECT TGI FROM TGIs LIMIT ?", (25,))]
        except sqlite3.DatabaseError as exc:
            logger.warning("Catalog database failed validation: %s", exc)
            return False
        if not sample:
            logger.warning("Catalog database contains no TGIs")
            return False
        # A format change upstream would otherwise look like "no matches".
        if not any(map(_TGI_TEXT_RE.match, sample)):
            logger.warning("Catalog database TGI format not recognised: %r", sample[0])
            return False
        return True

    def close(self) -> None:
        if self._conn is not None:
            try:
                self._conn.close()
            except sqlite3.DatabaseError:
                pass
            self._conn = None

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        self.close()
        return False

    def _query(self, sql, params):
        if self._dead or self._conn is None:
            return None
        try:
            with self._lock:
                return [dict(row) for row in self._conn.execute(sql, params)]
        except sqlite3.DatabaseError as exc:
            logger.warning("Catalog database query failed, using the online catalog: %s", exc)
            self._dead = True
            return None

    def search_tgi(self, tgi):
        return self._query(_SELECT + " WHERE TGIs.TGI = ? LIMIT 2000", (format_tgi_text(tgi),))

    def search_iids(self, iids):
        keys = ["%08x" % (int(iid) & 0xFFFFFFFF) for iid in iids]
        matches = []
        for start in range(0, len(keys), _SQL_PARAM_CHUNK):
            chunk = keys[start:start + _SQL_PARAM_CHUNK]
            marks = ", ".join("?" * len(chunk))
            rows = self._query("%s WHERE substr(TGIs.TGI, -8) IN (%s)" % (_SELECT, marks), chunk)
            if rows is None:
                return None
            matches.extend(rows)
        return matches


def open_database(path=None):
    """The usable local catalog or None; without a path, a staged download is promoted first."""
    if path is None:
        promote_staged()
        path = database_path()
    if not Path(path).is_file():
        return None
    return LocalCatalogDatabase(path).open()


def _build_indexes(path, progress=None) -> None:
    # Best effort, lookups are only slower without them. ANALYZE makes the planner use the expression index.
    if progress is not None:
        progress("index", 0, 0)
    conn = None
    try:
        conn = sqlite3.connect(str(path))
        existing = [str(row[1]).lower() for row in conn.execute("PRAGMA index_list(TGIs)")]
        indexes = [("tgi_iid", "TGIs(substr(TGI, -8))"), ("pkgfiles_file", "PackageFiles(FileId)")]
        if not any("tgi" in name for name in existing):
            indexes.append(("tgi_full", "TGIs(TGI)"))
        for name, target in indexes:
            conn.execute("CREATE INDEX IF NOT EXISTS idx_sc4pimx_%s ON %s" % (name, target))
        conn.execute("ANALYZE")
        conn.commit()
    except sqlite3.DatabaseError as exc:
        logger.warning("Could not index the catalog database (lookups will be slower): %s", exc)
    finally:
        if conn is not None:
            try:
                conn.close()
            except sqlite3.DatabaseError:
                pass


def _validate_download(path) -> bool:
    try:
        size = path.stat().st_size
    except OSError:
        return False
    if size < _MIN_PLAUSIBLE_BYTES:
        logger.warning("Downloaded catalog database is implausibly small (%d bytes)", size)
        return False
    db = LocalCatalogDatabase(path).open()
    if db is None:
        return False
    db.close()
    return True


def _failed(message, exc) -> str:
    logger.warning(message, exc)
    note_download_failure()
    return "error"


def download_database(url=None, timeout=DEFAULT_DOWNLOAD_TIMEOUT_SECONDS, progress=None, cancel=None) -> str:
    """Return "ok", "unchanged", "cancelled", "error" or "busy"; never raises.

    progress(phase, done, total) gets phase "download" or "index"; cancel is an Event polled between chunks.
    The existing database is kept unless the new one validates.
    """
    if not _download_lock.acquire(blocking=False):
        return "busy"
    target, part, staged = database_path(), part_path(), staging_path()
    try:
        ensure_user_data_dir()
        request = Request(DEFAULT_DATABASE_URL if url is None else url, headers={"User-Agent": "SC4PIM-X"})
        mtime = _mtime(target)
        if mtime is not None:
            request.add_header("If-Modified-Since", formatdate(mtime, usegmt=True))
        try:
            with urlopen(request, timeout=timeout) as response:
                try:
                    total = int(response.headers.get("Content-Length") or 0)
                except (TypeError, ValueError):
                    total = 0
                if total and not _MIN_PLAUSIBLE_BYTES <= total <= _MAX_PLAUSIBLE_BYTES:
                    logger.warning("Refusing catalog download of implausible size %d", total)
                    return "error"
                done = 0
                with open(part, "wb") as stream:
                    while True:
                        if cancel is not None and cancel.is_set():
                            return "cancelled"
                        chunk = response.read(_CHUNK_BYTES)
                        if not chunk:
                            break
                        stream.write(chunk)
                        done += len(chunk)
                        if progress is not None:
                            progress("download", done, total)
        except OSError as exc:
            if isinstance(exc, HTTPError) and exc.code == 304:
                try:
                    os.utime(target, None)  # restart the staleness clock
                except OSError:
                    pass
                return "unchanged"
            return _failed("Catalog database download failed: %s", exc)
        if not _validate_download(part):
            note_download_failure()
            return "error"
        _build_indexes(part, progress)
        try:
            os.replace(part, staged)
        except OSError as exc:
            return _failed("Could not stage the downloaded catalog database: %s", exc)
        clear_download_failure()
        promote_staged()
        return "ok"
    finally:
        try:
            if part.exists():
                part.unlink()
        except OSError:
            pass
        _download_lock.release()
