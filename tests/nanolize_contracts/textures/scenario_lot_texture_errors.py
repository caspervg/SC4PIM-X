import struct

from sc4pimx.LotTextures import decode_zoom, load_texture, lot_texture_is_overlay
from sc4pimx.SC4DatTools import SC4Entry


def entry(tmp_path, iid, content=None):
    path = tmp_path / ("%08x.dat" % iid)
    if content is not None:
        path.write_bytes(content)
    size = 16 if content is None else len(content)
    return SC4Entry(struct.pack("<IIIII", 0x7AB50E44, 0x0986135E, iid, 0, size), 0, str(path))


class Library:
    def __init__(self, entries):
        self.entries = entries

    def getEntry(self, t, g, i):
        return self.entries.get(i)


def scenario_decode_zoom_of_missing_file(tmp_path):
    decode_zoom(entry(tmp_path, 0xABCDEF01))


def scenario_decode_zoom_of_non_fsh_content(tmp_path):
    decode_zoom(entry(tmp_path, 1, b"NOPE" * 8))


def scenario_decode_zoom_of_empty_content(tmp_path):
    decode_zoom(entry(tmp_path, 1, b""))


def scenario_load_texture_with_one_broken_zoom(tmp_path):
    body = bytes([0x7F, 0, 0, 0]) + struct.pack("<HHHHHH", 1, 1, 0, 0, 0, 0) + b"\x01\x02\x03"
    good = struct.pack("<IIII", 0x49504853, 24 + len(body), 1, 0) + b"IMG0" + struct.pack("<I", 24) + body
    load_texture([entry(tmp_path, 1, good), entry(tmp_path, 2, b"NOPE" * 8)])


def scenario_overlay_check_twice_on_absent_texture(tmp_path):
    library = Library({})
    first = lot_texture_is_overlay(library, 100)
    library.entries[100] = entry(tmp_path, 100, b"NOPE" * 8)
    return [first, lot_texture_is_overlay(library, 100)]
