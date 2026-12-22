"""Exact decoded pixels of tiny FSH images, one per pixel format."""
import struct

import pytest

from sc4pimx.FSHConverter import decodeFSH
from sc4pimx.FSHReader import FSHReader


def build_fsh(*images):
    """``images`` are (code, width, height, mip_count, payload)."""
    offset = 16 + 8 * len(images)
    directory = b""
    bodies = b""
    for number, (code, width, height, mips, payload) in enumerate(images):
        body = bytes([code, 0, 0, 0]) + struct.pack("<HHHHHH", width, height, 0, 0, 0, mips << 12) + payload
        directory += b"IM%02d" % number + struct.pack("<I", offset)
        bodies += body
        offset += len(body)
    return struct.pack("<IIII", 0x49504853, offset, len(images), 0x44495230) + directory + bodies


def pixels(*values):
    return bytes(channel for value in values for channel in value)


@pytest.mark.parametrize(
    "code,payload,rgb,alpha,has_alpha",
    [
        pytest.param(0x7D, bytes([1, 2, 3, 255, 4, 5, 6, 0]), [3, 2, 1, 6, 5, 4], [255, 0], True, id="32bit"),
        pytest.param(0x7D, bytes([1, 2, 3, 255, 4, 5, 6, 255]), [3, 2, 1, 6, 5, 4], [255, 255], False,
                     id="32bit-opaque"),
        pytest.param(0x7D, bytes([1, 2, 3, 254, 4, 5, 6, 255]), [3, 2, 1, 6, 5, 4], [254, 255], True,
                     id="32bit-barely-translucent"),
        pytest.param(0x7F, bytes([1, 2, 3, 4, 5, 6]), [3, 2, 1, 6, 5, 4], [255, 255], False, id="24bit"),
        pytest.param(0x6D, struct.pack("<HH", 0xF123, 0x8ABC), [0x11, 0x22, 0x33, 0xAA, 0xBB, 0xCC],
                     [0xFF, 0x88], True, id="4444"),
        pytest.param(0x78, struct.pack("<HH", 0xF800, 0x0821), [255, 0, 0, 8, 4, 8], [255, 255], False,
                     id="0565"),
        pytest.param(0x7E, struct.pack("<HH", 0xFC00, 0x0421), [255, 0, 0, 8, 8, 8], [255, 0], True,
                     id="1555"),
    ],
)
def test_uncompressed_formats(code, payload, rgb, alpha, has_alpha):
    buffer = build_fsh((code, 2, 1, 0, payload))

    assert decodeFSH(buffer) == (1, has_alpha, bytes(rgb), bytes(alpha), (2, 1))
    bitmap = FSHReader.parse(buffer).entries[0].bitmaps[0]
    expected = pixels((*rgb[0:3], alpha[0]), (*rgb[3:6], alpha[1]))
    assert FSHReader.convert_to_rgba8(bitmap) == expected


RED, BLUE = 0xF800, 0x001F


@pytest.mark.parametrize(
    "c0,c1,row,has_alpha",
    [
        pytest.param(RED, BLUE, [(255, 0, 0, 255), (0, 0, 255, 255), (170, 0, 85, 255), (85, 0, 170, 255)],
                     False, id="four-colours"),
        pytest.param(BLUE, RED, [(0, 0, 255, 255), (255, 0, 0, 255), (127, 0, 127, 255), (0, 0, 0, 0)],
                     True, id="three-colours-and-transparent"),
        pytest.param(RED, RED, [(255, 0, 0, 255), (255, 0, 0, 255), (255, 0, 0, 255), (0, 0, 0, 0)],
                     True, id="equal-endpoints"),
    ],
)
def test_dxt1_block(c0, c1, row, has_alpha):
    # 0xE4 selects palette entries 0, 1, 2, 3 across a row.
    buffer = build_fsh((0x60, 4, 4, 0, struct.pack("<HH", c0, c1) + b"\xe4" * 4))

    layers, alpha_flag, rgb, alpha, size = decodeFSH(buffer)

    assert (layers, alpha_flag, size) == (1, has_alpha, (4, 4))
    assert rgb == pixels(*[value[:3] for value in row]) * 4
    assert alpha == bytes(value[3] for value in row) * 4


def test_dxt1_blocks_are_laid_out_left_to_right_then_down():
    def solid(colour):
        return struct.pack("<HH", colour, 0) + bytes(4)

    buffer = build_fsh((0x60, 8, 8, 0, solid(0xF800) + solid(0x07E0) + solid(0x001F) + solid(0xFFFF)))

    rgb, size = decodeFSH(buffer)[2::2]

    top = (bytes([255, 0, 0]) * 4 + bytes([0, 255, 0]) * 4) * 4
    bottom = (bytes([0, 0, 255]) * 4 + bytes([255, 255, 255]) * 4) * 4
    assert size == (8, 8)
    assert rgb == top + bottom


def test_dxt3_alpha_nibbles_and_always_four_colours():
    alpha_block = bytes([0x10, 0x32, 0x54, 0x76, 0x98, 0xBA, 0xDC, 0xFE])
    # c0 < c1 would mean a transparent fourth colour in DXT1, but not in DXT3.
    colour_block = struct.pack("<HH", 0x0000, 0xFFFF) + b"\xff" * 4
    buffer = build_fsh((0x61, 4, 4, 0, alpha_block + colour_block))

    assert decodeFSH(buffer) == (
        1, True, bytes([170]) * 48, bytes(17 * i for i in range(16)), (4, 4))


@pytest.mark.parametrize(
    "a0,a1,table",
    [
        pytest.param(255, 0, [255, 0, 218, 182, 145, 109, 72, 36], id="eight-step"),
        pytest.param(0, 255, [0, 255, 51, 102, 153, 204, 0, 255], id="six-step"),
    ],
)
def test_dxt5_interpolated_alpha(a0, a1, table):
    bits = sum((i % 8) << (3 * i) for i in range(16))
    alpha_block = bytes([a0, a1]) + bits.to_bytes(6, "little")
    colour_block = struct.pack("<HH", 0xFFFF, 0x0000) + bytes(4)
    buffer = build_fsh((0x62, 4, 4, 0, alpha_block + colour_block))

    assert decodeFSH(buffer) == (1, True, b"\xff" * 48, bytes(table * 2), (4, 4))


def test_layers_of_one_size_are_concatenated_until_the_size_changes():
    buffer = build_fsh(
        (0x7F, 1, 1, 0, bytes([1, 2, 3])),
        (0x7D, 1, 1, 0, bytes([4, 5, 6, 7])),
        (0x7F, 2, 1, 0, bytes(6)),
        (0x7F, 1, 1, 0, bytes([8, 9, 10])),
    )

    assert decodeFSH(buffer) == (2, True, bytes([3, 2, 1, 6, 5, 4]), bytes([255, 7]), (1, 1))


def test_only_the_first_bitmap_of_a_mipmapped_image_is_decoded():
    buffer = build_fsh((0x7F, 2, 2, 1, bytes(range(12)) + b"\x63\x64\x65"))

    assert decodeFSH(buffer) == (
        1, False, bytes([2, 1, 0, 5, 4, 3, 8, 7, 6, 11, 10, 9]), b"\xff" * 4, (2, 2))


@pytest.mark.parametrize(
    "buffer,message",
    [
        pytest.param(b"", "Buffer too small for FSH header", id="empty"),
        pytest.param(b"SHPI" + bytes(11), "Buffer too small for FSH header", id="fifteen-bytes"),
        pytest.param(b"NOPE" * 8, "Invalid FSH header", id="bad-magic"),
        pytest.param(struct.pack("<IIII", 0x49504853, 16, 0, 0), "FSH file contains no entries",
                     id="no-entries"),
        pytest.param(build_fsh((0x60, 2, 2, 0, bytes(8))), "FSH entry contains no bitmaps",
                     id="dxt1-not-multiple-of-four"),
        pytest.param(build_fsh((0x7D, 2, 2, 0, bytes(15))), "Read past end of buffer", id="truncated"),
        pytest.param(build_fsh((0x05, 2, 2, 0, bytes(16))), "Unsupported format code",
                     id="unknown-format"),
    ],
)
def test_rejected_files(buffer, message):
    with pytest.raises(ValueError, match=message):
        decodeFSH(buffer)
