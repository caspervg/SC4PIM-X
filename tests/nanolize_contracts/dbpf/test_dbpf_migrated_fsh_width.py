import struct

import pytest

from sc4pimx import QFS
from sc4pimx.FSHReader import FSHReader
from sc4pimx.SC4Constants import FSH_TYPE, NETWORK_FSH_GROUP
from sc4pimx.SC4DatTools import SC4Entry, snapshot_entry_content

TILE = 0x5D540000


def fsh_body(width, directory_entries=1):
    """An FSH whose first bitmap is *width* px wide, after a directory of *directory_entries* entries."""
    first = 16 + 8 * directory_entries
    directory = b"".join(b"G%03d" % n + struct.pack("<I", first) for n in range(directory_entries))
    header = b"SHPI" + struct.pack("<I", first + 16 + 4096) + struct.pack("<I", directory_entries) + b"G264"
    return header + directory + b"\x60\x00\x00\x00" + struct.pack("<HHII", width, width, 0, 0) + bytes(4096)


def fsh_head(width):
    """The start of an FSH file with one square bitmap of *width* pixels."""
    shpi = b"SHPI" + struct.pack("<II", 40, 1) + b"G264"
    directory = b"bmp " + struct.pack("<I", 24)
    bitmap = struct.pack("<I", 0x60) + struct.pack("<HH", width, width)
    return shpi + directory + bitmap


def compressed_entry(tmp_path, body, iid):
    stream = QFS.encode(body)
    raw = struct.pack("<I", len(stream) + 4) + stream
    path = tmp_path / "tiles.dat"
    path.write_bytes(b"pad!" + raw)
    return SC4Entry(struct.pack("IIIII", FSH_TYPE, NETWORK_FSH_GROUP, iid, 4, len(raw)), 0, str(path))


@pytest.mark.parametrize("directory_entries", [1, 8])
def test_the_width_of_a_compressed_entry_is_read(tmp_path, directory_entries):
    entry = compressed_entry(tmp_path, fsh_body(64, directory_entries), TILE)

    assert FSHReader.first_width(snapshot_entry_content(entry, keep_qfs=True)) == 64


def test_the_width_is_read_from_the_head_of_a_compressed_entry(tmp_path):
    entry = compressed_entry(tmp_path, fsh_head(64) + bytes(4096), 0x5000)

    assert FSHReader.first_width(snapshot_entry_content(entry, keep_qfs=True)) == 64
