"""FSHReader: parsing the file structure, reading the first width and converting bitmaps."""
import struct

import pytest

from sc4pimx import QFS
from sc4pimx.FSHReader import FSHReader

SHPI = 0x49504853


def image(code, width, height, payload, mips=0, block_size=0, attachment=b""):
    head = bytes([code]) + block_size.to_bytes(3, "big")
    head += struct.pack("<HHHHHH", width, height, 0, 0, 0, mips << 12)
    return head + payload + attachment


def build_fsh(*entries, magic=SHPI):
    """``entries`` are (4-byte name, image bytes)."""
    offset = 16 + 8 * len(entries)
    directory = b""
    bodies = b""
    for name, body in entries:
        directory += name + struct.pack("<I", offset)
        bodies += body
        offset += len(body)
    return struct.pack("<IIII", magic, offset, len(entries), 0x30354447) + directory + bodies


def test_parse_reports_header_entries_and_bitmaps():
    buffer = build_fsh(
        (b"ab\x00\x00", image(0x7D, 2, 1, bytes(range(8)))),
        # 0x80 on the record byte is not part of the format code.
        (b"WXYZ", image(0x80 | 0x7F, 4, 2, bytes(range(24)) + bytes(range(100, 106)), mips=1)),
    )

    record = FSHReader.parse(buffer)

    header = record.header
    assert (header.magic, header.size, header.num_entries, header.dir_id) == (SHPI, len(buffer), 2, 0x30354447)
    assert [e.name for e in record.entries] == ["ab", "WXYZ"]
    assert [(e.format_code, e.width, e.height, e.mip_count, e.label) for e in record.entries] == [
        (0x7D, 2, 1, 0, ""), (0x7F, 4, 2, 1, "")]
    first, second = record.entries
    assert [(b.code, b.width, b.height, b.mip_level, b.data) for b in first.bitmaps] == [
        (0x7D, 2, 1, 0, bytes(range(8)))]
    assert [(b.code, b.width, b.height, b.mip_level, b.data) for b in second.bitmaps] == [
        (0x7F, 4, 2, 0, bytes(range(24))), (0x7F, 2, 1, 1, bytes(range(100, 106)))]


def test_parse_stops_dxt_mipmaps_below_four_pixels():
    buffer = build_fsh((b"IMG0", image(0x60, 8, 8, bytes(32) + bytes(8), mips=3)))

    entry = FSHReader.parse(buffer).entries[0]

    assert entry.mip_count == 3
    assert [(b.width, b.height, len(b.data)) for b in entry.bitmaps] == [(8, 8, 32), (4, 4, 8)]


@pytest.mark.parametrize("magic", [SHPI, 0x34363247, 0x36363247, 0x34353347])
def test_parse_accepts_each_known_magic(magic):
    buffer = build_fsh((b"IMG0", image(0x7F, 1, 1, b"\x01\x02\x03")), magic=magic)

    record = FSHReader.parse(buffer)

    assert record.header.magic == magic
    assert record.entries[0].bitmaps[0].data == b"\x01\x02\x03"


def test_parse_reads_the_label_attachment():
    attachment = b"\x70\x00\x00\x00" + b"roof\x00junk"
    buffer = build_fsh((b"IMG0", image(0x7F, 1, 1, bytes(3), block_size=19, attachment=attachment)))

    assert FSHReader.parse(buffer).entries[0].label == "roof"


def test_parse_of_compressed_bytes_equals_parse_of_plain_bytes():
    buffer = build_fsh((b"IMG0", image(0x7D, 8, 8, bytes(256))))
    packed = QFS.encode(buffer)

    record = FSHReader.parse(packed)

    assert record.header.size == len(buffer)
    assert record.entries[0].bitmaps[0].data == bytes(256)


def test_parse_of_no_entries_gives_an_empty_list():
    record = FSHReader.parse(build_fsh())

    assert record.header.num_entries == 0
    assert record.entries == []


@pytest.mark.parametrize(
    "buffer,message",
    [
        pytest.param(b"", "Buffer too small for FSH header", id="empty"),
        pytest.param(bytes(15), "Buffer too small for FSH header", id="fifteen-bytes"),
        pytest.param(bytes(16), "Invalid FSH header", id="zeroes"),
        pytest.param(b"\x10\xfb\x00\x01\x00" + bytes(11), "Failed to decompress FSH payload",
                     id="broken-compression"),
        pytest.param(struct.pack("<IIII", SHPI, 24, 1, 0) + b"IMG0" + struct.pack("<I", 24),
                     "Invalid FSH directory offsets", id="offset-at-end"),
        pytest.param(struct.pack("<IIII", SHPI, 16, 1, 0), "Read past end of buffer", id="no-directory"),
        pytest.param(build_fsh((b"IMG0", image(0x7D, 2, 2, bytes(15)))), "Read past end of buffer",
                     id="short-bitmap"),
    ],
)
def test_parse_rejects(buffer, message):
    with pytest.raises(ValueError, match=message):
        FSHReader.parse(buffer)


@pytest.mark.parametrize("width", [1, 640, 65535])
def test_first_width_reads_plain_and_compressed_headers(width):
    buffer = build_fsh((b"IMG0", image(0x7F, width, 1, bytes(3 * width))))

    assert FSHReader.first_width(buffer) == width
    assert FSHReader.first_width(QFS.encode(buffer)) == width


def test_first_width_finds_the_first_image_behind_a_long_directory():
    entries = [(b"I%03d" % i, image(0x7F, 7 if i == 0 else 3, 1, bytes(21 if i == 0 else 9)))
               for i in range(20)]
    buffer = build_fsh(*entries)

    assert FSHReader.first_width(buffer) == 7
    assert FSHReader.first_width(QFS.encode(buffer)) == 7


def test_first_width_needs_the_headers_only():
    buffer = build_fsh((b"IMG0", image(0x7D, 300, 200, b"")))

    assert FSHReader.first_width(buffer) == 300


@pytest.mark.parametrize(
    "buffer",
    [
        pytest.param(b"", id="empty"),
        pytest.param(b"NOPE" * 8, id="not-fsh"),
        pytest.param(b"SHPI" + bytes(8), id="header-cut-off"),
        pytest.param(struct.pack("<IIII", SHPI, 0, 1, 0) + b"IMG0" + struct.pack("<I", 1000),
                     id="offset-outside"),
        pytest.param(b"\x10\xfb\x00\x01\x00", id="broken-compression"),
    ],
)
def test_first_width_is_none_when_it_cannot_be_read(buffer):
    assert FSHReader.first_width(buffer) is None


@pytest.mark.parametrize(
    "code,width,payload_size,message",
    [
        pytest.param(0x05, 2, 0, "Unsupported format code: 5", id="unknown-format"),
        pytest.param(0x62, 2, 16, "DXT dimensions must be multiple of 4", id="dxt-odd-size"),
    ],
)
def test_convert_rejects_a_parsed_bitmap(code, width, payload_size, message):
    buffer = build_fsh((b"IMG0", image(code, width, width, bytes(payload_size))))
    bitmap = FSHReader.parse(buffer).entries[0].bitmaps[0]

    with pytest.raises(ValueError, match=message):
        FSHReader.convert_to_rgba8(bitmap)
