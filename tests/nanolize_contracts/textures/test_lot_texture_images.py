"""Loading lot textures from SC4 entries, the overlay cache and the PIL images."""
import struct

import pytest

from sc4pimx import QFS
from sc4pimx.LotTextures import (
    PREVIEW_ZOOM,
    ZOOM_LEVELS,
    clear_lot_texture_cache,
    decode_zoom,
    load_lot_texture,
    load_texture,
    lot_texture_is_overlay,
    zoom_image,
    zoom_images,
)
from sc4pimx.SC4DatTools import SC4Entry

TYPE = 0x7AB50E44
GROUP = 0x0986135E
TEX_ID = 0x12340000


def fsh(red, alpha=255):
    """A 2x1 32-bit image: two pixels (red, 2, 3) and (red + 1, 5, 6)."""
    pixels = bytes([3, 2, red, 255, 6, 5, red + 1, alpha])
    body = bytes([0x7D, 0, 0, 0]) + struct.pack("<HHHHHH", 2, 1, 0, 0, 0, 0) + pixels
    head = struct.pack("<IIII", 0x49504853, 24 + len(body), 1, 0)
    return head + b"IMG0" + struct.pack("<I", 24) + body


def entry(path, iid, content):
    path.write_bytes(content)
    return SC4Entry(struct.pack("<IIIII", TYPE, GROUP, iid, 0, len(content)), 0, str(path))


class Library:
    """What the functions take as virtual_dat: something with getEntry(t, g, i)."""

    def __init__(self):
        self.entries = {}

    def getEntry(self, t, g, i):
        return self.entries.get((t, g, i))

    def put(self, tmp_path, zoom, content, tex_id=TEX_ID):
        path = tmp_path / ("%08x.dat" % (tex_id + zoom))
        self.entries[TYPE, GROUP, tex_id + zoom] = entry(path, tex_id + zoom, content)


def test_decode_zoom_reads_plain_and_compressed_entries(tmp_path):
    content = fsh(10, alpha=128)
    packed = QFS.encode(content)
    stored = struct.pack("<I", len(packed) + 4) + packed

    for name, data in (("plain", content), ("packed", stored)):
        zoom = decode_zoom(entry(tmp_path / name, TEX_ID, data))

        assert zoom.size == (2, 1)
        assert zoom.img == bytes([10, 2, 3, 11, 5, 6])
        assert zoom.alpha == bytes([255, 128])
        assert zoom.has_alpha is True


def test_unreadable_entry_is_an_error_and_is_not_remembered(tmp_path):
    dat = Library()
    missing = str(tmp_path / "gone.dat")
    dat.entries[TYPE, GROUP, TEX_ID] = SC4Entry(
        struct.pack("<IIIII", TYPE, GROUP, TEX_ID, 0, 10), 0, missing)

    with pytest.raises(OSError) as caught:
        decode_zoom(dat.entries[TYPE, GROUP, TEX_ID])
    assert str(caught.value) == "Cannot read texture 0x12340000"
    with pytest.raises(OSError):
        lot_texture_is_overlay(dat, TEX_ID)
    with pytest.raises(OSError):
        load_lot_texture(dat, TEX_ID)

    dat.put(tmp_path, 0, fsh(1, alpha=0))
    assert lot_texture_is_overlay(dat, TEX_ID) is True


def test_load_texture_of_no_entries_is_none():
    assert load_texture([]) is None
    assert load_texture([None] * 5) is None


@pytest.mark.parametrize(
    "present,substitutes",
    [
        pytest.param([0], {1: 0, 2: 0, 3: 0, 4: 0}, id="only-lowest"),
        pytest.param([4], {0: 4, 1: 4, 2: 4, 3: 4}, id="only-highest"),
        pytest.param([1, 3], {0: 1, 2: 1, 4: 3}, id="gaps"),
        pytest.param([0, 1, 2, 3, 4], {}, id="complete"),
    ],
)
def test_load_texture_fills_missing_zooms(tmp_path, present, substitutes):
    entries = [
        entry(tmp_path / str(z), TEX_ID + z, fsh(10 * (z + 1))) if z in present else None
        for z in range(5)
    ]

    texture = load_texture(entries)

    assert texture.substitutes == substitutes
    assert [zoom.img[0] for zoom in texture.zooms] == [10 * (substitutes.get(z, z) + 1) for z in range(5)]
    assert texture.is_overlay is False


def test_zoom_levels_are_consecutive_iids_and_preview_is_the_fourth(tmp_path):
    dat = Library()
    for zoom in range(6):
        dat.put(tmp_path, zoom, fsh(10 * (zoom + 1)))

    texture = load_lot_texture(dat, TEX_ID)

    assert ZOOM_LEVELS == 5
    assert PREVIEW_ZOOM == 3
    assert [zoom.img[0] for zoom in texture.zooms] == [10, 20, 30, 40, 50]


def test_zoom_image_with_and_without_alpha(tmp_path):
    zoom = decode_zoom(entry(tmp_path / "z", TEX_ID, fsh(10, alpha=7)))

    plain = zoom_image(zoom, False)
    see_through = zoom_image(zoom, True)

    assert (plain.mode, plain.size, plain.tobytes()) == ("RGB", (2, 1), bytes([10, 2, 3, 11, 5, 6]))
    assert (see_through.mode, see_through.size) == ("RGBA", (2, 1))
    assert see_through.tobytes() == bytes([10, 2, 3, 255, 11, 5, 6, 7])


@pytest.mark.parametrize("last_alpha,mode", [(255, "RGB"), (254, "RGBA")])
def test_zoom_images_use_one_mode_for_the_whole_texture(tmp_path, last_alpha, mode):
    dat = Library()
    for zoom in range(4):
        dat.put(tmp_path, zoom, fsh(10 * (zoom + 1)))
    dat.put(tmp_path, 4, fsh(50, alpha=last_alpha))

    images = zoom_images(load_lot_texture(dat, TEX_ID))

    assert [image.mode for image in images] == [mode] * 5
    assert [image.getpixel((0, 0))[:3] for image in images] == [(10 * (z + 1), 2, 3) for z in range(5)]
    if mode == "RGBA":
        assert [image.getpixel((1, 0))[3] for image in images] == [255, 255, 255, 255, 254]


def test_overlay_answer_is_kept_until_the_cache_is_cleared(tmp_path):
    dat = Library()
    dat.put(tmp_path, 0, fsh(1))
    assert lot_texture_is_overlay(dat, TEX_ID) is False

    dat.put(tmp_path, 0, fsh(1, alpha=0))
    assert lot_texture_is_overlay(dat, TEX_ID) is False
    clear_lot_texture_cache(dat)
    assert lot_texture_is_overlay(dat, TEX_ID) is True


def test_loading_a_texture_replaces_the_remembered_answer(tmp_path):
    dat = Library()
    dat.put(tmp_path, 0, fsh(1))
    assert lot_texture_is_overlay(dat, TEX_ID) is False

    dat.put(tmp_path, 0, fsh(1, alpha=0))
    assert load_lot_texture(dat, TEX_ID).is_overlay is True
    assert lot_texture_is_overlay(dat, TEX_ID) is True


def test_overlay_answers_are_separate_per_texture_and_library(tmp_path):
    first, second = Library(), Library()
    clear_lot_texture_cache(first)
    first.put(tmp_path, 0, fsh(1, alpha=0))
    first.put(tmp_path, 0, fsh(1), tex_id=TEX_ID + 0x10)
    (tmp_path / "other").mkdir()
    second.put(tmp_path / "other", 0, fsh(1))

    assert lot_texture_is_overlay(first, TEX_ID) is True
    assert lot_texture_is_overlay(first, TEX_ID + 0x10) is False
    assert lot_texture_is_overlay(second, TEX_ID) is False
    assert lot_texture_is_overlay(first, TEX_ID) is True


def test_absent_texture_is_none_on_load_and_a_base_on_check(tmp_path):
    dat = Library()
    assert load_lot_texture(dat, TEX_ID) is None

    # A failed load leaves no answer behind.
    dat.put(tmp_path, 2, fsh(1, alpha=0))
    assert lot_texture_is_overlay(dat, TEX_ID) is True
    assert lot_texture_is_overlay(dat, TEX_ID + 0x10) is False
