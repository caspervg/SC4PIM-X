"""decodeFSH agrees byte for byte with the public reader, for every pixel format."""
import random
import struct

import pytest

from sc4pimx import QFS, FSHConverter
from sc4pimx.FSHReader import FSHReader


def build_fsh(entries_spec):
    num = len(entries_spec)
    offsets = []
    bodies = []
    cur = 16 + num * 8
    for name, code, w, h, payload in entries_spec:
        offsets.append((name, cur))
        body = bytes([code, 0, 0, 0]) + struct.pack("<HHHHHH", w, h, 0, 0, 0, 0) + payload
        bodies.append(body)
        cur += len(body)

    out = bytearray(struct.pack("<IIII", 0x49504853, cur, num, 0x44495230))
    for name, off in offsets:
        out.extend(name.ljust(4, b"\x00")[:4])
        out.extend(struct.pack("<I", off))
    for body in bodies:
        out.extend(body)
    return bytes(out)


def reference_decode(buffer):
    """The decode result, put together from FSHReader.parse and FSHReader.convert_to_rgba8."""
    record = FSHReader.parse(buffer)
    layers = []
    size = None
    for entry in record.entries:
        bitmap = entry.bitmaps[0]
        if size is None:
            size = (bitmap.width, bitmap.height)
        elif (bitmap.width, bitmap.height) != size:
            break
        layers.append(FSHReader.convert_to_rgba8(bitmap))
    rgba = b"".join(layers)
    rgb = bytes(value for index, value in enumerate(rgba) if index % 4 != 3)
    alpha = rgba[3::4]
    return len(layers), any(value < 255 for value in alpha), rgb, alpha, size


@pytest.mark.parametrize(
    "code,w,h,payload_size",
    [
        pytest.param(0x60, 16, 16, 128, id="dxt1"),
        pytest.param(0x61, 16, 16, 256, id="dxt3"),
        pytest.param(0x62, 16, 16, 256, id="dxt5"),
        pytest.param(0x7D, 12, 10, 480, id="32bit"),
        pytest.param(0x7F, 12, 10, 360, id="24bit"),
        pytest.param(0x6D, 12, 10, 240, id="4444"),
        pytest.param(0x78, 12, 10, 240, id="0565"),
        pytest.param(0x7E, 12, 10, 240, id="1555"),
    ],
)
def test_fsh_decode_byte_for_byte_parity(code, w, h, payload_size):
    assert FSHConverter.FSH_BACKEND in ("rust", "python")
    rng = random.Random(0xF54 + code)
    payload = bytes(rng.randrange(256) for _ in range(payload_size))
    raw_fsh = build_fsh([(b"IMG0", code, w, h, payload)])

    expected = reference_decode(raw_fsh)
    assert FSHConverter.decodeFSH(raw_fsh) == expected

    qfs_fsh = QFS.encode(raw_fsh)
    assert qfs_fsh is not None
    assert FSHConverter.decodeFSH(qfs_fsh) == expected
    assert reference_decode(qfs_fsh) == expected


def test_multilayer_and_mismatched_size_fsh_parity():
    rng = random.Random(99)
    raw_fsh = build_fsh([
        (b"L000", 0x61, 16, 16, bytes(rng.randrange(256) for _ in range(256))),
        (b"L001", 0x61, 16, 16, bytes(rng.randrange(256) for _ in range(256))),
        # Different dimension stops layer concatenation
        (b"L002", 0x61, 8, 8, bytes(rng.randrange(256) for _ in range(64))),
    ])

    expected = reference_decode(raw_fsh)
    res = FSHConverter.decodeFSH(raw_fsh)
    assert res == expected
    assert res[0] == 2
    assert res[4] == (16, 16)
