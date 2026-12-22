"""QFS / RefPack codec: the native module when built, else Python. Bad input gives None, never an exception."""
from __future__ import annotations

try:
    import sc4pimx_qfs as _native
except ImportError:
    _native = None
QFS_BACKEND = "python" if _native is None else "rust"


def is_qfs_compressed(buffer: bytes) -> bool:
    return len(buffer) >= 2 and buffer[0] & 0xFE == 0x10 and buffer[1] == 0xFB


def decode(buffer: bytes) -> bytes | None:
    try:
        return _decode(buffer) if _native is None else _native.decode(bytes(buffer))
    except Exception:
        return None


def decode_head(buffer: bytes, nbytes: int) -> bytes | None:
    """First nbytes (fewer for a shorter stream) without decoding the rest."""
    try:
        return None if nbytes < 0 else _decode(buffer, nbytes)
    except Exception:
        return None


def encode(buffer: bytes) -> bytes | None:
    """Without the 4-byte compressed-size prefix of a DBPF entry."""
    try:
        return _encode(buffer) if _native is None else _native.encode(bytes(buffer))
    except Exception:
        return None


def _decode(buffer, stop=None):
    data = bytes(buffer)
    end = len(data)
    if end < 5 or not is_qfs_compressed(data):
        return None
    size = data[2] << 16 | data[3] << 8 | data[4]
    pos = 8 if data[0] & 1 else 5
    if pos > end:
        return None
    out = bytearray(size if stop is None else min(size, stop))
    done = 0
    while True:
        control = data[pos]
        if control < 0x80:
            second = data[pos + 1]
            pos += 2
            literals = control & 3
            length = (control >> 2 & 7) + 3
            offset = ((control & 0x60) << 3) + second + 1
        elif control < 0xC0:
            second, third = data[pos + 1], data[pos + 2]
            pos += 3
            literals = second >> 6
            length = (control & 0x3F) + 4
            offset = ((second & 0x3F) << 8) + third + 1
        elif control < 0xE0:
            second, third, fourth = data[pos + 1], data[pos + 2], data[pos + 3]
            pos += 4
            literals = control & 3
            length = ((control & 0x0C) << 6) + fourth + 5
            offset = ((control & 0x10) << 12) + (second << 8) + third + 1
        else:
            pos += 1
            literals = ((control & 0x1F) << 2) + 4 if control < 0xFC else control & 3
            length = 0
        if literals:
            if pos + literals > end or done + literals + length > size:
                return None
            out[done:done + literals] = data[pos:pos + literals]
            pos += literals
            done += literals
        if length:
            if offset > done or done + length > size:
                return None
            source = done - offset
            if offset >= length:
                out[done:done + length] = out[source:source + length]
            else:  # overlapping copy: the last `offset` bytes repeat
                out[done:done + length] = (out[source:done] * (length // offset + 1))[:length]
            done += length
        elif control >= 0xFC:
            if done != size:
                return None
            return bytes(out if stop is None else out[:stop])
        if stop is not None and done >= stop:
            return bytes(out[:stop])


def _literal_runs(out, data, start, end):
    """Emit the whole groups of four of data[start:end]; return where the 0..3 left over begin."""
    stop = end - (end - start) % 4
    for at in range(start, stop, 112):
        run = data[at:min(at + 112, stop)]
        out.append(0xE0 | (len(run) - 4) >> 2)
        out += run
    return stop


def _encode(buffer):
    data = bytes(buffer)
    size = len(data)
    if size > 0xFFFFFF:
        return None
    out = bytearray(b"\x10\xfb" + size.to_bytes(3, "big"))
    head = [-1] * 0x10000
    prev = [-1] * size
    pos = start = 0
    while pos <= size - 3:
        key = (data[pos] << 8 ^ data[pos + 1] << 4 ^ data[pos + 2]) & 0xFFFF
        candidate = head[key]
        best = offset = header = 0
        if candidate >= 0:
            floor = max(0, pos - 131072)
            limit = min(size - pos, 1028)
            prefix = data[pos:pos + 3]
            best_score = 1
            for _ in range(96):
                if candidate < floor:
                    break
                # Offsets only grow along a chain, so only a longer match can win.
                if data[candidate + best] == data[pos + best] and data.startswith(prefix, candidate):
                    length = 3
                    while length < limit and data[candidate + length] == data[pos + length]:
                        length += 1
                    distance = pos - candidate
                    cost = (2 if length <= 10 and distance <= 1024
                            else 3 if length <= 67 and distance <= 16384 else 4)
                    score = length - cost
                    if length > best and score >= best_score:
                        best, offset, header, best_score = length, distance, cost, score
                        if length == limit or length >= 256:
                            break
                candidate = prev[candidate]
        prev[pos] = head[key]
        head[key] = pos
        if not best:
            pos += 1
            continue
        start = _literal_runs(out, data, start, pos)
        count = pos - start
        back = offset - 1
        if header == 2:
            out += bytes((back >> 8 << 5 | (best - 3) << 2 | count, back & 0xFF))
        elif header == 3:
            out += bytes((0x80 | best - 4, count << 6 | back >> 8, back & 0xFF))
        else:
            extra = best - 5
            out += bytes((0xC0 | count | extra >> 8 << 2 | back >> 16 << 4, back >> 8 & 0xFF,
                          back & 0xFF, extra & 0xFF))
        out += data[start:pos]
        # Only the last 64 positions of a match are indexed.
        stop = min(pos + best, size - 2)
        for at in range(max(pos + 1, stop - 64), stop):
            key = (data[at] << 8 ^ data[at + 1] << 4 ^ data[at + 2]) & 0xFFFF
            prev[at] = head[key]
            head[key] = at
        pos += best
        start = pos
    start = _literal_runs(out, data, start, size)
    out.append(0xFC | size - start)
    out += data[start:]
    return bytes(out)
