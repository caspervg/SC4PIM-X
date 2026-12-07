"""SC4 data structures and virtual DAT file management.

This module provides classes for managing SC4 building descriptions, textures,
lots, and virtual DAT file collections.
"""
import codecs
import functools
import logging
import os
import struct
import threading
import time
from collections import deque, namedtuple
from concurrent.futures import ThreadPoolExecutor

from PIL import Image

from . import FSHConverter
from .LotTextures import PREVIEW_ZOOM, clear_lot_texture_cache, lot_texture_is_overlay
from .paths import asset_path, image_db_path
from .S3DReader import S3D
from .SC4Constants import RKT0, RKT1, RKT2, RKT3, RKT4, RKT5, S3D_TYPE
from .SC4DataFunctions import LOT_CONFIG_PROPERTY_FIRST, LOT_CONFIG_PROPERTY_LAST, ToTile, first_rkt, rkt4_records
from .SC4DatTools import *
from .textutil import encode_sc4_text, parse_sc4_xml
from .translation import *
from .util import basic_cmp

logger = logging.getLogger(__name__)


ConvertibleCategory = namedtuple(
    'ConvertibleCategory', ('category', 'breadcrumb', 'target_kind')
)

_CONVERT_BUILDING_ROOT = 0x0C8FBB55
_CONVERT_GROWABLE_ROOTS = frozenset((0xAC8FBB73, 0x2CAA4E2A))
_CONVERT_PLOPPABLE_ROOT = 0xCC8FBC2D
_CONVERT_EXCLUDED_CATEGORIES = frozenset((0xD30E71DF, 0xCC8ABC2D))


def conversion_target_kind(category):
    """Return ``growable``/``ploppable`` for a Building category leaf."""
    current = category
    while current is not None:
        category_id = getattr(current, 'ID', None)
        if category_id in _CONVERT_GROWABLE_ROOTS:
            return 'growable'
        if category_id == _CONVERT_PLOPPABLE_ROOT:
            return 'ploppable'
        current = getattr(current, 'parent', None)
    return None


def _category_has_generation_rules(category):
    return bool(
        len(category.setProperties)
        + len(category.factorProperties)
        + len(category.pairedFactorProperties)
        + len(category.programProperties)
        + len(category.evalProperties)
        + len(category.code)
    )


def list_convertible_categories(building_root):
    """List usable Building-category leaves with localized breadcrumbs.

    ``building_root`` is passed explicitly so this enumeration has no virtual
    DAT or wx dependency and can be tested with ordinary category objects.
    Unknown/Unused branches and leaves without generation rules are omitted.
    """
    if building_root is None or getattr(building_root, 'ID', None) != _CONVERT_BUILDING_ROOT:
        return []

    result = []

    def visit(category, breadcrumb):
        if getattr(category, 'ID', None) in _CONVERT_EXCLUDED_CATEGORIES:
            return
        path = breadcrumb + (str(category.Name),)
        children = list(category.childs)
        if children:
            for child in children:
                visit(child, path)
            return
        target_kind = conversion_target_kind(category)
        if target_kind is not None and _category_has_generation_rules(category):
            result.append(ConvertibleCategory(category, path[1:], target_kind))

    visit(building_root, ())
    result.sort(key=lambda item: tuple(part.casefold() for part in item.breadcrumb))
    return result


class Family:

    def __init__(self, familyID, virtualDAT, tree):
        self.familyID = familyID
        self.name = '0x%08X' % familyID
        self.bNamed = False
        potentialCohorts = virtualDAT.getEntries(87304289, 0, familyID + 268435456, gMask=0)
        if potentialCohorts != []:
            for cohort in potentialCohorts:
                try:
                    if cohort.exemplar.entry == cohort:
                        pass
                except Exception:
                    cohort.read_file(None, True, True)
                    exemplar = SC4Exemplar(cohort)
                    cohort.exemplar = exemplar
                    cohort.rawContent = None
                    cohort.content = None

                name = cohort.exemplar.GetProp(32)
                if name is not None:
                    self.name = name[0] + ' [%s]' % self.name
                    self.bNamed = True
                break

        self.members = []
        self.item = None
        self.tree = tree
        return

    def addMember(self, propDesc):
        self.members.append(propDesc)
        item = self.tree.AppendItem(self.item, propDesc.exemplar.GetProp(32)[0])
        self.tree.SetPyData(item, propDesc)


class ExemplarDesc:
    """A list row for one exemplar. T21Desc has the same entry and tgi attributes, so the list needs no type test."""

    @property
    def entry(self):
        return self.exemplar.entry

    @property
    def tgi(self):
        return tuple(self.exemplar.entry.tgi)


class FloraDesc(ExemplarDesc):

    def __init__(self, entry):
        self.exemplar = entry.exemplar
        try:
            self.name = entry.exemplar.GetProp(32)[0]
        except Exception:
            self.name = 'Unnamed 0x%08X-0x%08X-0x%08X' % (entry.tgi[0], entry.tgi[1], entry.tgi[2])

        self.fileName = entry.fileName
        return


class ATCProxy():

    def __init__(self, entry, atc):
        if entry is None:
            self.fileName = invisibleATC
            self.name = unknonwMsg
        else:
            self.name = '0x%08X-0x%08X' % (entry.tgi[1], entry.tgi[2])
            self.fileName = entry.fileName
        self.sc4Model = atc
        return


class FoundationDesc(ExemplarDesc):

    def __init__(self, entry):
        self.exemplar = entry.exemplar
        try:
            self.name = entry.exemplar.GetProp(32)[0]
        except Exception:
            self.name = 'Unnamed 0x%08X-0x%08X-0x%08X' % (entry.tgi[0], entry.tgi[1], entry.tgi[2])

        self.fileName = entry.fileName
        return


def GetCategories(root, desc):
    if CheckAgainstFilter(root, desc.exemplar):
        b = False
        if len(root.childs) == 0:
            if len(root.setProperties) + len(root.factorProperties) + len(root.pairedFactorProperties) + len(
                    root.programProperties) + len(root.evalProperties) + len(root.code) > 0:
                b = True
                if desc not in root.descriptors:
                    root.descriptors.append(desc)
                return (True, [(root.Name, root.ID)])
        else:
            names = []
            for child in root.childs:
                b1, namesunder = GetCategories(child, desc)
                if b1:
                    names += namesunder
                    if desc not in root.descriptors:
                        root.descriptors.append(desc)
                b = b or b1

            return (
                b, names)
    return (
        False, [])


class BuildingDesc(ExemplarDesc):

    def __init__(self, entry):
        self.exemplar = entry.exemplar
        try:
            self.name = entry.exemplar.GetProp(32)[0]
        except Exception:
            self.name = 'Unnamed 0x%08X-0x%08X-0x%08X' % (entry.tgi[0], entry.tgi[1], entry.tgi[2])

        self.fileName = entry.fileName
        return


def Categorize(root, desc):
    if CheckAgainstFilter(root, desc.exemplar):
        b = False
        if len(root.childs) == 0:
            b = True
            root.descriptors.append(desc)
            try:
                desc.cats.append(root.ID)
            except Exception:
                desc.cats = [
                    root.ID]

        else:
            for child in root.childs:
                b1 = Categorize(child, desc)
                b = b or b1
                if b1:
                    break

        return b
    return False


def CheckAgainstFilter(cat, exemplar):
    needed = cat.filters.needed
    for f in needed:
        id = f[0]
        value = f[1]
        exemplarValue = exemplar.GetProp(id)
        if value is None and exemplarValue is None:
            return False
        if value is not None:
            if exemplarValue is None:
                return False
            if value not in exemplarValue:
                return False

    notallowed = cat.filters.notallowed
    for f in notallowed:
        id = f[0]
        value = f[1]
        exemplarValue = exemplar.GetProp(id)
        if value is None and exemplarValue is not None:
            return False
        if value is not None:
            if exemplarValue is None:
                pass
            elif value in exemplarValue:
                return False

    return True


def Clamp(prop, v):
    if prop.minVal and v < prop.minVal:
        v = prop.minVal
    if prop.maxVal and v > prop.maxVal:
        v = prop.maxVal
    return v


def ConvertAPropToReadable(prop, propFormat):
    resultat = u''
    if LOT_CONFIG_PROPERTY_FIRST <= prop.id <= LOT_CONFIG_PROPERTY_LAST:
        mapFirstVal = [
            'Building', 'Prop', 'Texture', 'Fence', 'Flora', 'Water', 'Land', 'Network']
        mapSecondVal = ['all', 'med only', 'high only']
        mapThirdVal = ['South', 'West', 'North', 'East']
        mapIdx = ['Type', 'LOD', 'Orientation', 'X Pos', 'Z Pos', 'Y Pos', 'xmin', 'ymin', 'xmax', 'ymax', 'Usage',
                  'ObjectID', 'RefID', 'RUL', 'RUL Flags', 'SC4Path']
        resultat += '%s: ' % mapIdx[0]
        resultat += mapFirstVal[prop.values[0]]
        resultat += ' - %s: ' % mapIdx[1]
        resultat += mapSecondVal[prop.values[1] // 16]
        resultat += ' - %s: ' % mapIdx[2]
        try:
            resultat += mapThirdVal[prop.values[2]]
        except Exception:
            resultat += hex2str(prop.values[2])

        for i, v in enumerate(prop.values):
            if i in range(3, 6):
                fvalue = ToTile(v)
                resultat += ' - %s: ' % mapIdx[i]
                resultat += '%d / %.3f' % (int(fvalue), (fvalue - int(fvalue)) * 16)
            if i in range(6, 10):
                fvalue = ToTile(v)
                resultat += ' - %s: ' % mapIdx[i]
                resultat += '%.3f' % (fvalue * 16)

        for i, v in enumerate(prop.values):
            if i >= 10:
                try:
                    resultat += ' - %s: ' % mapIdx[i]
                except Exception:
                    resultat += ' - unknown: '

                resultat += hex2str(v)

        return resultat
    for i, v in enumerate(prop.values):
        if resultat != u'':
            resultat += ' '
        if 'COL:%d' % i in propFormat.Options:
            resultat += codecs.encode(propFormat.Options['COL:%d' % i], 'unicode_escape').decode('ascii') + ':'
        if v in propFormat.Options:
            resultat += codecs.encode(propFormat.Options[v], 'unicode_escape').decode('ascii')
        elif prop.typeValue == 2816:
            if v == 0:
                resultat += 'False'
            else:
                resultat += 'True'
        elif prop.typeValue == 3072:
            if isinstance(v, bytes):
                resultat += v.decode('unicode_escape')
            else:
                resultat += codecs.decode(v, 'unicode_escape')
        elif prop.typeValue == 2304:
            resultat += format_float_value(v)
        elif prop.typeValue == 2048 and propFormat.ShowAsHex:
            resultat += hex2str(v, 64)
        elif prop.typeValue == 1792 and propFormat.ShowAsHex:
            resultat += hex2str(v)
        elif propFormat.ShowAsHex:
            resultat += '0x%08X' % v
        else:
            resultat += '%d' % v

    return resultat


def _normalize_bool_text_value(value):
    token = str(value).strip()
    lower = token.lower()
    if lower in ("true", "false"):
        return lower.title()
    try:
        return "True" if int(token, 0) != 0 else "False"
    except ValueError:
        return token


def CreateAPropFromString(prop, value):
    if isinstance(value, bytes):
        value = value.decode('utf-8', errors='replace')
    else:
        value = str(value)
    count = prop.Count
    if prop.Type != 'String':
        parts = [p for p in value.split(',') if p.strip() != '']
        value = ','.join(parts)
        if count == 1 and len(parts) <= 1:
            count = 0
        else:
            count = len(parts)
    elif count == 1:
        count = 0
    if prop.Type == 'Bool':
        value = ','.join(_normalize_bool_text_value(v) for v in parts)
    if prop.Type == 'String':
        count = 1
        buffer = '0x%08x:{"%s"}=%s:%d:("%s")' % (prop.ID, prop.Name, prop.Type, count, value)
    else:
        buffer = '0x%08x:{"%s"}=%s:%d:(%s)' % (prop.ID, prop.Name, prop.Type, count, value)
    return buffer


def make_ltext_entry(t, g, i, utxt, file_name):
    """A standalone LTEXT SC4Entry for (t, g, i), ready for ``addEntries``.

    Same wire format ``SC4PIMApp.CreateLTEXTEntry``/``DuplicateLTEXTEntry``
    build inline, factored out so callers that aren't a bound property-page
    method (e.g. dialogs generating a brand-new resource) can produce one too.
    """
    newVal = encode_sc4_text(utxt)
    buffer = struct.pack('III', t, g, i)
    buffer += struct.pack('II', 0, 4 + len(newVal))
    entry = SC4Entry(buffer, 0, file_name)
    content = struct.pack('H', len(utxt))
    content += struct.pack('H', 4096)
    content += newVal
    entry.content = content
    entry.Maj()
    return entry


def _env_true(name):
    return os.environ.get(name, '').strip().lower() in ('1', 'true', 'yes', 'on')


def EnsureStandardModelImage(virtual_dat, tgi):
    """Return the ilStandardModels index for a model's thumbnail.

    The thumbnail JPG is decoded and added to the image list on first use
    (lazy loading), so the LE picker only pays for the models it actually
    shows. The result -- including index 0 (the NoPreview placeholder) when
    the thumbnail is missing or unreadable -- is cached in s3dEntries, so each
    model is decoded at most once per session.
    """
    idx = virtual_dat.s3dEntries.get(tgi)
    if idx is not None:
        return idx
    idx = 0
    file_name = str(image_db_path('%s-%s.jpg' % (hex2str(tgi[1]), hex2str(tgi[2]))))
    if os.path.exists(file_name):
        image = wx.Bitmap(file_name, wx.BITMAP_TYPE_JPEG)
        if image.IsOk():
            added = virtual_dat.ilStandardModels.Add(image)
            if added != -1:
                idx = added
    virtual_dat.s3dEntries[tgi] = idx
    return idx


class ImageListLoaderProps(object):

    def __init__(self, virtualDAT):
        self.virtualDAT = virtualDAT
        self.keepGoing = self.running = False

    def Start(self):
        self.keepGoing = self.running = True
        if _env_true('SC4PIM_SKIP_PROP_IMAGES'):
            self.running = False
            return
        wx.CallAfter(self.Run)

    def Stop(self):
        self.keepGoing = False

    def IsRunning(self):
        return self.running

    def Reset(self):
        self.Stop()
        while self.IsRunning():
            time.sleep(0.01)

        self.Start()

    def LoadJPGToBitmap(self, fileName):
        pil = Image.open(fileName)
        image = wx.Image(pil.size[0], pil.size[1])
        image.SetData(pil.convert('RGB').tobytes())
        return image.ConvertToBitmap()

    def _AddStandardModelImage(self, file_name, tgi=None):
        if not os.path.exists(file_name):
            return
        image = wx.Bitmap(file_name, wx.BITMAP_TYPE_JPEG)
        if not image.IsOk():
            return
        idx = self.virtualDAT.ilStandardModels.Add(image)
        if idx == -1:
            logger.error('PropLoader: error adding JPG file for %s (%dx%d), %d already loaded',
                         file_name, image.GetWidth(), image.GetHeight(),
                         self.virtualDAT.ilStandardModels.GetImageCount())
        elif tgi is not None:
            self.virtualDAT.s3dEntries[tgi] = idx

    def Run(self, dlg=None):
        if _env_true('SC4PIM_SKIP_PROP_IMAGES'):
            self.running = False
            return
        # Model thumbnails used to be decoded up front -- thousands of JPG
        # decodes + wx.ImageList.Add calls that froze the UI for seconds right
        # after load. They are now loaded lazily by EnsureStandardModelImage()
        # the first time each model is shown in an LE picker. Here we only
        # build the pre-sized image list (so later Add() calls stay O(1) --
        # an unsized wx.ImageList regrows its master bitmap on every Add) and
        # register the NoPreview placeholder at index 0.
        self.virtualDAT.ilStandardModels = wx.ImageList(
            64, 64, True, len(self.virtualDAT.standardModels) + 2)
        self.virtualDAT.s3dEntries = {}
        self._AddStandardModelImage(str(asset_path('other', 'NoPreview.jpg')), None)
        self.running = False


class ImageListLoaderTexture(object):

    # The GUI thread adds decoded textures in slices of at most this many seconds, so it can paint in between.
    DRAIN_SLICE_SECONDS = 0.01

    def __init__(self, virtualDAT):
        self.virtualDAT = virtualDAT
        self.keepGoing = self.running = False
        self._pending = deque()
        self._decoded_all = False
        # GUI-thread callbacks: on_progress(added, total) after each slice, on_done() once at the end.
        self.on_progress = self.on_done = None
        self.added = self.total = 0
        self.done = False

    def Start(self):
        self.keepGoing = self.running = True
        self._pending = deque()
        self._decoded_all = False
        self.added = 0
        self.total = len(self.virtualDAT.allTextures)
        self.done = False
        self.virtualDAT.textureLayerCounts.clear()
        clear_lot_texture_cache(self.virtualDAT)
        if _env_true('SC4PIM_SKIP_TEXTURE_IMAGES'):
            self.running = False
            self.done = True
            return
        # wx objects must be created on the GUI thread, so pre-size the image
        # lists here; the FSH decoding then runs on a background worker pool.
        allTex = self.virtualDAT.allTextures
        self.virtualDAT.ilBase = wx.ImageList(64, 64, True, len(allTex) + 2)
        self.virtualDAT.ilOver = wx.ImageList(64, 64, True, len(allTex) + 2)
        threading.Thread(target=self.Run, name='sc4-texture-loader',
                         daemon=True).start()

    def Stop(self):
        self.keepGoing = False

    def IsRunning(self):
        return self.running

    @staticmethod
    def _CmpTGI(tgi1, tgi2):
        if tgi1[0] == tgi2[0]:
            if tgi1[1] == tgi2[1]:
                return basic_cmp(tgi1[2], tgi2[2])
            else:
                return basic_cmp(tgi1[1], tgi2[1])
        else:
            return basic_cmp(tgi1[0], tgi2[0])

    def _AddTextureImage(self, rgb_bytes, size, trueAlpha, texEntry, nbrLayers):
        self.virtualDAT.textureLayerCounts[texEntry] = max(1, int(nbrLayers))
        expected = size[0] * size[1] * 3
        if len(rgb_bytes) != expected:
            logger.error('TextureLoader: invalid RGB buffer size for %s (%d != %d)',
                         texEntry.fileName, len(rgb_bytes), expected)
            return
        image = wx.Image(size[0], size[1])
        image.SetData(rgb_bytes)
        if trueAlpha:
            idx = self.virtualDAT.ilOver.Add(image.ConvertToBitmap())
            if idx == -1:
                logger.error('OverlayLoader: error adding fsh %s-%s-%s from %s',
                             hex2str(texEntry.tgi[0]), hex2str(texEntry.tgi[1]),
                             hex2str(texEntry.tgi[2]), texEntry.fileName)
            self.virtualDAT.overTexEntriesDict[texEntry] = idx
            self.virtualDAT.overTexEntries.append(texEntry)
        else:
            idx = self.virtualDAT.ilBase.Add(image.ConvertToBitmap())
            if idx == -1:
                logger.error('BaseLoader: error adding fsh %s-%s-%s from %s',
                             hex2str(texEntry.tgi[0]), hex2str(texEntry.tgi[1]),
                             hex2str(texEntry.tgi[2]), texEntry.fileName)
            self.virtualDAT.baseTexEntriesDict[texEntry] = idx
            self.virtualDAT.baseTexEntries.append(texEntry)

    def _Drain(self):
        """Add queued textures on the GUI thread, a short slice at a time."""
        pending = self._pending
        # Read before pending: the worker sets it after its last append.
        decoded_all = self._decoded_all
        if not self.keepGoing:
            pending.clear()
            decoded_all = True
        deadline = time.perf_counter() + self.DRAIN_SLICE_SECONDS
        while pending and time.perf_counter() < deadline:
            item = pending.popleft()
            try:
                self._AddTextureImage(*item)
            except Exception:
                texEntry = item[3]
                logger.warning('Lot Editor texture %s-%s-%s from %s is not in the texture lists. '
                               'Check or replace that file.',
                               hex2str(texEntry.tgi[0]), hex2str(texEntry.tgi[1]), hex2str(texEntry.tgi[2]),
                               texEntry.fileName, exc_info=True)
            self.added += 1
        if pending or not decoded_all:
            if self.on_progress is not None:
                self.on_progress(self.added, self.total)
            wx.CallLater(15, self._Drain)
            return
        if self.keepGoing:
            self._FinalizeTextureLists()
        self.done = True
        if self.on_done is not None:
            self.on_done()

    def _FinalizeTextureLists(self):
        self.virtualDAT.baseTexEntries.sort(key=functools.cmp_to_key(lambda n1, n2: self._CmpTGI(n1.tgi, n2.tgi)))
        self.virtualDAT.overTexEntries.sort(key=functools.cmp_to_key(lambda n1, n2: self._CmpTGI(n1.tgi, n2.tgi)))

    def Run(self):
        if _env_true('SC4PIM_SKIP_TEXTURE_IMAGES'):
            self.running = False
            return
        allTex = list(self.virtualDAT.allTextures)
        workers = max(2, min(8, (os.cpu_count() or 4)))
        if FSHConverter.FSH_BACKEND == 'python':
            # Pure-Python decoding holds the GIL. More threads add no speed, and they starve the GUI thread.
            workers = 1
        logger.debug('Decoding %d textures with %d worker threads',
                     len(allTex), workers)
        try:
            # Decode FSH textures in parallel; only the wx.ImageList.Add
            # (in _AddTextureImage) is marshalled back to the GUI thread.
            # Each entry stores its own returned index and the lists are
            # sorted afterwards, so out-of-order completion is harmless.
            with ThreadPoolExecutor(max_workers=workers,
                                    thread_name_prefix='sc4-tex') as pool:
                wx.CallAfter(self._Drain)
                for result in pool.map(self._decode_texture, allTex):
                    if not self.keepGoing:
                        break
                    if result is not None:
                        rgb_bytes, trueAlpha, texEntry, nbrLayers = result
                        self._pending.append((rgb_bytes, (64, 64), trueAlpha, texEntry, nbrLayers))
        except Exception:
            logger.exception('Texture loader thread failed')
        self._decoded_all = True
        self.running = False

    def _decode_texture(self, texEntry):
        """Decode one FSH texture to a 64x64 RGB byte buffer.

        Runs on a worker thread and performs no wx calls. Returns
        ``(rgb_bytes, trueAlpha, texEntry, nbrLayers)`` or ``None`` on failure.
        """
        if not self.keepGoing:
            return None
        try:
            texEntry.read_file(None, True, True)
            nbrLayers, trueAlpha, img, alpha, size = FSHConverter.decodeFSH(
                texEntry.content
            )
        except Exception as exc:
            logger.warning('TextureLoader: failed to decode FSH from %s: %s',
                           texEntry.fileName, exc)
            texEntry.content = None
            texEntry.rawContent = None
            return None
        texEntry.content = None
        texEntry.rawContent = None
        # Base vs overlay is a property of the whole texture (all zoom
        # levels), not of this one preview image.
        try:
            trueAlpha = lot_texture_is_overlay(
                self.virtualDAT, texEntry.tgi[2] - PREVIEW_ZOOM
            )
        except Exception as exc:
            logger.warning('TextureLoader: failed to classify %s: %s',
                           texEntry.fileName, exc)
        try:
            pilz = Image.frombytes('RGB', size, img)
        except Exception as exc:
            logger.warning('TextureLoader: failed to load RGB for %s: %s',
                           texEntry.fileName, exc)
            return None
        if trueAlpha:
            try:
                blank = Image.new('RGB', size, 16777215)
                alpha = Image.frombytes('L', size, alpha)
                pilz = Image.composite(pilz, blank, alpha)
            except Exception as exc:
                logger.warning('TextureLoader: failed alpha composite for %s: %s',
                               texEntry.fileName, exc)
                return None
        pilz = pilz.resize((64, 64), Image.BICUBIC)
        return pilz.convert('RGB').tobytes(), trueAlpha, texEntry, nbrLayers
        return


def IsAChild(cat, id):
    if cat is None:
        return False
    if cat.ID == id:
        return True
    return IsAChild(cat.parent, id)


def IsFromCategoryDesc(cat, desc):
    return desc in cat.descriptors


def IsFromCategory(cat, exemplar):
    if cat is None:
        return True
    return CheckAgainstFilter(cat, exemplar) and IsFromCategory(cat.parent, exemplar)


class LotDesc(ExemplarDesc):

    def __init__(self, entry):
        self.exemplar = entry.exemplar
        try:
            self.name = entry.exemplar.GetProp(32)[0]
        except Exception:
            self.name = 'Unnamed 0x%08X-0x%08X-0x%08X' % (entry.tgi[0], entry.tgi[1], entry.tgi[2])

        self.fileName = entry.fileName
        return


def PrintCat(cat, spaces=0):
    logger.debug('%s%s', ' ' * spaces, cat.Name)
    for child in cat.childs:
        PrintCat(child, spaces + 1)


class PropDesc(ExemplarDesc):

    def __init__(self, entry):
        self.exemplar = entry.exemplar
        try:
            self.name = entry.exemplar.GetProp(32)[0]
        except Exception:
            self.name = 'Unnamed 0x%08X-0x%08X-0x%08X' % (entry.tgi[0], entry.tgi[1], entry.tgi[2])

        self.fileName = entry.fileName
        return


FULL_GEOMETRY_PROP = 0xE83A081D
ZOOM_MASK_PROP = 0x0ABFC024
ATC_TYPE = 698733036
# our per-zoom mesh order -> the game's RKT1 view slot (IID + slot * 0x10)
_VIEW_SLOTS = (0, 3, 2, 1)
# The resource viewer looks for at most this many RKT5 states.
RKT5_MAX_STATES = 16
def model_viewer(exemplar, virtualDAT, mainFrame=None, tgi=None):
    """ResourceViewer for an exemplar's model, with its zoom mask and full-geometry flag, or None."""
    rkt = first_rkt(exemplar)
    if rkt is None:
        return None
    viewer = ResourceViewer(rkt[0], rkt[1], virtualDAT, mainFrame, tgi)
    viewer.full_geometry = exemplar.GetProp(FULL_GEOMETRY_PROP) is not None
    mask = exemplar.GetProp(ZOOM_MASK_PROP)
    if mask:
        viewer.zoom_mask = int(mask[0])
    return viewer


def _rkt_model(prop, data, virtualDAT):
    """Cached model for one RKT0/1/2/3 value (T, G, I...), or None when no mesh exists."""
    data = tuple(data)
    if len(data) < 3:
        return None
    if prop == RKT0:
        if data[0] == ATC_TYPE:
            return virtualDAT.atcsDict.get(data)
        cache, key = virtualDAT.otherModelsDict, data
    elif prop == RKT1:
        cache, key = virtualDAT.standardModelsDict, data[:3]
    elif prop == RKT2:
        cache, key = virtualDAT.standardModelsDict, (RKT2,) + data
    elif prop == RKT3:
        cache, key = virtualDAT.otherModelsDict, data[:3]
    else:
        return None
    if key in cache:
        return cache[key]
    if prop == RKT0:
        what = SC4ModelMesh(data[1], data[2], virtualDAT)
    elif prop == RKT1:
        what = SC4Model(data[1], data[2], virtualDAT)
    elif prop == RKT2:
        ids = data[2:] + (0,) * 20
        what = SC4Model(data[1], data[2], virtualDAT, [[ids[z * 4 + slot] for slot in _VIEW_SLOTS] for z in range(5)])
    else:
        what = SC4Model1MeshPerZoom(data[0], data[1], data[2:7], virtualDAT)
    if not what.is_valid:
        return None
    models = virtualDAT.otherModels if prop in (RKT0, RKT3) else virtualDAT.standardModels
    models.append(StandardModel(what.mainMesh.entry, what))
    cache[key] = what
    return what


class ResourceKey():

    def __init__(self, TID, GID, IID, virtualDAT):
        self.name = '0x%08X-0x%08X-0x%08X' % (TID, GID, IID)
        self.GID = GID
        self.IID = IID
        self.virtualDAT = virtualDAT


class ResourceViewer():

    def __init__(self, rkType, rktData, virtualDAT, mainFrame, tgi=None, name=None):
        rktData = tuple(rktData)
        self.Name = name
        self.tgi = tgi
        self.mainFrame = mainFrame
        self.rkType = rkType
        self.rktData = rktData
        self.viewingData = []
        # For RKT4 only: viewingData holds the model of each record, and stateModels maps each occupant state
        # to its (model, raw XYZ offset) pairs. A state can have several models, for example the pole and the
        # light cone of a Maxis lamppost at night. None for the other RK types.
        self.stateModels = None
        # BuildingModelRotation (0xE83A081D): the model turns in the world instead of facing the camera
        self.full_geometry = False
        # AppearanceZoomsFlag (0x0ABFC024): bit n set = shown at zoom n + 1
        self.zoom_mask = 0x1F
        if rkType == RKT4:
            # Records are (state, x, y, z, inner RKT, values...). The value count depends on the
            # inner RKT, and the game draws the records whose state equals the occupant's state.
            groups = {}
            flat = []
            for state, offset, inner, data in rkt4_records(rktData):
                model = _rkt_model(inner, data, virtualDAT)
                if model is not None:
                    flat.append(model)
                    # offsets are (X, Y, Z) with Y vertical, as the renderer's translate expects
                    groups.setdefault(state, []).append((model, offset))
            self.viewingData = flat
            self.stateModels = groups
        elif rkType == RKT5 and len(rktData) >= 3:
            # RKT1 whose IID moves 0x10000 per occupant state
            for state in range(RKT5_MAX_STATES):
                model = _rkt_model(RKT1, rktData[:2] + ((rktData[2] + state * 0x10000) & 0xFFFFFFFF,), virtualDAT)
                if model is None:
                    break
                self.viewingData.append(model)
        else:
            model = _rkt_model(rkType, rktData, virtualDAT)
            if model is not None:
                self.viewingData.append(model)
        return None

    @property
    def stateCount(self):
        # Highest model state + 1. A state below it can have no models.
        if self.stateModels is not None:
            return max(self.stateModels) + 1 if self.stateModels else 0
        return len(self.viewingData)

    def PreLoad(self, virtualDAT, s3DTexturesHolder):
        # Preload every model, not just state 0: alternate states (night change
        # or a time/date timer) and extra per-state models (e.g. a lamppost's
        # night light cone) must each be GL-initialised or they render invisible.
        for what in self.viewingData:
            what.PreLoad(virtualDAT, s3DTexturesHolder)
        return None

    def draw(self, viewer, fileNameStatic, zoom, rot, state):
        if state is None:
            state = 0
        try:
            what = self.viewingData[state]
        except IndexError:
            if viewer.s3d_mesh is not None:
                viewer.s3d_mesh.free_3d(viewer.s3d_textures_holder)
                viewer.s3d_mesh = None
            viewer.refresh(False)
            return
        except Exception:
            logger.exception('Model render failed (state=%r)', state)
            raise

        viewer = what.__class__.viewer
        self.mainFrame.viewer = viewer
        viewer.init_gl()
        viewer.refresh(False)
        if what.__class__ == SC4Model:
            what.draw(viewer, fileNameStatic, zoom, rot)
            if what.mainMesh.entry is None:
                fileNameStatic.SetLabel(invisibleModel)
            else:
                fileNameStatic.SetLabel(what.mainMesh.entry.fileName)
            fileNameStatic.Refresh(False)
        else:
            what.draw(viewer, fileNameStatic, zoom, rot)
        return


class SC4Model1MeshPerZoom():

    def __init__(self, TID, GID, IIDs, virtualDAT):
        self.name = '0x%08X-0x%08X' % (GID, IIDs[0])
        self.GID = GID
        self.IID = IIDs[0]
        self.virtualDAT = virtualDAT
        IIDs = tuple(IIDs[:5]) + (0,) * (5 - len(IIDs[:5]))
        self.s3dMeshes = [S3D(virtualDAT.getEntry(S3D_TYPE, GID, x) if x else None) for x in IIDs]
        self.mainMesh = next((m for m in self.s3dMeshes if m.entry is not None), self.s3dMeshes[0])
        self.is_valid = self.bValid = self.mainMesh.entry is not None
        self.descName = self.name

    def PreLoad(self, virtualDAT, s3DTexturesHolder):
        for mesh in self.s3dMeshes:
            mesh.LEInit(virtualDAT, s3DTexturesHolder)

    def draw(self, viewer, fileNameStatic, nZoom=-1, nRot=0, state=0):
        viewer.angle_mul = 1
        if nZoom == -1:
            viewer.use_best_fit = True
            self.s3dMeshes[4].initialize(self.virtualDAT, viewer)
        else:
            viewer.use_best_fit = False
            viewer.zoom = nZoom
            self.s3dMeshes[nZoom].initialize(self.virtualDAT, viewer)


class SC4ModelMesh():

    def __init__(self, GID, IID, virtualDAT):
        self.name = '0x%08X-0x%08X' % (GID, IID)
        # Always define descName; an xml SC4PLUGINDESC entry overrides it below
        # when present. Without this default, models lacking that xml raise
        # AttributeError in StandardModel.__init__.
        self.descName = self.name
        self.GID = GID
        self.IID = IID
        self.virtualDAT = virtualDAT
        self.mainMesh = S3D(virtualDAT.getEntry(S3D_TYPE, GID, IID + 0))
        self.is_valid = True
        self.descName = self.name
        if self.mainMesh.entry is None:
            self.is_valid = False
        xmlEntry = virtualDAT.getEntry(2289530369, GID, IID)
        if xmlEntry:
            xmlEntry.read_file(None, True, True)
            try:
                xmlDoc = parse_sc4_xml(xmlEntry.content)
                for node in xmlDoc.childNodes:
                    if node.nodeType == node.ELEMENT_NODE and node.tagName == 'SC4PLUGINDESC':
                        self.name = self.name + ' [' + node.getAttribute('Name') + ']'
                        self.descName = node.getAttribute('Name')

                del xmlDoc
                xmlEntry.content = None
                xmlEntry.rawContent = None
                del xmlEntry
            except Exception:
                logger.exception('Error reading XML for model 0x%08X-0x%08X in %s',
                                 GID, IID, xmlEntry.fileName)
                xmlEntry.content = None
                xmlEntry.rawContent = None
                self.descName = self.name
                del xmlEntry

        else:
            self.name = self.name + xmlNotFound
            self.descName = self.name
        return

    def PreLoad(self, virtualDAT, s3DTexturesHolder):
        self.mainMesh.LEInit(virtualDAT, s3DTexturesHolder)

    def draw(self, viewer, fileNameStatic, nZoom=-1, nRot=0, state=0):
        preAngle = [0, 90, 180, 270]
        viewer.pre_angle = preAngle[nRot]
        viewer.angle_mul = 1
        if nZoom == -1:
            viewer.use_best_fit = True
            self.mainMesh.initialize(self.virtualDAT, viewer)
        else:
            viewer.use_best_fit = False
            viewer.zoom = nZoom
            self.mainMesh.initialize(self.virtualDAT, viewer)


class SC4Model():

    def __init__(self, GID, IID, virtualDAT, iids=None, complete_only=False):
        """iids: 5 zooms x 4 views of instance ids (RKT2); default is the RKT1 layout from IID.
        With complete_only, an incomplete model reads no XML and makes no meshes. Only use its complete flag."""
        self.name = '0x%08X-0x%08X' % (GID, IID)
        # Always define descName; an xml SC4PLUGINDESC entry overrides it below
        # when present. Without this default, models lacking that xml raise
        # AttributeError in StandardModel.__init__.
        self.descName = self.name
        self.GID = GID
        self.IID = IID
        self.virtualDAT = virtualDAT
        if iids is None:
            iids = [[(IID + zoom * 0x100 + slot * 0x10) & 0xFFFFFFFF for slot in _VIEW_SLOTS] for zoom in range(5)]
        entries = [[virtualDAT.getEntry(S3D_TYPE, GID, i) if i else None for i in row] for row in iids]
        # complete: every zoom and view exists, which is how the model catalog tells RKT1 from single meshes
        self.complete = all(e is not None for row in entries for e in row)
        self.is_valid = any(e is not None for row in entries for e in row)
        if not self.is_valid or (complete_only and not self.complete):
            return
        xmlEntry = virtualDAT.getEntry(2289530369, GID, IID)
        if xmlEntry:
            xmlEntry.read_file(None, True, True)
            try:
                xmlDoc = parse_sc4_xml(xmlEntry.content)
                for node in xmlDoc.childNodes:
                    if node.nodeType == node.ELEMENT_NODE and node.tagName == 'SC4PLUGINDESC':
                        self.name = self.name + ' [' + node.getAttribute('Name') + ']'
                        self.descName = node.getAttribute('Name')

                del xmlDoc
                xmlEntry.content = None
                xmlEntry.rawContent = None
                del xmlEntry
            except Exception:
                logger.exception('Error reading XML for model 0x%08X-0x%08X in %s',
                                 GID, IID, xmlEntry.fileName)
                xmlEntry.content = None
                xmlEntry.rawContent = None
                self.descName = self.name
                del xmlEntry

        else:
            self.name = self.name + xmlNotFound
            self.descName = self.name
        self.s3dMeshes = [[S3D(entry) for entry in row] for row in entries]
        self.mainMesh = next(m for row in self.s3dMeshes for m in row if m.entry is not None)

    def draw(self, viewer, fileNameStatic, nZoom=-1, nRot=0, state=0):
        viewer.pre_angle = 0
        viewer.angle_mul = 1
        if nZoom == -1:
            viewer.use_best_fit = True
            self.s3dMeshes[4][nRot].initialize(self.virtualDAT, viewer)
        else:
            viewer.use_best_fit = False
            viewer.zoom = nZoom
            self.s3dMeshes[nZoom][nRot].initialize(self.virtualDAT, viewer)

    def PreLoad(self, virtualDAT, s3DTexturesHolder):
        for zoom in range(5):
            for rotation in range(4):
                self.s3dMeshes[zoom][rotation].LEInit(virtualDAT, s3DTexturesHolder)


class StandardModel():

    def __init__(self, entry, sc4Model):
        self.name = sc4Model.descName
        if entry is None:
            self.fileName = invisibleModel
        else:
            self.fileName = entry.fileName
        self.sc4Model = sc4Model
        self.entry = entry
        return
