import random

from sc4pimx import QFS


def test_decode_head_returns_the_first_bytes():
    rng = random.Random(7)
    payload = b"SHPI" + bytes(rng.randrange(4) for _ in range(5000)) + b"Z" * 3000
    encoded = QFS.encode(payload)

    for nbytes in (0, 1, 24, 40, 4999, len(payload), len(payload) + 10):
        assert QFS.decode_head(encoded, nbytes) == payload[:nbytes]
    assert QFS.decode_head(encoded, -1) is None


def test_decode_head_stops_inside_the_final_literals():
    # The stop command of a 3-byte stream carries all 3 bytes.
    assert QFS.decode_head(QFS.encode(b"abc"), 1) == b"a"


def test_decode_head_stops_before_a_corrupt_tail():
    payload = bytes(range(256)) * 4
    encoded = QFS.encode(payload)
    # Without its stop command the stream is invalid, so only an early stop decodes it.
    truncated = encoded[:len(encoded) // 2]
    assert QFS.decode(truncated) is None
    assert QFS.decode_head(truncated, 32) == payload[:32]


def test_qfs_backend_attribute():
    assert QFS.QFS_BACKEND in ("rust", "python")
