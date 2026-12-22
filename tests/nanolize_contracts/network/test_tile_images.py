import logging
import struct

from sc4pimx.LotTextures import zoom_images
from sc4pimx.NetworkTileResolver import NetworkTileResolver
from sc4pimx.SC4DatTools import SC4Entry

EXEMPLAR = 0x6534284A
FSH = 0x7AB50E44
FSH_GROUP = 0x1ABE787D
TILE = 0x5D540000
RED, GREEN, BLUE, GREY = (200, 0, 0, 255), (0, 200, 0, 255), (0, 0, 200, 255), (90, 90, 90, 255)


class Plugins:
    def __init__(self, *entries):
        self.allEntries = list(entries)
        self.t21TileIndex = {}

    def getEntry(self, t, g, i):
        return next((e for e in self.allEntries if e.tgi == (t, g, i)), None)


def make_entry(tgi, data, file_name="tiles.dat"):
    entry = SC4Entry(struct.pack("IIIII", *tgi, 0, len(data)), 0, file_name)
    entry.content = entry.rawContent = data
    return entry


def fsh_bytes(rgba, side):
    """An FSH with one 32-bit bitmap of one colour."""
    red, green, blue, alpha = rgba
    record = struct.pack("<I6H", 0x7D, side, side, 0, 0, 0, 0) + bytes((blue, green, red, alpha)) * (side * side)
    head = b"SHPI" + struct.pack("<II", 24 + len(record), 1) + b"G264" + b"0000" + struct.pack("<I", 24)
    return head + record


def fsh_texture_entry(iid, rgba, side=4):
    return make_entry((FSH, FSH_GROUP, iid), fsh_bytes(rgba, side))


def test_decode_fsh_pil_gives_an_rgba_image():
    resolver = NetworkTileResolver(Plugins())

    opaque = resolver.decode_fsh_pil(fsh_texture_entry(TILE, RED, side=8))
    assert (opaque.mode, opaque.size, opaque.getpixel((0, 0))) == ("RGBA", (8, 8), RED)

    translucent = resolver.decode_fsh_pil(fsh_texture_entry(TILE, (10, 20, 30, 40)))
    assert translucent.getpixel((3, 3)) == (10, 20, 30, 40)

    resized = resolver.decode_fsh_pil(fsh_texture_entry(TILE, GREEN), size=16)
    assert (resized.size, resized.getpixel((8, 8))) == ((16, 16), GREEN)


def test_decode_fsh_pil_gives_none_for_a_broken_texture():
    resolver = NetworkTileResolver(Plugins())

    assert resolver.decode_fsh_pil(make_entry((FSH, FSH_GROUP, TILE), b"SHPI broken")) is None
    assert resolver.decode_fsh_pil(make_entry((FSH, FSH_GROUP, TILE), b"")) is None


def test_load_texture_gives_five_zoom_levels():
    plugins = Plugins(*[fsh_texture_entry(TILE + z, (z, 100, 100, 255), side=4 << z) for z in range(5)])

    texture = NetworkTileResolver(plugins).load_texture(TILE)

    assert texture.is_overlay is False
    assert texture.substitutes == {}
    assert [tuple(zoom.size) for zoom in texture.zooms] == [(4, 4), (8, 8), (16, 16), (32, 32), (64, 64)]
    assert [im.mode for im in zoom_images(texture)] == ["RGB"] * 5
    assert [im.getpixel((0, 0)) for im in zoom_images(texture)] == [(z, 100, 100) for z in range(5)]


def test_load_texture_fills_a_variation_from_variation_0():
    plugins = Plugins(fsh_texture_entry(TILE + 1, RED), fsh_texture_entry(TILE + 3, BLUE), fsh_texture_entry(TILE + 0x13, GREEN))
    resolver = NetworkTileResolver(plugins)

    plain = resolver.load_texture(TILE)
    assert plain.substitutes == {0: 1, 2: 1, 4: 3}
    assert [im.getpixel((0, 0)) for im in zoom_images(plain)] == [
        im[:3] for im in (RED, RED, RED, BLUE, BLUE)]

    wealthy = resolver.load_texture(TILE, variation=1)
    assert wealthy.substitutes == {0: 1, 2: 1, 4: 3}
    assert [im.getpixel((0, 0)) for im in zoom_images(wealthy)] == [
        im[:3] for im in (RED, RED, RED, GREEN, GREEN)]
    assert resolver.load_texture(TILE, variation=5).substitutes == plain.substitutes


def test_load_texture_without_an_fsh_is_none():
    resolver = NetworkTileResolver(Plugins(fsh_texture_entry(TILE + 0x10, RED)))

    assert resolver.load_texture(0x1000) is None
    assert resolver.load_texture(TILE, variation=3) is None  # only variation 1 has an FSH
    assert resolver.load_texture(TILE, variation=1).substitutes == {1: 0, 2: 0, 3: 0, 4: 0}


def test_thumbnail_uses_zoom_3_up_to_64_pixels_and_zoom_4_above():
    plugins = Plugins(fsh_texture_entry(TILE + 3, RED), fsh_texture_entry(TILE + 4, BLUE))
    resolver = NetworkTileResolver(plugins)

    for size, colour in ((32, RED), (64, RED), (65, BLUE), (128, BLUE)):
        image = resolver.get_tile_thumbnail_pil(TILE, size=size)
        assert (image.mode, image.size, image.getpixel((size // 2, size // 2))) == ("RGBA", (size, size), colour)
    default = resolver.get_tile_thumbnail_pil(TILE)
    assert (default.size, default.getpixel((32, 32))) == ((64, 64), RED)


def test_thumbnail_shows_the_variation_that_is_asked_for():
    resolver = NetworkTileResolver(Plugins(fsh_texture_entry(TILE + 3, RED), fsh_texture_entry(TILE + 0x23, GREEN)))

    colours = [resolver.get_tile_thumbnail_pil(TILE, variation=v).getpixel((5, 5)) for v in (0, 2, 1, 0, 2)]

    assert colours == [RED, GREEN, RED, RED, GREEN]


def test_thumbnail_is_cached_until_invalidate():
    plugins = Plugins(fsh_texture_entry(TILE + 3, RED))
    resolver = NetworkTileResolver(plugins)
    assert resolver.get_tile_thumbnail_pil(TILE).getpixel((5, 5)) == RED

    plugins.allEntries[0] = fsh_texture_entry(TILE + 3, GREY)
    resolver.invalidate_t21_counts()
    assert resolver.get_tile_thumbnail_pil(TILE).getpixel((5, 5)) == RED
    resolver.invalidate()
    assert resolver.get_tile_thumbnail_pil(TILE).getpixel((5, 5)) == GREY


def test_thumbnail_of_a_missing_or_model_tile_is_a_placeholder():
    body = b"EQZB1###" + struct.pack("<IIIIIHHBHH3I", 0, 0, 0, 1, 0x27812821, 0x300, 0x80, 0, 3, 0, 1, 2, 3)
    model = make_entry((EXEMPLAR, 0x2821ED93, 0x200), body)
    resolver = NetworkTileResolver(Plugins(model))

    for tile_id, background, border in (
        (0x100, (58, 58, 64, 255), (140, 140, 150, 255)),
        (0x200, (48, 64, 84, 255), (110, 170, 235, 255)),
    ):
        for size in (32, 64):
            image = resolver.get_tile_thumbnail_pil(tile_id, size=size)
            assert (image.mode, image.size) == ("RGBA", (size, size))
            assert image.getpixel((0, 0)) == background
            assert image.getpixel((1, 1)) == border
            assert image.getpixel((size - 2, size // 2)) == border


def test_broken_textures_warn_once_for_each_entry(caplog):
    plugins = Plugins(*[make_entry((FSH, FSH_GROUP, TILE + z), b"SHPI broken", "bad.dat") for z in range(5)])
    resolver = NetworkTileResolver(plugins)

    def warnings():
        return [r.getMessage() for r in caplog.records
                if r.levelno == logging.WARNING and r.name == "sc4pimx.NetworkTileResolver"]

    with caplog.at_level(logging.WARNING, logger="sc4pimx.NetworkTileResolver"):
        thumbnail = resolver.get_tile_thumbnail_pil(TILE)
        assert thumbnail.getpixel((0, 0)) == (58, 58, 64, 255)
        assert len(warnings()) == 1
        resolver.invalidate()
        resolver.get_tile_thumbnail_pil(TILE)
        assert len(warnings()) == 1
        assert resolver.load_texture(TILE) is None  # its first entry is another one
        assert resolver.load_texture(TILE) is None
        assert len(warnings()) == 2

    assert all("0x5D54000" in message and "bad.dat" in message for message in warnings())
