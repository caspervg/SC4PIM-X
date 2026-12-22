"""The loaded plugins: entries in load order, their indexes, the derived lists and the parse cache."""
import itertools
import logging
import marshal
import os
import sqlite3
import time
import xml.dom.minidom
from concurrent.futures import ThreadPoolExecutor
from typing import Optional

from . import translation as tr
from .paths import (data_file_path, ensure_user_data_dir, image_db_dir, sc4path_thumb_dir, sc4path_thumb_path)
from .SC4Constants import LTEXT_TYPE, T21_CATEGORY_ID
from .SC4DataFunctions import (LOT_CONFIG_PROPERTY_FIRST, LOT_CONFIG_PROPERTY_LAST, DuplicateProp, FinalizeCategory,
                               ReadStageVsDensity, ReadZoning, elements, readCategoryDef, readPropertyDef)
from .SC4DatTools import COHORT_TYPE, INDEX_RECORD, BuildSortedFilesList, DatFile, SC4Entry, SC4Exemplar, hex2str
from .SC4NetworkRules import RUL_TYPE, load_network_rules, load_tile_piece_names
from .SC4PathReader import list_sc4path_entries
from .SC4T21Data import T21Desc

logger = logging.getLogger(__name__)

# Bump on any change of the cached fields; rows of other versions are parsed again.
CACHE_VERSION = 4
_CONTAINER_EXTENSIONS = ('.dat', '.sc4model', '.sc4lot', '.sc4desc')
_BUILDINGS, _LOTS, _PROPS = 0x0C8FBB55, 0x0C85BD24, 0x0C8FBD24  # category IDs
_EXEMPLAR = 0x6534284A
_FINALIZED_TYPES = (0x7AB50E44, _EXEMPLAR, 0x29A5D1EC, 0x5AD0E817)  # FSH, exemplar, ATC, S3D


def format_tgi(tgi):
    return '0x%08X 0x%08X 0x%08X' % tuple(tgi) if tgi else '<unknown TGI>'


def _cache_key(path: str) -> str:
    return os.path.normcase(os.path.abspath(path))


def _existing_filenames(directory):
    try:
        with os.scandir(directory) as it:
            return {os.path.normcase(entry.name) for entry in it}
    except OSError:
        return set()


def _pack_entries(entries) -> Optional[bytes]:
    """Cache blob of freshly parsed entries (before a merge), or None. Bodies are stored decompressed."""
    if not entries:
        return None
    try:
        records = [(e.buffer, e.order, e.lenContent, getattr(e, 'content', None), e.compressed) for e in entries]
        return marshal.dumps((entries[0].fileName, entries[0].dateUpdated, records))
    except Exception:
        logger.warning('Could not serialize DatFile entries', exc_info=True)
        return None


def _unpack_entries(blob: bytes) -> list:
    file_name, date, records = marshal.loads(blob)
    new, unpack = SC4Entry.__new__, INDEX_RECORD.unpack
    entries = []
    for buffer, order, length, content, compressed in records:
        entry = new(SC4Entry)
        entry._fill(unpack(buffer), buffer, order, file_name, date)
        entry.lenContent = length
        entry.compressed = compressed
        entry.content = content
        # A compressed body on disk differs from content, so read_file fetches it again if it is written.
        entry.rawContent = None if compressed else content
        entries.append(entry)
    return entries


class DatFileCache:
    """SQLite cache of parsed entry lists, keyed by path, mtime and size; loaded at open, written at flush."""

    def __init__(self, db_path: str, stat_cache: Optional[dict] = None):
        self.db_path = db_path
        self._conn: Optional[sqlite3.Connection] = None
        self._index: dict = {}  # path -> (mtime_ns, size, blob)
        self._pending: list = []
        self._hits = self._misses = self._corrupt = 0
        # normcased absolute path -> (mtime_ns, size) from the directory walk; saves a stat per file
        self._stat_cache: dict = stat_cache or {}

    @classmethod
    def open_default(cls, stat_cache: Optional[dict] = None) -> 'DatFileCache':
        return cls(str(ensure_user_data_dir() / 'dat_cache.sqlite'), stat_cache=stat_cache).open()

    def open(self) -> 'DatFileCache':
        self._conn = sqlite3.connect(self.db_path, check_same_thread=False)
        try:
            self._conn.execute('PRAGMA journal_mode=WAL')
            self._conn.execute('PRAGMA synchronous=NORMAL')
        except sqlite3.DatabaseError:
            logger.warning('Could not set SQLite pragmas on %s', self.db_path)
        self._conn.execute('CREATE TABLE IF NOT EXISTS dat_cache (path TEXT PRIMARY KEY, mtime_ns INTEGER NOT NULL, '
                           'size INTEGER NOT NULL, cache_version INTEGER NOT NULL, blob BLOB NOT NULL)')
        rows = self._conn.execute('SELECT path, mtime_ns, size, blob FROM dat_cache WHERE cache_version = ?',
                                  (CACHE_VERSION,))
        self._index = {path: rest for path, *rest in rows}
        logger.debug('DBPF parse cache loaded: %d entries from %s', len(self._index), self.db_path)
        return self

    def _stat(self, key: str, path: str):
        known = self._stat_cache.get(key)
        if known is not None:
            return known
        try:
            stat = os.stat(path)
        except OSError:
            return None
        return stat.st_mtime_ns, stat.st_size

    def lookup(self, path: str):
        """Cached entries, or None on a miss, a stale or a corrupt row. Thread-safe."""
        key = _cache_key(path)
        cached = self._index.get(key)
        if cached is None or self._stat(key, path) != (cached[0], cached[1]):
            self._misses += 1
            return None
        try:
            entries = _unpack_entries(cached[2])
        except Exception:
            self._corrupt += 1
            return None
        self._hits += 1
        return entries

    def queue_store(self, path: str, blob: bytes) -> None:
        key = _cache_key(path)
        stat = self._stat(key, path)
        if stat is not None and blob is not None:
            self._pending.append((key, *stat, CACHE_VERSION, blob))

    def flush(self) -> None:
        if not self._pending or self._conn is None:
            return
        rows, self._pending = self._pending, []
        try:
            with self._conn:
                self._conn.executemany('INSERT OR REPLACE INTO dat_cache '
                                       '(path, mtime_ns, size, cache_version, blob) VALUES (?, ?, ?, ?, ?)', rows)
        except sqlite3.DatabaseError:
            logger.exception('Failed to flush %d cache rows', len(rows))

    def stats(self) -> tuple:
        return self._hits, self._misses, self._corrupt

    def close(self) -> None:
        try:
            self.flush()
        finally:
            if self._conn is not None:
                try:
                    self._conn.close()
                except sqlite3.DatabaseError:
                    pass
                self._conn = None

    def __enter__(self) -> 'DatFileCache':
        if self._conn is None:
            self.open()
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.close()


class VirtualDat(object):
    this = None
    # attribute -> factory, filled by the UI module SC4Data (image lists), so that this module needs no wx
    ui_resources: dict = {}

    def __init__(self, visual_tree):
        VirtualDat.this = self
        self.tree = visual_tree  # its UpdateEntry(entry, virtual_dat, bStandard, dlg) categorises an entry
        self.missing_pictures = None
        self.problem_entries = []
        self.sc4path_entries = []
        self.missing_sc4path_pictures = []
        self.sc4path_metadata = {}
        self.baseTexEntries, self.overTexEntries = [], []
        self.baseTexEntriesDict, self.overTexEntriesDict = {}, {}
        self.textureLayerCounts = {}  # filled by the texture loader
        self.lotTextureOverlay = {}  # lot texture IID -> is overlay, filled by LotTextures
        self.s3dEntries = {}
        self.allTextures = []
        self.allEntries = []
        self.TGIIndex = {}  # tgi -> position in allEntries
        self.shadowed = {}  # tgi -> names of the overridden files, in load order
        self.shadowed_entries = {}  # tgi -> overridden exemplar entries (only they can be T21s)
        self.t21TileIndex = {}
        self.t21Descriptors = []
        self.t21ShadowedDescriptors = []
        self._t21_active, self._t21_shadowed = set(), set()  # membership of the two lists
        self._t21_desc_of_entry = {}
        self._networkTileResolver = self._network_rules = self._tile_piece_names = None
        self.maxis_folder = None  # set by the UI before the load
        self.cohorts = []
        self.properties = {}
        self.categories = {}
        self.builtin_family_names = {}  # for Maxis prop families without a readable cohort name
        self.standardModels, self.standardModelsDict = [], {}
        self.otherModels, self.otherModelsDict = [], {}
        self.atcs, self.atcsDict = [], {}
        self.rootCategory = None
        self.lotStages = {}
        self.baseTex = {}
        self.zoning = {}
        self.MaxSlopeBeforeLotFoundation = '90'
        self.MaxSlopeAllowed = '90'
        self._scan_stat_cache: dict = {}
        self.ReadProperties()

    def __getattr__(self, name):
        factory = VirtualDat.ui_resources.get(name)
        if factory is None:
            raise AttributeError(name)
        value = self.__dict__[name] = factory()
        return value

    def ComputeZoning(self, purpose, height):
        return sorted(values[0] for (kind, limit), values in self.zoning.items() if kind == purpose and height < limit)

    def _descriptor_by_id(self, category_id, ident, kind):
        if ident in self.categories:
            for desc in self.categories[ident].descriptors:
                found = desc.exemplar.GetProp(16)
                if found and found[0] == kind and desc.exemplar.entry.tgi[0] == _EXEMPLAR:
                    return desc
        return next((d for d in self.categories[category_id].descriptors if d.exemplar.entry.tgi[2] == ident), None)

    def FindBuildingFromID(self, buildingID):
        return self._descriptor_by_id(_BUILDINGS, buildingID, 2)

    def FindPropFromID(self, propID):
        return self._descriptor_by_id(_PROPS, propID, 30)

    def _index_of_category(self, category_id, attribute, keys_of):
        """{key: [descriptors]} of a category, rebuilt when the category or its size changes."""
        category = self.categories.get(category_id)
        descs = category.descriptors if category is not None else ()
        stamp = (id(category), len(descs))
        cached = self.__dict__.get(attribute)
        if cached is None or cached[0] != stamp:
            index = {}
            for desc in descs:
                for key in keys_of(desc):
                    index.setdefault(key, []).append(desc)
            cached = self.__dict__[attribute] = (stamp, index)
        return cached[1]

    @staticmethod
    def _building_of_lot(exemplar, first_only):
        """IIDs of the building objects of a lot; with *first_only* only the first."""
        found = []
        for lcp in range(LOT_CONFIG_PROPERTY_FIRST, LOT_CONFIG_PROPERTY_LAST + 1):
            values = exemplar.GetProp(lcp)
            if values is None:
                break
            if values[0] == 0 and len(values) > 12:
                found.append(values[12])
                if first_only:
                    break
        return dict.fromkeys(found)

    def _lots_by_building(self):
        return self._index_of_category(_LOTS, '_lot_building_iid_cache',
                                       lambda d: self._building_of_lot(d.exemplar, False))

    @staticmethod
    def _building_possible_iids(buildingExamplar):
        return [*(buildingExamplar.GetProp(0x27812870) or ()), buildingExamplar.entry.tgi[2]]  # families

    def FindBuildingFromLot(self, lotExamplar):
        building = next(iter(self._building_of_lot(lotExamplar, True)), None)
        if building is None:
            return None
        if building in self.categories:
            return self.FindBuildingFromID(building)
        index = self._index_of_category(_BUILDINGS, '_building_iid_cache', lambda d: (d.exemplar.entry.tgi[2],))
        return index.get(building, [None])[0]

    def HasLotForBuilding(self, buildingExamplar):
        index = self._lots_by_building()
        return any(iid in index for iid in self._building_possible_iids(buildingExamplar))

    def FindLotFromBuilding(self, buildingExamplar):
        lots = self.FindAllLotsFromBuilding(buildingExamplar)
        return lots[0] if lots else None

    def FindAllLotsFromBuilding(self, buildingExamplar):
        index = self._lots_by_building()
        return list(dict.fromkeys(desc for iid in self._building_possible_iids(buildingExamplar)
                                  for desc in index.get(iid, ())))

    def GetAllEntriesFromFile(self, fileName):
        return [entry for entry in self.allEntries if entry.fileName == fileName]

    def LoadedEntriesOfFile(self, file_name):
        """The entries of a file, also those that a later file overrides."""
        key = _cache_key(file_name)
        same = {}
        found = []
        overridden = itertools.chain.from_iterable(self.shadowed_entries.values())
        for entry in itertools.chain(self.allEntries, overridden):
            name = entry.fileName
            if name not in same:
                same[name] = _cache_key(name or '') == key
            if same[name]:
                found.append(entry)
        return found

    def ReadProperties(self):
        document = xml.dom.minidom.parse(str(data_file_path('new_properties.xml')))
        for section in elements(document.documentElement):
            for node in elements(section):
                tag = (section.tagName, node.tagName)
                if tag == ('PROPERTIES', 'PROPERTY'):
                    prop = readPropertyDef(node)
                    self.properties[prop.ID] = prop
                elif tag == ('CATEGORIES', 'CATEGORY'):
                    category = readCategoryDef(node)
                    if category.parentID != 0:
                        parent = category.parent = self.categories[category.parentID]
                        if not category.imgName:
                            category.imgName, category.imgIdx = parent.imgName, parent.imgIdx
                        parent.childs.append(category)
                    else:
                        self.rootCategory = category
                    self.categories[category.ID] = category
                elif tag == ('FAMILIES', 'FAMILY'):
                    try:
                        family = int(node.getAttribute('ID'), 16)
                    except ValueError:
                        continue
                    if node.getAttribute('Name'):
                        self.builtin_family_names[family] = node.getAttribute('Name')
                elif tag == ('LOTCREATION', 'STAGEvsDENSITY'):
                    ratio, purpose, wealth, texture = ReadStageVsDensity(node)
                    self.lotStages[purpose, wealth] = ratio
                    self.baseTex[purpose, wealth] = texture
                elif tag in (('LOTCREATION', 'MaxSlopeBeforeLotFoundation'), ('LOTCREATION', 'MaxSlopeAllowed')):
                    setattr(self, node.tagName, node.getAttribute('value'))
                elif tag == ('LOTCREATION', 'ZONING'):
                    purpose, value, stages, height = ReadZoning(node)
                    self.zoning.setdefault((purpose, height), []).append(value)
        first = self.properties[LOT_CONFIG_PROPERTY_FIRST]
        for lcp in range(LOT_CONFIG_PROPERTY_FIRST + 1, LOT_CONFIG_PROPERTY_LAST + 1):
            self.properties[lcp] = DuplicateProp(first, lcp)

    def addFolder(self, dlg, folderName, bRecurse=True, bStandard=False):
        logger.debug('Scanning folder %s (recurse=%s, standard=%s)', folderName, bool(bRecurse), bool(bStandard))
        report = dlg is not None and hasattr(dlg, 'SetStatus')
        if report:
            dlg.SetStatus(tr.startupScanningFolder % folderName, tr.startupBuildingFileList)
        names = BuildSortedFilesList(folderName, bRecurse)
        total = len(names)
        logger.debug('Found %d candidate files in %s', total, folderName)
        label = os.path.basename(folderName.rstrip('\\/')) or folderName
        for number, file_name in enumerate(names, 1):
            if not self._is_sc4_container(file_name):
                continue
            if report and (number % 10 == 0 or number == total):
                dlg.SetStatus(tr.startupLoadingFolder % (label, number, total), os.path.basename(file_name))
            try:
                self.addFile(dlg, file_name, bStandard)
            except Exception:
                logger.warning('Skipping unreadable file %s', file_name, exc_info=True)
                if dlg:
                    dlg.LogError('Skipped unreadable file : %s' % file_name)

    def gather_container_files(self, folderName, bRecurse=True):
        """DBPF files of a folder in load order. Records their stats for the parse cache. Thread-safe."""
        files = []
        self._scandir_gather(folderName, bRecurse, files)
        return files

    def _scandir_gather(self, folder, recurse, files):
        try:
            listing = os.scandir(folder)
        except OSError:
            return
        folders, found = [], []
        with listing:
            for entry in listing:
                try:
                    if entry.is_dir(follow_symlinks=False):
                        if recurse:
                            folders.append(entry.path)
                    elif entry.name.lower().endswith(_CONTAINER_EXTENSIONS) or self._is_sc4_container(entry.path):
                        stat = entry.stat()
                        found.append(entry.path)
                        self._scan_stat_cache[_cache_key(entry.path)] = (stat.st_mtime_ns, stat.st_size)
                except OSError:
                    continue
        files.extend(sorted(found, key=str.lower))
        for sub in sorted(folders, key=str.lower):
            self._scandir_gather(sub, True, files)

    def load_files_parallel(self, file_list, progress_cb=None):
        """Parse (fileName, bStandard) pairs in threads and merge them in order on the calling thread, which
        blocks, so not the GUI thread. *progress_cb*(done, total, fileName) reports each file."""
        file_list = list(file_list)
        total = len(file_list)
        workers = max(2, min(8, os.cpu_count() or 4))
        logger.debug('Parsing %d files with %d worker threads', total, workers)
        cache = DatFileCache.open_default(stat_cache=self._scan_stat_cache)

        def parse(item):
            file_name, standard = item
            try:
                entries = cache.lookup(file_name)
                if entries is None:
                    entries = DatFile(file_name, None, True).entries
                    return item, entries, None, _pack_entries(entries)
                # An unopenable cache hit must not shadow a readable provider.
                with open(file_name, 'rb'):
                    pass
                return item, entries, None, None
            except Exception as exc:
                return item, None, exc, None

        try:
            with ThreadPoolExecutor(max_workers=workers, thread_name_prefix='sc4-loader') as pool:
                for done, ((file_name, standard), entries, error, blob) in enumerate(pool.map(parse, file_list), 1):
                    if entries is None:
                        logger.warning('Skipping unreadable file %s', file_name, exc_info=error)
                    else:
                        try:
                            self.addEntries(entries, None, standard, False)
                        except Exception:
                            logger.warning('Failed to merge entries from %s', file_name, exc_info=True)
                        else:
                            if blob is not None:
                                cache.queue_store(file_name, blob)
                    if progress_cb is not None:
                        progress_cb(done, total, file_name)
        finally:
            logger.debug('DBPF parse cache: %d hits, %d misses, %d corrupt', *cache.stats())
            cache.close()

    def addFile(self, dlg, fileName, bStandard=False, bForceUpdate=False):
        logger.debug('Loading DAT file %s (standard=%s, force_update=%s)',
                     fileName, bool(bStandard), bool(bForceUpdate))
        if not self._is_sc4_container(fileName):
            logger.debug('Skipping non-SC4 container file %s', fileName)
            return
        entries = DatFile(fileName, dlg, True).entries
        logger.debug('Loaded %d entries from %s', len(entries), fileName)
        self.addEntries(entries, dlg, bStandard, bForceUpdate)

    @staticmethod
    def _is_sc4_container(file_name):
        if os.path.splitext(file_name)[1].lower() in _CONTAINER_EXTENSIONS:
            return True
        try:
            with open(file_name, 'rb') as handle:
                return handle.read(4) == b'DBPF'
        except OSError:
            return False

    def addEntries(self, entries, dlg, bStandard, bForceUpdate):
        """Merge entries; a later one wins its TGI. With *bForceUpdate* the tree is updated for each."""
        index, all_entries = self.TGIIndex, self.allEntries
        before = len(all_entries)
        for entry in entries:
            entry.bStandard = bStandard
            entry.virtual_dat = self
            tgi = entry.tgi
            position = index.get(tgi)
            if position is None:
                index[tgi] = len(all_entries)
                all_entries.append(entry)
            else:
                old = all_entries[position]
                if old.fileName != entry.fileName:
                    self.shadowed.setdefault(tgi, []).append(old.fileName)
                    self.shadowed_entries.setdefault(tgi, []).append(old)
                    self._drop_shadowed_body(old)
                all_entries[position] = entry
            if bForceUpdate:
                self.tree.UpdateEntry(entry, self, bStandard, dlg)
        self.InvalidateNetworkCaches(entries)
        new = len(all_entries) - before
        logger.debug('Registered %d entries (%d new, %d replaced)', len(entries), new, len(entries) - new)

    @staticmethod
    def _drop_shadowed_body(entry):
        """Free the loaded body; a shadowed T21 reads its file again when used."""
        if not getattr(entry, 'dirty', False):
            entry.rawContent = entry.content = None

    def getEntries(self, t, g, i, tMask=4294967295, gMask=4294967295, iMask=4294967295):
        if t == COHORT_TYPE and tMask == 4294967295:
            return filter(lambda e: e.tgi[1] & gMask == g and e.tgi[2] & iMask == i, self.cohorts)
        return filter(lambda e: e.tgi[0] & tMask == t and e.tgi[1] & gMask == g and e.tgi[2] & iMask == i,
                      self.allEntries)

    def getEntry(self, t, g, i):
        position = self.TGIIndex.get((t, g, i))
        return None if position is None else self.allEntries[position]

    def record_problem(self, entry, reason):
        problems = self.__dict__.setdefault('problem_entries', [])
        tgi = getattr(entry, 'tgi', None)
        problems.append((tuple(tgi) if tgi else None, getattr(entry, 'fileName', None) or '<unknown>', reason))

    def problem_files(self):
        return list(dict.fromkeys(name for _, name, _ in self.__dict__.get('problem_entries', ())))

    def providerFiles(self, tgi):
        """Files that supply *tgi* in load order, the winner last."""
        tgi = tuple(tgi)
        entry = self.getEntry(*tgi)
        if entry is None:
            return []
        files = dict.fromkeys(self.shadowed.get(tgi, ()))
        files.pop(entry.fileName, None)
        return [*files, entry.fileName]

    def RemoveEntry(self, entry):
        if entry in self.cohorts:
            self.cohorts.remove(entry)
        try:
            position = self.allEntries.index(entry)
        except ValueError:
            pass
        else:
            del self.allEntries[position]
            if self.TGIIndex.get(entry.tgi) == position:
                del self.TGIIndex[entry.tgi]
            for i in range(position, len(self.allEntries)):
                self.TGIIndex[self.allEntries[i].tgi] = i
        self.InvalidateNetworkCaches([entry])

    def InvalidateNetworkCaches(self, entries=None, t21_only=False):
        """Drop the caches built from *entries* (None: any). With *t21_only* only the T21 counts of the tile list;
        the network rules stay unless a RUL or LTEXT changed."""
        resolver = self._networkTileResolver
        if resolver is not None:
            if t21_only:
                resolver.invalidate_t21_counts()
            else:
                resolver.invalidate()
        if t21_only or (self._network_rules is None and self._tile_piece_names is None):
            return
        if entries is None or any(e.tgi[0] in (RUL_TYPE, LTEXT_TYPE) for e in entries):
            self._network_rules = self._tile_piece_names = None

    def GetNetworkRules(self):
        """(RUL0, RUL1, tile ID -> piece IDs), parsed once."""
        if self._network_rules is None:
            self._network_rules = load_network_rules(self)
        return self._network_rules

    def HasNetworkRules(self):
        return self._network_rules is not None

    def GetTilePieceNames(self):
        if self._tile_piece_names is None:
            self._tile_piece_names = load_tile_piece_names(self)
        return self._tile_piece_names

    def AddT21Entry(self, entry, shadowed=False, release_exemplar=True):
        """The T21Desc of *entry* (made, indexed and put in the T21 category once), or None if it is no T21.
        Parses the exemplar if needed; raises OSError if the file cannot be read."""
        desc = self._t21_desc_of_entry.get(entry)
        if desc is not None:
            return desc
        parsed = 'exemplar' not in entry.__dict__
        if parsed:
            entry.read_file(None, True, True)
            entry.exemplar = SC4Exemplar(entry, self)
            entry.rawContent = entry.content = None
        if not entry.exemplar.IsT21():
            if parsed:
                entry.exemplar.free()
                del entry.exemplar
            return None
        desc = T21Desc(entry, self, is_shadowed=shadowed, release_exemplar=release_exemplar)
        self.RegisterT21Descriptor(desc, shadowed=shadowed)
        category = self.categories.get(T21_CATEGORY_ID)
        if category is not None:
            category.descriptors.append(desc)
            desc.cats.append(category.ID)
        return desc

    def RegisterT21Descriptor(self, desc, shadowed=False):
        if shadowed:
            if desc not in self._t21_shadowed:
                self._t21_shadowed.add(desc)
                self.t21ShadowedDescriptors.append(desc)
        elif desc not in self._t21_active:
            self._t21_active.add(desc)
            self.t21Descriptors.append(desc)
            for tile in getattr(desc, 'tile_ids', ()) or ():
                if tile:  # without a tile ID the game does not load the T21
                    self.t21TileIndex.setdefault(int(tile), []).append(desc)
        entry = getattr(desc, 'entry', None)
        if entry is not None:
            self._t21_desc_of_entry[entry] = desc
        self.InvalidateNetworkCaches(t21_only=True)

    def UnregisterT21Descriptor(self, desc):
        for members, listed in ((self._t21_active, self.t21Descriptors),
                                (self._t21_shadowed, self.t21ShadowedDescriptors)):
            if desc in members:
                members.discard(desc)
                listed.remove(desc)
        for tile in [t for t, bucket in self.t21TileIndex.items() if desc in bucket]:
            self.t21TileIndex[tile].remove(desc)
            if not self.t21TileIndex[tile]:
                del self.t21TileIndex[tile]
        entry = getattr(desc, 'entry', None)
        if entry is not None and self._t21_desc_of_entry.get(entry) is desc:
            del self._t21_desc_of_entry[entry]
        self.InvalidateNetworkCaches(t21_only=True)

    def RefreshT21Descriptor(self, desc, exemplar=None):
        self.UnregisterT21Descriptor(desc)
        if exemplar is not None and hasattr(desc, 'refresh_from_exemplar'):
            desc.refresh_from_exemplar(exemplar)
        self.RegisterT21Descriptor(desc, shadowed=getattr(desc, 'is_shadowed', False))

    def FindT21sByTileId(self, tile_id):
        return list(self.t21TileIndex.get(int(tile_id), ()))

    def GetT21ShadowChain(self, tgi):
        """(provider files, overridden entries) of *tgi*."""
        tgi = tuple(tgi)
        return self.providerFiles(tgi), list(self.shadowed_entries.get(tgi, ()))

    def GetNetworkTileResolver(self):
        if self._networkTileResolver is None:
            from .NetworkTileResolver import NetworkTileResolver

            self._networkTileResolver = NetworkTileResolver(self)
        return self._networkTileResolver

    def IndexShadowedT21s(self):
        """Index the overridden versions of the active T21s."""
        for _ in self._index_shadowed_t21s():
            pass

    def _index_shadowed_t21s(self):
        """Yields before each T21 that it reads."""
        listed = {(d.tgi, d.fileName) for d in self.t21ShadowedDescriptors}  # a reloaded file gives new entries
        for tgi in {d.tgi for d in self.t21Descriptors}:
            for old in self.shadowed_entries.get(tgi, ()):
                if (tgi, getattr(old, 'fileName', '')) in listed:
                    continue
                yield
                try:
                    desc = self.AddT21Entry(old, shadowed=True)
                    if desc is not None:
                        listed.add((tgi, desc.fileName))
                except Exception:
                    logger.warning('Skipping unreadable shadowed T21 %s in %s', format_tgi(tgi),
                                   getattr(old, 'fileName', '<unknown>'), exc_info=True)

    def Finalize(self, dlg):
        for _ in self.FinalizeIncremental(dlg, batch_size=0):
            pass

    def FinalizeIncremental(self, dlg, batch_size=5000):
        """Build the derived lists, yielding between batches so the GUI thread stays responsive (0: one batch)."""
        start = time.time()
        total = len(self.allEntries)
        logger.debug('Finalizing virtual DAT with %d entries', total)
        if dlg is not None and hasattr(dlg, 'SetStatus'):
            dlg.SetStatus(tr.startupFinalizing, tr.startupEntriesLoaded % total)
        self.problem_entries = []
        cohorts = []
        update = self.tree.UpdateEntry
        for number, entry in enumerate(self.allEntries, 1):
            kind = entry.tgi[0]
            if kind == COHORT_TYPE:
                cohorts.append(entry)
            if kind == COHORT_TYPE or kind in _FINALIZED_TYPES:
                try:
                    update(entry, self, entry.bStandard, dlg)
                except Exception as exc:
                    name = getattr(entry, 'fileName', '<unknown>')
                    logger.warning('Entry %s in %s failed to finalize', format_tgi(getattr(entry, 'tgi', None)), name,
                                   exc_info=True)
                    self.record_problem(entry, '%s: %s' % (type(exc).__name__, exc))
                    if not isinstance(exc, OSError):
                        raise
            if batch_size and number % batch_size == 0:
                if dlg is not None:
                    if hasattr(dlg, 'SetStatus'):
                        dlg.SetStatus(tr.startupBuildingResourceIndex, tr.startupEntryProgress % (number, total))
                    if hasattr(dlg, 'SetProgress'):
                        dlg.SetProgress(number, total)
                yield
        self.cohorts = cohorts
        if getattr(self, 't21Descriptors', None):
            batch = max(1, batch_size // 50)  # these are read from their files
            for number, _ in enumerate(self._index_shadowed_t21s(), 1):
                if batch_size and number % batch == 0:
                    yield
        if self.problem_entries:
            files = self.problem_files()
            logger.warning('%d entries in %d files could not be read: %s',
                           len(self.problem_entries), len(files), ', '.join(files[:10]))
        FinalizeCategory(self.rootCategory)

        def scan(missing, directory, candidates):
            """Add (thumbnail path, item) for the (path, item) candidates without a file in *directory*."""
            existing = _existing_filenames(directory)
            for number, candidate in enumerate(candidates, 1):
                if candidate is None:
                    continue
                if os.path.normcase(os.path.basename(candidate[0])) not in existing:
                    missing.append(candidate)
                if batch_size and number % batch_size == 0:
                    yield

        def model_thumbnail(ids, item):
            if ids[0] is None or ids[1] is None:
                return None
            return os.path.join(str(directory), '%s-%s.jpg' % (hex2str(ids[0]), hex2str(ids[1]))), item

        directory = image_db_dir()
        self.missing_pictures = []
        for listed in (self.standardModels, self.otherModels):
            yield from scan(self.missing_pictures, directory, (
                model_thumbnail((getattr(m.sc4Model, 'GID', None), getattr(m.sc4Model, 'IID', None)), m)
                for m in listed))
        # ATCs have no geometry; their thumbnail is cropped from the FSH.
        self.missing_atc_pictures = []
        yield from scan(self.missing_atc_pictures, directory, (
            model_thumbnail(a.sc4Model.tgi[1:], a.sc4Model)
            if a.sc4Model is not None and a.sc4Model.entry is not None else None for a in self.atcs))
        self.sc4path_entries = list_sc4path_entries(self)
        self.missing_sc4path_pictures = []
        yield from scan(self.missing_sc4path_pictures, sc4path_thumb_dir(),
                        ((str(sc4path_thumb_path(item.iid)), item) for item in self.sc4path_entries))
        self.sc4path_metadata = {}
        logger.debug('Finalized virtual DAT in %.3fs: %d standard models, %d other models, %d textures, '
                     '%d missing pictures, %d missing ATC pictures', time.time() - start, len(self.standardModels),
                     len(self.otherModels), len(self.allTextures), len(self.missing_pictures),
                     len(self.missing_atc_pictures))
        yield
