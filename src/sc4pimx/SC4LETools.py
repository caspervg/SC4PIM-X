"""Lot editor tool panels: the asset catalog (grid, list, filters) and the classic tools window."""
import datetime
import io
import logging
import os
import random
import time
from functools import cached_property

import wx
import wx.lib.agw.balloontip as BT
from PIL import Image, ImageDraw

from . import FSHConverter, treeDnD
from .ATCReader import ATC, ATC_PREVIEW_FRAME_MS
from .config import load_lot_editor
from .paths import asset_path, ensure_user_data_dir, image_db_path, user_data_path
from .SC4Data import *
from .SC4Constants import EXEMPLAR_TYPE, RKT0, RKT1, RKT3, RKT4, RKT5, S3D_TYPE
from .SC4OpenGL import *
from .SC4VirtualDat import VirtualDat
from .TablerIcons import icon_bundle, icon_button, icon_toggle_button, set_button_icon
from .translation import *
from .UITheme import asset_card_colours, is_dark, select
from .util import basic_cmp

try:
    import win32gui
except ImportError:
    win32gui = None

logger = logging.getLogger(__name__)

_UNSET = object()
MULTI_FSH_LABEL = "Multi"
TEXTURE_STRIP_TILE_SIZE = 96
TEXTURE_WEALTH_LABELS = {0x0000: "0", 0x1000: "$", 0x2000: "$$", 0x3000: "$$$"}
BEHAVIOR_DOT_COLOURS = {
    "day_night": (0x63, 0x66, 0xF1),
    "timed": (0xF5, 0x9E, 0x0B),
    "seasonal": (0x10, 0xB9, 0x81),
    "chance": (0xF4, 0x3F, 0x5E),
}
_THUMBNAIL_TIMESLICE_SECONDS = 0.010  # bitmaps are made on the GUI thread, in slices this long

_ATC_TID = 0x29A5D1EC
_TEXTURE_KEY = (0x7AB50E44, 0x0986135E)  # (type, group) of lot textures
PROP_CATEGORY_ID = 0x0C8FBD24
EFFECT_CATEGORY_ID = 0x0C8FBC00
FLORA_CATEGORY_ID = 0x6D155E57
_FAMILY_ROOT_IDS = (0xF3BA8221, 0xF3BA8521)
VISUAL_EFFECT_NAME_PROP = 0xC98204B8
_TEXTURE_KINDS = ('base texture', 'overlay texture')


def _fmt_hour(value):
    value = float(value)
    return '%02d:%02d' % (int(value) % 24, int(round((value - int(value)) * 60)) % 60)


def _fmt_date(month, day):
    month = int(month)
    if not 1 <= month <= 12:
        return '%02d-%02d' % (month, int(day))
    names = (LEXMonthJan, LEXMonthFeb, LEXMonthMar, LEXMonthApr, LEXMonthMay, LEXMonthJun,
             LEXMonthJul, LEXMonthAug, LEXMonthSep, LEXMonthOct, LEXMonthNov, LEXMonthDec)
    return '%s %d' % (names[month - 1], int(day))


def CmpTGI(tgi1, tgi2):
    return basic_cmp(tgi1[0], tgi2[0]) or basic_cmp(tgi1[1], tgi2[1]) or basic_cmp(tgi1[2], tgi2[2])


def CreateIID():
    """Random top nibble over the seconds elapsed since May 2005."""
    delta = datetime.datetime.today() - datetime.datetime(2005, 5, 5, 21, 24, 15)
    seconds = delta.days * 24 * 3600 + delta.seconds
    return random.randrange(0, 15) * 0x10000000 + (seconds & 0x0FFFFFFF)


def _is_prop_exemplar(desc):
    """A prop (30) or flora (15) exemplar."""
    exemplar = desc.exemplar
    return exemplar.entry.tgi[0] == EXEMPLAR_TYPE and exemplar.GetProp(16)[0] in (30, 15)


def _safe_prop_descs(descriptors):
    """The prop and flora descriptors, skipping unreadable ones."""
    found = []
    for desc in descriptors:
        try:
            if _is_prop_exemplar(desc):
                found.append(desc)
        except Exception:
            pass
    return found


def _family_members(cat_id):
    try:
        descriptors = VirtualDat.this.categories[cat_id].descriptors
    except Exception:
        return []
    return _safe_prop_descs(descriptors)


def _start_drag(window, obj):
    data = treeDnD.DropData()
    data.setObject(obj)
    composite = wx.DataObjectComposite()
    composite.Add(data)
    source = wx.DropSource(window)
    source.SetData(composite)
    source.DoDragDrop(wx.Drag_AllowMove)


def BitmapFromPIL(pilz):
    image = wx.Image(pilz.size[0], pilz.size[1])
    image.SetData(pilz.convert('RGB').tobytes())
    return image.ConvertToBitmap()


def _load_rgb(path, size):
    return Image.open(path).convert('RGB').resize((size, size), Image.BICUBIC)


def _no_preview(size):
    return _load_rgb(asset_path('other', 'NoPreview.jpg'), size)


def BuildImageForTGI(tgi, size=128):
    path = str(image_db_path('%s-%s.jpg' % (hex2str(tgi[1]), hex2str(tgi[2])), large=True))
    return _load_rgb(path, size) if os.path.exists(path) else _no_preview(size)


def _is_model_tid(tid):
    return tid in (S3D_TYPE, _ATC_TID)


def BuildImagesForPropStates(exemplar, size=128):
    """One PIL thumbnail per occupant state of the exemplar's model."""
    rkt0, rkt1, rkt3, rkt4, rkt5 = (exemplar.GetProp(p) for p in (RKT0, RKT1, RKT3, RKT4, RKT5))
    for rkt in (rkt0, rkt1):
        if rkt and _is_model_tid(rkt[0]):
            return [BuildImageForTGI(tuple(rkt), size)]
    if rkt3 and _is_model_tid(rkt3[0]):
        return [BuildImageForTGI((rkt3[0], rkt3[1], rkt3[-1]), size)]
    if rkt4:  # records of 8 values, ending in (key property, T, G, I)
        images = []
        for start in range(0, len(rkt4) // 8 * 8, 8):
            rkt = rkt4[start + 4:start + 8]
            valid = rkt[0] in (RKT0, RKT1, RKT5) and _is_model_tid(rkt[1])
            images.append(BuildImageForTGI(tuple(rkt[1:]) if valid else (0, 0, 0), size))
        return images
    if rkt5 and _is_model_tid(rkt5[0]):
        return [BuildImageForTGI(tuple(rkt5), size)]
    return [_no_preview(size)]


def prop_preview_gif_path(exemplar):
    """The looping preview GIF of an animated prop in the image database, or None."""
    candidates = []
    for prop_id in (RKT0, RKT1, RKT5):
        rkt = exemplar.GetProp(prop_id)
        if rkt and len(rkt) >= 3:
            candidates.append((rkt[1], rkt[2]))
    rkt3 = exemplar.GetProp(RKT3)
    if rkt3 and len(rkt3) >= 3:
        candidates.append((rkt3[1], rkt3[-1]))
    rkt4 = exemplar.GetProp(RKT4) or ()
    for start in range(0, len(rkt4) // 8 * 8, 8):
        record = rkt4[start + 4:start + 8]
        if len(record) >= 4 and record[0] in (RKT0, RKT1, RKT5):
            candidates.append((record[2], record[3]))
    for group, instance in candidates:
        path = str(image_db_path('%s-%s.gif' % (hex2str(group), hex2str(instance)), large=True))
        if os.path.exists(path):
            return path
    return None


def BuildImageForProp(exemplar):
    """(bitmap, has several states); several states make a horizontal strip."""
    images = BuildImagesForPropStates(exemplar, 128)
    if len(images) == 1:
        return BitmapFromPIL(images[0]), False
    full = Image.new('RGB', (128 * len(images), 128))
    draw = ImageDraw.Draw(full)
    for index, image in enumerate(images):
        full.paste(image.convert('RGB'), (128 * index, 0))
        draw.rectangle((128 * index, 0, 128 * index + 127, 127), outline=(255, 255, 255))
    return BitmapFromPIL(full), True


class OverlayProxy:
    def __init__(self, texEntry):
        self.what = texEntry.tgi[2] - 3


class BaseProxy:
    def __init__(self, texEntry):
        self.what = texEntry.tgi[2] - 3


class PropProxy:
    def __init__(self, desc):
        self.what = desc.exemplar.entry.tgi


class FamilyProxy:
    def __init__(self, familyID):
        self.what = familyID


def _prop_behaviour(exemplar):
    """(active BEHAVIOR_DOT_COLOURS keys, time of day, date start, date duration, date interval, chance)."""
    night, hours, start, duration, interval, chance = (
        exemplar.GetProp(p) for p in (0x49C9C93C, 0x4A149631, 0xCA7515CC, 0x4A764564, 0x0A751675, 0x4A751AD5))
    chance = chance[0] if chance else None
    active = (("day_night", night and night[0]), ("timed", hours and len(hours) >= 2),
              ("seasonal", start or duration or interval), ("chance", chance is not None and chance < 100))
    return [key for key, on in active if on], hours, start, duration, interval, chance


class LEAssetItem:
    def __init__(self, kind, label, sublabel, proxy, source=None, badge=None, extra_text='', hex_id=''):
        """source is the texture entry, the descriptor or, for a family, its ID; hex_id has no 0x."""
        self.kind = kind
        self.label = label
        self.sublabel = sublabel
        self.proxy = proxy
        self.source = source
        self.badge = badge or kind
        self.extra_text = extra_text
        self.hex_id = hex_id

    @cached_property
    def search_text(self):
        file_name = ''
        try:
            if hasattr(self.source, 'fileName'):
                file_name = self.source.fileName or ''
            elif hasattr(self.source, 'exemplar'):
                file_name = self.source.exemplar.entry.fileName or ''
        except Exception:
            pass
        return ('%s %s %s %s %s %s %s' % (self.kind, self.badge, self.label, self.sublabel, self.hex_id,
                                          self.extra_text, file_name)).lower()

    @cached_property
    def sort_label(self):
        return self.label.upper()

    @property
    def type_label(self):
        return {
            'base texture': LEXAssetTypeBaseTexture, 'overlay texture': LEXAssetTypeOverlayTexture,
            'prop': LEXAssetTypeProp, 'effect': LEXAssetTypeEffect, 'flora': LEXAssetTypeFlora,
            'family': LEXAssetTypeFamily, 'icon': LEXAssetTypeIcon,
        }.get(self.kind, self.kind)

    @property
    def fav_key(self):
        """Favorites key that survives rebuilds."""
        try:
            if self.kind in _TEXTURE_KINDS:
                return '%s:%d' % (self.kind, self.source.tgi[2])
            if self.kind in ('prop', 'effect', 'flora'):
                t = self.source.exemplar.entry.tgi
                return '%s:%d-%d-%d' % (self.kind, t[0], t[1], t[2])
            if self.kind == 'family':
                return 'family:%d' % self.source
        except Exception:
            pass
        return '%s:%s' % (self.kind, self.sublabel)

    @property
    def occupant_size(self):
        """(width, height, depth) in metres of a prop or flora, else None."""
        if self.kind not in ('prop', 'effect', 'flora'):
            return None
        try:
            size = self.source.exemplar.GetProp(0x27812810)
        except Exception:
            return None
        if not size or len(size) < 3:
            return None
        return float(size[0]), float(size[1]), float(size[2])

    @cached_property
    def behavior_dots(self):
        """(r, g, b) of each active behaviour."""
        if self.kind not in ('prop', 'flora'):
            return ()
        try:
            return tuple(BEHAVIOR_DOT_COLOURS[key] for key in _prop_behaviour(self.source.exemplar)[0])
        except Exception:
            return ()


class LEAssetThumbnailProvider:
    MAX_ANIM_BITMAPS = 30  # longer animations repeat sampled frames, keeping their duration
    MAX_CACHED_ANIMATIONS = 32

    def __init__(self):
        self.cache = {}
        self.state_counts = {}
        self.state_strips = {}
        self.texture_layers = {}  # entry key -> (layer count, PIL images)
        self.texture_layer_counts = {}
        self.anim_cache = {}  # (gif path, size) -> frames, [] for a broken file; LRU by insertion order
        self.thumb_size = 72
        self.placeholder = self._build_placeholder('...')
        self._queue = []  # keys, the end is loaded first
        self._queue_item = {}
        self._queue_cb = {}
        self._draining = False

    def SetThumbSize(self, size):
        size = int(size)
        if size == self.thumb_size:
            return
        self.thumb_size = size
        self.cache = {}
        self.anim_cache = {}
        self.placeholder = self._build_placeholder('...')

    def _gif_path_for(self, item):
        path = getattr(item, '_gif_path_cache', _UNSET)
        if path is _UNSET:
            path = None
            exemplar = getattr(getattr(item, 'source', None), 'exemplar', None)
            if exemplar is not None and item.kind in ('prop', 'flora', 'effect'):
                try:
                    path = prop_preview_gif_path(exemplar)
                except Exception:
                    logger.exception('Failed to resolve prop preview GIF')
            item._gif_path_cache = path
        return path

    def AnimationFrames(self, item):
        """Thumbnail-sized bitmaps of an animated prop, or None."""
        path = self._gif_path_for(item)
        if not path:
            return None
        key = (path, self.thumb_size)
        frames = self.anim_cache.pop(key, None)
        if frames is not None:
            self.anim_cache[key] = frames
        else:
            frames = []
            try:
                with Image.open(path) as gif:
                    count = max(1, int(getattr(gif, 'n_frames', 1)))
                    step = max(1, (count + self.MAX_ANIM_BITMAPS - 1) // self.MAX_ANIM_BITMAPS)
                    sampled = []
                    for index in range(0, count, step):
                        gif.seek(index)
                        sampled.append(self._bitmap_from_pil(gif.convert('RGB')))
                    frames = [sampled[index // step] for index in range(count)]
            except Exception:
                logger.exception('Failed to load prop preview GIF %s', path)
                frames = []
            self.anim_cache[key] = frames
            while len(self.anim_cache) > self.MAX_CACHED_ANIMATIONS:
                self.anim_cache.pop(next(iter(self.anim_cache)))
        return frames or None

    def _build_placeholder(self, label, size=None):
        size = size or self.thumb_size
        margin = max(4, size // 12)
        bitmap = wx.Bitmap(size, size)
        dc = wx.MemoryDC(bitmap)
        dc.SetBackground(wx.Brush(select((232, 235, 238), (48, 52, 56))))
        dc.Clear()
        dc.SetPen(wx.Pen(select((180, 187, 194), (82, 88, 94))))
        dc.SetBrush(wx.Brush(select((245, 247, 249), (58, 62, 68))))
        dc.DrawRoundedRectangle(margin, margin, size - 2 * margin, size - 2 * margin, 6)
        dc.SetTextForeground(select((98, 108, 118), (170, 178, 186)))
        dc.DrawLabel(label, wx.Rect(0, 0, size, size), wx.ALIGN_CENTER)
        dc.SelectObject(wx.NullBitmap)
        return bitmap

    def _bitmap_from_pil(self, image, size=None):
        return BitmapFromPIL(image.convert('RGB').resize(size or (self.thumb_size, self.thumb_size), Image.BICUBIC))

    def _scale_bitmap(self, bmp, size=None):
        if not bmp or not bmp.IsOk():
            return self.placeholder
        width, height = size or (self.thumb_size, self.thumb_size)
        return bmp.ConvertToImage().Scale(width, height, wx.IMAGE_QUALITY_HIGH).ConvertToBitmap()

    @staticmethod
    def _texture_entry_key(entry):
        try:
            tgi = tuple(entry.tgi)
        except Exception:
            tgi = ()
        return getattr(entry, 'fileName', ''), tgi, id(entry) if not tgi else None

    def _cache_texture_layer_count(self, key, count):
        counts = getattr(self, 'texture_layer_counts', None)
        if counts is None:
            counts = self.texture_layer_counts = {}
        counts[key] = count

    def _texture_layer_images(self, entry, include_all=True):
        """(layer count, PIL images) of a FSH entry; only the first image unless include_all (then cached)."""
        key = self._texture_entry_key(entry)
        if include_all and key in self.texture_layers:
            result = self.texture_layers[key]
            self._cache_texture_layer_count(key, result[0])
            return result
        images, count = [], 0
        try:
            entry.read_file(None, True, True)
            layers, true_alpha, img, alpha, size = FSHConverter.decodeFSH(entry.content)
            count = max(1, int(layers))
            pixels = size[0] * size[1]
            for index in range(count if include_all else 1):
                if (index + 1) * pixels * 3 > len(img):
                    break
                image = Image.frombytes('RGB', size, img[index * pixels * 3:(index + 1) * pixels * 3])
                if true_alpha:
                    if (index + 1) * pixels > len(alpha):
                        break
                    mask = Image.frombytes('L', size, alpha[index * pixels:(index + 1) * pixels])
                    image = Image.composite(image, Image.new('RGB', size, 0xFFFFFF), mask)
                images.append(image)
        except Exception:
            logger.debug('Failed to decode MultiFSH texture %s', getattr(entry, 'tgi', None), exc_info=True)
        finally:
            try:
                entry.content = entry.rawContent = None
            except Exception:
                pass
        result = (count, tuple(images))
        if count:
            self._cache_texture_layer_count(key, count)
        if include_all:
            if len(self.texture_layers) >= 128:
                self.texture_layers.pop(next(iter(self.texture_layers)))
            self.texture_layers[key] = result
        return result

    def _known_texture_layer_count(self, entry):
        key = self._texture_entry_key(entry)
        count = getattr(self, 'texture_layer_counts', {}).get(key)
        if count is not None:
            return count
        try:
            count = VirtualDat.this.textureLayerCounts.get(entry)
        except Exception:
            count = None
        if count is not None:
            count = max(1, int(count))
            self._cache_texture_layer_count(key, count)
        return count

    def _texture_bitmap(self, entry, overlay):
        try:
            data = VirtualDat.this
            images, indexes = ((data.ilOver, data.overTexEntriesDict) if overlay
                               else (data.ilBase, data.baseTexEntriesDict))
            index = indexes.get(entry)
            if index is not None:
                return self._scale_bitmap(images.GetBitmap(index))
        except Exception:
            pass
        layers = self._texture_layer_images(entry, include_all=False)[1]
        return self._bitmap_from_pil(layers[0]) if layers else self._build_placeholder('!')

    def _prop_bitmap(self, desc):
        try:
            return self._bitmap_from_pil(BuildImagesForPropStates(desc.exemplar, 128)[0])
        except Exception:
            return self._build_placeholder('!')

    def _family_descs(self, cat_id):
        return sorted(_family_members(cat_id), key=lambda desc: desc.name.upper())

    def _family_images(self, item, size=96):
        images = []
        for desc in self._family_descs(item.source):
            try:
                images.append(BuildImagesForPropStates(desc.exemplar, size)[0])
            except Exception:
                pass
        return images or [_no_preview(size)]

    def _family_bitmap(self, item):
        try:
            return self._bitmap_from_pil(self._family_images(item, 128)[0])
        except Exception:
            return self._build_placeholder('F')

    @staticmethod
    def _strip_palette():
        """(background, border)"""
        try:
            dark = is_dark()
        except Exception:
            dark = False
        return ((45, 48, 52), (80, 86, 92)) if dark else ((255, 255, 255), (190, 195, 200))

    def _tile_strip(self, images, tile, columns, count):
        background, border = self._strip_palette()
        full = Image.new('RGB', (tile * columns, tile * ((count + columns - 1) // columns)), background)
        draw = ImageDraw.Draw(full)
        for index, image in enumerate(images):
            x, y = index % columns * tile, index // columns * tile
            full.paste(image.convert('RGB'), (x + (tile - image.width) // 2, y + (tile - image.height) // 2))
            draw.rectangle((x, y, x + tile - 1, y + tile - 1), outline=border)
        return BitmapFromPIL(full)

    def _state_images(self, item):
        key = self._cache_key(item)
        if key not in self.state_strips:
            family = item.kind == 'family'
            images = (self._family_images(item, 80) if family
                      else BuildImagesForPropStates(item.source.exemplar, 96))
            count = self.state_counts[key] = len(images)
            columns = min(6, max(1, count)) if family else count
            self.state_strips[key] = self._tile_strip(images, 80 if family else 96, columns, count)
        return self.state_strips[key]

    def TextureLayerCount(self, item, resolve=True):
        """With resolve=False an unknown count is 1 and nothing is decoded."""
        if item.kind not in _TEXTURE_KINDS or item.source is None:
            return 1
        count = self._known_texture_layer_count(item.source)
        if count is not None:
            return count
        return max(1, self._texture_layer_images(item.source)[0]) if resolve else 1

    def IsMultiFSH(self, item, resolve=True):
        return self.TextureLayerCount(item, resolve=resolve) > 1

    def MultiLabel(self, item, resolve=True):
        return MULTI_FSH_LABEL if self.IsMultiFSH(item, resolve=resolve) else None

    def TextureWealthLabel(self, item):
        if item.kind not in _TEXTURE_KINDS or item.source is None:
            return None
        try:
            return TEXTURE_WEALTH_LABELS.get(int(item.source.tgi[2]) & 0xF000)
        except Exception:
            return None

    def _texture_state_strip(self, item):
        key = self._cache_key(item)
        if key in self.state_strips:
            return self.state_strips[key]
        count, images = self._texture_layer_images(item.source)
        if count <= 1:
            return None
        tile = TEXTURE_STRIP_TILE_SIZE
        thumbs = [image.copy() for image in images]
        for thumb in thumbs:
            thumb.thumbnail((tile - 8, tile - 8), Image.BICUBIC)
        self.state_strips[key] = self._tile_strip(thumbs, tile, count, count)
        return self.state_strips[key]

    def StateCount(self, item):
        if item.kind not in ('prop', 'effect', 'flora', 'family') or item.source is None:
            return 1
        key = self._cache_key(item)
        if key not in self.state_counts:
            try:
                if item.kind == 'family':
                    self.state_counts[key] = len(self._family_descs(item.source))
                else:
                    rkt4 = item.source.exemplar.GetProp(RKT4)
                    self.state_counts[key] = max(1, len(rkt4) // 8) if rkt4 else 1
            except Exception:
                self.state_counts[key] = 1
        return self.state_counts[key]

    def StateStrip(self, item):
        """Bitmap of all states or texture layers, or None for a single one."""
        try:
            if item.kind in _TEXTURE_KINDS:
                return self._texture_state_strip(item)
            return self._state_images(item) if self.StateCount(item) > 1 else None
        except Exception:
            return None

    def CountLabel(self, item):
        return LEXAssetBrowserMembers if item.kind == 'family' else LEXAssetBrowserStates

    def _cache_key(self, item):
        return item.kind, item.sublabel, id(item.source)

    def _build_bitmap(self, item):
        kind = item.kind
        if kind in _TEXTURE_KINDS:
            return self._texture_bitmap(item.source, kind == 'overlay texture')
        if kind in ('prop', 'flora'):
            return self._prop_bitmap(item.source)
        if kind == 'family':
            return self._family_bitmap(item)
        label = {'effect': 'FX', 'icon': 'I'}.get(kind)
        return self._build_placeholder(label) if label else self.placeholder

    def _drain(self):
        deadline = time.perf_counter() + _THUMBNAIL_TIMESLICE_SECONDS
        while self._queue:
            key = self._queue.pop()
            item = self._queue_item.pop(key, None)
            on_loaded = self._queue_cb.pop(key, None)
            if item is not None and key not in self.cache:
                try:
                    self.cache[key] = self._build_bitmap(item)
                except Exception:
                    self.cache[key] = self._build_placeholder('!')
                if on_loaded:
                    try:
                        on_loaded(False)
                    except RuntimeError:
                        pass
            if self._queue and time.perf_counter() >= deadline:
                wx.CallAfter(self._drain)
                return
        self._draining = False

    def RestrictTo(self, items):
        """Drop pending loads of other items and load these in the given order."""
        keep = {}
        for item in items:
            key = self._cache_key(item)
            if key in self._queue_item and key not in keep:
                keep[key] = self._queue_item[key] = item
        for key in list(self._queue_item):
            if key not in keep:
                self._queue_item.pop(key, None)
                self._queue_cb.pop(key, None)
        self._queue = list(reversed(keep))

    def GetBitmap(self, item, on_loaded=None):
        """The cached bitmap, else the placeholder; with on_loaded it is queued and on_loaded(False) follows."""
        key = self._cache_key(item)
        if key in self.cache:
            return self.cache[key]
        if on_loaded is not None:
            self._queue_item[key] = item
            self._queue_cb[key] = on_loaded
            if key not in self._queue:
                self._queue.append(key)
            if not self._draining:
                self._draining = True
                wx.CallAfter(self._drain)
        return self.placeholder

    def GetBitmapNow(self, item):
        key = self._cache_key(item)
        if key not in self.cache:
            self.cache[key] = self._build_bitmap(item)
        return self.cache[key]


def _font(points, bold=True):
    return wx.Font(points, wx.FONTFAMILY_DEFAULT, wx.FONTSTYLE_NORMAL,
                   wx.FONTWEIGHT_BOLD if bold else wx.FONTWEIGHT_NORMAL)


def _rounded(dc, rect, fill, border, radius, width=1):
    dc.SetBrush(wx.Brush(fill))
    dc.SetPen(wx.Pen(border, width))
    dc.DrawRoundedRectangle(rect.x, rect.y, rect.width, rect.height, radius)


class LEAssetGrid(wx.ScrolledWindow):
    GAP = 10

    def __init__(self, parent, thumbnail_provider, on_select=None, on_context=None, on_activate=None):
        wx.ScrolledWindow.__init__(self, parent, -1, style=wx.BORDER_NONE | wx.VSCROLL)
        self.SetBackgroundStyle(wx.BG_STYLE_PAINT)
        self.SetScrollRate(0, 24)
        self.thumbnail_provider = thumbnail_provider
        self.THUMB = thumbnail_provider.thumb_size
        self._set_card_metrics()
        self.on_select, self.on_context, self.on_activate = on_select, on_context, on_activate
        self.items = []
        self.selected = self.hovered = -1
        self.drag_start = None
        self.state_popup = None
        self._anim_timer = wx.Timer(self)  # runs only while an animated card is on screen
        self._anim_tick = 0
        self._any_anim = False
        self._animated_visible = []
        self.Bind(wx.EVT_TIMER, self.OnAnimTick, self._anim_timer)
        for event, handler in (
                (wx.EVT_WINDOW_DESTROY, self.OnDestroy), (wx.EVT_SHOW, self.OnShow), (wx.EVT_PAINT, self.OnPaint),
                (wx.EVT_SIZE, self.OnSize), (wx.EVT_LEFT_DOWN, self.OnLeftDown), (wx.EVT_LEFT_UP, self.OnLeftUp),
                (wx.EVT_MOTION, self.OnMotion), (wx.EVT_LEAVE_WINDOW, self.OnLeaveWindow),
                (wx.EVT_RIGHT_DOWN, self.OnRightDown), (wx.EVT_LEFT_DCLICK, self.OnDoubleClick)):
            self.Bind(event, handler)

    def _stop_animation(self):
        if self._anim_timer.IsRunning():
            self._anim_timer.Stop()

    def SetItems(self, items):
        self._stop_animation()
        self._animated_visible = []
        self.items = items
        self.selected = self.hovered = -1
        self._hide_state_popup()
        self.Scroll(0, 0)
        self._update_virtual_size()
        self.Refresh(False)

    def _set_card_metrics(self):
        self.compact_cards = self.THUMB < 72  # no badge and sublabel
        self.CARD_W = self.THUMB + (40 if self.compact_cards else 70)
        self.CARD_H = self.THUMB + (42 if self.compact_cards else 88)

    def SetThumbSize(self, size):
        self.thumbnail_provider.SetThumbSize(size)
        self.THUMB = self.thumbnail_provider.thumb_size
        self._set_card_metrics()
        self._update_virtual_size()
        self.Refresh(False)

    def _columns(self):
        return max(1, (max(1, self.GetClientSize()[0]) + self.GAP) // (self.CARD_W + self.GAP))

    def _rows(self, columns):
        return (len(self.items) + columns - 1) // columns

    def _update_virtual_size(self):
        rows = self._rows(self._columns())
        self.SetVirtualSize((max(self.CARD_W, self.GetClientSize()[0]), rows * (self.CARD_H + self.GAP) + self.GAP))

    def OnSize(self, event):
        self._update_virtual_size()
        self.Refresh(False)
        event.Skip()

    def OnAnimTick(self, event):
        if not self.IsShownOnScreen() or not self._animated_visible:
            self._anim_timer.Stop()
            return
        self._anim_tick += 1
        for index in self._animated_visible:  # repaint the animated cards only
            rect = self._item_rect(index)
            x, y = self.CalcScrolledPosition(rect.x, rect.y)
            self.RefreshRect(wx.Rect(x, y, rect.width, rect.height), False)

    def OnShow(self, event):
        if event.IsShown():
            self.Refresh(False)
        else:
            self._hide_state_popup()
            self._stop_animation()
        event.Skip()

    def OnDestroy(self, event):
        if event.GetEventObject() is self:
            self._hide_state_popup()
            self._stop_animation()
        event.Skip()

    def _item_rect(self, idx):
        row, column = divmod(idx, self._columns())
        return wx.Rect(self.GAP + column * (self.CARD_W + self.GAP), self.GAP + row * (self.CARD_H + self.GAP),
                       self.CARD_W, self.CARD_H)

    def _hit_test(self, pos):
        x, y = self.CalcUnscrolledPosition(pos[0], pos[1])
        index = int(y // (self.CARD_H + self.GAP) * self._columns() + x // (self.CARD_W + self.GAP))
        if 0 <= index < len(self.items) and self._item_rect(index).Contains(x, y):
            return index
        return -1

    def _shorten(self, dc, text, width):
        if dc.GetTextExtent(text)[0] <= width:
            return text
        while text and dc.GetTextExtent(text + '...')[0] > width:
            text = text[:-1]
        return text + '...'

    def OnPaint(self, event):
        dc = wx.AutoBufferedPaintDC(self)
        self.PrepareDC(dc)
        dc.SetBackground(wx.Brush(wx.SystemSettings.GetColour(wx.SYS_COLOUR_APPWORKSPACE)))
        dc.Clear()
        width, height = self.GetClientSize()[0], self.GetClientSize()[1]
        if not self.items:
            dc.SetTextForeground(wx.SystemSettings.GetColour(wx.SYS_COLOUR_GRAYTEXT))
            dc.DrawLabel(LEXAssetBrowserNoMatches, wx.Rect(0, 20, width, 30), wx.ALIGN_CENTER)
            return
        top = self.CalcUnscrolledPosition(0, 0)[1]
        columns, stride = self._columns(), self.CARD_H + self.GAP
        first_row, end_row = max(0, top // stride), min(self._rows(columns), (top + height) // stride + 1)
        viewport = wx.Rect(0, top, width, height)
        visible = []
        self._animated_visible = []
        for index in range(int(first_row) * columns, min(len(self.items), int(end_row) * columns)):
            rect = self._item_rect(index)
            if rect.Intersects(viewport):
                if self._draw_card(dc, index, rect):
                    self._animated_visible.append(index)
                visible.append(self.items[index])
        self.thumbnail_provider.RestrictTo(visible)
        self._any_anim = bool(self._animated_visible)
        if not self._any_anim:
            self._stop_animation()
        elif not self._anim_timer.IsRunning():
            self._anim_timer.Start(ATC_PREVIEW_FRAME_MS)

    def _pill_height(self):
        return 16 if self.THUMB < 72 else 18

    def _draw_thumbnail_pill(self, dc, label, x, y, background, foreground):
        dc.SetFont(_font(8))
        rect = wx.Rect(x, y, dc.GetTextExtent(label)[0] + 10, self._pill_height())
        _rounded(dc, rect, background, background, 5)
        dc.SetTextForeground(foreground)
        dc.DrawLabel(label, rect, wx.ALIGN_CENTER)

    def _draw_text(self, dc, text, rect, colour, points, bold=True, shorten_by=0):
        dc.SetTextForeground(colour)
        dc.SetFont(_font(points, bold))
        dc.DrawLabel(self._shorten(dc, text, rect.width - shorten_by), rect, wx.ALIGN_CENTER)

    def _draw_card(self, dc, idx, rect):
        """True when the card is animated."""
        item = self.items[idx]
        selected = idx == self.selected
        bg, border, text = asset_card_colours(selected)
        _rounded(dc, rect, bg, border, 6, 2 if selected else 1)
        provider = self.thumbnail_provider
        frames = provider.AnimationFrames(item)
        bitmap = frames[self._anim_tick % len(frames)] if frames else provider.GetBitmap(item, self.Refresh)
        size = self.THUMB
        tx, ty = rect.x + (rect.width - size) // 2, rect.y + 12
        dc.DrawBitmap(bitmap, tx, ty, True)
        white = wx.Colour(255, 255, 255)
        if item.kind in _TEXTURE_KINDS:
            multi = provider.MultiLabel(item, resolve=False)
            if multi:
                self._draw_thumbnail_pill(dc, multi, tx + 4, ty + 4, select((39, 120, 126), (50, 130, 137)), white)
            wealth = provider.TextureWealthLabel(item)
            if wealth:
                self._draw_thumbnail_pill(dc, wealth, tx + 4, ty + size - self._pill_height() - 4,
                                          select((156, 181, 140), (88, 115, 75)),
                                          select((20, 36, 24), (255, 255, 255)))
        dots = item.behavior_dots
        if dots:
            dc.SetPen(wx.Pen(white, 1))
            for index, colour in enumerate(dots):
                dc.SetBrush(wx.Brush(wx.Colour(*colour)))
                dc.DrawCircle(tx + size - 8 - index * 11, ty + 8, 4)
        states = provider.StateCount(item)
        if states > 1:
            indicator = wx.Rect(tx + size - 22, ty + size - 20, 20, 18)
            pill = select((45, 92, 150), (65, 122, 196))
            _rounded(dc, indicator, pill, pill, 6)
            dc.SetTextForeground(white)
            dc.SetFont(_font(8))
            dc.DrawLabel(str(states), indicator, wx.ALIGN_CENTER)
        if self.compact_cards:
            self._draw_text(dc, item.label, wx.Rect(rect.x + 5, rect.y + 19 + size, rect.width - 10, 16), text, 8)
            return bool(frames)
        muted = text if selected else wx.SystemSettings.GetColour(wx.SYS_COLOUR_GRAYTEXT)
        badge = wx.Rect(rect.x + 10, rect.y + 19 + size, rect.width - 20, 18)
        _rounded(dc, badge, select((238, 241, 244), (55, 59, 64)), select((220, 224, 228), (78, 84, 90)), 5)
        dc.SetTextForeground(wx.SystemSettings.GetColour(wx.SYS_COLOUR_WINDOWTEXT) if selected else muted)
        dc.SetFont(_font(8, False))
        dc.DrawLabel(self._shorten(dc, item.badge, badge.width - 8), badge.Deflate(4, 0), wx.ALIGN_CENTER)
        self._draw_text(dc, item.label, wx.Rect(rect.x + 9, rect.y + 44 + size, rect.width - 18, 18), text, 9)
        self._draw_text(dc, item.sublabel, wx.Rect(rect.x + 9, rect.y + 65 + size, rect.width - 18, 18), muted, 8,
                        False)
        return bool(frames)

    def _select_at(self, position):
        index = self._hit_test(position)
        if index != -1:
            self.selected = index
            if self.on_select:
                self.on_select(self.items[index])
        return index

    def OnLeftDown(self, event):
        self._hide_state_popup()
        self.SetFocus()
        if self._select_at(event.GetPosition()) != -1:
            self.drag_start = event.GetPosition()
            self.Refresh(False)
        event.Skip()

    def OnLeftUp(self, event):
        self.drag_start = None
        event.Skip()

    def OnRightDown(self, event):
        self._hide_state_popup()
        self.SetFocus()
        index = self._select_at(event.GetPosition())
        if index != -1:
            self.Refresh(False)
            if self.on_context:
                self.on_context(self.items[index])
        event.Skip()

    def OnDoubleClick(self, event):
        index = self._hit_test(event.GetPosition())
        if index != -1 and self.on_activate:
            self.on_activate(self.items[index])
        event.Skip()

    def _card_tooltip_rows(self, item):
        """('span', text, bold), ('pair', label, value) or ('dot', colour, text) rows."""
        rows = [('span', item.label, True), ('span', item.type_label, False)]
        multi = self.thumbnail_provider.MultiLabel(item)
        if multi:
            rows.append(('span', multi, True))
        hex_id = getattr(item, 'hex_id', '')
        if hex_id and hex_id != item.label:
            rows.append(('span', '0x' + hex_id, False))
        file_name = ''
        try:
            name = getattr(item.source, 'fileName', None)
            if name is None and hasattr(item.source, 'exemplar'):
                name = item.source.exemplar.entry.fileName
            if name:
                file_name = os.path.split(name)[1]
        except Exception:
            pass
        if item.sublabel and item.sublabel not in (item.label, file_name):
            rows.append(('span', item.sublabel, False))
        size = item.occupant_size
        if size:
            rows.append(('pair', LEXInspectorSize + ':', '%.1f x %.1f x %.1f m' % size))
        rows.extend(self._prop_behavior_rows(item))
        if file_name and file_name != item.label:
            rows.append(('span', file_name, False))
        return rows

    def _prop_behavior_rows(self, item):
        if item.kind not in ('prop', 'flora') or item.source is None:
            return []
        try:
            exemplar = item.source.exemplar
        except AttributeError:
            return []
        rows = []
        families = exemplar.GetProp(0x27812870) or ()
        if families:
            header = (LEXTooltipMemberOfFamily if len(families) == 1
                      else LEXTooltipMemberOfFamilies.format(len(families)))
            rows.append(('span', header + ':', True))
            for family in families:
                name = ''
                try:
                    category = VirtualDat.this.categories.get(family)
                    if category is not None:
                        name = category.Name or ''
                except Exception:
                    pass
                rows.append(('span', '  - %s (0x%08X)' % (name, family) if name else '  - 0x%08X' % family, False))
        flags, hours, start, duration, interval, chance = _prop_behaviour(exemplar)
        if flags:
            texts = {'day_night': LEXTooltipDayNight, 'timed': LEXTooltipTimed, 'seasonal': LEXTooltipSeasonal}
            if 'chance' in flags:
                texts['chance'] = '%s %d%%' % (LEXTooltipSpawnChance, chance)
            rows.append(('span', LEXTooltipBehavior + ':', True))
            rows.extend(('dot', BEHAVIOR_DOT_COLOURS[key], texts[key]) for key in flags)
        else:
            rows.append(('pair', LEXTooltipBehavior + ':', LEXTooltipStatic))

        def days(value):
            count = int(value)
            return '%d %s' % (count, LEXTooltipDayUnit if count == 1 else LEXTooltipDaysUnit)

        if 'timed' in flags:
            rows.append(('pair', LEXTooltipVisibleBetween + ':', '%s-%s' % (_fmt_hour(hours[0]), _fmt_hour(hours[1]))))
        if start and len(start) >= 2:
            rows.append(('pair', LEXTooltipStartsOn + ':', _fmt_date(start[0], start[1])))
        if duration:
            rows.append(('pair', LEXTooltipStaysFor + ':', days(duration[0])))
        if interval and int(interval[0]) > 0:
            rows.append(('pair', LEXTooltipRepeatsEvery + ':', days(interval[0])))
        if 'chance' in flags:
            rows.append(('pair', LEXTooltipSpawnChance + ':', '%d%%' % chance))
        return rows

    def OnMotion(self, event):
        index = self._hit_test(event.GetPosition())
        if event.LeftIsDown() or event.Dragging():
            self.hovered = index
            self._hide_state_popup()  # a hover card would get under a drag
        elif index != self.hovered:
            self.hovered = index
            self.UnsetToolTip()
            if index == -1:
                self._hide_state_popup()
            else:
                self._show_state_popup(index, event.GetPosition())
        start = self.drag_start
        if (event.Dragging() and event.LeftIsDown() and start is not None
                and (abs(event.GetX() - start.x) >= 5 or abs(event.GetY() - start.y) >= 5)):
            self.drag_start = None
            if 0 <= self.selected < len(self.items):
                _start_drag(self, self.items[self.selected].proxy)
        event.Skip()

    def OnLeaveWindow(self, event):
        self.hovered = -1
        self._hide_state_popup()
        event.Skip()

    def _hide_state_popup(self):
        if self.state_popup is not None:
            try:
                self.state_popup.Destroy()
            except RuntimeError:
                pass
            self.state_popup = None

    def _show_state_popup(self, idx, pos):
        self._hide_state_popup()
        if not 0 <= idx < len(self.items):
            return
        item = self.items[idx]
        strip = self.thumbnail_provider.StateStrip(item)
        rows = self._card_tooltip_rows(item)
        if not rows and strip is None:
            return
        # Not a PopupTransientWindow: its mouse capture swallows the press that starts a drag on macOS.
        popup = wx.PopupWindow(self, wx.BORDER_SIMPLE)
        panel = wx.Panel(popup, -1)

        def text(value, bold=False):
            label = wx.StaticText(panel, -1, value)
            if bold:
                font = label.GetFont()
                font.SetWeight(wx.FONTWEIGHT_BOLD)
                label.SetFont(font)
            return label

        outer = wx.BoxSizer(wx.VERTICAL)
        if rows:
            grid = wx.GridBagSizer(vgap=2, hgap=8)
            for row, (kind, first, second) in enumerate(rows):
                if kind == 'span':
                    grid.Add(text(first, second), pos=(row, 0), span=(1, 2), flag=wx.ALIGN_LEFT)
                elif kind == 'dot':
                    line = wx.BoxSizer(wx.HORIZONTAL)
                    bullet = text('●')
                    bullet.SetForegroundColour(wx.Colour(*first))
                    line.Add(bullet, 0, wx.RIGHT, 4)
                    line.Add(text(second), 0)
                    grid.Add(line, pos=(row, 0), span=(1, 2), flag=wx.ALIGN_LEFT)
                else:
                    grid.Add(text(first, True), pos=(row, 0), flag=wx.ALIGN_LEFT)
                    grid.Add(text(second), pos=(row, 1), flag=wx.ALIGN_LEFT)
            outer.Add(grid, 0, wx.ALL, 6)
        if strip is not None:
            outer.Add(wx.StaticBitmap(panel, -1, strip), 0, wx.LEFT | wx.RIGHT | wx.BOTTOM, 6)
        panel.SetSizer(outer)
        outer.Fit(panel)
        size = panel.GetBestSize()
        popup.SetSize(size)
        screen = self.ClientToScreen((pos.x + 16, pos.y + 18))
        display = wx.Display.GetFromPoint(screen)
        if display != wx.NOT_FOUND:
            area = wx.Display(display).GetClientArea()
            x = min(screen.x, area.GetRight() - size.width - 4)
            y = min(screen.y, area.GetBottom() - size.height - 4)
            screen = wx.Point(max(area.GetLeft() + 4, x), max(area.GetTop() + 4, y))
        popup.Position(screen, (0, 0))
        popup.Show()
        self.state_popup = popup


class LEAssetList(wx.ListCtrl):
    """The compact, virtual view of the catalog."""

    def __init__(self, parent, on_select=None, on_context=None, on_activate=None):
        wx.ListCtrl.__init__(self, parent, -1,
                             style=wx.LC_REPORT | wx.LC_VIRTUAL | wx.LC_SINGLE_SEL | wx.BORDER_NONE)
        self.items = []
        self.on_select, self.on_context, self.on_activate = on_select, on_context, on_activate
        for index, (label, width) in enumerate(
                ((LEXInspectorName, 190), (LEXInspectorType, 95), (LEXInspectorID, 95))):
            self.InsertColumn(index, label)
            self.SetColumnWidth(index, width)
        self.Bind(wx.EVT_LIST_ITEM_SELECTED, self.OnSelected)
        self.Bind(wx.EVT_LIST_BEGIN_DRAG, self.OnBeginDrag)
        self.Bind(wx.EVT_LIST_ITEM_RIGHT_CLICK, self.OnRightClick)
        self.Bind(wx.EVT_LIST_ITEM_ACTIVATED, self.OnActivated)

    def SetItems(self, items):
        self.items = items
        self.SetItemCount(len(items))
        self.Refresh(False)

    def OnGetItemText(self, item, col):
        if not 0 <= item < len(self.items):
            return ''
        asset = self.items[item]
        if col == 0:
            return asset.label
        if col == 1:
            return asset.type_label
        return getattr(asset, 'hex_id', '') or asset.sublabel

    def _with_item(self, event, callback):
        index = event.GetIndex()
        if callback and 0 <= index < len(self.items):
            callback(self.items[index])

    def OnSelected(self, event):
        self._with_item(event, self.on_select)

    def OnRightClick(self, event):
        self._with_item(event, self.on_context)

    def OnActivated(self, event):
        self._with_item(event, self.on_activate)

    def OnBeginDrag(self, event):
        self._with_item(event, lambda item: _start_drag(self, item.proxy))


class LEAssetBrowserPanel(wx.Panel):
    """The catalog. editor supplies lot* collections and optional callbacks (plop, place, inspect, save)."""

    THUMB_STEPS = [56, 72, 96, 120]
    KIND_FILTERS = ('all', 'textures', 'base_textures', 'overlay_textures', 'props', 'effects', 'flora', 'families')
    KIND_ORDER = {'base texture': 0, 'overlay texture': 1, 'prop': 2, 'effect': 3, 'flora': 4, 'family': 5}
    SORT_KEYS = ('name', 'type', 'id')

    def __init__(self, parent, editor):
        wx.Panel.__init__(self, parent, -1)
        self.editor = editor
        settings = load_lot_editor()

        def choice(key, allowed, default):
            value = str(settings.get(key, default))
            return value if value in allowed else default

        self.scope = choice('AssetScope', ('lot', 'library', 'favorites'), 'lot')
        self.kind_filter = choice('AssetFilter', self.KIND_FILTERS, 'all')
        self.sort_key = choice('AssetSort', self.SORT_KEYS, 'name')
        self.sort_ascending = bool(settings.get('AssetSortAscending', True))
        self.favorites = set(map(str, settings.get('Favorites') or []))
        self.groups = {str(name): set(map(str, keys or []))
                       for name, keys in (settings.get('AssetGroups') or {}).items() if str(name).strip()}
        self.active_group = ''
        self.all_items = []
        self._items_by_kind = {}
        self._filtered_items = []
        self._selected_item = None
        self._library_cache = None  # (fingerprint, items)
        self.thumbnail_provider = LEAssetThumbnailProvider()
        self.thumbnail_provider.SetThumbSize(int(settings.get('ThumbSize', 72)))

        root = wx.BoxSizer(wx.VERTICAL)
        sides = wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM
        middle = wx.ALIGN_CENTER_VERTICAL
        header = wx.BoxSizer(wx.HORIZONTAL)
        title = wx.StaticText(self, -1, LEXAssetBrowserAssets)
        title.SetFont(_font(11))
        header.Add(title, 1, middle | wx.RIGHT, 8)
        self.count_label = wx.StaticText(self, -1, '')
        header.Add(self.count_label, 0, middle)
        root.Add(header, 0, wx.EXPAND | wx.ALL, 10)
        self.search = wx.SearchCtrl(self, -1, style=wx.TE_PROCESS_ENTER)
        self.search.ShowSearchButton(True)
        self.search.ShowCancelButton(True)
        self.search.SetDescriptiveText(LEXAssetBrowserSearchHint)
        root.Add(self.search, 0, sides, 10)

        scopes = wx.BoxSizer(wx.HORIZONTAL)
        self.scope_buttons = {}
        for scope, label, icon, border in (
                ('lot', LEXAssetBrowserCurrentLot, 'building-community', 4),
                ('library', LEXAssetBrowserLibrary, 'library', 4),
                ('favorites', LEXAssetBrowserFavorites, 'star', 0)):
            button = self.scope_buttons[scope] = wx.ToggleButton(self, -1, label)
            set_button_icon(button, icon)
            button.Bind(wx.EVT_TOGGLEBUTTON, lambda event, value=scope: self.SetScope(value))
            scopes.Add(button, 1, wx.RIGHT, border)
        root.Add(scopes, 0, sides, 10)

        self.group_bar = wx.Panel(self, -1)
        group_row = wx.BoxSizer(wx.HORIZONTAL)
        self.group_choice = wx.Choice(self.group_bar, -1, choices=[LEXAssetBrowserAllFavorites])
        self.group_choice.SetSelection(0)
        group_row.Add(self.group_choice, 1, middle | wx.RIGHT, 4)
        self.group_add_btn = icon_button(self.group_bar, 'plus', LEXAssetBrowserNewGroup)
        group_row.Add(self.group_add_btn, 0, middle | wx.RIGHT, 2)
        self.group_del_btn = icon_button(self.group_bar, 'trash', LEXAssetBrowserDeleteGroup)
        group_row.Add(self.group_del_btn, 0, middle)
        self.group_bar.SetSizer(group_row)
        root.Add(self.group_bar, 0, sides, 10)
        self.group_choice.Bind(wx.EVT_CHOICE, self.OnGroupChoice)
        self.group_add_btn.Bind(wx.EVT_BUTTON, self.OnNewGroup)
        self.group_del_btn.Bind(wx.EVT_BUTTON, self.OnDeleteGroup)
        self._sync_group_choices()

        filters = wx.BoxSizer(wx.HORIZONTAL)
        self.filter_choice = wx.Choice(self, -1, choices=[
            LEXAssetBrowserAll, LEXAssetBrowserTextures, LETreeBaseTextures, LETreeOverlayTextures,
            LEXAssetBrowserProps, LEXAssetBrowserEffects, LETreeFlora, LEXAssetBrowserFamilies])
        self.filter_choice.SetSelection(self.KIND_FILTERS.index(self.kind_filter))
        filters.Add(self.filter_choice, 1, middle)
        self.sort_choice = wx.Choice(
            self, -1, choices=[LEXAssetBrowserSortName, LEXAssetBrowserSortType, LEXAssetBrowserSortId])
        self.sort_choice.SetSelection(self.SORT_KEYS.index(self.sort_key))
        self.sort_choice.SetToolTip(LEXAssetBrowserSortBy)
        filters.Add(self.sort_choice, 0, middle | wx.LEFT, 6)
        self.sort_direction = icon_toggle_button(self, 'sort-ascending', LEXAssetBrowserSortDescending)
        self.sort_direction.SetValue(not self.sort_ascending)
        filters.Add(self.sort_direction, 0, middle | wx.LEFT, 4)
        root.Add(filters, 0, sides, 6)

        view_row = wx.BoxSizer(wx.HORIZONTAL)
        self.presentation = icon_toggle_button(self, 'list', LEXAssetBrowserCompact)
        view_row.Add(self.presentation, 0, middle | wx.RIGHT, 4)
        self.plop_toggle = icon_toggle_button(self, 'plus', LEXAssetBrowserPlopMode)
        self.plop_toggle.Enable(False)
        view_row.Add(self.plop_toggle, 0, middle | wx.RIGHT, 6)
        thumb_size = int(settings.get('ThumbSize', 72))
        step = min(range(len(self.THUMB_STEPS)), key=lambda i: abs(self.THUMB_STEPS[i] - thumb_size))
        self.thumb_slider = wx.Slider(self, -1, step, 0, len(self.THUMB_STEPS) - 1, size=(90, -1))
        self.thumb_slider.SetToolTip(LEXAssetBrowserThumbSize)
        view_row.Add(self.thumb_slider, 1, middle)
        root.Add(view_row, 0, sides, 10)

        self.grid = LEAssetGrid(self, self.thumbnail_provider, self._on_grid_select,
                                self._on_context, self._on_activate)
        self.list = LEAssetList(self, self._on_grid_select, self._on_context, self._on_activate)
        root.Add(self.grid, 1, sides, 10)
        root.Add(self.list, 1, sides, 10)
        self.list.Hide()
        self.SetSizer(root)
        self.search.Bind(wx.EVT_TEXT, self.OnSearch)
        self.filter_choice.Bind(wx.EVT_CHOICE, self.OnFilter)
        self.sort_choice.Bind(wx.EVT_CHOICE, self.OnSort)
        self.sort_direction.Bind(wx.EVT_TOGGLEBUTTON, self.OnSortDirection)
        self.presentation.Bind(wx.EVT_TOGGLEBUTTON, self.OnPresentation)
        self.plop_toggle.Bind(wx.EVT_TOGGLEBUTTON, self.OnPlopToggle)
        self.thumb_slider.Bind(wx.EVT_SLIDER, self.OnThumbSize)
        self._debounce = None
        self._destroyed = False
        self.Bind(wx.EVT_WINDOW_DESTROY, self.OnDestroy)
        self.Bind(wx.EVT_LEFT_DOWN, self._on_panel_click)
        self.search.SetValue(str(settings.get('AssetSearch', '')))
        self.presentation.SetValue(bool(settings.get('AssetCompact', False)))
        self.OnPresentation(None)
        self.OnSortDirection(None)
        self.SetScope(self.scope)

    def GetState(self):
        """The LotEditor settings the panel restores."""
        return {
            'AssetScope': self.scope, 'AssetFilter': self.kind_filter, 'AssetSort': self.sort_key,
            'AssetSortAscending': self.sort_ascending, 'AssetSearch': self.search.GetValue(),
            'AssetCompact': bool(self.presentation.GetValue()), 'Favorites': sorted(self.favorites),
            'AssetGroups': {name: sorted(keys) for name, keys in sorted(self.groups.items())},
            'ThumbSize': self.grid.THUMB,
        }

    def _call_editor(self, method, *args):
        if hasattr(self.editor, method):
            getattr(self.editor, method)(*args)

    def OnThumbSize(self, event):
        self.grid.SetThumbSize(self.THUMB_STEPS[self.thumb_slider.GetValue()])

    def _on_context(self, item):
        key = item.fav_key
        is_favorite = key in self.favorites
        menu = wx.Menu()

        def add(target, label, action, append=None):
            entry = (append or target.Append)(-1, label)
            target.Bind(wx.EVT_MENU, lambda event: action(), entry)
            return entry

        def start_plop():
            self._selected_item = item
            self.plop_toggle.Enable(True)
            self.plop_toggle.SetValue(True)
            self._call_editor('StartPlopMode', item)

        def toggle_favorite():
            (self.favorites.discard if is_favorite else self.favorites.add)(key)
            self._call_editor('SaveEditorState')
            self.RefreshAssets()

        def saved_group():
            self._call_editor('SaveEditorState')
            if self.scope == 'favorites':
                self.RefreshAssets()

        def toggle_group(name, present):
            (self.groups[name].discard if present else self.groups[name].add)(key)
            saved_group()

        def create_and_add():
            name = self._prompt_new_group()
            if name:
                self.groups.setdefault(name, set()).add(key)
                self._sync_group_choices()
                saved_group()

        add(menu, LEXAssetBrowserPlopItem, start_plop)
        menu.AppendSeparator()
        add(menu, LEXAssetRemoveFavorite if is_favorite else LEXAssetAddFavorite, toggle_favorite)
        group_menu = wx.Menu()
        for name in sorted(self.groups, key=str.casefold):
            present = key in self.groups[name]
            add(group_menu, name, lambda name=name, present=present: toggle_group(name, present),
                group_menu.AppendCheckItem).Check(present)
        if self.groups:
            group_menu.AppendSeparator()
        add(group_menu, LEXAssetBrowserNewGroup, create_and_add)
        menu.AppendSubMenu(group_menu, LEXAssetBrowserGroupsMenu)
        self.PopupMenu(menu)
        menu.Destroy()

    def _sync_group_choices(self):
        names = self._group_names = sorted(self.groups, key=str.casefold)
        self.group_choice.Set([LEXAssetBrowserAllFavorites] + names)
        if self.active_group in self.groups:
            self.group_choice.SetSelection(names.index(self.active_group) + 1)
        else:
            self.active_group = ''
            self.group_choice.SetSelection(0)
        self.group_del_btn.Enable(bool(self.active_group))

    def _prompt_new_group(self):
        return wx.GetTextFromUser(LEXAssetBrowserNewGroupPrompt, LEXAssetBrowserNewGroupTitle, '', self).strip()

    def OnGroupChoice(self, event):
        index = self.group_choice.GetSelection()
        self.active_group = self._group_names[index - 1] if 0 < index <= len(self._group_names) else ''
        self.group_del_btn.Enable(bool(self.active_group))
        self.RefreshAssets()

    def _groups_changed(self):
        self._sync_group_choices()
        self._call_editor('SaveEditorState')
        self.RefreshAssets()

    def OnNewGroup(self, event):
        name = self._prompt_new_group()
        if name:
            self.groups.setdefault(name, set())
            self.active_group = name
            self._groups_changed()

    def OnDeleteGroup(self, event):
        if not self.active_group or self.active_group not in self.groups:
            return
        if wx.MessageBox(LEXAssetBrowserDeleteGroupConfirm % self.active_group, LEXAssetBrowserDeleteGroup,
                         wx.YES_NO | wx.NO_DEFAULT | wx.ICON_WARNING, self) != wx.YES:
            return
        self.groups.pop(self.active_group, None)
        self.active_group = ''
        self._groups_changed()

    def RefreshAssets(self):
        self.all_items = self._build_items()
        self._sort_items()
        self.ApplyFilters()

    def _sort_items(self):
        if self.sort_key == 'type':
            key = lambda item: (self.KIND_ORDER.get(item.kind, 99), item.sort_label)
        elif self.sort_key == 'id':
            key = lambda item: self._sort_hex_value(item.hex_id)
        else:
            key = lambda item: item.sort_label
        self.all_items.sort(key=key, reverse=not self.sort_ascending)
        buckets = {name: [] for name in self.KIND_FILTERS}
        buckets['all'] = self.all_items
        names = {kind: self.KIND_FILTERS[order + 2] for kind, order in self.KIND_ORDER.items()}
        for item in self.all_items:
            if item.kind in names:
                buckets[names[item.kind]].append(item)
                if item.kind in _TEXTURE_KINDS:
                    buckets['textures'].append(item)
        self._items_by_kind = buckets

    @staticmethod
    def _sort_hex_value(hex_id):
        try:
            return int(hex_id, 16)
        except (TypeError, ValueError):
            return -1

    def SetScope(self, scope):
        self.scope = scope
        for key, button in self.scope_buttons.items():
            button.SetValue(key == scope)
        if hasattr(self, 'group_bar'):
            self.group_bar.Show(scope == 'favorites')
            self.Layout()
        self.RefreshAssets()

    def OnSearch(self, event):
        if self._destroyed:
            return
        if self._debounce:
            self._debounce.Stop()
        self._debounce = wx.CallLater(120, self.ApplyFilters)

    def OnDestroy(self, event):
        if event.GetEventObject() is self:
            self._destroyed = True
            if self._debounce:
                self._debounce.Stop()
                self._debounce = None
        event.Skip()

    def _on_panel_click(self, event):
        child = wx.FindWindowAtPoint(self.ClientToScreen(event.GetPosition()))
        if child is None or child is self:
            control = self.grid if self.grid.IsShown() else self.list
            if control.IsShown():
                control.SetFocus()
        event.Skip()

    def OnFilter(self, event):
        self.kind_filter = self.KIND_FILTERS[self.filter_choice.GetSelection()]
        self.ApplyFilters()

    def SetKindFilter(self, kind):
        if kind not in self.KIND_FILTERS or self.kind_filter == kind:
            return
        self.kind_filter = kind
        self.filter_choice.SetSelection(self.KIND_FILTERS.index(kind))
        self.ApplyFilters()

    def OnSort(self, event):
        self.sort_key = self.SORT_KEYS[self.sort_choice.GetSelection()]
        self._sort_items()
        self.ApplyFilters()

    def OnSortDirection(self, event):
        self.sort_ascending = not self.sort_direction.GetValue()
        self.sort_direction.SetBitmap(icon_bundle('sort-ascending' if self.sort_ascending else 'sort-descending'))
        self.sort_direction.SetToolTip(
            LEXAssetBrowserSortDescending if self.sort_ascending else LEXAssetBrowserSortAscending)
        self._sort_items()
        self.ApplyFilters()

    def OnPresentation(self, event):
        compact = self.presentation.GetValue()
        self.presentation.SetBitmap(icon_bundle('layout-grid' if compact else 'list'))
        self.presentation.SetToolTip(LEXAssetBrowserGrid if compact else LEXAssetBrowserCompact)
        self.grid.Show(not compact)
        self.list.Show(compact)
        self.thumb_slider.Show(not compact)
        (self.list if compact else self.grid).SetItems(self._filtered_items)
        self.Layout()

    def OnPlopToggle(self, event):
        if not self.plop_toggle.GetValue():
            self._call_editor('CancelPlopMode')
        elif self._selected_item is not None and hasattr(self.editor, 'StartPlopMode'):
            self.editor.StartPlopMode(self._selected_item)
        else:
            self.plop_toggle.SetValue(False)

    def SetPlopActive(self, active):
        if hasattr(self, 'plop_toggle'):
            self.plop_toggle.SetValue(bool(active))

    def _on_grid_select(self, item):
        self._selected_item = item
        if hasattr(self, 'plop_toggle'):
            self.plop_toggle.Enable(item is not None)
        self._call_editor('UpdateAssetInspector', item)
        if self.plop_toggle.GetValue() and item is not None:
            self._call_editor('StartPlopMode', item)

    def _on_activate(self, item):
        self._call_editor('PlaceAssetCentered', item.proxy)

    def _texture_item(self, entry, overlay):
        hex_id = hex2str(entry.tgi[2] - 3)[2:]
        return LEAssetItem('overlay texture' if overlay else 'base texture', hex_id,
                           os.path.split(entry.fileName)[1], (OverlayProxy if overlay else BaseProxy)(entry), entry,
                           LEXAssetBrowserOverlayBadge if overlay else LEXAssetBrowserBaseBadge, hex_id=hex_id)

    def _prop_item(self, desc, flora=False, effect=False):
        name = desc.exemplar.GetProp(32)
        hex_id = hex2str(desc.exemplar.entry.tgi[2])[2:]
        file_name = desc.exemplar.entry.fileName
        kind, badge = (('flora', LEXAssetBrowserFloraBadge) if flora else
                       ('effect', LEXAssetBrowserEffectBadge) if effect else ('prop', LEXAssetBrowserPropBadge))
        return LEAssetItem(kind, name[0] if name else hex_id, os.path.split(file_name)[1] if file_name else '',
                           PropProxy(desc), desc, badge, hex_id=hex_id)

    def _family_member_descs(self, cat_id):
        return _family_members(cat_id)

    def _family_item(self, cat_id, member_descs=None):
        hex_id = hex2str(cat_id)[2:]
        label = ''
        try:
            label = VirtualDat.this.categories[cat_id].Name or ''
        except Exception:
            pass
        label = label or VirtualDat.this.builtin_family_names.get(cat_id, '') or hex_id
        names = []
        for desc in self._family_member_descs(cat_id) if member_descs is None else member_descs:
            try:
                name = desc.exemplar.GetProp(32)
            except Exception:
                continue
            if name:
                names.append(str(name[0]))
        sublabel = '%d %s' % (len(names), LEXAssetBrowserMembers) if names else ''
        return LEAssetItem('family', label, sublabel, FamilyProxy(cat_id), cat_id,
                           LEXAssetBrowserFamilyBadge, ' '.join(names), hex_id=hex_id)

    def _build_items(self):
        if self.scope == 'lot':
            items = []
            for attribute, overlay in (('lotBaseTextures', False), ('lotOverTextures', True)):
                for iid in getattr(self.editor, attribute, []):
                    entry = VirtualDat.this.getEntry(*_TEXTURE_KEY, iid)
                    if entry is not None:
                        items.append(self._texture_item(entry, overlay))
            for attribute, kind in (('lotPropDescs', {}), ('lotEffectDescs', {'effect': True}),
                                    ('lotFloraDescs', {'flora': True})):
                items.extend(self._prop_item(desc, **kind) for desc in getattr(self.editor, attribute, []))
            items.extend(self._family_item(cat_id) for cat_id in getattr(self.editor, 'lotFamiliesPropID', []))
            return items
        fingerprint = self._library_fingerprint()
        if self._library_cache is None or self._library_cache[0] != fingerprint:
            self._library_cache = (fingerprint, self._build_library_items())
        items = self._library_cache[1]
        if self.scope == 'favorites':
            members = (self.groups[self.active_group] if self.active_group and self.active_group in self.groups
                       else self.favorites)
            return [item for item in items if item.fav_key in members]
        return list(items)

    @staticmethod
    def _library_fingerprint():
        """Collection sizes: descriptors are only ever appended during a session."""
        data = VirtualDat.this
        counts = [id(data), len(getattr(data, 'baseTexEntries', ())), len(getattr(data, 'overTexEntries', ()))]
        for cat_id in (PROP_CATEGORY_ID, EFFECT_CATEGORY_ID, FLORA_CATEGORY_ID):
            category = data.categories.get(cat_id)
            counts.append(len(category.descriptors) if category is not None else 0)
        for root_id in _FAMILY_ROOT_IDS:
            category = data.categories.get(root_id)
            children = category.childs if category is not None else ()
            counts += [len(children), sum(len(sub.descriptors) for sub in children)]
        return tuple(counts)

    def _build_library_items(self):
        data = VirtualDat.this

        def descriptors(cat_id):
            category = data.categories.get(cat_id)
            return category.descriptors if category is not None else []

        items = [self._texture_item(entry, False) for entry in getattr(data, 'baseTexEntries', [])]
        items += [self._texture_item(entry, True) for entry in getattr(data, 'overTexEntries', [])]

        def add_props(cat_id, **kind):
            for desc in _safe_prop_descs(descriptors(cat_id)):
                try:
                    items.append(self._prop_item(desc, **kind))
                except Exception:
                    pass

        add_props(PROP_CATEGORY_ID)
        items += [self._prop_item(d, effect=True) for d in descriptors(EFFECT_CATEGORY_ID) if IsEffectDesc(d)]
        add_props(FLORA_CATEGORY_ID, flora=True)
        for root_id in _FAMILY_ROOT_IDS:
            category = data.categories.get(root_id)
            for sub in category.childs if category is not None else ():
                members = self._family_member_descs(sub.ID)
                if members:
                    items.append(self._family_item(sub.ID, members))
        return items

    def ApplyFilters(self):
        if self._destroyed:
            return
        text = self.search.GetValue().strip().lower()
        pool = self._items_by_kind.get(self.kind_filter, self.all_items)
        filtered = self._filtered_items = [item for item in pool if text in item.search_text] if text else pool
        self.count_label.SetLabel('%d' % len(filtered))
        (self.list if self.presentation.GetValue() else self.grid).SetItems(filtered)


# The classic tools window. Its personal groups persist in groups.ini as Python statements.

class GroupProxy:
    """A personal group; kind 0 base textures, 1 overlays, 2 props and families, 4 flora."""

    def __init__(self, name, kind):
        self.name = name
        self.IID = CreateIID()
        self.kind = kind
        self.items = []  # texture instance IDs (lot value + 3), prop TGIs or family category IDs
        self.itemIdx = None

    def Save(self, fout):
        fout.write('group = GroupProxy( "%s" , %d )\n' % (self.name, self.kind))
        for item in self.items:
            if isinstance(item, tuple):
                fout.write('group.AddItem( (%s) )\n' % ','.join(hex2str(i) for i in item))
            else:
                fout.write('group.AddItem( %s )\n' % hex2str(item - 3 if self.kind in (0, 1) else item))
        fout.write('self.AddGroup( group )\n\n')

    def _add_family_node(self, tree, cat_id):
        try:
            sub = VirtualDat.this.categories[cat_id]
        except KeyError:
            return False
        tree.SetPyData(tree.AppendItem(self.itemIdx, sub.Name), sub.ID)
        return True

    def AddToTree(self, tree):
        # base-texture groups (kind 0) have never been shown
        root = {1: 'personalOverlayTexturesItem', 2: 'personalPropsItem', 4: 'personalFloraItem'}.get(self.kind)
        if root is None:
            return
        self.itemIdx = tree.AppendItem(getattr(tree, root), self.name)
        tree.SetPyData(self.itemIdx, self)
        if self.kind == 2:
            for item in self.items:
                if not isinstance(item, tuple):
                    self._add_family_node(tree, item)

    def RemoveItem(self, what):
        value = what.what + 3 if self.kind in (0, 1) else getattr(what, 'what', what)
        if value in self.items:
            self.items.remove(value)

    def AddItem(self, what, tree=None):
        if self.kind in (0, 1):
            what += 3
        elif self.kind == 4 and not isinstance(what, tuple) or self.kind not in (2, 3, 4):
            return
        if what in self.items:
            return
        self.items.append(what)
        if self.kind in (2, 3) and not isinstance(what, tuple) and self.itemIdx is not None and tree is not None:
            if self._add_family_node(tree, what):
                tree.Refresh(False)

    def Display(self, lstCtrl):
        data = VirtualDat.this
        if self.kind in (0, 1):
            entries = [data.getEntry(*_TEXTURE_KEY, iid) for iid in self.items]
            lstCtrl.Reset(data.ilBase if self.kind == 0 else data.ilOver,
                          sorted((e for e in entries if e is not None), key=lambda e: e.tgi),
                          FillListForTex, DisplayNameForTex)
            return

        def find(tgi):
            if isinstance(tgi, tuple):
                for desc in data.categories[PROP_CATEGORY_ID].descriptors:
                    if tuple(desc.exemplar.entry.tgi[:3]) == tgi[:3]:
                        return desc
            return None

        found = [desc for desc in map(find, self.items) if desc is not None]
        lstCtrl.Reset(data.ilStandardModels, sorted(found, key=lambda d: d.name.upper()),
                      FillListForProps, DisplayNameForPropsName)


class TreeDropTarget(wx.DropTarget):
    _ACCEPTS = {1: (OverlayProxy,), 2: (PropProxy, FamilyProxy), 4: (PropProxy,)}  # group kind -> proxies

    def __init__(self, tree):
        wx.DropTarget.__init__(self)
        self._makeObjects()
        self.tree = tree

    def _makeObjects(self):
        self.data = treeDnD.DropData()
        self.comp = wx.DataObjectComposite()
        self.comp.Add(self.data)
        self.SetDataObject(self.comp)

    def OnEnter(self, x, y, d):
        return d

    def OnLeave(self):
        pass

    def OnDrop(self, x, y):
        self.item, self.flags = self.tree.HitTest((x, y))
        return True

    def OnDragOver(self, x, y, d):
        item = self.tree.HitTest((x, y))[0]
        if item:
            self.tree.EnsureVisible(item)
            if isinstance(self.tree.GetPyData(item), GroupProxy):
                return d
        return wx.DragNone

    def OnData(self, x, y, d):
        item = self.tree.HitTest((x, y))[0]
        if not item:
            return None
        if not self.GetData():
            return d
        data = self.data.getObject()
        group = self.tree.GetPyData(item)
        if data.__class__ in self._ACCEPTS.get(group.kind, ()):
            group.AddItem(data.what, self.tree)
            return d
        return wx.DragNone


def GetTGIForProp(desc):
    """Model TGI shown for a prop, (0, 0, 0) if none."""
    rkt0, rkt1, rkt3, rkt4, rkt5 = (desc.exemplar.GetProp(p) for p in (RKT0, RKT1, RKT3, RKT4, RKT5))
    for rkt in (rkt0, rkt1):
        if rkt and rkt[0] == S3D_TYPE:
            return tuple(rkt)
    if rkt3 and rkt3[0] == S3D_TYPE:
        return rkt3[0], rkt3[1], rkt3[-1]
    tgi = (0, 0, 0)
    for start in range(0, len(rkt4 or ()) // 4 * 4, 4):
        if rkt4[start] == RKT1:
            tgi = tuple(rkt4[start + 1:start + 4])
            break
    return tuple(rkt5) if rkt5 and rkt5[0] == S3D_TYPE else tgi


def FillListForTex(self, entries, fnPrint):
    data = VirtualDat.this
    for entry in entries:
        if entry in data.overTexEntriesDict:
            index, proxy = data.overTexEntriesDict[entry], OverlayProxy
        elif entry in data.baseTexEntriesDict:
            index, proxy = data.baseTexEntriesDict[entry], BaseProxy
        else:
            continue
        row = self.InsertItem(self.GetItemCount(), fnPrint(entry), index)
        self.SetPyData(row, proxy(entry))


def FillListForProps(self, entries, fnPrint, catID=None):
    for desc in entries:
        if not _is_prop_exemplar(desc):
            continue
        tgi = GetTGIForProp(desc)
        index = EnsureStandardModelImage(VirtualDat.this, tgi) if tgi != (0, 0, 0) else 0
        row = self.InsertItem(self.GetItemCount(), fnPrint(desc), index)
        self.SetPyData(row, FamilyProxy(catID) if catID else PropProxy(desc))


def IsEffectDesc(desc):
    try:
        return (desc.exemplar.entry.tgi[0] == EXEMPLAR_TYPE and desc.exemplar.GetProp(16)[0] == 30
                and desc.exemplar.GetProp(VISUAL_EFFECT_NAME_PROP) is not None)
    except Exception:
        return False


def DisplayNameForIcon(entry):
    return hex2str(entry.tgi[2])[2:]


def FillListForIcon(self, entries, fnPrint):
    for entry in entries:
        if entry is None:
            continue
        try:
            if entry.content is None:
                entry.read_file(None, True, True)
        except Exception:
            entry.read_file(None, True, True)
        picture = Image.open(io.BytesIO(entry.content)).convert('RGB')
        image = wx.Image(44 * 4, 44)
        image.SetData(picture.tobytes())
        VirtualDat.this.ilIcon.Replace(0, image.ConvertToBitmap())
        self.InsertItem(self.GetItemCount(), fnPrint(entry), 0)


def FillListForNothing(self, entries, fnPrint):
    pass


def DisplayNameForPropsTGI(desc):
    return '%s\n%s' % (hex2str(desc.exemplar.entry.tgi[2])[2:], desc.exemplar.GetProp(32)[0])


def DisplayNameForPropsName(desc):
    return '%s\n%s' % (desc.exemplar.GetProp(32)[0], hex2str(desc.exemplar.entry.tgi[2])[2:])


def DisplayNameForTex(entry):
    return hex2str(entry.tgi[2] - 3)[2:]


class ImageListCtrl(wx.ListCtrl):
    def __init__(self, frame, parent, il, entries, fnFill, fnPrint):
        wx.ListCtrl.__init__(self, parent, -1, style=wx.LC_SINGLE_SEL | wx.LC_ICON | wx.LC_AUTOARRANGE
                             | wx.LC_HRULES | wx.LC_VRULES)
        self.Reset(il, entries, fnFill, fnPrint)
        self.Bind(wx.EVT_LIST_BEGIN_DRAG, self.OnBeginDrag)
        self.Bind(wx.EVT_MENU, self.OnRemoveItem, id=wx.ID_CUT)
        self.SetAcceleratorTable(wx.AcceleratorTable([(wx.ACCEL_NORMAL, wx.WXK_DELETE, wx.ID_CUT)]))
        self.parent = frame
        balloon = BT.BalloonTip(message='PIM')
        balloon.SetTarget(self)
        balloon.SetStartDelay(500)
        if win32gui is not None:
            win32gui.SendMessage(self.GetHandle(), 4096 + 53, 0, 64 + 10)  # LVM_SETICONSPACING

    def OnRemoveItem(self, event):
        group = self.parent.IsItPersonalGroup(self.parent.currentItem)
        if group is not None:
            for index in self.GetSelectedItems()[:1]:
                group.RemoveItem(self.GetPyData(index))
                self.DeleteItem(index)

    def SetPyData(self, idx, what):
        self.pyDatas[idx] = what

    def GetPyData(self, idx):
        return self.pyDatas.get(idx)

    def Reset(self, il, entries, fnFill, fnPrint, catID=None):
        wx.BeginBusyCursor()
        self.pyDatas = {}
        self.Freeze()
        self.ClearAll()
        self.InsertColumn(0, 'Image')
        self.il = il
        self.SetColumnWidth(0, 10)
        fnFill(self, entries, fnPrint, *(() if catID is None else (catID,)))
        self.SetImageList(il, wx.IMAGE_LIST_NORMAL)
        self.Thaw()
        wx.EndBusyCursor()

    def GetSelectedItems(self):
        selection = []
        item = self.GetNextItem(-1, wx.LIST_NEXT_ALL, wx.LIST_STATE_SELECTED)
        while item != -1:
            selection.append(item)
            item = self.GetNextItem(item, wx.LIST_NEXT_ALL, wx.LIST_STATE_SELECTED)
        return selection

    def OnBeginDrag(self, event):
        # Must start inside the mouse event: wxOSX hands the current NSEvent to the drag session.
        picked = [data for data in map(self.GetPyData, self.GetSelectedItems()) if data is not None]
        _start_drag(self, picked[-1] if picked else None)


class LETreeCtrl(wx.TreeCtrl):
    def __init__(self, frame, virtualDAT, parent):
        wx.TreeCtrl.__init__(self, parent, -1)
        self.virtualDAT = virtualDAT
        self.root = self.AddRoot(LETreeTools)

        def children(node, *pairs):
            for attribute, label in pairs:
                setattr(self, attribute, self.AppendItem(node, label))

        children(self.root, ('texturesItem', LETreeTextures))
        children(self.texturesItem, ('baseTexturesItem', LETreeBaseTextures),
                 ('overlayTexturesItem', LETreeOverlayTextures))
        children(self.root, ('propsItem', LETreeProps))
        children(self.propsItem, ('singlePropsItemTGI', LETreePropsByTGI), ('singlePropsItemName', LETreePropsByName),
                 ('effectsItem', LEXAssetBrowserEffects), ('familiesPropsItem', LETreePropsFamily))
        children(self.root, ('floraItem', LETreeFlora), ('lotItem', LETreeLot))
        children(self.lotItem, ('lotBaseTexturesItem', LETreeBaseTextures),
                 ('lotOverlayTexturesItem', LETreeOverlayTextures), ('lotPropsItem', LETreeProps),
                 ('lotFloraItem', LETreeFlora), ('lotIcon', LETreeIcon))
        children(self.root, ('personalItem', LETreePref))
        children(self.personalItem, ('personalBaseTexturesItem', LETreeBaseTextures),
                 ('personalOverlayTexturesItem', LETreeOverlayTextures), ('personalPropsItem', LETreeProps),
                 ('personalFloraItem', LETreeFlora))
        for root_id in _FAMILY_ROOT_IDS:
            for sub in sorted(virtualDAT.categories[root_id].childs, key=lambda n: n.ID):
                if any(map(_is_prop_exemplar, sub.descriptors)):
                    self.SetPyData(self.AppendItem(self.familiesPropsItem, sub.Name), sub.ID)
        self.Bind(wx.EVT_MENU, frame.OnDeleteKey, id=wx.ID_CUT)
        self.SetAcceleratorTable(wx.AcceleratorTable([(wx.ACCEL_NORMAL, wx.WXK_DELETE, wx.ID_CUT)]))
        self.lotSizeXOver = self.lotSizeYOver = frame.lotSizeXOver

    def IsUnder(self, root, item):
        while item != self.root:
            if item == root:
                return True
            item = self.GetItemParent(item)
        return False


_FRAME_STYLE = (wx.CLIP_CHILDREN | wx.MAXIMIZE_BOX | wx.MINIMIZE_BOX | wx.CAPTION | wx.FRAME_TOOL_WINDOW
                | wx.RESIZE_BORDER)


class TextureDlg(wx.Frame):
    def __init__(self, parent, style=_FRAME_STYLE | wx.FRAME_FLOAT_ON_PARENT):
        wx.Frame.__init__(self, parent, -1, title=LEMainTitle, style=style)
        self.Bind(wx.EVT_CLOSE, self.OnCloseWindow)
        self.parent = parent
        self.lotSizeXOver = self.lotSizeYOver = parent.lotSizeXOver
        self.currentItem = None
        self.SetMinSize((300, 300))
        splitter = wx.SplitterWindow(self, -1, style=wx.CLIP_CHILDREN | wx.SP_LIVE_UPDATE | wx.SP_3D)
        left = wx.Panel(splitter)
        self.tree = LETreeCtrl(self, VirtualDat.this, left)
        box = wx.BoxSizer(wx.VERTICAL)
        box.Add(self.tree, 1, wx.EXPAND)
        self.bConfig = wx.Button(left, -1, LEToggleTop, (-1, -1))
        set_button_icon(self.bConfig, 'pinned' if self.GetWindowStyleFlag() & wx.FRAME_FLOAT_ON_PARENT else 'pin')
        self.bConfig.Bind(wx.EVT_BUTTON, self.OnButton)
        box.Add(self.bConfig, 0, wx.EXPAND)
        left.SetSizer(box)
        left.Layout()
        self.tree.ExpandAll()
        self.Bind(wx.EVT_TREE_SEL_CHANGED, self.OnSelChanged, self.tree)
        self.Bind(wx.EVT_TREE_ITEM_RIGHT_CLICK, self.OnRightUp, self.tree)
        self.propList = ImageListCtrl(self, splitter, VirtualDat.this.ilBase, None, FillListForNothing,
                                      DisplayNameForTex)
        splitter.SplitVertically(left, self.propList, 120)
        splitter.SetMinimumPaneSize(120)
        parent.lotFamiliesPropID.sort()
        for family in parent.lotFamiliesPropID:
            self.CreateSubFamilies(family, self.tree.lotPropsItem)
        self.groups = []
        groups_file = user_data_path('groups.ini')
        if groups_file.exists():
            with open(groups_file, 'r', encoding='utf-8', errors='replace') as stream:
                exec(compile(stream.read(), 'groups.ini', 'exec'), globals(), {'self': self})
        self.tree.SetDropTarget(TreeDropTarget(self.tree))

    def OnButton(self, event):
        """Toggle floating on the parent by recreating the window."""
        style = _FRAME_STYLE
        if not self.GetWindowStyleFlag() & wx.FRAME_FLOAT_ON_PARENT:
            self.SetWindowStyle(self.GetWindowStyleFlag() | wx.FRAME_FLOAT_ON_PARENT)
            style |= wx.FRAME_FLOAT_ON_PARENT
        else:
            self.SetWindowStyle(self.GetWindowStyleFlag() - wx.FRAME_FLOAT_ON_PARENT)
        self.parent.LETools = None
        self.Save()
        dlg = TextureDlg(self.parent, style)
        dlg.Show()
        self.Close()
        self.parent.LETools = dlg

    def ReBuildLot(self):
        self.parent.lotFamiliesPropID.sort()
        self.tree.DeleteChildren(self.tree.lotPropsItem)
        for family in self.parent.lotFamiliesPropID:
            self.CreateSubFamilies(family, self.tree.lotPropsItem)
        if self.currentItem is not None and self.tree.IsUnder(self.tree.lotItem, self.currentItem):
            self.Redraw(self.currentItem, self.tree)

    def _personal_root(self, item):
        tree = self.tree
        for root in (tree.personalBaseTexturesItem, tree.personalOverlayTexturesItem, tree.personalPropsItem,
                     tree.personalFloraItem):
            if tree.IsUnder(root, item):
                return root
        return None

    def IsItPersonalGroup(self, item):
        if self._personal_root(item) is not None:
            data = self.tree.GetPyData(item)
            if isinstance(data, GroupProxy):
                return data
        return None

    def _confirmed(self, message, title):
        dlg = wx.MessageDialog(self, message, title, wx.YES_NO | wx.YES_DEFAULT | wx.ICON_INFORMATION)
        confirmed = dlg.ShowModal() == wx.ID_YES
        dlg.Destroy()
        return confirmed

    def OnDeleteKey(self, event):
        item = self.currentItem
        if self.IsItPersonalGroup(item) is not None:
            if self._confirmed(LEConfirmDeletGroupMsg, LEConfirmDeletGroupTitle):
                self.OnDeleteGroup(event)
        elif self._personal_root(item) is not None and self.tree.GetPyData(item):
            if self._confirmed(LEConfirmDeletFamilyMsg, LEConfirmDeletFamilyTitle):
                self.OnRemoveFamily(event)

    def OnRightUp(self, event):
        item = event.GetItem()
        if not item:
            return
        self.currentItem = item
        self.tree.SelectItem(item)
        root = self._personal_root(item)
        if root is None:
            return
        menu = wx.Menu()
        data = None if item == root else self.tree.GetPyData(item)
        if item == root:
            label, handler = LEMenuCreateGroup, self.OnAddGroup
        elif isinstance(data, GroupProxy):
            label, handler = LEMenuDeleteGroup, self.OnDeleteGroup
        else:
            label, handler = LEMenuDeleteFamily, self.OnRemoveFamily
        if item == root or data:
            self.Bind(wx.EVT_MENU, handler, menu.Append(-1, label))
            self.PopupMenu(menu)
        menu.Destroy()

    def AddGroup(self, group):
        self.groups.append(group)
        group.AddToTree(self.tree)

    def OnAddGroup(self, event):
        dlg = wx.TextEntryDialog(self, LEGroupNameDlg, LEGroupNameDlgTitle, '')
        if dlg.ShowModal() == wx.ID_OK:
            tree = self.tree
            kinds = ((tree.personalOverlayTexturesItem, 1), (tree.personalPropsItem, 2), (tree.personalFloraItem, 4))
            kind = next((kind for node, kind in kinds if self.currentItem == node), 0)
            self.AddGroup(GroupProxy(dlg.GetValue(), kind))
            tree.Expand(self.currentItem)
            self.Refresh(False)
        dlg.Destroy()

    def _delete_node(self, item):
        self.tree.DeleteChildren(item)
        self.tree.Delete(item)
        self.Refresh(False)

    def OnRemoveFamily(self, event):
        item = self.currentItem
        cat_id = self.tree.GetPyData(item)
        self.currentItem = self.tree.GetItemParent(item)
        self._delete_node(item)
        self.tree.GetPyData(self.currentItem).RemoveItem(cat_id)

    def OnDeleteGroup(self, event):
        self.groups.remove(self.tree.GetPyData(self.currentItem))
        self._delete_node(self.currentItem)
        self.currentItem = None

    def CreateSubFamilies(self, familyID, rootItem):
        sub = VirtualDat.this.categories[familyID]
        self.tree.SetPyData(self.tree.AppendItem(rootItem, sub.Name), sub.ID)

    def OnSelChanged(self, event):
        self.currentItem = event.GetItem()
        self.Redraw(self.currentItem, event.GetEventObject())

    def Redraw(self, item, tree):
        data = VirtualDat.this
        show = self.propList.Reset

        def show_props(descriptors, key=lambda d: d.name.upper(), name=DisplayNameForPropsName, *extra):
            descriptors.sort(key=key)
            show(data.ilStandardModels, descriptors, FillListForProps, name, *extra)

        def show_lot_textures(images, iids):
            entries = [data.getEntry(*_TEXTURE_KEY, iid) for iid in iids]
            show(images, sorted(entries, key=lambda e: e.tgi), FillListForTex, DisplayNameForTex)

        if item == tree.baseTexturesItem:
            show(data.ilBase, data.baseTexEntries, FillListForTex, DisplayNameForTex)
        elif item == tree.overlayTexturesItem:
            show(data.ilOver, data.overTexEntries, FillListForTex, DisplayNameForTex)
        elif item == tree.singlePropsItemTGI:
            show_props(data.categories[PROP_CATEGORY_ID].descriptors, lambda d: d.exemplar.entry.tgi,
                       DisplayNameForPropsTGI)
        elif item == tree.singlePropsItemName:
            show_props(data.categories[PROP_CATEGORY_ID].descriptors)
        elif item == tree.effectsItem:
            show_props(data.categories[EFFECT_CATEGORY_ID].descriptors)
        elif item == tree.floraItem:
            show_props(data.categories[FLORA_CATEGORY_ID].descriptors)
        elif item == tree.lotBaseTexturesItem:
            show_lot_textures(data.ilBase, self.parent.lotBaseTextures)
        elif item == tree.lotOverlayTexturesItem:
            show_lot_textures(data.ilOver, self.parent.lotOverTextures)
        elif item == tree.lotPropsItem:
            show_props(self.parent.lotPropDescs)
        elif item == tree.lotFloraItem:
            show_props(self.parent.lotFloraDescs)
        elif item == tree.lotIcon:
            entry = data.getEntry(0x856DDBAC, 0x6A386D26, self.parent.exemplar.entry.tgi[2])
            show(data.ilIcon, [entry], FillListForIcon, DisplayNameForIcon)
        else:
            picked = tree.GetPyData(item)
            if picked is None:
                show(data.ilBase, None, FillListForNothing, DisplayNameForTex)
            elif isinstance(picked, GroupProxy):
                picked.Display(self.propList)
            else:
                show_props(data.categories[picked].descriptors, lambda d: d.name.upper(), DisplayNameForPropsName,
                           picked)

    def Save(self):
        x, y = self.GetPosition()
        width, height = self.GetSize()
        with open(ensure_user_data_dir() / 'groups.ini', 'wt') as fout:
            fout.write('self.Move( ( %d, %d ) )\n' % (x, y))
            fout.write('self.SetSize( ( %d, %d ) )\n' % (width, height))
            for group in self.groups:
                group.Save(fout)

    def OnCloseWindow(self, event):
        self.Save()
        self.parent.LETools = None
        event.Skip()
        return True
