"""Lot and network textures: five FSH zoom levels at IIDs tex_id + 0 (smallest) to tex_id + 4.

A texture is an overlay when any zoom level has a pixel that is not opaque. This is decided for the
texture as a whole (DXT leaves stray alpha at single levels) and never from the FSH format.
"""
from __future__ import annotations

import threading
from typing import TYPE_CHECKING, NamedTuple, Optional

from . import FSHConverter
from .SC4Constants import FSH_TYPE as LOT_TEXTURE_TYPE

if TYPE_CHECKING:
    from PIL import Image

LOT_TEXTURE_GROUP = 0x0986135E
ZOOM_LEVELS = 5
PREVIEW_ZOOM = 3  # the level shown in the asset picker and lot tree

_cache_lock = threading.Lock()


class LotTextureZoom(NamedTuple):
    """First FSH layer of one zoom level."""

    size: tuple
    img: bytes
    alpha: bytes
    has_alpha: bool


class LotTexture(NamedTuple):
    is_overlay: bool
    zooms: list
    substitutes: dict  # missing zoom level -> the level standing in for it


def decode_zoom(entry) -> LotTextureZoom:
    from .SC4DatTools import snapshot_entry_content  # deferred: SC4DatTools imports this module

    content = snapshot_entry_content(entry)
    if content is None:
        raise IOError("Cannot read texture 0x%08X" % entry.tgi[2])
    _, has_alpha, img, alpha, size = FSHConverter.decodeFSH(content)
    return LotTextureZoom(size, img, alpha, has_alpha)


def zoom_image(zoom: LotTextureZoom, alpha: bool) -> Image.Image:
    from PIL import Image

    image = Image.frombytes("RGB", zoom.size, zoom.img)
    if alpha:
        image.putalpha(Image.frombytes("L", zoom.size, zoom.alpha))
    return image


def zoom_images(texture: LotTexture) -> list:
    """All RGBA for an overlay, else all RGB."""
    return [zoom_image(zoom, texture.is_overlay) for zoom in texture.zooms]


def load_texture(entries) -> Optional[LotTexture]:
    """entries: one per zoom level, None where missing. None when all are."""
    decoded = {level: decode_zoom(entry) for level, entry in enumerate(entries) if entry is not None}
    if not decoded:
        return None
    # The closest lower level, else the lowest present one.
    substitutes = {level: max((z for z in decoded if z < level), default=min(decoded))
                   for level in range(ZOOM_LEVELS) if level not in decoded}
    zooms = [decoded[substitutes.get(level, level)] for level in range(ZOOM_LEVELS)]
    return LotTexture(any(zoom.has_alpha for zoom in decoded.values()), zooms, substitutes)


def _zoom_entry(virtual_dat, tex_id, level):
    return virtual_dat.getEntry(LOT_TEXTURE_TYPE, LOT_TEXTURE_GROUP, tex_id + level)


def _overlay_cache(virtual_dat):
    """Call with _cache_lock held."""
    cache = getattr(virtual_dat, "lotTextureOverlay", None)
    if cache is None:
        cache = virtual_dat.lotTextureOverlay = {}
    return cache


def load_lot_texture(virtual_dat, tex_id) -> Optional[LotTexture]:
    texture = load_texture([_zoom_entry(virtual_dat, tex_id, level) for level in range(ZOOM_LEVELS)])
    if texture is not None:
        with _cache_lock:
            _overlay_cache(virtual_dat)[tex_id] = texture.is_overlay
    return texture


def lot_texture_is_overlay(virtual_dat, tex_id) -> bool:
    """Cached; decodes from the smallest level and stops at the first with alpha. Thread-safe."""
    with _cache_lock:
        cached = _overlay_cache(virtual_dat).get(tex_id)
    if cached is not None:
        return cached
    entries = (_zoom_entry(virtual_dat, tex_id, level) for level in range(ZOOM_LEVELS))
    result = any(entry is not None and decode_zoom(entry).has_alpha for entry in entries)
    with _cache_lock:
        _overlay_cache(virtual_dat)[tex_id] = result
    return result


def clear_lot_texture_cache(virtual_dat):
    with _cache_lock:
        _overlay_cache(virtual_dat).clear()
