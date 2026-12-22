"""Dependency lookups in the local SQLite catalog (catalog_db), falling back to the hosted API."""
from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from urllib.parse import urlencode
from urllib.request import urlopen

from . import catalog_db

logger = logging.getLogger(__name__)

DEFAULT_TIMEOUT_SECONDS = 15.0
DEFAULT_IID_BATCH_SIZE = 25


@dataclass(frozen=True)
class CatalogLookupResult:
    status: str  # "ok", "disabled" or "error"
    matches: list


def _number(settings, key, kind, default, minimum):
    try:
        return max(minimum, kind(settings.get(key, default)))
    except (TypeError, ValueError):
        return default


class DependencyCatalogClient:
    def __init__(self, settings):
        self.enabled = bool(settings.get("Enabled", False))
        self.base_url = str(settings.get("BaseUrl", "")).strip().rstrip("/")
        self.timeout = _number(settings, "TimeoutSeconds", float, DEFAULT_TIMEOUT_SECONDS, 1.0)
        self.iid_batch_size = _number(settings, "IidBatchSize", int, DEFAULT_IID_BATCH_SIZE, 1)
        # False here so that a bare dict never reaches for the user's database; config.py has the real default.
        self.use_local = bool(settings.get("UseLocalDatabase", False))
        self._local = None
        self._local_checked = False

    @property
    def local_available(self):
        return self._local_db() is not None

    @property
    def has_source(self):
        return bool(self.base_url) or self.local_available

    def _local_db(self):
        # Opened on first use: the dialog builds clients on the GUI thread.
        if not self.use_local:
            return None
        if not self._local_checked:
            self._local_checked = True
            self._local = catalog_db.open_database()
        return self._local

    def close(self):
        if self._local is not None:
            self._local.close()
            self._local = None

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        self.close()
        return False

    def _search(self, local_search, path, params, describe):
        local = self._local_db()
        if local is not None:
            matches = local_search(local)
            if matches is not None:
                return CatalogLookupResult("ok", matches)
        if not self.base_url:
            return CatalogLookupResult("disabled", [])
        return self._fetch("%s/api/%s?%s" % (self.base_url, path, urlencode(params())), describe)

    def search_tgi(self, tgi):
        if not self.enabled or not tgi:
            return CatalogLookupResult("disabled", [])
        return self._search(lambda db: db.search_tgi(tgi), "search",
                            lambda: {"tgi": "0x%08X, 0x%08X, 0x%08X" % tuple(tgi)}, "TGI %r" % (tgi,))

    def search_iid(self, iid):
        if not self.enabled or iid is None:
            return CatalogLookupResult("disabled", [])
        return self._search(lambda db: db.search_iids([iid]), "iid",
                            lambda: {"value": "0x%08X" % int(iid)}, "IID %r" % (iid,))

    def search_iids(self, iids):
        """{iid: CatalogLookupResult}, batched; both back ends return flat lists that are re-split by TGI."""
        wanted = list(dict.fromkeys(int(iid) for iid in iids if iid is not None))
        if not wanted:
            return {}

        def unresolved(status, chunk):
            return {iid: CatalogLookupResult(status, []) for iid in chunk}

        if not self.enabled:
            return unresolved("disabled", wanted)
        local = self._local_db()
        if local is not None:
            matches = local.search_iids(wanted)
            if matches is not None:
                return _split_by_iid(wanted, matches)
        if not self.base_url:
            return unresolved("disabled", wanted)
        results = {}
        for start in range(0, len(wanted), self.iid_batch_size):
            chunk = wanted[start:start + self.iid_batch_size]
            values = ", ".join("0x%08X" % iid for iid in chunk)
            found = self._fetch("%s/api/iid?%s" % (self.base_url, urlencode({"value": values})), "IIDs %r" % (chunk,))
            results.update(unresolved("error", chunk) if found.status == "error"
                           else _split_by_iid(chunk, found.matches))
        return results

    def _fetch(self, url, describe):
        # One retry: the hosted service cold-starts and often misses a short timeout the first time.
        for _ in range(2):
            try:
                with urlopen(url, timeout=self.timeout) as response:
                    data = json.loads(response.read().decode("utf-8"))
            except (OSError, ValueError) as exc:
                error = exc
                continue
            items = data.get("value") if isinstance(data, dict) else data
            if not isinstance(items, list):
                return CatalogLookupResult("error", [])
            return CatalogLookupResult("ok", [item for item in items if isinstance(item, dict)])
        logger.warning("Dependency catalog lookup failed for %s: %s", describe, error)
        return CatalogLookupResult("error", [])


def format_catalog_match(match):
    package = str(match.get("Package") or "").strip()
    file_name = str(match.get("FileName") or "").strip()
    if package and file_name:
        return "catalog: %s (%s)" % (package, file_name)
    return "catalog: %s" % (package or file_name) if package or file_name else ""


def _split_by_iid(iids, matches):
    by_iid = {iid: [] for iid in iids}
    for match in matches:
        parts = str(match.get("TGI") or "").split(",")
        try:
            by_iid[int(parts[2], 16)].append(match)
        except (IndexError, ValueError, KeyError):
            pass
    return {iid: CatalogLookupResult("ok", found) for iid, found in by_iid.items()}
