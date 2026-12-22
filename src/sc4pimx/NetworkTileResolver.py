"""Textures, models and SC4Paths of network tiles, indexed on first use and decoded on demand into LRU caches."""
from __future__ import annotations

import logging
import os
import struct
import threading
from collections import OrderedDict
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Dict, List, Optional, Tuple

from .FSHReader import FSHReader
from .LotTextures import ZOOM_LEVELS, LotTexture, decode_zoom, load_texture, zoom_image
from .SC4Constants import EXEMPLAR_TYPE, FSH_TYPE, NETWORK_FSH_GROUP, NETWORK_S3D_GROUP, RKT4, S3D_TYPE
from .SC4DataFunctions import first_rkt
from .SC4DatTools import SC4Entry, SC4Exemplar, snapshot_entry_content
from .SC4PathReader import SC4PATH_GIDS, SC4PATH_TYPE, SC4PathParseError, parse_sc4path

if TYPE_CHECKING:
    from PIL import Image

logger = logging.getLogger(__name__)

NETWORK_TILE_EXEMPLAR_GROUP = 0xA8434037  # highway
RAIL_TILE_EXEMPLAR_GROUP = 0xE8347989
# Each network has its own tile exemplar group; NAM puts the RHW tiles in the dirt road group.
NETWORK_TILE_EXEMPLAR_GROUPS = frozenset((
    NETWORK_TILE_EXEMPLAR_GROUP, RAIL_TILE_EXEMPLAR_GROUP, 0x2821ED93, 0xA92A02EA, 0xCBE084CB, 0xCB730FAC,
    0xEBE084D1, 0x6BE08658, 0x2B79DFFB, 0xEBE084C2))
MAX_THUMB_CACHE = 512
MAX_ASSET_CACHE = 512


@dataclass
class NetworkTileAsset:
    tile_id: int
    kind: str  # "fsh" | "s3d" | "missing"
    fsh_entries: Dict[Tuple[int, int], object] = field(default_factory=dict)  # (variation, zoom) -> SC4Entry
    available_variations: Tuple[int, ...] = ()
    tile_exemplar_entry: Optional[object] = None
    s3d_rkt: Optional[Tuple[int, Tuple[int, ...]]] = None  # (RKT property, values) of the drawn model
    sc4path_info: Dict[str, object] = field(default_factory=dict)
    source_file: str = ''
    label: str = ''

    def drawn_variation(self, variation: int) -> int:
        return variation if variation in self.available_variations else 0

    def best_fsh_entry(self, variation: int = 0, preferred_zoom: int = 4):
        """Entry of *variation*, else of 0: the preferred zoom, then the closest lower, then higher."""
        zooms = [preferred_zoom, *range(preferred_zoom - 1, -1, -1), *range(preferred_zoom + 1, 5)]
        for var in (variation, 0):
            for zoom in zooms:
                if (var, zoom) in self.fsh_entries:
                    return self.fsh_entries[var, zoom]
        return None


@dataclass(frozen=True)
class BrowseableNetworkTile:
    tile_id: int
    kind: str  # as NetworkTileAsset.kind
    has_sc4path: bool
    t21_count: int
    source_file: str
    variations: Tuple[int, ...]


def _source(entry) -> str:
    return getattr(entry, 'fileName', '') or ''


def _by_file(items, entry_of):
    """Yield (item, open handle or None), opening each file once and reading it in order."""
    files: Dict[str, list] = {}
    for item in items:
        files.setdefault(_source(entry_of(item)), []).append(item)
    for file_name, group in files.items():
        try:
            handle = open(file_name, 'rb')
        except OSError:
            handle = None
        try:
            for item in sorted(group, key=lambda i: getattr(entry_of(i), 'initialFileLocation', 0)):
                yield item, handle
        finally:
            if handle is not None:
                handle.close()


def load_sc4path_info(virtual_dat, iid: int, fallback: Optional[Dict[int, object]] = None) -> Dict[str, object]:
    """{"iid", "path_file", "entry", "error"} of an SC4Path, from the SC4Path groups or else *fallback*
    (IID -> entry). Thread-safe."""
    iid = int(iid) & 0xFFFFFFFF
    info: Dict[str, object] = {'iid': iid, 'path_file': None, 'entry': None, 'error': 'missing'}
    entry = None
    for gid in SC4PATH_GIDS:
        entry = virtual_dat.getEntry(SC4PATH_TYPE, gid, iid)
        if entry is not None:
            break
    if entry is None and fallback is not None:
        entry = fallback.get(iid)
    if entry is None:
        return info
    info['entry'] = entry
    try:
        content = snapshot_entry_content(entry)
        if content is None:
            info['error'] = 'unreadable'
        else:
            info['path_file'] = parse_sc4path(content)
            info['error'] = ''
    except SC4PathParseError as exc:
        info['error'] = f'parse error: {exc}'
    except Exception as exc:
        logger.warning('Failed to load SC4Path 0x%08X', iid, exc_info=True)
        info['error'] = f'load error: {exc}'
    return info


class NetworkTileResolver:

    def __init__(self, virtual_dat):
        self.virtual_dat = virtual_dat
        self._lock = threading.Lock()
        # Each invalidate adds 1; a worker that started before it does not cache its result.
        self._generation = 0
        self._warned = set()
        self._asset_cache: OrderedDict = OrderedDict()
        self._thumb_cache: OrderedDict = OrderedDict()
        self._reset()

    def _reset(self) -> None:
        self._indexed = False
        # New dicts rather than clear(): a running worker keeps a full index.
        self._fsh_net: Dict[int, object] = {}
        self._fsh_fallback: Dict[int, object] = {}
        self._tile_exemplars: Dict[int, object] = {}
        self._sc4path_by_iid: Dict[int, object] = {}
        self._asset_cache.clear()
        self._thumb_cache.clear()
        self._browse_list: Optional[List[BrowseableNetworkTile]] = None
        self._tile_scan = None  # file reads of the tile list; a T21 change keeps them

    def invalidate(self) -> None:
        with self._lock:
            self._generation += 1
            self._reset()

    def invalidate_t21_counts(self) -> None:
        with self._lock:
            self._generation += 1
            self._browse_list = None

    def _warn_once(self, entry, message: str, *args) -> None:
        key = (getattr(entry, 'fileName', ''), tuple(getattr(entry, 'tgi', ())))
        with self._lock:
            if key in self._warned:
                return
            self._warned.add(key)
        logger.warning(message, *args, exc_info=True)

    def _ensure_index(self) -> int:
        """Returns the generation of the caches."""
        with self._lock:
            if not self._indexed:
                for entry in getattr(self.virtual_dat, 'allEntries', ()) or ():
                    t, g, i = entry.tgi
                    if t == FSH_TYPE:
                        if g == NETWORK_FSH_GROUP:
                            self._fsh_net[i] = entry
                        else:
                            self._fsh_fallback.setdefault(i, entry)
                    elif t == EXEMPLAR_TYPE and g in NETWORK_TILE_EXEMPLAR_GROUPS:
                        self._tile_exemplars[i] = entry
                    elif t == SC4PATH_TYPE and (g in SC4PATH_GIDS or i not in self._sc4path_by_iid):
                        self._sc4path_by_iid[i] = entry
                self._indexed = True
            return self._generation

    def _collect_fsh(self, tid: int, has_model: bool):
        """({(variation, zoom): FSH entry}, variations that have one)."""
        entries: Dict[Tuple[int, int], object] = {}
        # Only FSH tiles have wealth variations (+0x10); for a model tile +0x10 is often the next tile of a pack.
        for var in (0,) if has_model else range(8):
            for zoom in range(ZOOM_LEVELS):
                iid = (tid + var * 0x10 + zoom) & 0xFFFFFFFF
                entry = self._fsh_net.get(iid)
                if entry is None:
                    entry = self._fsh_fallback.get(iid)
                if entry is not None:
                    entries[var, zoom] = entry
        return entries, tuple(dict.fromkeys(var for var, _ in entries))

    def _tile_rkt(self, entry, fh=None):
        """(RKT property, values) of a tile exemplar, or None. Thread-safe: an unparsed exemplar is parsed from a
        snapshot into a private detached copy."""
        try:
            exemplar = getattr(entry, 'exemplar', None)
            # Only empty stubs are kept when the parent cohort has an exemplar type that is not parsed.
            if exemplar is None or not any(p.id for p in exemplar.props):
                content = snapshot_entry_content(entry, fh)
                if content is None:
                    return None
                copy = SC4Entry(struct.pack('<IIIII', *entry.tgi, 0, len(content)), 0, _source(entry))
                copy.content = copy.rawContent = content
                exemplar = SC4Exemplar(copy, self.virtual_dat, detached=True)
            rkt = first_rkt(exemplar)
            if rkt is not None and len(rkt[1]) >= (8 if rkt[0] == RKT4 else 3):
                return rkt
        except Exception:
            self._warn_once(entry, 'Network tile 0x%08X shows no 3D model: its tile exemplar in %s cannot be read. '
                            'Check or replace that file.', entry.tgi[2], getattr(entry, 'fileName', ''))
        return None

    def _cached(self, cache: OrderedDict, key):
        with self._lock:
            value = cache.get(key)
            if value is not None:
                cache.move_to_end(key)
            return value

    def _store(self, cache: OrderedDict, key, value, limit: int, generation: int):
        with self._lock:
            if self._generation == generation:
                cache[key] = value
                if len(cache) > limit:
                    cache.popitem(last=False)
        return value

    def resolve(self, tile_id: int) -> NetworkTileAsset:
        tid = int(tile_id) & 0xFFFFFFFF
        generation = self._ensure_index()
        cached = self._cached(self._asset_cache, tid)
        if cached is not None:
            return cached
        exemplar_entry = self._tile_exemplars.get(tid)
        rkt = self._tile_rkt(exemplar_entry) if exemplar_entry is not None else None
        entries, variations = self._collect_fsh(tid, rkt is not None)
        first = exemplar_entry if exemplar_entry is not None else next(iter(entries.values()), None)
        source = _source(first)
        label = '0x%08X' % tid
        if source:
            label = f'{label} ({os.path.basename(source)})'
        asset = NetworkTileAsset(
            tid, 's3d' if rkt is not None else 'fsh' if entries else 'missing', entries, variations, exemplar_entry,
            rkt, load_sc4path_info(self.virtual_dat, tid, self._sc4path_by_iid), source, label)
        return self._store(self._asset_cache, tid, asset, MAX_ASSET_CACHE, generation)

    @staticmethod
    def suggest_variation_for_t21(asset: NetworkTileAsset, wealths: Tuple[int, ...]) -> int:
        available = asset.available_variations
        for wealth in (3, 2, 1):
            if wealth in wealths and wealth in available:
                return wealth
        return 0 if 0 in available or not available else available[0]

    def decode_fsh_pil(self, entry, size: Optional[int] = None) -> Optional[Image.Image]:
        """RGBA image of an FSH entry, resized to *size* square."""
        from PIL import Image

        try:
            zoom = decode_zoom(entry)
            image = zoom_image(zoom, zoom.has_alpha).convert('RGBA')
            if size is not None and image.size != (size, size):
                image = image.resize((size, size), Image.Resampling.LANCZOS)
            return image
        except Exception:
            self._warn_once(entry, 'Network tile texture 0x%08X shows as a placeholder: it cannot be decoded from %s. '
                            'Check or replace that file.', entry.tgi[2], getattr(entry, 'fileName', ''))
            return None

    def get_tile_thumbnail_pil(self, tile_id: int, variation: int = 0, size: int = 64) -> Image.Image:
        tid = int(tile_id) & 0xFFFFFFFF
        key = (tid, int(variation), int(size))
        generation = self._generation
        cached = self._cached(self._thumb_cache, key)
        if cached is not None:
            return cached
        asset = self.resolve(tid)
        image = None
        if asset.fsh_entries:
            # Zoom 3 is 64 px and zoom 4 is 128 px.
            entry = asset.best_fsh_entry(variation, 4 if size > 64 else 3)
            if entry is not None:
                image = self.decode_fsh_pil(entry, size=size)
        if image is None:
            image = self._make_placeholder_thumb(tid, asset.kind, size)
        return self._store(self._thumb_cache, key, image, MAX_THUMB_CACHE, generation)

    @staticmethod
    def _make_placeholder_thumb(tile_id: int, kind: str, size: int) -> Image.Image:
        from PIL import Image, ImageDraw

        model = kind == 's3d'
        image = Image.new('RGBA', (size, size), (48, 64, 84, 255) if model else (58, 58, 64, 255))
        draw = ImageDraw.Draw(image)
        border = (110, 170, 235, 255) if model else (140, 140, 150, 255)
        draw.rectangle([1, 1, size - 2, size - 2], outline=border, width=2)
        if model:
            mid = size // 2
            draw.polygon([(mid, 10), (size - 12, mid - 6), (mid, mid + 8), (12, mid - 6)], outline=(180, 220, 255, 255))
            draw.text((8, size - 16), '3D S3D', fill=(210, 235, 255, 255))
        else:
            draw.line([(6, 6), (size - 7, size - 7)], fill=(120, 120, 130, 255), width=1)
            draw.line([(size - 7, 6), (6, size - 7)], fill=(120, 120, 130, 255), width=1)
            draw.text((6, size - 16), f'{tile_id & 0xFFFF:04X}', fill=(200, 200, 210, 255))
        return image

    def load_texture(self, tile_id: int, variation: int = 0) -> Optional[LotTexture]:
        """The five zoom levels, or None. A level that *variation* lacks comes from variation 0."""
        entries = self.resolve(tile_id).fsh_entries
        if not entries:
            return None
        picked = [entries.get((variation, zoom)) or entries.get((0, zoom)) for zoom in range(ZOOM_LEVELS)]
        try:
            return load_texture(picked)
        except Exception:
            entry = next(e for e in picked if e is not None)
            self._warn_once(entry, 'Network tile 0x%08X shows no texture: an FSH in %s cannot be decoded. '
                            'Check or replace that file.', tile_id & 0xFFFFFFFF, getattr(entry, 'fileName', ''))
            return None

    def _scan_tiles(self, fsh, tile_exemplars):
        """(IIDs that start five zoom levels, their widths, tile -> RKT). Reads files: call without the lock."""
        runs = [iid for iid in sorted(fsh) if all(iid + z in fsh for z in range(1, ZOOM_LEVELS))]
        widths: Dict[int, Optional[int]] = {}
        for entry, handle in _by_file({fsh[i + z] for i in runs for z in (0, 1)}, lambda e: e):
            # Without a handle this still serves an entry that is held in memory.
            data = snapshot_entry_content(entry, handle, keep_qfs=True)
            widths[entry.tgi[2]] = FSHReader.first_width(data) if data else None
        rkts = {tid: self._tile_rkt(entry, handle)
                for (tid, entry), handle in _by_file(tile_exemplars.items(), lambda item: item[1])}
        return runs, widths, rkts

    def list_browseable_tiles(self) -> List[BrowseableNetworkTile]:
        """One item per base tile: zoom (+0..+4) and variation (+var * 0x10) instances are folded into it."""
        generation = self._ensure_index()
        with self._lock:
            if self._browse_list is not None:
                return list(self._browse_list)
            scan, fsh = self._tile_scan, self._fsh_net
            tile_exemplars, sc4paths = self._tile_exemplars, self._sc4path_by_iid
        if scan is None:
            scan = self._scan_tiles(fsh, tile_exemplars)
        runs, widths, rkts = scan
        t21_index = getattr(self.virtual_dat, 't21TileIndex', {}) or {}

        # A tile texture grows with the zoom; BAT, prop and automata textures of the same group mostly do not.
        # A tile ID can end in 0, 5 or A.
        raw = {}
        covered = -1
        for iid in runs:
            small, large = widths.get(iid), widths.get(iid + 1)
            if iid > covered and (small is None or large is None or small < large):
                raw[iid] = fsh[iid]
                covered = iid + 4
        for tid in t21_index:
            if tid in fsh and tid not in raw:
                raw[tid] = fsh[tid]

        bases = {}  # tile -> (kind, source file, variations)
        for base, entry in raw.items():
            root = base & ~0x70
            variation = (base >> 4) & 7
            if not (variation and root in raw and base not in tile_exemplars):
                root, variation = base, 0
            bases.setdefault(root, ('fsh', _source(entry), set()))[2].add(variation)
        # The same kind as resolve().
        for iid, entry in tile_exemplars.items():
            has_model = rkts.get(iid) is not None
            if iid in bases and not has_model:
                continue
            entries, variations = self._collect_fsh(iid, has_model)
            bases[iid] = ('s3d' if has_model else 'fsh' if entries else 'missing', _source(entry), variations)

        items = [BrowseableNetworkTile(tid, kind, tid in sc4paths, len(t21_index.get(tid, ())), source,
                                       tuple(sorted(variations)))
                 for tid, (kind, source, variations) in sorted(bases.items())]
        with self._lock:
            if self._generation == generation:
                self._tile_scan = scan
                self._browse_list = items
        return list(items)
