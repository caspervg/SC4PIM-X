"""wx side of SC4Resources: image lists, thumbnails and the texture loader. Data code must not import this."""
import logging
import os
import threading
import time
from collections import deque
from concurrent.futures import ThreadPoolExecutor

import wx
from PIL import Image

from . import FSHConverter
from .LotTextures import PREVIEW_ZOOM, clear_lot_texture_cache, lot_texture_is_overlay
from .paths import asset_path, image_db_path
from .SC4DatTools import *
from .SC4Resources import *
from .SC4VirtualDat import VirtualDat
from .translation import *

logger = logging.getLogger(__name__)


def _icon_list():
    images = wx.ImageList(44 * 4, 44, True)
    images.Add(wx.Image(44 * 4, 44).ConvertToBitmap())
    return images


VirtualDat.ui_resources.update(
    ilOver=lambda: wx.ImageList(64, 64, True), ilBase=lambda: wx.ImageList(64, 64, True),
    ilStandardModels=lambda: wx.ImageList(64, 64, True), ilIcon=_icon_list)


def _env_true(name):
    return os.environ.get(name, '').strip().lower() in ('1', 'true', 'yes', 'on')


def _thread_count():
    return max(2, min(8, os.cpu_count() or 4))


def EnsureStandardModelImage(virtual_dat, tgi):
    """ilStandardModels index of a model's thumbnail, loaded on first use; 0 is the placeholder."""
    index = virtual_dat.s3dEntries.get(tgi)
    if index is not None:
        return index
    index = 0
    file_name = str(image_db_path('%s-%s.jpg' % (hex2str(tgi[1]), hex2str(tgi[2]))))
    if os.path.exists(file_name):
        image = wx.Bitmap(file_name, wx.BITMAP_TYPE_JPEG)
        if image.IsOk():
            added = virtual_dat.ilStandardModels.Add(image)
            if added != -1:
                index = added
    virtual_dat.s3dEntries[tgi] = index
    return index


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
        picture = Image.open(fileName)
        image = wx.Image(*picture.size)
        image.SetData(picture.convert('RGB').tobytes())
        return image.ConvertToBitmap()

    def _AddStandardModelImage(self, file_name, tgi=None):
        if not os.path.exists(file_name):
            return
        image = wx.Bitmap(file_name, wx.BITMAP_TYPE_JPEG)
        if not image.IsOk():
            return
        images = self.virtualDAT.ilStandardModels
        index = images.Add(image)
        if index == -1:
            logger.error('PropLoader: error adding JPG file for %s (%dx%d), %d already loaded',
                         file_name, image.GetWidth(), image.GetHeight(), images.GetImageCount())
        elif tgi is not None:
            self.virtualDAT.s3dEntries[tgi] = index

    def Run(self, dlg=None):
        if not _env_true('SC4PIM_SKIP_PROP_IMAGES'):
            # Thumbnails load lazily (EnsureStandardModelImage). Presized: an unsized list regrows on every Add.
            self.virtualDAT.ilStandardModels = wx.ImageList(64, 64, True, len(self.virtualDAT.standardModels) + 2)
            self.virtualDAT.s3dEntries = {}
            self._AddStandardModelImage(str(asset_path('other', 'NoPreview.jpg')), None)
        self.running = False


class ImageListLoaderTexture(object):

    DRAIN_SLICE_SECONDS = 0.01  # the GUI thread adds textures in slices this long, to paint in between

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
        # wx objects are made on the GUI thread; the decoding runs on workers.
        self.virtualDAT.ilBase = wx.ImageList(64, 64, True, self.total + 2)
        self.virtualDAT.ilOver = wx.ImageList(64, 64, True, self.total + 2)
        threading.Thread(target=self.Run, name='sc4-texture-loader', daemon=True).start()

    def Stop(self):
        self.keepGoing = False

    def IsRunning(self):
        return self.running

    def _AddTextureImage(self, rgb_bytes, size, trueAlpha, texEntry, nbrLayers):
        data = self.virtualDAT
        data.textureLayerCounts[texEntry] = max(1, int(nbrLayers))
        expected = size[0] * size[1] * 3
        if len(rgb_bytes) != expected:
            logger.error('TextureLoader: invalid RGB buffer size for %s (%d != %d)',
                         texEntry.fileName, len(rgb_bytes), expected)
            return
        image = wx.Image(*size)
        image.SetData(rgb_bytes)
        kind, images, indexes, entries = (
            ('OverlayLoader', data.ilOver, data.overTexEntriesDict, data.overTexEntries) if trueAlpha
            else ('BaseLoader', data.ilBase, data.baseTexEntriesDict, data.baseTexEntries))
        index = images.Add(image.ConvertToBitmap())
        if index == -1:
            logger.error('%s: error adding fsh %s-%s-%s from %s', kind, *map(hex2str, texEntry.tgi),
                         texEntry.fileName)
        indexes[texEntry] = index
        entries.append(texEntry)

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
                entry = item[3]
                logger.warning('Lot Editor texture %s-%s-%s from %s is not in the texture lists. '
                               'Check or replace that file.', *map(hex2str, entry.tgi), entry.fileName, exc_info=True)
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
        for entries in (self.virtualDAT.baseTexEntries, self.virtualDAT.overTexEntries):
            entries.sort(key=lambda entry: tuple(entry.tgi))

    def Run(self):
        if _env_true('SC4PIM_SKIP_TEXTURE_IMAGES'):
            self.running = False
            return
        textures = list(self.virtualDAT.allTextures)
        # Python decoding holds the GIL: more threads add no speed and starve the GUI thread.
        workers = 1 if FSHConverter.FSH_BACKEND == 'python' else _thread_count()
        logger.debug('Decoding %d textures with %d worker threads', len(textures), workers)
        try:
            with ThreadPoolExecutor(max_workers=workers, thread_name_prefix='sc4-tex') as pool:
                wx.CallAfter(self._Drain)
                for result in pool.map(self._decode_texture, textures):
                    if not self.keepGoing:
                        break
                    if result is not None:
                        rgb_bytes, trueAlpha, entry, layers = result
                        self._pending.append((rgb_bytes, (64, 64), trueAlpha, entry, layers))
        except Exception:
            logger.exception('Texture loader thread failed')
        self._decoded_all = True
        self.running = False

    def _decode_texture(self, texEntry):
        """Worker thread: (64x64 RGB bytes, is overlay, entry, layer count), or None."""
        if not self.keepGoing:
            return None
        try:
            texEntry.read_file(None, True, True)
            layers, trueAlpha, img, alpha, size = FSHConverter.decodeFSH(texEntry.content)
        except Exception as exc:
            logger.warning('TextureLoader: failed to decode FSH from %s: %s', texEntry.fileName, exc)
            return None
        finally:
            texEntry.content = texEntry.rawContent = None
        try:
            # Overlay or base is a property of all zoom levels, not of this preview.
            trueAlpha = lot_texture_is_overlay(self.virtualDAT, texEntry.tgi[2] - PREVIEW_ZOOM)
        except Exception as exc:
            logger.warning('TextureLoader: failed to classify %s: %s', texEntry.fileName, exc)
        stage = 'to load RGB'
        try:
            picture = Image.frombytes('RGB', size, img)
            if trueAlpha:
                stage = 'alpha composite'
                picture = Image.composite(picture, Image.new('RGB', size, 16777215), Image.frombytes('L', size, alpha))
        except Exception as exc:
            logger.warning('TextureLoader: failed %s for %s: %s', stage, texEntry.fileName, exc)
            return None
        return picture.resize((64, 64), Image.BICUBIC).convert('RGB').tobytes(), trueAlpha, texEntry, layers
