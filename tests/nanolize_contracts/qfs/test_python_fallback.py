"""The codec when the native extension, or wx, cannot be imported."""

import random
import runpy
import sys

from sc4pimx import QFS


def load_without(*blocked):
    """Run the codec module afresh while importing any of *blocked* fails."""
    saved = {name: sys.modules[name] for name in blocked if name in sys.modules}
    sys.modules.update(dict.fromkeys(blocked))
    try:
        return runpy.run_module("sc4pimx.QFS")
    finally:
        for name in blocked:
            del sys.modules[name]
        sys.modules.update(saved)


def test_python_fallback_without_the_native_codec():
    codec = load_without("sc4pimx_qfs")

    assert codec["QFS_BACKEND"] == "python"
    assert codec["encode"](b"") == bytes.fromhex("10fb000000fc")
    assert codec["encode"](b"abc") == bytes.fromhex("10fb000003ff616263")
    assert codec["encode"](bytearray(b"abcabcabcabc")) == bytes.fromhex("10fb00000c1b02616263fc")
    assert codec["encode"](b"a" * 2000) == bytes.fromhex("10fb0007d0cd0000ff61cc0000c6fc")
    assert codec["decode"](bytes.fromhex("10fb00000c1b02616263fc")) == b"abcabcabcabc"
    assert codec["decode_head"](bytes.fromhex("10fb00000c1b02616263fc"), 5) == b"abcab"
    assert codec["is_qfs_compressed"](b"\x10\xfb") is True
    assert codec["decode"](b"\x10\xfb\x00\x00\x04\xfc") is None
    assert codec["decode"](None) is None
    assert codec["encode"](None) is None
    assert codec["encode"]("abc") is None
    assert codec["encode"](bytes(0x1000000)) is None


def test_python_fallback_agrees_with_the_default_codec():
    codec = load_without("sc4pimx_qfs")
    rng = random.Random(0x5C4)
    block = bytes(rng.randrange(256) for _ in range(1500))
    far = bytes(rng.randrange(256) for _ in range(20000))
    payloads = [
        block,
        # Repeats that are near, more than 1024 back and more than 16384 back.
        block[:200] * 4,
        block + block,
        block + far + block,
        bytes(rng.randrange(4) for _ in range(5000)),
    ]

    for payload in payloads:
        encoded = codec["encode"](payload)
        assert encoded == QFS.encode(payload)
        assert codec["decode"](encoded) == payload
        assert QFS.decode(encoded) == payload


def test_codec_loads_and_works_without_wx():
    codec = load_without("wx")

    encoded = codec["encode"](b"abcabcabcabc")

    assert encoded == bytes.fromhex("10fb00000c1b02616263fc")
    assert codec["decode"](encoded) == b"abcabcabcabc"
    assert codec["decode_head"](encoded, 4) == b"abca"
