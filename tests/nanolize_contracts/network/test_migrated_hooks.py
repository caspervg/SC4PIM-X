import struct
import threading

from sc4pimx.LotTextures import zoom_images
from sc4pimx.NetworkTileResolver import NetworkTileResolver
from sc4pimx.SC4DatTools import SC4Entry

EXEMPLAR_TYPE = 0x6534284A
FSH_TYPE = 0x7AB50E44
NETWORK_FSH_GROUP = 0x1ABE787D
ROAD_TILE_GROUP = 0x2821ED93
TILE = 0x5D540000


class Plugins:
    def __init__(self, *entries):
        self.allEntries = list(entries)
        self.t21TileIndex = {}

    def getEntry(self, t, g, i):
        return next((e for e in self.allEntries if e.tgi == (t, g, i)), None)


class HookedEntry(SC4Entry):
    """An entry that calls *hook* once, when its body is read for the first time."""

    hook = None

    @property
    def rawContent(self):
        hook, self.hook = self.hook, None
        if hook is not None:
            hook()
        return self.body

    @rawContent.setter
    def rawContent(self, value):
        self.body = value


def make_entry(cls, tgi, data=None, file_name="tiles.dat"):
    entry = cls(struct.pack("IIIII", *tgi, 0, len(data or b"")), 0, file_name)
    if data is not None:
        entry.content = entry.rawContent = data
    return entry


def fsh_tile_entries(first=None):
    entries = [make_entry(SC4Entry, (FSH_TYPE, NETWORK_FSH_GROUP, TILE + z)) for z in range(5)]
    if first is not None:
        entries[0] = first
    return entries


def test_a_resolve_during_invalidate_does_not_cache_a_missing_tile():
    body = b"EQZB1###" + struct.pack("IIII", 0, 0, 0, 0)
    exemplar = make_entry(HookedEntry, (EXEMPLAR_TYPE, ROAD_TILE_GROUP, TILE), body)
    resolver = NetworkTileResolver(Plugins(*fsh_tile_entries(), exemplar))
    invalidated = []

    def invalidate_on_the_gui_thread():
        worker = threading.Thread(target=resolver.invalidate, daemon=True)
        worker.start()
        worker.join(timeout=5)
        invalidated.append(True)

    exemplar.hook = invalidate_on_the_gui_thread
    resolver.get_tile_thumbnail_pil(TILE)

    assert invalidated == [True]
    assert resolver.resolve(TILE).kind == "fsh"


def test_the_tile_list_reads_its_files_without_the_resolver_lock():
    head = (b"SHPI" + struct.pack("<II", 40, 1) + b"G264" + b"0000" + struct.pack("<I", 24)
            + struct.pack("<IHH", 0x60, 8, 8))
    first = make_entry(HookedEntry, (FSH_TYPE, NETWORK_FSH_GROUP, TILE), head)
    resolver = NetworkTileResolver(Plugins(*fsh_tile_entries(first)))
    resolved = []
    seen_during_the_read = []

    def resolve_on_a_worker():
        worker = threading.Thread(target=lambda: resolved.append(resolver.resolve(TILE).kind), daemon=True)
        worker.start()
        worker.join(timeout=5)
        seen_during_the_read.extend(resolved)

    first.hook = resolve_on_a_worker
    tiles = resolver.list_browseable_tiles()

    assert seen_during_the_read == ["fsh"]
    assert [t.tile_id for t in tiles] == [TILE]


def fsh_bytes(alpha):
    """A 2x2 32-bit FSH whose last pixel has the given alpha."""
    pixels = bytes((0, 0, 0, 255)) * 3 + bytes((0, 0, 0, alpha))
    record = struct.pack("<I6H", 0x7D, 2, 2, 0, 0, 0, 0) + pixels
    head = b"SHPI" + struct.pack("<II", 24 + len(record), 1) + b"G264" + b"0000" + struct.pack("<I", 24)
    return head + record


def test_network_tile_decides_alpha_once_for_every_zoom():
    contents = {0: 255, 1: 200, 2: 200, 3: 200, 4: 200}
    entries = [make_entry(SC4Entry, (FSH_TYPE, NETWORK_FSH_GROUP, 0x5000 + z), fsh_bytes(alpha))
               for z, alpha in contents.items()]
    resolver = NetworkTileResolver(Plugins(*entries))

    texture = resolver.load_texture(0x5000, 0)

    assert texture.is_overlay is True
    assert [image.mode for image in zoom_images(texture)] == ["RGBA"] * 5
