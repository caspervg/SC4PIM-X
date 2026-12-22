"""decode_head: the first bytes of a stream, without reading the rest of it."""

import pytest

from sc4pimx import QFS


def header(size):
    return b"\x10\xfb" + size.to_bytes(3, "big")


# A literal run, a copy that carries one literal, and a stop command with three.
STREAM = header(14) + b"\xe0abcd\x0d\x04e\xffxyz"
PLAIN = b"abcdeabcdeaxyz"


@pytest.mark.parametrize("nbytes", [0, 1, 3, 4, 5, 10, 11, 12, 13, 14, 15, 0x1000000])
def test_head_is_the_start_of_the_whole_output(nbytes):
    result = QFS.decode_head(STREAM, nbytes)

    assert isinstance(result, bytes)
    assert result == PLAIN[:nbytes]


@pytest.mark.parametrize("nbytes", [-1, -100])
def test_negative_length_returns_none(nbytes):
    assert QFS.decode_head(STREAM, nbytes) is None


def test_head_ends_at_a_literal_run_when_nothing_follows_it():
    cut = header(8) + b"\xe0abcd"

    assert QFS.decode_head(cut, 3) == b"abc"
    assert QFS.decode_head(cut, 4) == b"abcd"
    assert QFS.decode_head(cut, 5) is None
    assert QFS.decode(cut) is None


def test_head_ends_inside_a_copy_when_nothing_follows_it():
    cut = header(100) + b"\xe0abcd\x00\x03"

    assert QFS.decode_head(cut, 5) == b"abcda"
    assert QFS.decode_head(cut, 7) == b"abcdabc"
    assert QFS.decode_head(cut, 8) is None


def test_head_of_the_largest_declared_size():
    cut = header(0xFFFFFF) + b"\xe0abcd"

    assert QFS.decode_head(cut, 2) == b"ab"


def test_head_skips_the_extended_header():
    stream = b"\x11\xfb\x00\x00\x04\xaa\xbb\xcc\xe0abcd\xfc"

    assert QFS.decode_head(stream, 2) == b"ab"


@pytest.mark.parametrize(
    "stream",
    [
        pytest.param(b"", id="empty"),
        pytest.param(b"\x10\xfa\x00\x00\x04\xe0abcd\xfc", id="wrong-magic"),
        pytest.param(header(4) + b"\xfc", id="stops-before-the-declared-size"),
        pytest.param(header(8) + b"\xe0abc", id="cut-literal-run"),
        pytest.param(header(3) + b"\xe0abcd\xfc", id="literal-run-past-declared-size"),
        pytest.param(header(8) + b"\x00\x00\xfc", id="copy-from-before-the-start"),
        pytest.param(None, id="not-bytes"),
    ],
)
def test_head_returns_none_when_the_stream_fails_before_the_head_is_complete(stream):
    assert QFS.decode_head(stream, 2) is None


def test_head_takes_a_bytearray_and_leaves_later_calls_unchanged():
    buffer = bytearray(STREAM)

    assert QFS.decode_head(buffer, 6) == b"abcdea"
    assert QFS.decode_head(buffer, 6) == b"abcdea"
    assert QFS.decode(buffer) == PLAIN
    assert buffer == STREAM
