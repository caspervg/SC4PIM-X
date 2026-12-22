from __future__ import annotations

import logging
import ntpath
import os
from dataclasses import dataclass, field

from . import catalog_db
from .DependencyCatalog import CatalogLookupResult, DependencyCatalogClient
from .SC4BaseGame import BASE_GAME_ARCHIVES, is_base_game_name
from .SC4PathReader import SC4PATH_GIDS, SC4PATH_MODEL_GID, SC4PATH_TYPE
from .translation import *

logger = logging.getLogger(__name__)

# LTEXT group offsets, one per game language.
LANGUAGE_GID_OFFSETS = (0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 15, 16, 17, 18, 19, 20, 35)
SOUND_TYPE_ID = 0x0B8D821A
SOUND_GIDS = (0x2A4D1937, 0x2A4D193D, 0xAA4D1920, 0xAA4D1930, 0xCA4D1943, 0xCA4D1948, 0xEA4D192A)
IGNORED_SOUND_IIDS = {0x8A8B7DD1, 0x2A8B7DB4}
# Shipped with SC4PIM and loaded first, so never a dependency.
TOOL_ASSET_FILES = {"cohorts.dat"}
BUILTIN_GAME_FILES = BASE_GAME_ARCHIVES | TOOL_ASSET_FILES
CATALOG_POST_BATCH = 25

_KIND_LABELS = {
    "Building": DepDlgKindBuilding, "Flora": DepDlgKindFlora, "Foundation": DepDlgKindFoundation,
    "Icon": DepDlgKindIcon, "LTEXT": DepDlgKindLTEXT, "Model": DepDlgKindModel, "Prop": DepDlgKindProp,
    "Query": DepDlgKindQuery, "SC4Path": DepDlgKindSC4Path, "Sound": DepDlgKindSound,
    "Texture": DepDlgKindTexture,
}
_KIND_GROUP_LABELS = {**_KIND_LABELS, "Building": DepDlgFilterBuildings, "Model": DepDlgFilterModels,
                      "Prop": DepDlgFilterProps, "Texture": DepDlgFilterTextures}
_GENERIC_NAMES = frozenset((
    "building", "buildings", "flora", "foundation", "foundations", "icon", "icons", "ltext", "model", "models",
    "prop", "props", "query", "queries", "sc4path", "sc4paths", "sc4 path", "sc4 paths", "sound", "sounds",
    "texture", "textures"))
_STATUS_ORDER = {"missing": 0, "found": 1, "ignored": 2}


def _hex32(value):
    return "0x%08X" % (int(value) & 0xFFFFFFFF)


def is_tool_asset_file(file_name):
    return ntpath.basename(str(file_name or "")).lower() in TOOL_ASSET_FILES


def is_builtin_game_file(file_name):
    return is_base_game_name(file_name) or is_tool_asset_file(file_name)


def found_catalog_status(file_name, tgi, catalog_enabled, catalog_base_url, catalog_local=False):
    if is_builtin_game_file(file_name):
        return "built_in"
    if tgi is None:
        return "not_applicable"
    return "pending" if catalog_enabled and (catalog_base_url or catalog_local) else "disabled"


def identification_catalog_status(row, catalog_enabled, catalog_base_url, catalog_local=False):
    if row.status == "ignored" or not row.catalog_lookup:
        return "not_applicable"
    if row.status == "found":
        return found_catalog_status(row.source, row.tgi, catalog_enabled, catalog_base_url, catalog_local)
    if row.status == "missing" and (row.tgi is not None or row.iid is not None):
        return "pending" if catalog_enabled and (catalog_base_url or catalog_local) else "disabled"
    return "not_applicable"


def is_ignored_sound_iid(iid):
    try:
        return int(str(iid), 0) & 0xFFFFFFFF in IGNORED_SOUND_IIDS
    except (TypeError, ValueError):
        return False


def is_placeholder_ltext_key(tgi):
    return tgi is not None and tuple(tgi) == (0, 0, 0)


@dataclass
class DependencyRow:
    id: int
    status: str  # "found", "missing" or "ignored"
    kind: str
    name: str
    key: str
    source: str
    referenced_by: str
    parent_id: int | None = None
    tgi: tuple[int, int, int] | None = None
    iid: int | None = None
    catalog_category: str | None = None
    catalog_status: str = "not_applicable"
    catalog_lookup: bool = True
    catalog_matches: list[dict] = field(default_factory=list)
    catalog_name: str = ""
    catalog_match_reason: str = ""
    candidates: list[str] = field(default_factory=list)  # files that supply the resource


@dataclass(frozen=True)
class CatalogResult:
    generation: int
    row_id: int
    status: str
    matches: list
    match_reason: str = ""


def _match_text(match, key):
    return str(match.get(key) or "").strip()


def match_title(match):
    return _match_text(match, "Package") or _match_text(match, "FileName")


def match_url(match):
    return _match_text(match, "Websites").split(";")[0].strip()


def match_search_values(match):
    return [_match_text(match, "Package"), _match_text(match, "FileName"), _match_text(match, "ExemplarName"),
            _match_text(match, "TGI").split(",")[-1].strip().upper().replace("0X", "0x")]


def row_kind_text(row):
    return _KIND_LABELS.get(row.kind, row.kind or "")


def row_kind_group_text(row):
    return _KIND_GROUP_LABELS.get(row.kind, row.kind or "")


def _normalised(value):
    return " ".join(str(value or "").lower().replace("_", " ").split())


def row_display_label(row):
    group = row_kind_group_text(row)
    prefixes = (row_kind_text(row), group, str(row.catalog_category or ""))
    generic = _GENERIC_NAMES.union(map(_normalised, prefixes))
    for value in (row.name, row.catalog_name):
        if value and _normalised(value) and _normalised(value) not in generic:
            specific = str(value).strip()
            break
    else:
        specific = row.key or (_hex32(row.iid) if row.iid is not None else row_kind_text(row))
    lowered = str(specific or "").strip().lower()
    if any(lowered.startswith(p.strip().lower() + ":") for p in prefixes if p.strip()):
        return specific
    if group and specific and _normalised(specific) != _normalised(group):
        return "%s: %s" % (group, specific)
    return specific or group or row.key


def row_catalog_title(row):
    return match_title(row.catalog_matches[0]) if row.catalog_matches else ""


def row_catalog_match_text(row):
    if not row.catalog_matches:
        return ""
    reason = {"exact_tgi": DepDlgCatalogExactTGI, "iid_fallback": DepDlgCatalogIIDFallback}.get(
        row.catalog_match_reason, DepDlgCatalogMatch)
    count = len(row.catalog_matches)
    return DepDlgCatalogMultipleCandidates % (reason, count) if count > 1 else reason


def row_catalog_state_text(row):
    if row.catalog_matches:
        return row_catalog_match_text(row)
    return {"pending": DepDlgStatusPending, "checked": DepDlgCatalogNoMatch, "unavailable": DepDlgStatusOffline,
            "disabled": DepDlgStatusDisabled, "built_in": DepDlgStatusBuiltIn}.get(row.catalog_status, "")


def sorted_rows(rows):
    """(row, is_child) pairs: parents by status, kind, name, key, each followed by its children."""
    def key(row):
        return (_STATUS_ORDER.get(row.status, 9), (row.kind or "").lower(), (row.name or "").lower(), row.key or "")

    children = {}
    for row in sorted(rows, key=key):
        children.setdefault(row.parent_id, []).append(row)
    return [pair for root in children.get(None, [])
            for pair in [(root, False), *((child, True) for child in children.get(root.id, []))]]


def minimize_choices(candidate_lists):
    """(one pick per list, names used): the union of the picks stays small.

    Single-candidate lists pin their name; the others reuse a pinned name, else the
    name covering most lists (ties: earliest position).
    """
    chosen = [names[-1] if names else "" for names in candidate_lists]
    required = {names[0] for names in candidate_lists if len(names) == 1}
    pending = [i for i, names in enumerate(candidate_lists) if len(names) > 1]
    while pending:
        rest = []
        for i in pending:
            name = next((name for name in candidate_lists[i] if name in required), None)
            if name is None:
                rest.append(i)
            else:
                chosen[i] = name
        if len(rest) == len(pending):
            count, rank = {}, {}
            for i in rest:
                for position, name in enumerate(candidate_lists[i]):
                    count[name] = count.get(name, 0) + 1
                    rank[name] = min(rank.get(name, position), position)
            required.add(min(count, key=lambda name: (-count[name], rank[name], name.lower())))
        pending = rest
    return chosen, required


def minimize_override_sources(rows):
    """Credit each found row to a provider the lot already needs; returns those providers."""
    targets = []
    for row in rows:
        if row.status != "found" or not row.candidates:
            continue
        # A Maxis file needs no dependency, so it beats any plugin overriding it.
        builtin = next((name for name in row.candidates if is_builtin_game_file(name)), None)
        if builtin is None:
            targets.append(row)
        else:
            row.source = builtin
    chosen, required = minimize_choices([row.candidates for row in targets])
    for row, name in zip(targets, chosen):
        row.source = name
    return required


def _candidate_titles(row):
    if row.source:
        for match in row.catalog_matches:
            if _match_text(match, "FileName").lower() == row.source.lower() and match_title(match):
                return [match_title(match)]
    return list(dict.fromkeys(filter(None, map(match_title, row.catalog_matches))))


def minimize_catalog_packages(rows):
    """Reorder each row's matches so that few packages are suggested."""
    targets = [row for row in rows if row.catalog_matches]
    chosen, required = minimize_choices([_candidate_titles(row) for row in targets])
    for row, title in zip(targets, chosen):
        if title:
            row.catalog_matches = sorted(row.catalog_matches, key=lambda match: match_title(match) != title)
    return required


def dependency_package_buckets(rows):
    """{lower-case title: summary} of the first catalog match of each row."""
    buckets = {}
    for row in rows:
        if not row.catalog_matches:
            continue
        match = row.catalog_matches[0]
        title = match_title(match)
        if not title:
            continue
        bucket = buckets.setdefault(title.lower(), {
            "title": title, "package": "", "file_name": "", "url": "", "found_count": 0, "missing_count": 0,
            "rows": [], "ids": set(), "refs": set(), "local_files": set()})
        for name, value in (("package", _match_text(match, "Package")), ("url", match_url(match)),
                            ("file_name", _match_text(match, "FileName"))):
            bucket[name] = bucket[name] or value
        if row.status in ("found", "missing"):
            bucket[row.status + "_count"] += 1
        if row.status == "found" and row.source and row.source != DepDlgNotFound:
            bucket["local_files"].add(row.source)
        if row.key:
            bucket["ids"].add(row.key)
        if row.referenced_by:
            bucket["refs"].add(row.referenced_by)
        bucket["rows"].append(row)
    return buckets


def sorted_buckets(buckets):
    return sorted(buckets.values(), key=lambda bucket: bucket["title"].lower())


def package_bucket_display_text(bucket):
    package = bucket["package"] or bucket["title"]
    file_name = bucket["file_name"]
    return "%s\n%s" % (package, file_name) if file_name and file_name != package else package


def dependency_plain_text(files, rows, selected=None):
    """The details panel as clipboard text."""
    lines = []
    if selected is not None and len(selected.candidates) > 1:
        lines.append("# " + DepDlgProvidersHeading % row_display_label(selected))
        lines += [DepDlgProviderListed % name if name == selected.source else name for name in selected.candidates]
        lines.append("")
    if files:
        lines += ["# " + DepDlgFilesHeading, *sorted(files, key=str.lower), ""]
    buckets = dependency_package_buckets(rows)
    if buckets:
        lines.append("# " + DepDlgPublishPackagesHeading)
        for bucket in sorted_buckets(buckets):
            text = package_bucket_display_text(bucket).replace("\n", " - ")
            lines.append("%s - %s" % (text, bucket["url"]) if bucket["url"] else text)
    return "\n".join(lines).strip()


def _in_group(match, group_id):
    parts = str(match.get("TGI") or "").split(",")
    if len(parts) < 2:
        return False
    group = parts[1].strip()
    try:
        return group == "#" or int(group, 16) == int(group_id)
    except (ValueError, TypeError):
        return False


def filter_catalog_matches(matches, catalog_category, expected_group=None):
    """Matches of the expected group if there are any, else those whose category is blank or the wanted one."""
    if expected_group is not None:
        same_group = [match for match in matches if _in_group(match, expected_group)]
        if same_group:
            return same_group
    if not catalog_category:
        return matches
    wanted = ("", catalog_category.lower())
    return [match for match in matches if str(match.get("Category") or "").lower() in wanted]


def lookup_catalog(client, tgi=None, iid=None, catalog_category=None, allow_iid_fallback=True):
    """(status, matches, reason): the exact TGI first, then the instance ID."""
    if tgi is not None:
        result = client.search_tgi(tgi)
        if result.matches:
            return result.status, result.matches, "exact_tgi"
        if result.status in ("disabled", "error"):
            return result.status, [], ""
    if allow_iid_fallback and iid is not None:
        result = client.search_iid(iid)
        group = tgi[1] if tgi is not None else None
        return result.status, filter_catalog_matches(result.matches, catalog_category, group), "iid_fallback"
    return ("ok" if tgi is not None else "disabled"), [], ""


def catalog_jobs(rows):
    """(row id, tgi, fallback iid, category) of the pending rows: missing by TGI, missing by IID, found."""
    jobs = []
    for row in rows:
        if row.catalog_status != "pending":
            continue
        if row.status == "missing" and (row.tgi is not None or row.iid is not None):
            jobs.append((0 if row.tgi is not None else 1, (row.id, row.tgi, row.iid, row.catalog_category)))
        elif row.status == "found" and row.tgi is not None:
            jobs.append((2, (row.id, row.tgi, None, row.catalog_category)))
    return [job for _, job in sorted(jobs, key=lambda item: item[0])]


def run_catalog_lookups(generation, jobs, catalog_settings, post):
    """Worker thread; post(results) receives batches of CatalogResult."""
    client = DependencyCatalogClient(catalog_settings)
    cache, fallback, batch = {}, [], []

    def flush(size=1):
        if len(batch) >= size:
            post(list(batch))
            batch.clear()

    def add(row_id, status, matches, reason=""):
        batch.append(CatalogResult(generation, row_id, status, matches, reason))
        flush(CATALOG_POST_BATCH)

    try:
        for job in jobs:
            row_id, tgi, iid, _ = job
            if tgi is not None:
                found = cache.get(tgi)
                if found is None:
                    found = cache[tgi] = client.search_tgi(tgi)
                if found.matches:
                    add(row_id, found.status, found.matches, "exact_tgi")
                    continue
                if found.status in ("disabled", "error"):
                    add(row_id, found.status, [])
                    continue
            if iid is not None:
                fallback.append(job)
            else:
                add(row_id, "ok" if tgi is not None else "disabled", [])
        flush()
        if fallback:
            # One batched request for all instance IDs.
            results = client.search_iids(job[2] for job in fallback)
            for row_id, tgi, iid, category in fallback:
                found = results.get(iid, CatalogLookupResult("error", []))
                matches = filter_catalog_matches(found.matches, category, tgi[1] if tgi is not None else None)
                batch.append(CatalogResult(generation, row_id, found.status, matches, "iid_fallback"))
            post(batch)
    finally:
        client.close()  # releases the file so a staged refresh can replace it


def download_catalog(catalog_settings, cancel, progress):
    try:
        return catalog_db.download_database(
            catalog_settings.get("DatabaseUrl") or None,
            timeout=float(catalog_settings.get("DownloadTimeoutSeconds", catalog_db.DEFAULT_DOWNLOAD_TIMEOUT_SECONDS)),
            progress=progress, cancel=cancel)
    except Exception:
        logger.exception("Catalog database download failed unexpectedly")
        return "error"


class DependencyCollector:
    """Fills self.rows from the lot self.exemplar using self.virtualDAT; self.lb hears of missing items."""

    def AddRow(self, status, kind, name, key, source, referenced_by, parent_id=None,
               tgi=None, iid=None, catalog_category=None, catalog_status="not_applicable",
               catalog_lookup=True):
        row = DependencyRow(self._next_row_id, status, kind, name or "", key or "", source or "",
                            referenced_by or "", parent_id, tuple(tgi) if tgi is not None else None, iid,
                            catalog_category, catalog_status, catalog_lookup)
        self._next_row_id += 1
        self.rows.append(row)
        self.rows_by_id[row.id] = row
        return row

    def AddFoundRow(self, kind, name, key, file_name, referenced_by, parent_id=None, tgi=None,
                    catalog_lookup=True):
        source = os.path.basename(file_name) if file_name else ""
        row = self.AddRow("found", kind, name, key, source, referenced_by,
                          parent_id=parent_id, tgi=tgi, catalog_lookup=catalog_lookup)
        if tgi is not None:
            row.candidates = [os.path.basename(path) for path in self.virtualDAT.providerFiles(tgi)
                              if not is_tool_asset_file(path)]
        if source and source not in row.candidates:
            row.candidates.append(source)
        return row

    def AddMissingRow(self, kind, name, key, referenced_by, parent_id=None,
                      tgi=None, iid=None, catalog_category=None, catalog_lookup=True):
        self.lb.Missing(DepDlgMissing)
        return self.AddRow("missing", kind, name, key, DepDlgNotFound, referenced_by, parent_id=parent_id,
                           tgi=tgi, iid=iid, catalog_category=catalog_category, catalog_lookup=catalog_lookup)

    def AddIgnoredRow(self, kind, name, key, referenced_by, source="ignored", parent_id=None):
        return self.AddRow("ignored", kind, name, key, source, referenced_by, parent_id=parent_id)

    def IsValidRTK(self, rtk):
        return rtk is not None and (rtk[0], rtk[1], rtk[2]) not in (
            (0x5AD0E817, 0xBADB57F1, 0), (0x29A5D1EC, 0x2A2458F9, 0), (0, 0, 0))

    def IsValidLTEXTKey(self, tgi):
        return tgi is not None and (tgi[0], tgi[1], tgi[2]) not in ((0, 0, 0), (0x2026960B, 0, 0))

    def TGIText(self, tgi):
        return "0x%08X-0x%08X-0x%08X" % (tgi[0], tgi[1], tgi[2])

    def EntryTGIText(self, entry):
        try:
            return self.TGIText(entry.tgi)
        except Exception:
            return ""

    def AddBuildingOrProp(self, group, desc):
        """Rows for a building, prop, flora or foundation and for the resources it references."""
        by = "%s: %s" % (group, desc.name)
        kind = {DepDlgProps: "Prop", DepDlgFlora: "Flora",
                DepDlgBuildingFoundation: "Foundation"}.get(group, "Building")
        try:
            own_tgi = tuple(desc.exemplar.entry.tgi)
        except Exception:
            own_tgi = None
        parent = self.AddFoundRow(kind, desc.name, self.EntryTGIText(desc.exemplar.entry), desc.fileName, by,
                                  tgi=own_tgi).id
        prop = desc.exemplar.GetProp
        lookup = self.virtualDAT.getEntry

        def found(kind, entry, tgi):
            self.AddFoundRow(kind, "", self.TGIText(tgi), entry.fileName, by, parent_id=parent, tgi=tgi)

        def missing(kind, tgi, category=None):
            self.AddMissingRow(kind, "", self.TGIText(tgi), by, parent_id=parent, tgi=tgi,
                               catalog_category=category)

        def reference(kind, tgi, category=None):
            entry = lookup(tgi[0], tgi[1], tgi[2])
            if entry:
                found(kind, entry, tgi)
            else:
                missing(kind, tgi, category)

        # ResourceKeyType0/1, then the model keys of each 8-value record of ResourceKeyType4.
        models = [prop(0x27812820), prop(0x27812821)]
        records = tuple(prop(0x27812824) or ())
        models += [records[i + 5:i + 8] for i in range(0, len(records) - 7, 8)]
        for tgi in models:
            if self.IsValidRTK(tgi):
                reference("Model", tgi)
        query = prop(0x2A499F85)
        if query:
            reference("Query", (0, 0x96A006B0, query[0]), "Query")
        icon = prop(0x8A2602B8)
        if icon:
            reference("Icon", (0x856DDBAC, 0x6A386D26, icon[0]), "Icon")
        for prop_id in (0xAA1DD397, 0x4A4C132E, 0x0A4C13CB, 0xC9B93A56, 0xCA19D7CA):
            sound = prop(prop_id)
            if not sound or is_ignored_sound_iid(sound[0]):
                continue
            for gid in SOUND_GIDS:
                entry = lookup(SOUND_TYPE_ID, gid, sound[0])
                if entry:
                    found("Sound", entry, (SOUND_TYPE_ID, gid, sound[0]))
                    break
            else:
                label = "0x%08X-(any sound G)-0x%08X" % (SOUND_TYPE_ID, sound[0])
                self.AddMissingRow("Sound", "", label, by, parent_id=parent, iid=sound[0], catalog_category="Sound")
        # User Visible Name Key and Item Description Key
        for prop_id in (0x8A416A99, 0xCA416AB5):
            key = prop(prop_id)
            if self.IsValidLTEXTKey(key):
                entries = [lookup(key[0], key[1] + offset, key[2]) for offset in LANGUAGE_GID_OFFSETS]
                for entry in filter(None, entries):
                    found("LTEXT", entry, entry.tgi)
                if not any(entries):
                    missing("LTEXT", key, "LTEXT")
            elif key is not None and not is_placeholder_ltext_key(key):
                self.AddIgnoredRow("LTEXT", "", self.TGIText(key), by, "placeholder", parent_id=parent)

    def _find_exemplar_entry_by_iid(self, iid):
        # Any group: effect props live in Maxis' lot-system group, outside the prop and flora categories.
        return next((entry for entry in self.virtualDAT.allEntries
                     if entry.tgi[0] == 0x6534284A and entry.tgi[2] == iid), None)

    def _add_descriptors(self, group, descriptors):
        descriptors = list(descriptors)
        for desc in descriptors:
            self.AddBuildingOrProp(group, desc)
        return bool(descriptors)

    def _add_object(self, category, ident, kind):
        """Descriptors of a building, prop or flora reference; False when nothing supplies it."""
        dat = self.virtualDAT
        group = {"Building": DepDlgBuilding, "Prop": DepDlgProps, "Flora": DepDlgFlora}[kind]
        # An ID of a family is a category of its own.
        if kind != "Flora" and ident in dat.categories:
            exemplar_type = 2 if kind == "Building" else 30
            return self._add_descriptors(group, (d for d in dat.categories[ident].descriptors
                                                 if d.exemplar.GetProp(16)[0] == exemplar_type))
        return self._add_descriptors(group, (d for d in dat.categories[category].descriptors
                                             if d.exemplar.entry.tgi[2] == ident))

    def BuildRows(self):
        dat = self.virtualDAT
        seen = set()
        foundation = self.exemplar.GetProp(0x88FCD877)
        if foundation and not self._add_descriptors(DepDlgBuildingFoundation, (
                d for d in dat.categories[0x6D055E57].descriptors if d.exemplar.entry.tgi[2] == foundation[0])):
            self.AddMissingRow("Building", "", _hex32(foundation[0]), DepDlgBuildingFoundation,
                               iid=foundation[0], catalog_category="Building")
        # Lot config objects: value 0 is the object type, value 12 the referenced ID.
        for prop_id in range(0x88EDC900, 0x88EDCE00):
            values = self.exemplar.GetProp(prop_id)
            if values is None:
                break
            kind = {0: "Building", 1: "Prop", 2: "Texture", 4: "Flora", 7: "SC4Path"}.get(values[0])
            if kind is None or (kind == "SC4Path" and len(values) <= 15):
                continue
            ident = values[15 if kind == "SC4Path" else 12]
            if kind != "Building":
                if (kind, ident) in seen or (kind == "SC4Path" and ident == 0):
                    continue
                seen.add((kind, ident))
            if kind == "Building":
                if not self._add_object(0x0C8FBB55, ident, kind):
                    self.AddMissingRow(kind, "", _hex32(ident), DepDlgBuilding, iid=ident, catalog_category=kind)
            elif kind in ("Prop", "Flora"):
                group = DepDlgProps if kind == "Prop" else DepDlgFlora
                if not self._add_object(0x0C8FBD24 if kind == "Prop" else 0x6D155E57, ident, kind):
                    entry = self._find_exemplar_entry_by_iid(ident)
                    if entry is not None:
                        self.AddFoundRow(kind, "", _hex32(ident), entry.fileName, group, tgi=entry.tgi)
                    else:
                        self.AddMissingRow(kind, "", _hex32(ident), group, iid=ident, catalog_category=kind)
            elif kind == "Texture":
                tgi = (0x7AB50E44, 0x0986135E, ident)
                entry = dat.getEntry(*tgi)
                if entry is None:
                    self.AddMissingRow(kind, "", _hex32(ident), DepDlgTextures, tgi=tgi, iid=ident,
                                       catalog_category=kind)
                else:
                    self.AddFoundRow(kind, "", _hex32(ident), entry.fileName, DepDlgTextures, tgi=tgi)
            else:
                for gid in SC4PATH_GIDS:
                    entry = dat.getEntry(SC4PATH_TYPE, gid, ident)
                    if entry:
                        tgi = (SC4PATH_TYPE, gid, ident)
                        self.AddFoundRow(kind, "", self.TGIText(tgi), entry.fileName, DepDlgNetwork, tgi=tgi)
                        break
                else:
                    tgi = (SC4PATH_TYPE, SC4PATH_MODEL_GID, ident)
                    self.AddMissingRow(kind, "", self.TGIText(tgi), DepDlgNetwork, tgi=tgi, iid=ident,
                                       catalog_category=kind)
