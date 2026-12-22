import struct

from sc4pimx.NetworkTileResolver import NetworkTileAsset, NetworkTileResolver, load_sc4path_info
from sc4pimx.SC4DatTools import SC4Entry

EXEMPLAR = 0x6534284A
FSH = 0x7AB50E44
FSH_GROUP = 0x1ABE787D
SC4PATH = 0x296678F7
TILE = 0x5D540000


class Plugins:
    def __init__(self, *entries):
        self.allEntries = list(entries)
        self.t21TileIndex = {}

    def getEntry(self, t, g, i):
        return next((e for e in self.allEntries if e.tgi == (t, g, i)), None)


def make_entry(tgi, data=b"", file_name="tiles.dat"):
    entry = SC4Entry(struct.pack("IIIII", *tgi, 0, len(data)), 0, file_name)
    entry.content = entry.rawContent = data
    return entry


def fsh_header(width):
    return (b"SHPI" + struct.pack("<II", 40, 1) + b"G264" + b"0000" + struct.pack("<I", 24)
            + struct.pack("<IHH", 0x60, width, width))


def zoom_entries(iid, widths=(8, 16, 32, 64, 128)):
    return [make_entry((FSH, FSH_GROUP, iid + z), fsh_header(w)) for z, w in enumerate(widths)]


def list_rows(resolver):
    return [(t.tile_id, t.kind, t.has_sc4path, t.t21_count, t.source_file, t.variations)
            for t in resolver.list_browseable_tiles()]


def scenario_tile_list_with_ten_textures_in_a_row():
    entries = []
    for start in (TILE, TILE + 5):
        entries += zoom_entries(start)
    return list_rows(NetworkTileResolver(Plugins(*entries)))


def scenario_tile_list_with_unreadable_widths():
    entries = [make_entry((FSH, FSH_GROUP, TILE + z), b"junk") for z in range(5)]
    return list_rows(NetworkTileResolver(Plugins(*entries)))


def scenario_tile_list_with_equal_first_widths():
    return list_rows(NetworkTileResolver(Plugins(*zoom_entries(TILE, (64, 64, 128, 128, 128)))))


def scenario_tile_list_of_variation_slot_7():
    return list_rows(NetworkTileResolver(Plugins(*zoom_entries(TILE), *zoom_entries(TILE + 0x70), *zoom_entries(TILE + 0x80))))


def scenario_tile_list_of_a_fallback_group_texture():
    entries = [make_entry((FSH, 0x99, TILE + z), fsh_header(8 << z), "other.dat") for z in range(5)]
    return list_rows(NetworkTileResolver(Plugins(*entries)))


def scenario_resolve_takes_the_later_network_entry_of_a_zoom():
    entries = [make_entry((FSH, FSH_GROUP, TILE), file_name="one.dat"),
               make_entry((FSH, FSH_GROUP, TILE), file_name="two.dat"),
               make_entry((FSH, 7, TILE + 1), file_name="three.dat"),
               make_entry((FSH, 8, TILE + 1), file_name="four.dat")]
    asset = NetworkTileResolver(Plugins(*entries)).resolve(TILE)
    return sorted((key, e.fileName) for key, e in asset.fsh_entries.items()), asset.label


def scenario_resolve_a_string_tile_id():
    asset = NetworkTileResolver(Plugins()).resolve("1234")
    return asset.tile_id, asset.label


def scenario_text_exemplar_with_a_model():
    text = (b"EQZT1###\r\nParentCohort=Key:{0x00000000,0x00000000,0x00000000}\r\nPropCount=0x00000001\r\n"
            b'0x27812821:{"Resource Key Type 1"}=Uint32:3:{0x5ad0e817,0xbadb57f1,0x5a000000}\r\n')
    plugins = Plugins(make_entry((EXEMPLAR, 0x2821ED93, TILE), text))
    asset = NetworkTileResolver(plugins).resolve(TILE)
    return asset.kind, asset.s3d_rkt


def scenario_best_fsh_entry_beyond_the_zoom_levels():
    entries = {(0, z): make_entry((FSH, FSH_GROUP, TILE + z)) for z in (1, 3)}
    asset = NetworkTileAsset(tile_id=TILE, kind="fsh", fsh_entries=entries)
    picked = [asset.best_fsh_entry(preferred_zoom=z) for z in (-1, 0, 2, 7)]
    return [None if e is None else e.tgi[2] for e in picked]


def scenario_load_sc4path_info_of_an_empty_path_entry():
    plugins = Plugins(make_entry((SC4PATH, 0xA966883F, 1), b""))
    info = load_sc4path_info(plugins, 1)
    return info["iid"], info["error"], info["path_file"]


def scenario_load_sc4path_info_of_a_truncated_path_file():
    plugins = Plugins(make_entry((SC4PATH, 0x69668828, 1), b"SC4PATHS\n1.2\n1\n0\n0\n"))
    info = load_sc4path_info(plugins, 0x100000001)
    return info["iid"], info["error"]


def scenario_thumbnail_size_and_variation_given_as_text():
    image = NetworkTileResolver(Plugins()).get_tile_thumbnail_pil("77", variation="0", size=16)
    return image.mode, image.size, image.getpixel((0, 0)), image.getpixel((1, 1))


def scenario_load_texture_after_entries_change():
    plugins = Plugins()
    resolver = NetworkTileResolver(plugins)
    first = resolver.load_texture(TILE)
    record = struct.pack("<I6H", 0x7D, 1, 1, 0, 0, 0, 0) + bytes((1, 2, 3, 4))
    body = b"SHPI" + struct.pack("<II", 44, 1) + b"G264" + b"0000" + struct.pack("<I", 24) + record
    plugins.allEntries.append(make_entry((FSH, FSH_GROUP, TILE + 2), body))
    second = resolver.load_texture(TILE)
    resolver.invalidate()
    third = resolver.load_texture(TILE)
    return (first, second, third.is_overlay, sorted(third.substitutes.items()),
            [(tuple(z.size), z.img, z.alpha) for z in third.zooms])
