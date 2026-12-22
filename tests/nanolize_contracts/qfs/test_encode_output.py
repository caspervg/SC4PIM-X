"""Exact compressed streams, input kinds and the size limit of the encoder."""

import pytest

from sc4pimx import QFS


@pytest.mark.parametrize(
    "payload, stream",
    [
        pytest.param(b"", "10fb000000fc", id="empty"),
        pytest.param(b"a", "10fb000001fd61", id="one-byte"),
        pytest.param(b"ab", "10fb000002fe6162", id="two-bytes"),
        pytest.param(b"abc", "10fb000003ff616263", id="three-bytes"),
        pytest.param(b"abcd", "10fb000004e061626364fc", id="four-bytes"),
        pytest.param(b"abcde", "10fb000005e061626364fd65", id="five-bytes"),
        pytest.param(b"abcabcabcabc", "10fb00000c1b02616263fc", id="two-byte-copy"),
        pytest.param(b"a" * 12, "10fb00000c87400061fc", id="three-byte-copy"),
        pytest.param(b"a" * 2000, "10fb0007d0cd0000ff61cc0000c6fc", id="four-byte-copies"),
        pytest.param(b"hello world, hello world!", "10fb000019e268656c6c6f20776f726c642c87400c20fd21", id="text"),
        pytest.param(bytes(range(112)), "10fb000070fb" + bytes(range(112)).hex() + "fc", id="one-full-literal-run"),
        pytest.param(
            bytes(range(113)), "10fb000071fb" + bytes(range(112)).hex() + "fd70", id="literal-run-and-one-left-over"
        ),
        pytest.param(
            bytes(range(116)),
            "10fb000074fb" + bytes(range(112)).hex() + "e0" + bytes(range(112, 116)).hex() + "fc",
            id="two-literal-runs",
        ),
    ],
)
def test_encode_writes_the_expected_stream(payload, stream):
    assert QFS.encode(payload) == bytes.fromhex(stream)


@pytest.mark.parametrize("kind", [bytearray, memoryview])
def test_encode_takes_any_bytes_like_input(kind):
    result = QFS.encode(kind(b"abcabcabcabc"))

    assert isinstance(result, bytes)
    assert result == bytes.fromhex("10fb00000c1b02616263fc")


@pytest.mark.parametrize("buffer", [None, "abc"])
def test_encode_returns_none_for_input_that_is_not_bytes(buffer):
    assert QFS.encode(buffer) is None


def test_encode_accepts_up_to_the_three_byte_size_and_refuses_one_more():
    largest = bytes(0xFFFFFF)

    encoded = QFS.encode(largest)

    assert encoded[:5] == b"\x10\xfb\xff\xff\xff"
    assert QFS.decode(encoded) == largest
    assert QFS.encode(bytes(0x1000000)) is None
    # A refusal leaves the codec usable.
    assert QFS.encode(b"abc") == b"\x10\xfb\x00\x00\x03\xffabc"
