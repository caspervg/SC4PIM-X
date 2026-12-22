import struct

from sc4pimx.NetworkTileResolver import NetworkTileResolver
from sc4pimx.SC4DatTools import SC4Entry

EXEMPLAR = 0x6534284A
FSH = 0x7AB50E44
FSH_GROUP = 0x1ABE787D
SC4PATH = 0x296678F7
ROAD_GROUP = 0x2821ED93
TILE = 0x5D540000


class Plugins:
    def __init__(self, *entries):
        self.allEntries = []
        self.t21TileIndex = {}
        self.add(*entries)

    def add(self, *entries):
        self.allEntries.extend(entries)

    def getEntry(self, t, g, i):
        return next((e for e in self.allEntries if e.tgi == (t, g, i)), None)


def make_entry(tgi, data=b"", file_name="tiles.dat"):
    entry = SC4Entry(struct.pack("IIIII", *tgi, 0, len(data)), 0, file_name)
    entry.content = entry.rawContent = data
    return entry


def fsh_header(width):
    """The headers of an FSH whose first bitmap is *width* pixels wide."""
    return (b"SHPI" + struct.pack("<II", 40, 1) + b"G264" + b"0000" + struct.pack("<I", 24)
            + struct.pack("<IHH", 0x60, width, width))


def zoom_entries(iid, widths=(8, 16, 32, 64, 128), file_name="tiles.dat"):
    return [make_entry((FSH, FSH_GROUP, iid + z), fsh_header(w), file_name) for z, w in enumerate(widths)]


def model_entry(iid, file_name="models.dat"):
    body = b"EQZB1###" + struct.pack("<IIIIIHHBHH3I", 0, 0, 0, 1, 0x27812821, 0x300, 0x80, 0, 3, 0, 1, 2, 3)
    return make_entry((EXEMPLAR, ROAD_GROUP, iid), body, file_name)


def list_rows(resolver):
    return [(t.tile_id, t.kind, t.has_sc4path, t.t21_count, t.source_file, t.variations)
            for t in resolver.list_browseable_tiles()]


def test_the_list_of_no_entries_is_empty():
    assert NetworkTileResolver(Plugins()).list_browseable_tiles() == []


def test_the_list_holds_only_runs_of_five_growing_textures():
    plugins = Plugins(
        *zoom_entries(TILE + 0x105, file_name="b.dat"),
        *zoom_entries(TILE, file_name="a.dat"),
        *zoom_entries(0x1000, widths=(8, 16, 32, 64)),  # four zoom levels only
        *zoom_entries(0x2000, widths=(256, 256, 256, 256, 256)),  # a fixed size: not a tile
    )

    assert list_rows(NetworkTileResolver(plugins)) == [
        (TILE, "fsh", False, 0, "a.dat", (0,)),
        (TILE + 0x105, "fsh", False, 0, "b.dat", (0,)),
    ]


def test_wealth_variations_collapse_into_the_base_tile():
    plugins = Plugins(*zoom_entries(TILE), *zoom_entries(TILE + 0x10), *zoom_entries(TILE + 0x30), *zoom_entries(TILE + 0x1010))

    tiles = NetworkTileResolver(plugins).list_browseable_tiles()

    # A variation without its base tile stays a tile of its own.
    assert [(t.tile_id, t.variations) for t in tiles] == [(TILE, (0, 1, 3)), (TILE + 0x1010, (0,))]


def test_model_tiles_paths_and_t21_counts():
    plugins = Plugins(
        *zoom_entries(TILE), *zoom_entries(TILE + 0x10),
        model_entry(TILE), model_entry(TILE + 0x10),
        model_entry(0x300),
        make_entry((EXEMPLAR, ROAD_GROUP, 0x400), b"EQZB1###" + bytes(16), "plain.dat"),
        make_entry((SC4PATH, 0xA966883F, TILE)),
        make_entry((SC4PATH, 0x1111, 0x300)),
        make_entry((FSH, FSH_GROUP, 0x500), fsh_header(64), "one.dat"),
    )
    plugins.t21TileIndex = {TILE: [object(), object()], 0x500: [object()], 0x600: [object()]}

    assert list_rows(NetworkTileResolver(plugins)) == [
        (0x300, "s3d", True, 0, "models.dat", ()),
        (0x400, "missing", False, 0, "plain.dat", ()),
        (0x500, "fsh", False, 1, "one.dat", (0,)),  # a T21 names it, so one zoom level is enough
        (TILE, "s3d", True, 2, "models.dat", (0,)),
        (TILE + 0x10, "s3d", False, 0, "models.dat", (0,)),
    ]


def test_the_list_follows_the_two_invalidations():
    plugins = Plugins(*zoom_entries(TILE))
    resolver = NetworkTileResolver(plugins)
    first = resolver.list_browseable_tiles()
    first.clear()  # the caller's own list
    assert list_rows(resolver) == [(TILE, "fsh", False, 0, "tiles.dat", (0,))]

    plugins.add(*zoom_entries(0x7000))
    plugins.t21TileIndex = {TILE: [object()]}
    assert list_rows(resolver) == [(TILE, "fsh", False, 0, "tiles.dat", (0,))]

    resolver.invalidate_t21_counts()  # counts the T21s again, without a new look at the entries
    assert list_rows(resolver) == [(TILE, "fsh", False, 1, "tiles.dat", (0,))]

    resolver.invalidate()
    assert list_rows(resolver) == [
        (0x7000, "fsh", False, 0, "tiles.dat", (0,)),
        (TILE, "fsh", False, 1, "tiles.dat", (0,)),
    ]


def test_the_list_reads_the_widths_from_the_files(tmp_path):
    path = tmp_path / "real.dat"
    heads = [fsh_header(w) for w in (8, 16, 32, 64, 128)] + [fsh_header(64)] * 5
    path.write_bytes(b"".join(heads))
    size = len(heads[0])
    entries = [SC4Entry(struct.pack("IIIII", FSH, FSH_GROUP, iid, n * size, size), 0, str(path))
               for n, iid in enumerate([TILE + z for z in range(5)] + [0x9000 + z for z in range(5)])]

    tiles = NetworkTileResolver(Plugins(*entries)).list_browseable_tiles()

    assert [(t.tile_id, t.source_file) for t in tiles] == [(TILE, str(path))]
