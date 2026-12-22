"""Lot texture classification and zoom substitution on real FSH entries."""
import struct

from sc4pimx.LotTextures import (
    LOT_TEXTURE_GROUP,
    LOT_TEXTURE_TYPE,
    load_lot_texture,
    lot_texture_is_overlay,
)
from sc4pimx.SC4DatTools import SC4Entry

TEX_ID = 0xF89049B0


def fsh_2x2(last_alpha):
    pixels = b"".join(bytes([10, 20, 30, a]) for a in (255, 255, 255, last_alpha))
    body = bytes([0x7D, 0, 0, 0]) + struct.pack("<HHHHHH", 2, 2, 0, 0, 0, 0) + pixels
    head = struct.pack("<IIII", 0x49504853, 24 + len(body), 1, 0x44495230)
    return head + b"IMG0" + struct.pack("<I", 24) + body


OPAQUE = fsh_2x2(255)
ALPHA = fsh_2x2(200)


class Library:
    """What the functions take as virtual_dat: something with getEntry(t, g, i)."""

    def __init__(self, entries):
        self.entries = entries

    def getEntry(self, t, g, i):
        return self.entries.get((t, g, i))


def library(tmp_path, zooms):
    """``zooms`` maps zoom level -> FSH bytes; absent levels are missing."""
    entries = {}
    for zoom, content in zooms.items():
        path = tmp_path / ("zoom%d.dat" % zoom)
        path.write_bytes(content)
        index = struct.pack("<IIIII", LOT_TEXTURE_TYPE, LOT_TEXTURE_GROUP, TEX_ID + zoom, 0, len(content))
        entries[LOT_TEXTURE_TYPE, LOT_TEXTURE_GROUP, TEX_ID + zoom] = SC4Entry(index, 0, str(path))
    return Library(entries)


def test_alpha_at_a_later_zoom_makes_the_whole_texture_an_overlay(tmp_path):
    dat = library(tmp_path, {0: OPAQUE, 1: ALPHA, 2: ALPHA, 3: ALPHA, 4: ALPHA})

    texture = load_lot_texture(dat, TEX_ID)

    assert texture.is_overlay is True
    assert len(texture.zooms) == 5


def test_opaque_at_every_zoom_is_a_base(tmp_path):
    dat = library(tmp_path, {z: OPAQUE for z in range(5)})

    assert load_lot_texture(dat, TEX_ID).is_overlay is False
    assert lot_texture_is_overlay(dat, TEX_ID) is False


def test_overlay_check_stops_at_first_zoom_with_alpha_and_is_cached(tmp_path):
    decoded = []

    class Recorded:
        """An in-memory entry that notes each time its bytes are taken."""

        def __init__(self, zoom, content):
            self.tgi = (LOT_TEXTURE_TYPE, LOT_TEXTURE_GROUP, TEX_ID + zoom)
            self.fileName = str(tmp_path / "unused.dat")
            self.rawContent = content
            self.zoom = zoom
            self.data = content

        @property
        def content(self):
            if not decoded or decoded[-1] != self.zoom:
                decoded.append(self.zoom)
            return self.data

    contents = {0: OPAQUE, 1: ALPHA, 2: OPAQUE, 3: OPAQUE, 4: OPAQUE}
    dat = Library({
        (LOT_TEXTURE_TYPE, LOT_TEXTURE_GROUP, TEX_ID + z): Recorded(z, c) for z, c in contents.items()
    })

    assert lot_texture_is_overlay(dat, TEX_ID) is True
    assert decoded == [0, 1]
    assert lot_texture_is_overlay(dat, TEX_ID) is True
    assert decoded == [0, 1]


def test_missing_zoom_uses_closest_lower_zoom(tmp_path):
    dat = library(tmp_path, {0: OPAQUE, 1: OPAQUE, 2: ALPHA, 4: OPAQUE})

    texture = load_lot_texture(dat, TEX_ID)

    assert texture.substitutes == {3: 2}
    assert texture.zooms[3] is texture.zooms[2]
    assert texture.is_overlay is True


def test_missing_lowest_zoom_uses_closest_higher_zoom(tmp_path):
    dat = library(tmp_path, {2: OPAQUE, 3: OPAQUE, 4: OPAQUE})

    texture = load_lot_texture(dat, TEX_ID)

    assert texture.substitutes == {0: 2, 1: 2}
    assert texture.zooms[0] is texture.zooms[2]


def test_texture_without_any_zoom_is_missing(tmp_path):
    assert load_lot_texture(library(tmp_path, {}), TEX_ID) is None
