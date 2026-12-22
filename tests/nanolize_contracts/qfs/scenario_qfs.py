import random

from sc4pimx import QFS


def shown(value):
    return None if value is None else value.hex()


def scenario_encode_short_repeats():
    payloads = [b"aaa", b"aaaa", b"aaaaaaa", b"abababab", b"xyzxyzq", b"A" * 11, b"A" * 68, b"A" * 1029, b"A" * 1033]
    return [shown(QFS.encode(payload)) for payload in payloads]


def scenario_encode_repeat_beyond_1024_bytes():
    rng = random.Random(11)
    block = bytes(rng.randrange(256) for _ in range(40))
    filler = bytes(rng.randrange(256) for _ in range(1100))
    encoded = QFS.encode(block + filler + block)
    return [len(encoded), shown(encoded[-48:]), QFS.decode(encoded) == block + filler + block]


def scenario_encode_repeat_beyond_16384_bytes():
    rng = random.Random(12)
    block = bytes(rng.randrange(256) for _ in range(40))
    filler = bytes(rng.randrange(256) for _ in range(17000))
    encoded = QFS.encode(block + filler + block)
    return [len(encoded), shown(encoded[-48:]), QFS.decode(encoded) == block + filler + block]


def scenario_encode_small_alphabet():
    rng = random.Random(13)
    return shown(QFS.encode(bytes(rng.randrange(3) for _ in range(300))))


def scenario_decode_every_prefix_of_a_stream():
    stream = b"\x10\xfb\x00\x00\x0e\xe0abcd\x0d\x04e\xffxyz"
    return [shown(QFS.decode(stream[:end])) for end in range(len(stream) + 1)]


def scenario_decode_head_on_every_prefix_of_a_stream():
    stream = b"\x10\xfb\x00\x00\x0e\xe0abcd\x0d\x04e\xffxyz"
    return [[shown(QFS.decode_head(stream[:end], n)) for n in (0, 1, 5, 14)] for end in range(len(stream) + 1)]


def scenario_is_qfs_compressed_first_byte_values():
    return [first for first in range(256) if QFS.is_qfs_compressed(bytes((first, 0xFB)))]


def scenario_memoryview_inputs():
    stream = memoryview(b"\x10\xfb\x00\x00\x04\xe0ABCD\xfc")
    return [
        QFS.is_qfs_compressed(stream),
        shown(QFS.decode(stream)),
        shown(QFS.decode_head(stream, 3)),
        shown(QFS.encode(memoryview(b"ABCD"))),
    ]
