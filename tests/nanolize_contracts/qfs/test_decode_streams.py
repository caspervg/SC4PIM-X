"""Hand-made QFS / RefPack streams with known outputs."""

import pytest

from sc4pimx import QFS


def header(size):
    return b"\x10\xfb" + size.to_bytes(3, "big")


def literal_runs(data):
    """Literal-run commands for *data*, whose length is a multiple of 4."""
    out = bytearray()
    for start in range(0, len(data), 112):
        chunk = data[start : start + 112]
        out.append(0xE0 + (len(chunk) - 4) // 4)
        out += chunk
    return bytes(out)


def numbered(length):
    """Bytes in which every 4-byte group differs, so a wrong copy offset shows."""
    return b"".join(i.to_bytes(4, "big") for i in range(length // 4))


@pytest.mark.parametrize(
    "buffer, expected",
    [
        (b"", False),
        (b"\x10", False),
        (b"\x10\xfb", True),
        (b"\x11\xfb", True),
        (b"\x10\xfb\x00\x00\x00\xfc", True),
        (b"\x10\xfa", False),
        (b"\x12\xfb", False),
        (b"\x90\xfb", False),
        (b"\xfb\x10", False),
        (b"\x09\x00\x00\x00\x10\xfb", False),
    ],
)
def test_is_qfs_compressed_looks_at_the_two_magic_bytes(buffer, expected):
    assert QFS.is_qfs_compressed(buffer) is expected


@pytest.mark.parametrize(
    "stream, expected",
    [
        pytest.param(header(0) + b"\xfc", b"", id="empty"),
        pytest.param(header(1) + b"\xfdA", b"A", id="one-final-literal"),
        pytest.param(header(2) + b"\xfeAB", b"AB", id="two-final-literals"),
        pytest.param(header(3) + b"\xffABC", b"ABC", id="three-final-literals"),
        pytest.param(header(4) + b"\xe0ABCD\xfc", b"ABCD", id="smallest-literal-run"),
        pytest.param(header(112) + b"\xfb" + bytes(range(112)) + b"\xfc", bytes(range(112)), id="largest-literal-run"),
        pytest.param(header(6) + b"\x03\x02abc\xfc", b"abcabc", id="copy-reaches-its-own-literals"),
        pytest.param(header(8) + b"\xe0abcd\x04\x03\xfc", b"abcdabcd", id="copy-without-overlap"),
        pytest.param(header(9) + b"\x15\x00a\xfc", b"a" * 9, id="one-byte-run"),
        pytest.param(header(13) + b"\x1f\x02abc\xfc", b"abcabcabcabca", id="overlapping-pattern"),
        pytest.param(b"\x11\xfb\x00\x00\x00\xaa\xbb\xcc\xfc", b"", id="extended-header-empty"),
        pytest.param(b"\x11\xfb\x00\x00\x02\xaa\xbb\xcc\xfeAB", b"AB", id="extended-header"),
        pytest.param(header(1) + b"\xfdAtrailing", b"A", id="bytes-after-the-stop-command"),
    ],
)
def test_decode_small_streams(stream, expected):
    assert QFS.decode(stream) == expected


def test_decode_largest_two_byte_copy():
    data = numbered(1024)
    # 3 literals, then 10 bytes from 1024 back.
    stream = header(1024 + 13) + literal_runs(data) + b"\x7f\xffxyz\xfc"

    assert QFS.decode(stream) == data + b"xyz" + data[3:13]


def test_decode_largest_three_byte_copy():
    data = numbered(16384)
    # No literals, 67 bytes from 16384 back.
    stream = header(16384 + 67) + literal_runs(data) + b"\xbf\x3f\xff\xfc"

    assert QFS.decode(stream) == data + data[:67]


def test_decode_largest_four_byte_copy():
    data = numbered(131072)
    # No literals, 1028 bytes from 131072 back.
    stream = header(131072 + 1028) + literal_runs(data) + b"\xdc\xff\xff\xff\xfc"

    assert QFS.decode(stream) == data + data[:1028]


@pytest.mark.parametrize(
    "stream",
    [
        pytest.param(header(0), id="no-stop-command"),
        pytest.param(header(4) + b"\xe0abcd", id="full-output-but-no-stop-command"),
        pytest.param(header(5) + b"\xe0abcd\xfc", id="output-shorter-than-declared"),
        pytest.param(header(3) + b"\xe0abcd\xfc", id="literal-run-past-declared-size"),
        pytest.param(header(1) + b"\xfeAB", id="final-literals-past-declared-size"),
        pytest.param(header(6) + b"\xe0abcd\x00\x00\xfc", id="copy-past-declared-size"),
        pytest.param(header(7) + b"\xe0abcd\x00\x04\xfc", id="copy-from-before-the-start"),
        pytest.param(header(3) + b"\x00", id="cut-two-byte-command"),
        pytest.param(header(4) + b"\x80\x00", id="cut-three-byte-command"),
        pytest.param(header(5) + b"\xc0\x00\x00", id="cut-four-byte-command"),
        pytest.param(header(4) + b"\xe0abc", id="cut-literal-run"),
        pytest.param(header(3) + b"\xffab", id="cut-final-literals"),
        pytest.param(header(6) + b"\x03\x00ab", id="cut-literals-of-a-copy"),
        pytest.param(b"\x11\xfb\x00\x00\x00\x00\x00", id="cut-extended-header"),
        pytest.param(b"\x12\xfb\x00\x00\x00\xfc", id="wrong-first-byte"),
        pytest.param(b"\x09\x00\x00\x00" + header(0) + b"\xfc", id="container-size-prefix-left-on"),
    ],
)
def test_decode_returns_none_for_an_invalid_stream(stream):
    assert QFS.decode(stream) is None


@pytest.mark.parametrize("buffer", [None, "\x10\xfb\x00\x00\x00\xfc"])
def test_decode_returns_none_for_input_that_is_not_bytes(buffer):
    assert QFS.decode(buffer) is None


@pytest.mark.parametrize("kind", [bytes, bytearray, memoryview])
def test_decode_takes_any_bytes_like_input_and_returns_bytes(kind):
    result = QFS.decode(kind(header(4) + b"\xe0ABCD\xfc"))

    assert isinstance(result, bytes)
    assert result == b"ABCD"
