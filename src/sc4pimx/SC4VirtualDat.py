import itertools
import logging
import os
import time
import xml.dom.minidom
from concurrent.futures import ThreadPoolExecutor

import wx

from .dat_cache import DatFileCache, serialize_entries
from .paths import data_file_path, image_db_dir, image_db_path, sc4path_thumb_dir, sc4path_thumb_path
from .SC4DataFunctions import (
    DuplicateProp,
    FinalizeCategory,
    LOT_CONFIG_PROPERTY_FIRST,
    LOT_CONFIG_PROPERTY_LAST,
    ReadStageVsDensity,
    ReadZoning,
    readCategoryDef,
    readPropertyDef,
)
from .SC4DatTools import BuildSortedFilesList, DatFile, hex2str
from .SC4PathReader import list_sc4path_entries
from .translation import (
    startupBuildingFileList,
    startupBuildingResourceIndex,
    startupEntriesLoaded,
    startupEntryProgress,
    startupFinalizing,
    startupLoadingFolder,
    startupScanningFolder,
)

logger = logging.getLogger(__name__)


def format_tgi(tgi):
    """``0xTTTTTTTT 0xGGGGGGGG 0xIIIIIIII``, or a placeholder when unknown."""
    if not tgi:
        return '<unknown TGI>'
    return '0x%08X 0x%08X 0x%08X' % tuple(tgi)


def _existing_filenames(directory):
    """Return a normalized set of filenames inside *directory* via one scandir."""
    try:
        with os.scandir(directory) as it:
            if os.name == 'nt':
                return {entry.name.lower() for entry in it}
            return {entry.name for entry in it}
    except OSError:
        return set()


class VirtualDat(object):
    this = None

    def __init__(self, visual_tree):
        self.missing_pictures = None
        self.problem_entries = []
        self.sc4path_entries = []
        self.missing_sc4path_pictures = []
        self.sc4path_metadata = {}
        VirtualDat.this = self
        self.ilOver = wx.ImageList(64, 64, True)
        self.ilBase = wx.ImageList(64, 64, True)
        self.ilStandardModels = wx.ImageList(64, 64, True)
        self.ilIcon = wx.ImageList(44 * 4, 44, True)
        image = wx.Image(44 * 4, 44)
        self.ilIcon.Add(image.ConvertToBitmap())
        self.baseTexEntries = []
        self.overTexEntries = []
        self.baseTexEntriesDict = {}
        self.overTexEntriesDict = {}
        # Populated by the background FSH loader. The asset browser uses
        # this metadata to draw crisp badges without decoding textures while
        # painting or scrolling.
        self.textureLayerCounts = {}
        # Lot texture IID -> is overlay, filled by LotTextures.
        self.lotTextureOverlay = {}
        self.s3dEntries = {}
        self.allTextures = []
        self.allEntries = []
        # tgi -> file names overridden by a later-loaded file, in load order.
        self.shadowed = {}
        # tgi -> shadowed SC4Entry objects (preserving earlier base/plugin T21s
        # so the unified T21 browser can display and clone overridden entries).
        self.shadowed_entries = {}
        # Type 21 (Network Lot) indexes, maintained incrementally.
        self.t21TileIndex = {}
        self.t21Descriptors = []
        self.t21ShadowedDescriptors = []
        self._networkTileResolver = None
        # The SimCity 4 install folder, or None when it is unknown. MainFrame sets it before the load.
        self.maxis_folder = None
        self.cohorts = []
        self.TGIIndex = {}
        self.tree = visual_tree
        self.properties = {}
        self.categories = {}
        # Fallback display names for Maxis-supplied prop families that ship
        # without a readable cohort name. Loaded from new_properties.xml.
        self.builtin_family_names = {}
        self.standardModels = []
        self.standardModelsDict = {}
        self.otherModels = []
        self.otherModelsDict = {}
        self.atcs = []
        self.atcsDict = {}
        self.rootCategory = None
        self.lotStages = {}
        self.baseTex = {}
        self.zoning = {}
        self.MaxSlopeBeforeLotFoundation = '90'
        self.MaxSlopeAllowed = '90'
        # Pre-stat cache: path -> (mtime_ns, size). Populated during
        # gather_container_files (where os.scandir already has the metadata)
        # so the DBPF parse cache can validate freshness without re-stat'ing
        # every file -- a measurable win on OneDrive/AV-shimmed filesystems
        # where each metadata syscall costs tens of ms.
        self._scan_stat_cache: dict = {}
        self.ReadProperties()
        return

    def ComputeZoning(self, purpose, height):
        x = [v for v in self.zoning.keys() if v[0] == purpose]
        res = [self.zoning[v][0] for v in x if height < v[1]]
        res.sort()
        return res

    def FindBuildingFromID(self, buildingID):
        if buildingID in self.categories:
            bOk = False
            for desc in self.categories[buildingID].descriptors:
                if desc.exemplar.GetProp(16)[0] == 2 and desc.exemplar.entry.tgi[0] == 1697917002:
                    return desc

        possibles = filter(lambda desc: desc.exemplar.entry.tgi[2] == buildingID,
                           self.categories[210746197].descriptors)
        for desc in possibles:
            return desc

    def _building_by_iid_index(self):
        cat = self.categories.get(210746197)
        descs = cat.descriptors if cat is not None else ()
        key = (id(cat), len(descs))
        cached = getattr(self, '_building_iid_cache', None)
        if cached is not None and cached[0] == key:
            return cached[1]
        index = {}
        for desc in descs:
            iid = desc.exemplar.entry.tgi[2]
            if iid not in index:
                index[iid] = desc
        self._building_iid_cache = (key, index)
        return index

    def _lots_by_building_iid_index(self):
        cat = self.categories.get(210091300)
        descs = cat.descriptors if cat is not None else ()
        key = (id(cat), len(descs))
        cached = getattr(self, '_lot_building_iid_cache', None)
        if cached is not None and cached[0] == key:
            return cached[1]
        index = {}
        for desc in descs:
            seen_iids = set()
            for lcp in range(2297284864, 2297286143):
                values = desc.exemplar.GetProp(lcp)
                if values is None:
                    break
                if values[0] == 0 and len(values) > 12:
                    iid = values[12]
                    if iid not in seen_iids:
                        seen_iids.add(iid)
                        index.setdefault(iid, []).append(desc)
        self._lot_building_iid_cache = (key, index)
        return index

    @staticmethod
    def _building_possible_iids(buildingExamplar):
        families = buildingExamplar.GetProp(662775920)
        if families is not None:
            return list(families) + [buildingExamplar.entry.tgi[2]]
        return [buildingExamplar.entry.tgi[2]]

    def FindBuildingFromLot(self, lotExamplar):
        buildingID = None
        for lcp in range(2297284864, 2297286144):
            values = lotExamplar.GetProp(lcp)
            if values is None:
                return
            if values[0] == 0:
                buildingID = values[12]
                break

        if buildingID is None:
            return
        if buildingID in self.categories:
            return self.FindBuildingFromID(buildingID)
        return self._building_by_iid_index().get(buildingID)

    def HasLotForBuilding(self, buildingExamplar):
        index = self._lots_by_building_iid_index()
        return any(iid in index for iid in self._building_possible_iids(buildingExamplar))

    def FindLotFromBuilding(self, buildingExamplar):
        index = self._lots_by_building_iid_index()
        for iid in self._building_possible_iids(buildingExamplar):
            lots = index.get(iid)
            if lots:
                return lots[0]
        return

    def FindAllLotsFromBuilding(self, buildingExamplar):
        index = self._lots_by_building_iid_index()
        result = []
        seen = set()
        for iid in self._building_possible_iids(buildingExamplar):
            for desc in index.get(iid, ()):
                desc_id = id(desc)
                if desc_id not in seen:
                    seen.add(desc_id)
                    result.append(desc)
        return result

    def FindPropFromID(self, propID):
        if propID in self.categories:
            bOk = False
            for desc in self.categories[propID].descriptors:
                kind = desc.exemplar.GetProp(16)
                if kind is not None and len(kind) > 0 and kind[0] == 30 and desc.exemplar.entry.tgi[0] == 1697917002:
                    return desc

        possibles = filter(lambda desc: desc.exemplar.entry.tgi[2] == propID, self.categories[210746660].descriptors)
        for desc in possibles:
            return desc

    def GetAllEntriesFromFile(self, fileName):
        return [entry for entry in self.allEntries if entry.fileName == fileName]

    def LoadedEntriesOfFile(self, file_name):
        """The loaded entries of *file_name*, also the ones that a later file overrides."""
        key = os.path.normcase(os.path.abspath(file_name))
        same = {}
        found = []
        shadowed = (e for entries in self.shadowed_entries.values() for e in entries)
        for entry in itertools.chain(self.allEntries, shadowed):
            name = entry.fileName
            hit = same.get(name)
            if hit is None:
                hit = same[name] = os.path.normcase(os.path.abspath(name or '')) == key
            if hit:
                found.append(entry)
        return found

    def ReadProperties(self):
        propertiesXML = xml.dom.minidom.parse(str(data_file_path('new_properties.xml')))
        for node in propertiesXML.documentElement.childNodes:
            if node.nodeType == node.ELEMENT_NODE and node.tagName == 'PROPERTIES':
                for subNode in node.childNodes:
                    if subNode.nodeType == subNode.ELEMENT_NODE and subNode.tagName == 'PROPERTY':
                        prop = readPropertyDef(subNode)
                        self.properties[prop.ID] = prop

            if node.nodeType == node.ELEMENT_NODE and node.tagName == 'CATEGORIES':
                for subNode in node.childNodes:
                    if subNode.nodeType == subNode.ELEMENT_NODE and subNode.tagName == 'CATEGORY':
                        category = readCategoryDef(subNode)
                        if category.parentID != 0:
                            category.parent = self.categories[category.parentID]
                            if category.imgName is None or category.imgName == '':
                                category.imgName = category.parent.imgName
                                category.imgIdx = category.parent.imgIdx
                            self.categories[category.parentID].childs.append(category)
                        else:
                            self.rootCategory = category
                        self.categories[category.ID] = category

            if node.nodeType == node.ELEMENT_NODE and node.tagName == 'FAMILIES':
                for subNode in node.childNodes:
                    if subNode.nodeType == subNode.ELEMENT_NODE and subNode.tagName == 'FAMILY':
                        try:
                            family_id = int(subNode.getAttribute('ID'), 16)
                        except ValueError:
                            continue
                        name = subNode.getAttribute('Name')
                        if name:
                            self.builtin_family_names[family_id] = name

            if node.nodeType == node.ELEMENT_NODE and node.tagName == 'LOTCREATION':
                for subNode in node.childNodes:
                    if subNode.nodeType == subNode.ELEMENT_NODE and subNode.tagName == 'STAGEvsDENSITY':
                        stagevsdensity, purpose, wealth, baseTex = ReadStageVsDensity(subNode)
                        self.lotStages[purpose, wealth] = stagevsdensity
                        self.baseTex[purpose, wealth] = baseTex
                    if subNode.nodeType == subNode.ELEMENT_NODE and subNode.tagName == 'MaxSlopeBeforeLotFoundation':
                        self.MaxSlopeBeforeLotFoundation = str(subNode.getAttribute('value'))
                    if subNode.nodeType == subNode.ELEMENT_NODE and subNode.tagName == 'MaxSlopeAllowed':
                        self.MaxSlopeAllowed = str(subNode.getAttribute('value'))
                    if subNode.nodeType == subNode.ELEMENT_NODE and subNode.tagName == 'ZONING':
                        purpose, value, stage, height = ReadZoning(subNode)
                        try:
                            self.zoning[purpose, height].append(value)
                        except KeyError:
                            self.zoning[purpose, height] = [
                                value]

        fProp = self.properties[LOT_CONFIG_PROPERTY_FIRST]
        for lcp in range(LOT_CONFIG_PROPERTY_FIRST + 1, LOT_CONFIG_PROPERTY_LAST + 1):
            self.properties[lcp] = DuplicateProp(fProp, lcp)

        return

    def addFolder(self, dlg, folderName, bRecurse=True, bStandard=False):
        logger.debug('Scanning folder %s (recurse=%s, standard=%s)', folderName, bool(bRecurse), bool(bStandard))
        can_report = dlg is not None and hasattr(dlg, 'SetStatus')
        if can_report:
            dlg.SetStatus(startupScanningFolder % folderName, startupBuildingFileList)
        filesName = BuildSortedFilesList(folderName, bRecurse)
        total = len(filesName)
        logger.debug('Found %d candidate files in %s', total, folderName)
        folderLabel = os.path.basename(folderName.rstrip('\\/')) or folderName
        for index, fileName in enumerate(filesName, 1):
            # Skip non-DBPF/SC4 container files early to avoid unnecessary reads.
            if not self._is_sc4_container(fileName):
                continue
            # Refresh the progress text periodically so large scans look alive.
            if can_report and (index % 10 == 0 or index == total):
                dlg.SetStatus(startupLoadingFolder % (folderLabel, index, total),
                              os.path.basename(fileName))
            try:
                self.addFile(dlg, fileName, bStandard)
            except Exception:
                # A single corrupt lot/model must not abort the whole scan.
                logger.warning('Skipping unreadable file %s', fileName, exc_info=True)
                if dlg:
                    dlg.LogError('Skipped unreadable file : %s' % fileName)

    def gather_container_files(self, folderName, bRecurse=True):
        """Return the SC4/DBPF container files under *folderName*, in load order.

        Used by the threaded loader to build a flat work list before parsing
        files in parallel. Safe to call from a background thread (no wx calls).

        Side effect: populates ``self._scan_stat_cache`` with the
        (mtime_ns, size) of every container file seen, taken from the
        ``os.scandir`` ``DirEntry.stat()`` result so the DBPF parse cache
        does not need to re-stat them later. The Windows ``DirEntry`` already
        carries this metadata from the directory enumeration, so capturing
        it here is effectively free; the savings show up at lookup time.
        """
        files = []
        stat_cache = self._scan_stat_cache
        self._scandir_gather(folderName, bRecurse, files, stat_cache)
        return files

    def _scandir_gather(self, folder, recurse, files_out, stat_cache):
        """Recursive scandir walk that captures stats while listing."""
        try:
            it = os.scandir(folder)
        except OSError:
            return
        sub_dirs = []
        sub_files = []
        with it:
            for entry in it:
                try:
                    if entry.is_dir(follow_symlinks=False):
                        if recurse:
                            sub_dirs.append(entry.path)
                        continue
                    name_lower = entry.name.lower()
                    if name_lower.endswith(('.dat', '.sc4model',
                                            '.sc4lot', '.sc4desc')):
                        # Known-good extension: skip the header probe.
                        st = entry.stat()
                        path = entry.path
                        sub_files.append(path)
                        stat_cache[os.path.normcase(os.path.abspath(path))] = (
                            st.st_mtime_ns, st.st_size)
                    elif self._is_sc4_container(entry.path):
                        st = entry.stat()
                        path = entry.path
                        sub_files.append(path)
                        stat_cache[os.path.normcase(os.path.abspath(path))] = (
                            st.st_mtime_ns, st.st_size)
                except OSError:
                    continue
        sub_files.sort(key=str.lower)
        files_out.extend(sub_files)
        if recurse:
            sub_dirs.sort(key=str.lower)
            for d in sub_dirs:
                self._scandir_gather(d, True, files_out, stat_cache)

    def load_files_parallel(self, file_list, progress_cb=None):
        """Parse *file_list* in parallel, then merge the results in order.

        *file_list* is an ordered sequence of ``(fileName, bStandard)`` tuples.
        DBPF parsing (file I/O + index decoding) runs in a thread pool; merging
        into the shared entry tables stays single-threaded on the calling
        thread, so load order -- and therefore plugin override order -- is
        preserved (``ThreadPoolExecutor.map`` yields results in input order).

        Must NOT be called on the GUI thread: ``DatFile`` parsing performs no
        wx calls, but this method blocks until every file is parsed.
        """
        file_list = list(file_list)
        total = len(file_list)
        workers = max(2, min(8, (os.cpu_count() or 4)))
        logger.debug('Parsing %d files with %d worker threads', total, workers)

        cache = DatFileCache.open_default(stat_cache=self._scan_stat_cache)

        def _parse(item):
            fileName, bStandard = item
            entries = cache.lookup(fileName)
            if entries is not None:
                try:
                    # A cached index is only useful if later lazy body reads
                    # can still open its source.  Validate that before merge:
                    # otherwise an inaccessible higher-priority cache hit can
                    # shadow a readable provider already in TGIIndex.
                    with open(fileName, 'rb'):
                        pass
                except OSError as exc:
                    return None, bStandard, fileName, exc, None
                return entries, bStandard, fileName, None, None
            try:
                # dlg=None -> no wx calls happen inside the worker thread.
                dat = DatFile(fileName, None, True)
                # Pickle BEFORE returning -- addEntries on the main thread
                # attaches a virtual_dat back-reference that holds wx objects.
                # Doing it here also parallelises the serialization.
                blob = serialize_entries(dat.entries)
                return dat.entries, bStandard, fileName, None, blob
            except Exception as exc:  # noqa: BLE001 - reported per file below
                return None, bStandard, fileName, exc, None

        done = 0
        try:
            with ThreadPoolExecutor(max_workers=workers,
                                    thread_name_prefix='sc4-loader') as pool:
                for entries, bStandard, fileName, exc, blob in pool.map(_parse, file_list):
                    done += 1
                    if entries is None:
                        logger.warning('Skipping unreadable file %s', fileName, exc_info=exc)
                    else:
                        try:
                            self.addEntries(entries, None, bStandard, False)
                        except Exception:
                            logger.warning('Failed to merge entries from %s', fileName,
                                           exc_info=True)
                        else:
                            if blob is not None:
                                cache.queue_store(fileName, blob)
                    if progress_cb is not None:
                        progress_cb(done, total, fileName)
        finally:
            hits, misses, corrupt = cache.stats()
            logger.debug('DBPF parse cache: %d hits, %d misses, %d corrupt',
                         hits, misses, corrupt)
            cache.close()

    def addFile(self, dlg, fileName, bStandard=False, bForceUpdate=False):
        logger.debug('Loading DAT file %s (standard=%s, force_update=%s)',
                     fileName, bool(bStandard), bool(bForceUpdate))
        if not self._is_sc4_container(fileName):
            logger.debug('Skipping non-SC4 container file %s', fileName)
            return
        sc4File = DatFile(fileName, dlg, True)
        logger.debug('Loaded %d entries from %s', len(sc4File.entries), fileName)
        self.addEntries(sc4File.entries, dlg, bStandard, bForceUpdate)

    @staticmethod
    def _is_sc4_container(file_name):
        ext = os.path.splitext(file_name)[1].lower()
        if ext in {'.dat', '.sc4model', '.sc4lot', '.sc4desc'}:
            return True
        # Fall back to a quick header check for non-standard extensions.
        try:
            with open(file_name, 'rb') as handle:
                return handle.read(4) == b'DBPF'
        except OSError:
            return False

    def addEntries(self, entries, dlg, bStandard, bForceUpdate):
        # Hot path: this runs 27k+ times during a full plugins scan, once per
        # DAT file, processing ~500k entries in total. The original loop spent
        # most of its time on attribute lookups and a try/except dedup. The
        # tightened version below local-binds the dict/list/append and tracks
        # the next free index locally so the inner loop is just dict.get +
        # branch. bForceUpdate is hoisted out -- only addFile sets it, and
        # that path isn't part of the bulk scan.
        index = self.TGIIndex
        all_entries = self.allEntries
        shadowed = self.shadowed
        append = all_entries.append
        n = len(all_entries)
        before = n
        replaced = 0

        if not bForceUpdate:
            for entry in entries:
                entry.bStandard = bStandard
                entry.virtual_dat = self
                tgi = entry.tgi
                existing = index.get(tgi)
                if existing is None:
                    index[tgi] = n
                    append(entry)
                    n += 1
                else:
                    old = all_entries[existing]
                    if old.fileName != entry.fileName:
                        shadowed.setdefault(tgi, []).append(old.fileName)
                        self.shadowed_entries.setdefault(tgi, []).append(old)
                    all_entries[existing] = entry
                    replaced += 1
        else:
            tree = self.tree
            for entry in entries:
                entry.bStandard = bStandard
                entry.virtual_dat = self
                tgi = entry.tgi
                existing = index.get(tgi)
                if existing is None:
                    index[tgi] = n
                    append(entry)
                    n += 1
                else:
                    old = all_entries[existing]
                    if old.fileName != entry.fileName:
                        shadowed.setdefault(tgi, []).append(old.fileName)
                        self.shadowed_entries.setdefault(tgi, []).append(old)
                    all_entries[existing] = entry
                    replaced += 1
                tree.UpdateEntry(entry, self, bStandard, dlg)

        if self._networkTileResolver is not None:
            self._networkTileResolver.invalidate()
        logger.debug('Registered %d entries (%d new, %d replaced)',
                     len(entries), n - before, replaced)

    def getEntries(self, t, g, i, tMask=4294967295, gMask=4294967295, iMask=4294967295):
        if t == 87304289 and tMask == 4294967295:
            return filter(lambda entry: entry.tgi[1] & gMask == g and entry.tgi[2] & iMask == i, self.cohorts)
        return filter(
            lambda entry: entry.tgi[0] & tMask == t and entry.tgi[1] & gMask == g and entry.tgi[2] & iMask == i,
            self.allEntries)

    def getEntry(self, t, g, i):
        try:
            return self.allEntries[self.TGIIndex[t, g, i]]
        except KeyError:
            return None

        return None

    def record_problem(self, entry, reason):
        """Remember an entry the loader could not read, for the startup report."""
        problems = getattr(self, 'problem_entries', None)
        if problems is None:
            problems = self.problem_entries = []
        tgi = getattr(entry, 'tgi', None)
        file_name = getattr(entry, 'fileName', None) or '<unknown>'
        problems.append((tuple(tgi) if tgi else None, file_name, reason))

    def problem_files(self):
        """File names from problem_entries, in first-seen order, deduplicated."""
        seen = []
        for _tgi, file_name, _reason in getattr(self, 'problem_entries', ()):
            if file_name not in seen:
                seen.append(file_name)
        return seen

    def providerFiles(self, tgi):
        """File names supplying *tgi*, in load order, winning file last."""
        tgi = tuple(tgi)
        entry = self.getEntry(*tgi)
        if entry is None:
            return []
        files = []
        for name in self.shadowed.get(tgi, ()):
            if name not in files:
                files.append(name)
        if entry.fileName in files:
            files.remove(entry.fileName)
        files.append(entry.fileName)
        return files

    def RegisterT21Descriptor(self, desc, shadowed=False):
        """Index a T21Desc in t21TileIndex and t21Descriptors."""
        if shadowed:
            if desc not in self.t21ShadowedDescriptors:
                self.t21ShadowedDescriptors.append(desc)
            return
        if desc not in self.t21Descriptors:
            self.t21Descriptors.append(desc)
        for tid in getattr(desc, 'tile_ids', ()) or ():
            if not tid:
                continue  # no tile ID: the game does not load the T21
            bucket = self.t21TileIndex.setdefault(int(tid), [])
            if desc not in bucket:
                bucket.append(desc)

    def UnregisterT21Descriptor(self, desc):
        """Remove a T21Desc from active T21 indexes."""
        if desc in self.t21Descriptors:
            self.t21Descriptors.remove(desc)
        if desc in self.t21ShadowedDescriptors:
            self.t21ShadowedDescriptors.remove(desc)
        for tid in list(self.t21TileIndex.keys()):
            bucket = self.t21TileIndex[tid]
            if desc in bucket:
                bucket.remove(desc)
                if not bucket:
                    del self.t21TileIndex[tid]

    def RefreshT21Descriptor(self, desc, exemplar=None):
        """Re-extract metadata from *exemplar* (if given) and re-index tile IDs."""
        self.UnregisterT21Descriptor(desc)
        if exemplar is not None and hasattr(desc, 'refresh_from_exemplar'):
            desc.refresh_from_exemplar(exemplar)
        self.RegisterT21Descriptor(desc, shadowed=getattr(desc, 'is_shadowed', False))

    def FindT21sByTileId(self, tile_id):
        """Return active T21Desc objects targeting *tile_id*."""
        return list(self.t21TileIndex.get(int(tile_id), ()))

    def GetT21ShadowChain(self, tgi):
        """Return (provider_files, shadowed_entries) for *tgi*."""
        tgi = tuple(tgi)
        return self.providerFiles(tgi), list(self.shadowed_entries.get(tgi, ()))

    def GetNetworkTileResolver(self):
        """Return a lazily-created NetworkTileResolver bound to this VirtualDat."""
        if self._networkTileResolver is None:
            from .NetworkTileResolver import NetworkTileResolver

            self._networkTileResolver = NetworkTileResolver(self)
        return self._networkTileResolver

    def IndexShadowedT21s(self, maxis_folder=None):
        """Index shadowed T21 ancestors whose active winning TGI is a T21Desc."""
        from .SC4DatTools import SC4Exemplar
        from .SC4T21Data import EXEMPLAR_TYPE_T21, T21_CATEGORY_ID, T21Desc

        active_t21_tgis = {d.tgi for d in getattr(self, 't21Descriptors', ())}
        if not active_t21_tgis:
            return
        t21_cat = getattr(self, 'categories', {}).get(T21_CATEGORY_ID)
        shadowed_map = getattr(self, 'shadowed_entries', None) or {}
        existing_pairs = {(d.tgi, d.fileName) for d in getattr(self, 't21ShadowedDescriptors', ())}
        for tgi in active_t21_tgis:
            for old_entry in shadowed_map.get(tgi, ()):
                if (tgi, getattr(old_entry, 'fileName', '')) in existing_pairs:
                    continue
                try:
                    if 'exemplar' not in old_entry.__dict__:
                        old_entry.read_file(None, True, True)
                        old_entry.exemplar = SC4Exemplar(old_entry, self)
                        old_entry.rawContent = None
                        old_entry.content = None
                    kind = old_entry.exemplar.GetProp(16)
                    if kind is not None and len(kind) > 0 and kind[0] == EXEMPLAR_TYPE_T21:
                        sdesc = T21Desc(
                            old_entry,
                            self,
                            maxis_folder=maxis_folder or self.maxis_folder,
                            is_shadowed=True,
                            release_exemplar=True,
                        )
                        self.RegisterT21Descriptor(sdesc, shadowed=True)
                        if t21_cat is not None:
                            t21_cat.descriptors.append(sdesc)
                            sdesc.cats.append(t21_cat.ID)
                        existing_pairs.add((tgi, sdesc.fileName))
                    else:
                        old_entry.exemplar.free()
                        del old_entry.exemplar
                except Exception:
                    logger.debug('Skipping unreadable shadowed T21 %s', format_tgi(tgi), exc_info=True)

    def Finalize(self, dlg):
        """Compatibility wrapper for callers that require synchronous finalization."""
        for _ in self.FinalizeIncremental(dlg, batch_size=0):
            pass

    def FinalizeIncremental(self, dlg, batch_size=5000):
        """Finalize derived indexes in bounded GUI-thread batches.

        Tree mutation must remain on the wx thread, but yielding between
        batches keeps painting, timers, and the startup surface responsive.
        ``batch_size=0`` retains the legacy synchronous behavior.
        """
        start = time.time()
        logger.debug('Finalizing virtual DAT with %d entries', len(self.allEntries))
        if dlg is not None and hasattr(dlg, 'SetStatus'):
            dlg.SetStatus(startupFinalizing,
                          startupEntriesLoaded % len(self.allEntries))
        # Single pass over allEntries, dispatching by tgi[0]. The previous
        # version walked the 500k+ entry list twice with filter+lambda, and
        # also assigned ``self.cohorts = filter(...)`` -- an iterator that
        # was exhausted by the immediately-following for loop, leaving
        # downstream readers of ``self.cohorts`` (SC4PIMApp.py:629, 1486;
        # SC4VirtualDat.py:416) with an empty iterable.
        self.problem_entries = []
        COHORT_T = 87304289
        OTHER_TS = (2058686020, 1697917002, 698733036, 1523640343)
        update_entry = self.tree.UpdateEntry
        cohorts_list = []
        cohorts_append = cohorts_list.append
        total_entries = len(self.allEntries)

        def _entry_failed(entry, exc):
            # Name the offending file and TGI for every failure, then skip
            # unreadable sources (>MAX_PATH, deleted between scan and
            # finalize) and re-raise anything else as a real bug.
            logger.warning('Entry %s in %s failed to finalize',
                           format_tgi(getattr(entry, 'tgi', None)),
                           getattr(entry, 'fileName', '<unknown>'),
                           exc_info=True)
            self.record_problem(entry, '%s: %s' % (type(exc).__name__, exc))
            if not isinstance(exc, OSError):
                raise exc

        for entry_index, entry in enumerate(self.allEntries, 1):
            t0 = entry.tgi[0]
            if t0 == COHORT_T:
                cohorts_append(entry)
                try:
                    update_entry(entry, self, entry.bStandard, dlg)
                except Exception as exc:
                    _entry_failed(entry, exc)
            elif t0 in OTHER_TS:
                try:
                    update_entry(entry, self, entry.bStandard, dlg)
                except Exception as exc:
                    _entry_failed(entry, exc)
            if batch_size and entry_index % batch_size == 0:
                if dlg is not None:
                    if hasattr(dlg, 'SetStatus'):
                        dlg.SetStatus(startupBuildingResourceIndex,
                                      startupEntryProgress % (entry_index, total_entries))
                    if hasattr(dlg, 'SetProgress'):
                        dlg.SetProgress(entry_index, total_entries)
                yield
        self.cohorts = cohorts_list
        if getattr(self, 't21Descriptors', None):
            self.IndexShadowedT21s()
        if self.problem_entries:
            logger.warning('%d entries in %d files could not be read: %s',
                           len(self.problem_entries),
                           len(self.problem_files()),
                           ', '.join(self.problem_files()[:10]))

        FinalizeCategory(self.rootCategory)
        img_dir = image_db_dir()
        existing_images = _existing_filenames(img_dir)
        img_dir_str = str(img_dir)
        is_nt = os.name == 'nt'
        self.missing_pictures = []
        for model_index, s3d in enumerate(self.standardModels, 1):
            base_name = '%s-%s.jpg' % (hex2str(s3d.sc4Model.GID), hex2str(s3d.sc4Model.IID))
            if (base_name.lower() if is_nt else base_name) not in existing_images:
                self.missing_pictures.append((os.path.join(img_dir_str, base_name), s3d))
            if batch_size and model_index % batch_size == 0:
                yield
        # otherModels covers animated S3Ds and RKT0/3/4 references that the
        # asset browser also tries to display; without an entry here their
        # cards fall back to NoPreview.
        for model_index, model in enumerate(self.otherModels, 1):
            gid = getattr(model.sc4Model, 'GID', None)
            iid = getattr(model.sc4Model, 'IID', None)
            if gid is None or iid is None:
                continue
            base_name = '%s-%s.jpg' % (hex2str(gid), hex2str(iid))
            if (base_name.lower() if is_nt else base_name) not in existing_images:
                self.missing_pictures.append((os.path.join(img_dir_str, base_name), model))
            if batch_size and model_index % batch_size == 0:
                yield
        # ATCs (animated overlay textures) have no GL geometry to render, so
        # they get a separate pass that crops frame 0 of the source FSH.
        self.missing_atc_pictures = []
        for atc_index, atc_proxy in enumerate(self.atcs, 1):
            atc = atc_proxy.sc4Model
            if atc is None or atc.entry is None:
                continue
            base_name = '%s-%s.jpg' % (hex2str(atc.tgi[1]), hex2str(atc.tgi[2]))
            if (base_name.lower() if is_nt else base_name) not in existing_images:
                self.missing_atc_pictures.append((os.path.join(img_dir_str, base_name), atc))
            if batch_size and atc_index % batch_size == 0:
                yield
        # SC4Paths get picker-grid thumbnails rendered the same way: collect
        # every entry here and let _load_finalize parse them, populate the
        # metadata table, and render PNGs for the ones missing from the cache.
        self.sc4path_entries = list_sc4path_entries(self)
        path_thumb_dir = sc4path_thumb_dir()
        existing_path_thumbs = _existing_filenames(path_thumb_dir)
        self.missing_sc4path_pictures = []
        for path_index, item in enumerate(self.sc4path_entries, 1):
            p = sc4path_thumb_path(item.iid)
            if (p.name.lower() if is_nt else p.name) not in existing_path_thumbs:
                self.missing_sc4path_pictures.append((str(p), item))
            if batch_size and path_index % batch_size == 0:
                yield
        self.sc4path_metadata = {}
        logger.debug(
            'Finalized virtual DAT in %.3fs: %d standard models, %d other models, %d textures, %d missing pictures, %d missing ATC pictures',
            time.time() - start,
            len(self.standardModels),
            len(self.otherModels),
            len(self.allTextures),
            len(self.missing_pictures),
            len(self.missing_atc_pictures))
        yield
