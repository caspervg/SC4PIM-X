import struct

from sc4pimx import QFS
from sc4pimx.FSHConverter import decodeFSH
from sc4pimx.FSHReader import FSHReader


def image(code, width, height, payload, mips=0, block_size=0, attachment=b""):
    head = bytes([code]) + block_size.to_bytes(3, "big")
    head += struct.pack("<HHHHHH", width, height, 0, 0, 0, mips << 12)
    return head + payload + attachment


def build_fsh(*bodies, magic=0x49504853):
    offset = 16 + 8 * len(bodies)
    directory = b""
    data = b""
    for number, body in enumerate(bodies):
        directory += b"IM%02d" % number + struct.pack("<I", offset)
        data += body
        offset += len(body)
    return struct.pack("<IIII", magic, offset, len(bodies), 0) + directory + data


def shown(buffer):
    layers, has_alpha, rgb, alpha, size = decodeFSH(buffer)
    return [layers, has_alpha, rgb.hex(), alpha.hex(), list(size)]


def scenario_decode_bytearray_input():
    return shown(bytearray(build_fsh(image(0x7F, 1, 1, b"\x01\x02\x03"))))


def scenario_decode_dxt1_mixed_block_endpoints():
    block = struct.pack("<HHI", 0x8410, 0x1234, 0x1B2D4E87)
    return shown(build_fsh(image(0x60, 4, 4, block)))


def scenario_decode_dxt5_uneven_alpha_endpoints():
    bits = sum((i % 8) << (3 * i) for i in range(16)).to_bytes(6, "little")
    colour = struct.pack("<HHI", 0x1234, 0x8410, 0xE4E4E4E4)
    return [
        shown(build_fsh(image(0x62, 4, 4, bytes([200, 13]) + bits + colour))),
        shown(build_fsh(image(0x62, 4, 4, bytes([13, 200]) + bits + colour))),
    ]


def scenario_decode_skips_a_dxt_entry_too_small_for_blocks():
    return shown(build_fsh(image(0x60, 2, 2, bytes(8)), image(0x7F, 1, 1, b"\x01\x02\x03")))


def scenario_parse_label_without_terminator():
    attachment = b"\x70\x00\x00\x00wall"
    record = FSHReader.parse(build_fsh(image(0x7F, 1, 1, bytes(3), block_size=19, attachment=attachment)))
    return record.entries[0].label


def scenario_parse_attachment_of_another_kind():
    attachment = b"\x6f\x00\x00\x00wall\x00"
    record = FSHReader.parse(build_fsh(image(0x7F, 1, 1, bytes(3), block_size=19, attachment=attachment)))
    return record.entries[0].label


def scenario_parse_second_entry_offset_not_after_first():
    buffer = bytearray(build_fsh(image(0x7F, 1, 1, bytes(3)), image(0x7F, 1, 1, bytes(3))))
    buffer[28:32] = buffer[20:24]
    FSHReader.parse(bytes(buffer))


def scenario_parse_compressed_non_fsh():
    FSHReader.parse(QFS.encode(bytes(range(48))))


def scenario_first_width_of_other_magic_and_none():
    other = build_fsh(image(0x7F, 5, 1, bytes(15)), magic=0x34363247)
    return [FSHReader.first_width(other), FSHReader.first_width(None), FSHReader.first_width(b"SHPI")]


def scenario_decode_entry_shorter_than_its_header():
    decodeFSH(build_fsh(b"\x7f\x00\x00\x00"))
