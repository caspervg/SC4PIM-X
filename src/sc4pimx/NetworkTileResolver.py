"""Lazy resolver & LRU cache for SimCity 4 network tile backdrops (FSH, S3D, SC4Path).

Zero startup cost: indexes are built lazily on first query from the already-loaded
VirtualDat.allEntries TGI list (no disk I/O), and FSH/S3D/SC4Path payloads are
decoded on demand with bounded LRU caches.
"""

from __future__ import annotations

import logging
import os
import struct
import threading
from collections import OrderedDict
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

from PIL import Image, ImageDraw

from .FSHReader import FSHReader
from .LotTextures import ZOOM_LEVELS, LotTexture, decode_zoom, load_texture, zoom_image
from .SC4Constants import EXEMPLAR_TYPE, FSH_TYPE, NETWORK_FSH_GROUP, RKT4
from .SC4Constants import NETWORK_S3D_GROUP as NETWORK_S3D_GROUP
from .SC4Constants import S3D_TYPE as S3D_TYPE
from .SC4DataFunctions import first_rkt
from .SC4DatTools import SC4Entry, SC4Exemplar, snapshot_entry_content
from .SC4PathReader import SC4PATH_GIDS, SC4PATH_TYPE, SC4PathParseError, parse_sc4path

logger = logging.getLogger(__name__)

NETWORK_TILE_EXEMPLAR_GROUP = 0xA8434037
RAIL_TILE_EXEMPLAR_GROUP = 0xE8347989
# Each network has its own group for tile exemplars. NAM puts the RHW tiles in the Dirtroad group.
NETWORK_TILE_EXEMPLAR_GROUPS = frozenset((
    NETWORK_TILE_EXEMPLAR_GROUP,  # Highway
    0x2821ED93,  # Road
    0xA92A02EA,  # Street
    0xCBE084CB,  # One-way road
    0xCB730FAC,  # Avenue
    0xEBE084D1,  # Ground highway
    0x6BE08658,  # Dirt road (RHW)
    RAIL_TILE_EXEMPLAR_GROUP,
    0x2B79DFFB,  # Light rail
    0xEBE084C2,  # Monorail
))

MAX_THUMB_CACHE = 512
MAX_ASSET_CACHE = 512


@dataclass
class NetworkTileAsset:
    """Resolved backdrop resources for a single network tile_id."""

    tile_id: int
    kind: str  # "fsh" | "s3d" | "missing"
    fsh_entries: Dict[Tuple[int, int], object] = field(default_factory=dict)  # (var, zoom) -> SC4Entry
    available_variations: Tuple[int, ...] = ()
    tile_exemplar_entry: Optional[object] = None
    s3d_tgi: Optional[Tuple[int, int, int]] = None
    # (RKT property, values) the game draws the tile model from
    s3d_rkt: Optional[Tuple[int, Tuple[int, ...]]] = None
    sc4path_info: Dict[str, object] = field(default_factory=dict)
    source_file: str = ""
    label: str = ""

    def drawn_variation(self, variation: int) -> int:
        """The variation that is drawn for *variation*: a missing one falls back to 0."""
        return variation if variation in self.available_variations else 0

    def best_fsh_entry(self, variation: int = 0, preferred_zoom: int = 4):
        """Return the closest available FSH entry for *variation* (falling back to var 0)."""
        for var in (variation, 0):
            # Prefer exact zoom, then closest lower, then closest higher
            if (var, preferred_zoom) in self.fsh_entries:
                return self.fsh_entries[(var, preferred_zoom)]
            lower = [z for z in range(preferred_zoom - 1, -1, -1) if (var, z) in self.fsh_entries]
            if lower:
                return self.fsh_entries[(var, lower[0])]
            higher = [z for z in range(preferred_zoom + 1, 5) if (var, z) in self.fsh_entries]
            if higher:
                return self.fsh_entries[(var, higher[0])]
        return None


@dataclass(frozen=True)
class BrowseableNetworkTile:
    """Canonical network tile entry for NetworkTilePickerDlg."""

    tile_id: int
    kind: str  # "fsh" | "s3d" | "missing", as in NetworkTileAsset
    has_sc4path: bool
    t21_count: int
    source_file: str
    variations: Tuple[int, ...]


def _fsh_widths(entries) -> Dict[int, Optional[int]]:
    """Width of the first bitmap of each FSH entry, keyed by instance ID. One file open per file."""
    by_file: Dict[str, list] = {}
    for entry in entries:
        by_file.setdefault(entry.fileName, []).append(entry)
    widths: Dict[int, Optional[int]] = {}
    for file_name, group in by_file.items():
        try:
            fh = open(file_name, "rb")
        except OSError:
            fh = None
        try:
            for entry in sorted(group, key=lambda e: e.initialFileLocation):
                data = snapshot_entry_content(entry, fh, keep_qfs=True)
                widths[entry.tgi[2]] = FSHReader.first_width(data) if data else None
        finally:
            if fh is not None:
                fh.close()
    return widths


def load_sc4path_info(virtual_dat, iid: int, fallback: Optional[Dict[int, object]] = None) -> Dict[str, object]:
    """The SC4Path *iid* as {"iid", "path_file", "entry", "error"}. Looks in the SC4Path groups, then in
    *fallback* (instance ID -> entry). Thread-safe: the entry does not change."""
    iid = int(iid) & 0xFFFFFFFF
    info: Dict[str, object] = {"iid": iid, "path_file": None, "entry": None, "error": "missing"}
    entry = None
    for gid in SC4PATH_GIDS:
        entry = virtual_dat.getEntry(SC4PATH_TYPE, gid, iid)
        if entry is not None:
            break
    if entry is None and fallback is not None:
        entry = fallback.get(iid)
    if entry is None:
        return info
    info["entry"] = entry
    try:
        content = snapshot_entry_content(entry)
        if content is None:
            info["error"] = "unreadable"
            return info
        info["path_file"] = parse_sc4path(content)
        info["error"] = ""
    except SC4PathParseError as exc:
        info["error"] = f"parse error: {exc}"
    except Exception as exc:
        logger.warning("Failed to load SC4Path 0x%08X", iid, exc_info=True)
        info["error"] = f"load error: {exc}"
    return info


class NetworkTileResolver:
    """Lazy network tile asset resolver bound to a VirtualDat instance."""

    def __init__(self, virtual_dat):
        self.virtual_dat = virtual_dat
        self._lock = threading.Lock()
        self._indexed = False
        self._fsh_net: Dict[int, object] = {}
        self._fsh_fallback: Dict[int, object] = {}
        self._tile_exemplars: Dict[int, object] = {}
        self._sc4path_by_iid: Dict[int, object] = {}
        self._asset_cache: OrderedDict[int, NetworkTileAsset] = OrderedDict()
        self._thumb_cache: OrderedDict[Tuple[int, int, int], Image.Image] = OrderedDict()
        self._browse_list: Optional[List[BrowseableNetworkTile]] = None
        # File reads of the tile list. A T21 change keeps them.
        self._tile_scan = None
        # Each invalidate adds 1. A worker that started before it does not store its result in a cache.
        self._generation = 0
        self._warned = set()

    def invalidate(self) -> None:
        with self._lock:
            self._generation += 1
            self._indexed = False
            # New dicts, not clear(): a worker that runs now keeps a full index.
            self._fsh_net = {}
            self._fsh_fallback = {}
            self._tile_exemplars = {}
            self._sc4path_by_iid = {}
            self._asset_cache.clear()
            self._thumb_cache.clear()
            self._browse_list = None
            self._tile_scan = None

    def _warn_once(self, entry, message: str, *args) -> None:
        """Log the current exception as a warning, once for each entry."""
        key = (getattr(entry, "fileName", ""), tuple(getattr(entry, "tgi", ())))
        with self._lock:
            if key in self._warned:
                return
            self._warned.add(key)
        logger.warning(message, *args, exc_info=True)

    def invalidate_t21_counts(self) -> None:
        """Drop the tile list, which counts the T21s of each tile. The other caches stay."""
        with self._lock:
            self._generation += 1
            self._browse_list = None

    def _ensure_index(self) -> int:
        """Build the index once. Returns the generation of the caches."""
        with self._lock:
            if self._indexed:
                return self._generation
            all_entries = getattr(self.virtual_dat, "allEntries", ()) or ()
            for entry in all_entries:
                t, g, i = entry.tgi
                if t == FSH_TYPE:
                    if g == NETWORK_FSH_GROUP:
                        self._fsh_net[i] = entry
                    elif i not in self._fsh_fallback:
                        self._fsh_fallback[i] = entry
                elif t == EXEMPLAR_TYPE and g in NETWORK_TILE_EXEMPLAR_GROUPS:
                    self._tile_exemplars[i] = entry
                elif t == SC4PATH_TYPE:
                    if g in SC4PATH_GIDS or i not in self._sc4path_by_iid:
                        self._sc4path_by_iid[i] = entry
            self._indexed = True
            return self._generation

    def _lookup_fsh(self, iid: int):
        iid &= 0xFFFFFFFF
        entry = self._fsh_net.get(iid)
        if entry is not None:
            return entry
        return self._fsh_fallback.get(iid)

    def _collect_fsh(self, tid: int, has_model: bool):
        """({(variation, zoom): FSH entry}, variations that have an entry) of tile *tid*."""
        fsh_entries: Dict[Tuple[int, int], object] = {}
        avail_vars: List[int] = []
        # The game draws the model of a tile with an RKT, so wealth variations (+0x10 each) only apply to an
        # FSH tile. For a model tile, +0x10 is often the next tile of the same pack.
        for var in (0,) if has_model else range(8):
            var_base = (tid + var * 0x10) & 0xFFFFFFFF
            found_any = False
            for zoom in range(5):
                entry = self._lookup_fsh(var_base + zoom)
                if entry is not None:
                    fsh_entries[(var, zoom)] = entry
                    found_any = True
            if found_any:
                avail_vars.append(var)
        return fsh_entries, avail_vars

    def _tile_rkt(self, entry, fh=None):
        """(RKT property, values) of the tile exemplar *entry*, or None. *fh* is an open handle of its file.

        Thread-safe: an exemplar that the loader did not parse is parsed from a snapshot into a private,
        detached exemplar. No shared entry changes.
        """
        try:
            ex = getattr(entry, "exemplar", None)
            # The loader keeps only empty stubs when the parent cohort has an exemplar type that it does not parse.
            if ex is None or not any(p.id for p in ex.props):
                content = snapshot_entry_content(entry, fh)
                if content is None:
                    return None
                t, g, i = entry.tgi
                tmp_hdr = struct.pack("IIIII", t, g, i, 0, len(content))
                tmp_entry = SC4Entry(tmp_hdr, 0, getattr(entry, "fileName", "") or "")
                tmp_entry.content = content
                tmp_entry.rawContent = content
                ex = SC4Exemplar(tmp_entry, self.virtual_dat, detached=True)
            rkt = first_rkt(ex)
            if rkt is not None and len(rkt[1]) >= (8 if rkt[0] == RKT4 else 3):
                return rkt
        except Exception:
            self._warn_once(entry, "Network tile 0x%08X shows no 3D model: its tile exemplar in %s cannot be read. "
                            "Check or replace that file.", entry.tgi[2], getattr(entry, "fileName", ""))
        return None

    def _resolve_tile_exemplar_s3d(self, tile_id: int):
        """(AutoTileBase exemplar entry of *tile_id* in a network tile group, its RKT), each None when absent."""
        entry = self._tile_exemplars.get(tile_id)
        if entry is None:
            return None, None
        return entry, self._tile_rkt(entry)

    def resolve(self, tile_id: int) -> NetworkTileAsset:
        """Resolve FSH, S3D, and SC4Path resources for *tile_id* (LRU-cached)."""
        tid = int(tile_id) & 0xFFFFFFFF
        generation = self._ensure_index()
        with self._lock:
            cached = self._asset_cache.get(tid)
            if cached is not None:
                self._asset_cache.move_to_end(tid)
                return cached

        tile_ex_entry, s3d_rkt = self._resolve_tile_exemplar_s3d(tid)

        fsh_entries, avail_vars = self._collect_fsh(tid, s3d_rkt is not None)

        # The game draws a model only for a tile whose AutoTileBase exemplar has an RKT, else the FSH quad.
        s3d_tgi = None
        if s3d_rkt is not None:
            s3d_tgi = tuple(int(v) for v in (s3d_rkt[1][5:8] if s3d_rkt[0] == RKT4 else s3d_rkt[1][:3]))

        if s3d_tgi is not None:
            kind = "s3d"
        elif fsh_entries:
            kind = "fsh"
        else:
            kind = "missing"

        source_file = ""
        if tile_ex_entry is not None:
            source_file = getattr(tile_ex_entry, "fileName", "") or ""
        elif fsh_entries:
            first_entry = next(iter(fsh_entries.values()))
            source_file = getattr(first_entry, "fileName", "") or ""
        elif s3d_tgi is not None:
            s3d_entry = self.virtual_dat.getEntry(*s3d_tgi)
            if s3d_entry is not None:
                source_file = getattr(s3d_entry, "fileName", "") or ""

        sc4path_info = load_sc4path_info(self.virtual_dat, tid, self._sc4path_by_iid)
        label = "0x%08X" % tid
        if source_file:
            label = f"{label} ({os.path.basename(source_file)})"

        asset = NetworkTileAsset(
            tile_id=tid,
            kind=kind,
            fsh_entries=fsh_entries,
            available_variations=tuple(avail_vars),
            tile_exemplar_entry=tile_ex_entry,
            s3d_tgi=s3d_tgi,
            s3d_rkt=s3d_rkt,
            sc4path_info=sc4path_info,
            source_file=source_file,
            label=label,
        )

        with self._lock:
            if self._generation == generation:
                self._asset_cache[tid] = asset
                if len(self._asset_cache) > MAX_ASSET_CACHE:
                    self._asset_cache.popitem(last=False)
        return asset

    def suggest_variation_for_t21(self, asset: NetworkTileAsset, wealths: Tuple[int, ...]) -> int:
        """Suggest wealth/zone FSH variation (0..7) matching a T21's wealth list."""
        for w in (3, 2, 1):
            if w in wealths and w in asset.available_variations:
                return w
        if 0 in asset.available_variations:
            return 0
        return asset.available_variations[0] if asset.available_variations else 0

    def decode_fsh_pil(self, entry, size: Optional[int] = None) -> Optional[Image.Image]:
        """Decode an FSH entry to a PIL RGBA Image."""
        try:
            zoom = decode_zoom(entry)
            img = zoom_image(zoom, zoom.has_alpha).convert("RGBA")
            if size is not None and img.size != (size, size):
                img = img.resize((size, size), Image.Resampling.LANCZOS)
            return img
        except Exception:
            self._warn_once(entry, "Network tile texture 0x%08X shows as a placeholder: it cannot be decoded from %s. "
                            "Check or replace that file.", entry.tgi[2], getattr(entry, "fileName", ""))
            return None

    def get_tile_thumbnail_pil(self, tile_id: int, variation: int = 0, size: int = 64) -> Image.Image:
        """Return a cached PIL RGBA thumbnail for *tile_id* (FSH, S3D badge, or missing)."""
        tid = int(tile_id) & 0xFFFFFFFF
        key = (tid, int(variation), int(size))
        with self._lock:
            generation = self._generation
            cached = self._thumb_cache.get(key)
            if cached is not None:
                self._thumb_cache.move_to_end(key)
                return cached

        asset = self.resolve(tid)
        img: Optional[Image.Image] = None
        if asset.fsh_entries:
            # Zoom 3 is 64 px and zoom 4 is 128 px.
            fsh_entry = asset.best_fsh_entry(variation=variation, preferred_zoom=4 if size > 64 else 3)
            if fsh_entry is not None:
                img = self.decode_fsh_pil(fsh_entry, size=size)

        if img is None:
            img = self._make_placeholder_thumb(tid, asset.kind, size)

        with self._lock:
            if self._generation != generation:
                return img
            self._thumb_cache[key] = img
            if len(self._thumb_cache) > MAX_THUMB_CACHE:
                self._thumb_cache.popitem(last=False)
        return img

    @staticmethod
    def _make_placeholder_thumb(tile_id: int, kind: str, size: int) -> Image.Image:
        bg = (48, 64, 84, 255) if kind == "s3d" else (58, 58, 64, 255)
        border = (110, 170, 235, 255) if kind == "s3d" else (140, 140, 150, 255)
        img = Image.new("RGBA", (size, size), bg)
        draw = ImageDraw.Draw(img)
        draw.rectangle([1, 1, size - 2, size - 2], outline=border, width=2)
        if kind == "s3d":
            # Isometric cube hint
            mid = size // 2
            draw.polygon([(mid, 10), (size - 12, mid - 6), (mid, mid + 8), (12, mid - 6)], outline=(180, 220, 255, 255))
            draw.text((8, size - 16), "3D S3D", fill=(210, 235, 255, 255))
        else:
            draw.line([(6, 6), (size - 7, size - 7)], fill=(120, 120, 130, 255), width=1)
            draw.line([(size - 7, 6), (6, size - 7)], fill=(120, 120, 130, 255), width=1)
            draw.text((6, size - 16), f"{tile_id & 0xFFFF:04X}", fill=(200, 200, 210, 255))
        return img

    def load_texture(self, tile_id: int, variation: int = 0) -> Optional[LotTexture]:
        """The five zoom levels of the FSH of *tile_id*, or None. A zoom level that *variation* lacks
        comes from variation 0."""
        entries = self.resolve(tile_id).fsh_entries
        if not entries:
            return None
        picked = [entries.get((variation, zoom)) or entries.get((0, zoom)) for zoom in range(ZOOM_LEVELS)]
        try:
            return load_texture(picked)
        except Exception:
            entry = next(e for e in picked if e is not None)
            self._warn_once(entry, "Network tile 0x%08X shows no texture: an FSH in %s cannot be decoded. "
                            "Check or replace that file.", tile_id & 0xFFFFFFFF, getattr(entry, "fileName", ""))
            return None

    def _scan_tiles(self, fsh, tile_exemplars):
        """(FSH widths, tile ID -> RKT) for the tile list. Reads the files, so call it without the lock."""
        runs = [iid for iid in sorted(fsh) if all((iid + z) in fsh for z in range(1, 5))]
        widths = _fsh_widths({fsh[i + z] for i in runs for z in (0, 1)})
        rkts: Dict[int, object] = {}
        by_file: Dict[str, list] = {}
        for tid, entry in tile_exemplars.items():
            by_file.setdefault(getattr(entry, "fileName", "") or "", []).append((tid, entry))
        for file_name, group in by_file.items():
            try:
                fh = open(file_name, "rb")
            except OSError:
                fh = None
            try:
                for tid, entry in sorted(group, key=lambda item: getattr(item[1], "initialFileLocation", 0)):
                    rkts[tid] = self._tile_rkt(entry, fh)
            finally:
                if fh is not None:
                    fh.close()
        return runs, widths, rkts

    def list_browseable_tiles(self) -> List[BrowseableNetworkTile]:
        """Collapse zoom (+0..+4) and variation (+var*0x10) entries into canonical base tiles."""
        generation = self._ensure_index()
        with self._lock:
            if self._browse_list is not None:
                return list(self._browse_list)
            scan = self._tile_scan
            fsh = self._fsh_net
            tile_exemplars = self._tile_exemplars
            sc4paths = self._sc4path_by_iid
        if scan is None:
            scan = self._scan_tiles(fsh, tile_exemplars)
        runs, widths, rkts = scan

        t21_index = getattr(self.virtual_dat, "t21TileIndex", {}) or {}
        bases: Dict[int, Dict[str, object]] = {}

        # A tile has five zoom textures at +0..+4, and the texture grows with the zoom (8 px, 16 px, ...).
        # BAT, prop and automata textures share the FSH group, but most have one entry or a fixed size.
        # A tile ID can end in 0, 5 or A.
        raw_bases = {}
        covered = -1
        for iid in runs:
            w0, w1 = widths.get(iid), widths.get(iid + 1)
            if iid > covered and (w0 is None or w1 is None or w0 < w1):
                raw_bases[iid] = fsh[iid]
                covered = iid + 4
        for tid in t21_index:
            if tid in fsh and tid not in raw_bases:
                raw_bases[tid] = fsh[tid]

        for base_z, entry in raw_bases.items():
            root_var0 = base_z & ~0x70
            var_slot = (base_z >> 4) & 0x7
            if var_slot != 0 and root_var0 in raw_bases and base_z not in tile_exemplars:
                canonical = root_var0
            else:
                canonical = base_z
                var_slot = 0
            rec = bases.get(canonical)
            if rec is None:
                bases[canonical] = {
                    "kind": "fsh",
                    "source_file": getattr(entry, "fileName", "") or "",
                    "variations": {var_slot},
                }
            else:
                rec["variations"].add(var_slot)

        # The same kind as resolve(): a model when the tile exemplar has an RKT, else the FSH.
        for iid, entry in tile_exemplars.items():
            has_model = rkts.get(iid) is not None
            rec = bases.get(iid)
            if rec is not None and not has_model:
                continue
            fsh_entries, avail_vars = self._collect_fsh(iid, has_model)
            bases[iid] = {
                "kind": "s3d" if has_model else "fsh" if fsh_entries else "missing",
                "source_file": getattr(entry, "fileName", "") or "",
                "variations": set(avail_vars),
            }

        items: List[BrowseableNetworkTile] = []
        for tid in sorted(bases.keys()):
            rec = bases[tid]
            items.append(
                BrowseableNetworkTile(
                    tile_id=tid,
                    kind=str(rec["kind"]),
                    has_sc4path=(tid in sc4paths),
                    t21_count=len(t21_index.get(tid, ())),
                    source_file=str(rec["source_file"]),
                    variations=tuple(sorted(rec["variations"])),
                )
            )

        with self._lock:
            if self._generation == generation:
                self._tile_scan = scan
                self._browse_list = items
        return list(items)
