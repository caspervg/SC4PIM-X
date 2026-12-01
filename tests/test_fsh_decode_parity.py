"""Byte-for-byte parity tests between Rust and Python FSH decoders across all pixel formats."""
import random
import struct

import pytest

from sc4pimx import FSHConverter, QFS
from sc4pimx.FSHReader import FSHReader


def _build_fsh(entries_spec):
    """Build a valid SHPI FSH binary from ``[(name_4b, code, w, h, payload_bytes), ...]``."""
    num = len(entries_spec)
    header_size = 16 + num * 8
    offsets = []
    bodies = []
    cur = header_size
    for name, code, w, h, payload in entries_spec:
        offsets.append((name, cur))
        entry_hdr = struct.pack("<BBHHHHHH", code, 0, 0, w, h, 0, 0, 0)
        # Entry header is 16 bytes: record_byte(1) + block_size(3) + w,h,xc,yc,xo,yo (6*2)
        entry_hdr = bytes([code, 0, 0, 0]) + struct.pack("<HHHHHH", w, h, 0, 0, 0, 0)
        body = entry_hdr + payload
        bodies.append(body)
        cur += len(body)

    out = bytearray(struct.pack("<IIII", 0x49504853, cur, num, 0x44495230))
    for name, off in offsets:
        out.extend(name.ljust(4, b"\x00")[:4])
        out.extend(struct.pack("<I", off))
    for body in bodies:
        out.extend(body)
    return bytes(out)


@pytest.mark.parametrize(
    "code,w,h",
    [
        pytest.param(FSHReader.CODE_DXT1, 16, 16, id="dxt1"),
        pytest.param(FSHReader.CODE_DXT3, 16, 16, id="dxt3"),
        pytest.param(FSHReader.CODE_DXT5, 16, 16, id="dxt5"),
        pytest.param(FSHReader.CODE_32BIT, 12, 10, id="32bit"),
        pytest.param(FSHReader.CODE_24BIT, 12, 10, id="24bit"),
        pytest.param(FSHReader.CODE_4444, 12, 10, id="4444"),
        pytest.param(FSHReader.CODE_0565, 12, 10, id="0565"),
        pytest.param(FSHReader.CODE_1555, 12, 10, id="1555"),
    ],
)
def test_rust_and_python_fsh_decode_byte_for_byte_parity(code, w, h):
    assert FSHConverter.FSH_BACKEND in ("rust", "python")
    rng = random.Random(0xF54 + code)
    size = FSHReader._expected_data_size(code, w, h)
    payload = bytes(rng.randrange(256) for _ in range(size))
    raw_fsh = _build_fsh([(b"IMG0", code, w, h, payload)])

    py_res = FSHConverter._decode_fsh_python(raw_fsh)
    assert FSHConverter.decodeFSH(raw_fsh) == py_res

    # Also test QFS-compressed FSH round-trip
    qfs_fsh = QFS.encode(raw_fsh)
    assert qfs_fsh is not None
    assert FSHConverter.decodeFSH(qfs_fsh) == py_res
    assert FSHConverter._decode_fsh_python(qfs_fsh) == py_res


def test_multilayer_and_mismatched_size_fsh_parity():
    rng = random.Random(99)
    s16 = FSHReader._expected_data_size(FSHReader.CODE_DXT3, 16, 16)
    s8 = FSHReader._expected_data_size(FSHReader.CODE_DXT3, 8, 8)
    raw_fsh = _build_fsh([
        (b"L000", FSHReader.CODE_DXT3, 16, 16, bytes(rng.randrange(256) for _ in range(s16))),
        (b"L001", FSHReader.CODE_DXT3, 16, 16, bytes(rng.randrange(256) for _ in range(s16))),
        # Different dimension stops layer concatenation
        (b"L002", FSHReader.CODE_DXT3, 8, 8, bytes(rng.randrange(256) for _ in range(s8))),
    ])

    py_res = FSHConverter._decode_fsh_python(raw_fsh)
    res = FSHConverter.decodeFSH(raw_fsh)
    assert res == py_res
    assert res[0] == 2
    assert res[4] == (16, 16)


@pytest.mark.parametrize("bad", [b"", b"NOPE" * 8, b"\x10\xfb\x00\x00\x10\x00"])
def test_malformed_fsh_raises_value_error(bad):
    with pytest.raises(ValueError):
        FSHConverter.decodeFSH(bad)
