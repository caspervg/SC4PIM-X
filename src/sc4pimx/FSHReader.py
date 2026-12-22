"""FSH (Maxis texture) files: parsing and conversion of bitmaps to RGBA8."""
from __future__ import annotations

import struct
from dataclasses import dataclass
from typing import NamedTuple, Optional

import numpy as np

from . import QFS


class Bitmap(NamedTuple):
    code: int
    width: int
    height: int
    mip_level: int
    data: bytes


@dataclass
class Entry:
    name: str
    format_code: int
    width: int
    height: int
    mip_count: int
    bitmaps: list
    label: str = ""


@dataclass
class FileHeader:
    magic: int
    size: int
    num_entries: int
    dir_id: int

    def is_valid(self) -> bool:
        return self.magic.to_bytes(4, "little") in (b"SHPI", b"G264", b"G266", b"G354")


@dataclass
class Record:
    header: FileHeader
    entries: list


def _require(data, size):
    if len(data) < size:
        raise ValueError("Read past end of buffer")


class FSHReader:
    CODE_32BIT = 0x7D
    CODE_24BIT = 0x7F
    CODE_4444 = 0x6D
    CODE_0565 = 0x78
    CODE_1555 = 0x7E
    CODE_DXT1 = 0x60
    CODE_DXT3 = 0x61
    CODE_DXT5 = 0x62

    @staticmethod
    def first_width(buffer: bytes) -> Optional[int]:
        """From the headers only, decoding no more of a QFS stream than they need."""
        try:
            if QFS.is_qfs_compressed(buffer):
                head = QFS.decode_head(buffer, 64)  # enough unless the directory is long
                end = struct.unpack_from("<I", head, 20)[0] + 8
                buffer = head if end <= len(head) else QFS.decode_head(buffer, end)
            if buffer and buffer[:4] == b"SHPI":
                return struct.unpack_from("<H", buffer, struct.unpack_from("<I", buffer, 20)[0] + 4)[0]
        except (struct.error, TypeError):
            pass
        return None

    @staticmethod
    def parse(buffer: bytes) -> Record:
        if len(buffer) < 16:
            raise ValueError("Buffer too small for FSH header")
        if QFS.is_qfs_compressed(buffer):
            buffer = QFS.decode(buffer)
            if buffer is None:
                raise ValueError("Failed to decompress FSH payload: Invalid QFS stream")
        _require(buffer, 16)
        header = FileHeader(*struct.unpack_from("<4I", buffer))
        if not header.is_valid():
            raise ValueError("Invalid FSH header")
        count = header.num_entries
        _require(buffer, 16 + 8 * count)
        directory = [struct.unpack_from("<4sI", buffer, 16 + 8 * i) for i in range(count)]
        ends = [offset for _, offset in directory[1:]] + [len(buffer)]
        entries = [FSHReader._entry(buffer, name, start, end) for (name, start), end in zip(directory, ends)]
        return Record(header, entries)

    @staticmethod
    def _entry(buffer, name, start, end):
        if start >= len(buffer) or start >= end:
            raise ValueError("Invalid FSH directory offsets")
        data = buffer[start:end]
        _require(data, 16)
        code = data[0] & 0x7F
        block_size = int.from_bytes(data[1:4], "big")
        width, height = struct.unpack_from("<2H", data, 4)
        mip_count = data[15] >> 4
        entry = Entry(name.decode("utf-8", "ignore").split("\x00")[0], code, width, height, mip_count, [])
        pos = 16
        for mip in range(mip_count + 1):
            w, h = max(1, width >> mip), max(1, height >> mip)
            if code in (FSHReader.CODE_DXT1, FSHReader.CODE_DXT3) and (w % 4 or h % 4):
                break
            size = FSHReader._expected_data_size(code, w, h)
            _require(data, pos + size)
            entry.bitmaps.append(Bitmap(code, w, h, mip, data[pos:pos + size]))
            pos += size
        attachment = start + block_size
        if block_size and attachment + 4 < end:
            tail = buffer[attachment:end]
            if len(tail) >= 5 and tail[0] == 0x70:
                entry.label = tail[4:].split(b"\x00")[0].decode("utf-8", "ignore")
        return entry

    @staticmethod
    def _expected_data_size(code: int, width: int, height: int) -> int:
        """0 for an unsupported format."""
        if code in (FSHReader.CODE_DXT1, FSHReader.CODE_DXT3, FSHReader.CODE_DXT5):
            return (width + 3) // 4 * ((height + 3) // 4) * (8 if code == FSHReader.CODE_DXT1 else 16)
        return width * height * {FSHReader.CODE_32BIT: 4, FSHReader.CODE_24BIT: 3, FSHReader.CODE_4444: 2,
                                 FSHReader.CODE_0565: 2, FSHReader.CODE_1555: 2}.get(code, 0)

    @staticmethod
    def convert_to_rgba8(bitmap: Bitmap) -> bytes:
        code, width, height, data = bitmap.code, bitmap.width, bitmap.height, bitmap.data
        if width == 0 or height == 0:
            raise ValueError("Invalid bitmap dimensions")
        expected = FSHReader._expected_data_size(code, width, height)
        if not expected:
            raise ValueError(f"Unsupported format code: {code}")
        if len(data) != expected:
            raise ValueError(f"Bitmap data size mismatch (expected {expected}, got {len(data)})")
        if code == FSHReader.CODE_32BIT:
            return np.frombuffer(data, np.uint8).reshape(-1, 4)[:, [2, 1, 0, 3]].tobytes()
        if code == FSHReader.CODE_24BIT:
            out = np.full((width * height, 4), 255, np.uint8)
            out[:, :3] = np.frombuffer(data, np.uint8).reshape(-1, 3)[:, ::-1]
            return out.tobytes()
        if code in _PACKED_CHANNELS:
            values = np.frombuffer(data, "<u2")
            out = np.full((width * height, 4), 255, np.uint8)
            for channel, (shift, bits) in enumerate(_PACKED_CHANNELS[code]):
                value = values >> shift & (1 << bits) - 1
                # Widen to 8 bits by repeating the high bits.
                out[:, channel] = value * 255 if bits == 1 else value << 8 - bits | value >> 2 * bits - 8
            return out.tobytes()
        if width % 4 or height % 4:
            raise ValueError("DXT dimensions must be multiple of 4")
        return _decode_dxt(code, width, height, data)


# (shift, bits) of R, G, B and, where stored, A in a 16-bit pixel.
_PACKED_CHANNELS = {
    FSHReader.CODE_4444: ((8, 4), (4, 4), (0, 4), (12, 4)),
    FSHReader.CODE_0565: ((11, 5), (5, 6), (0, 5)),
    FSHReader.CODE_1555: ((10, 5), (5, 5), (0, 5), (15, 1)),
}


def _decode_dxt(code, width, height, data):
    blocks = np.frombuffer(data, np.uint8).reshape(-1, 8 if code == FSHReader.CODE_DXT1 else 16)
    count = len(blocks)
    colour = blocks[:, -8:]
    ends = colour[:, :4].view("<u2").astype(np.int32)
    r, g, b = ends >> 11, ends >> 5 & 63, ends & 31
    rgb = np.stack((r << 3 | r >> 2, g << 2 | g >> 4, b << 3 | b >> 2), axis=2)
    low, high = rgb[:, 0], rgb[:, 1]
    # DXT1 with c0 <= c1 has three colours and transparent black.
    four = (ends[:, 0] > ends[:, 1]) | (code != FSHReader.CODE_DXT1)
    palette = np.full((count, 4, 4), 255, np.uint8)
    palette[:, 0, :3] = low
    palette[:, 1, :3] = high
    palette[:, 2, :3] = np.where(four[:, None], (2 * low + high) // 3, (low + high) // 2)
    palette[:, 3, :3] = np.where(four[:, None], (low + 2 * high) // 3, 0)
    palette[:, 3, 3] = four * 255
    selectors = colour[:, 4:].view("<u4") >> np.arange(0, 32, 2) & 3
    pixels = palette[np.arange(count)[:, None], selectors]
    if code == FSHReader.CODE_DXT3:
        pixels[:, 0::2, 3] = (blocks[:, :8] & 15) * 17
        pixels[:, 1::2, 3] = (blocks[:, :8] >> 4) * 17
    elif code == FSHReader.CODE_DXT5:
        a0, a1 = blocks[:, :1].astype(np.int32), blocks[:, 1:2].astype(np.int32)
        six, four_steps = np.arange(1, 7), np.arange(1, 5)
        ramp6 = ((7 - six) * a0 + six * a1) // 7
        ramp4 = np.concatenate((((5 - four_steps) * a0 + four_steps * a1) // 5,
                                np.zeros_like(a0), np.full_like(a0, 255)), axis=1)
        levels = np.concatenate((a0, a1, np.where(a0 > a1, ramp6, ramp4)), axis=1)
        indices = blocks[:, :8].view("<u8") >> np.arange(16, 64, 3, dtype=np.uint64) & np.uint64(7)
        pixels[:, :, 3] = np.take_along_axis(levels, indices.astype(np.intp), axis=1)
    image = pixels.reshape(height // 4, width // 4, 4, 4, 4).transpose(0, 2, 1, 3, 4)
    return image.tobytes()
