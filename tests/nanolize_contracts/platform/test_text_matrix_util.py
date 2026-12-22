import struct
from xml.parsers.expat import ExpatError

import numpy
import pytest

from sc4pimx import SC4Matrix, textutil, util
from sc4pimx.SC4DatTools import SC4Entry

XML = '<?xml version="1.0" encoding="UTF-8"?><p Name="%s"/>'


@pytest.mark.parametrize(
    "data, name",
    [
        ((XML % "Friedrichstraße").encode("utf-8"), "Friedrichstraße"),
        ((XML % "Friedrichstraße €").encode("cp1252"), "Friedrichstraße €"),
        (bytearray((XML % "é").encode("cp1252")), "é"),
        (memoryview((XML % "é").encode("utf-8")), "é"),
        ((XML % "X").encode("ascii").replace(b"X", b"\x81"), "\x81"),
        ('<p Name="Straße"/>', "Straße"),
    ],
)
def test_sc4_xml_is_parsed_whatever_its_8bit_encoding(data, name):
    document = textutil.parse_sc4_xml(data)

    assert document.documentElement.getAttribute("Name") == name


@pytest.mark.parametrize("data", [b"", b"<p>", "not xml"])
def test_text_that_is_not_xml_is_rejected(data):
    with pytest.raises(ExpatError):
        textutil.parse_sc4_xml(data)


@pytest.mark.parametrize(
    "data, text",
    [
        (b"", ""),
        (b"H\x00i\x00", "Hi"),
        (b"\xac\x20", "€"),
        (b"abc", "abc"),
        (b"\xe9", "é"),
        (b"\x00\xd8", "\x00\xd8"),
    ],
)
def test_sc4_text_is_utf16_or_else_latin1(data, text):
    assert textutil.decode_sc4_text(data) == text


def test_sc4_text_encodes_as_utf16_little_endian():
    assert textutil.encode_sc4_text("") == b""
    assert textutil.encode_sc4_text("A€") == b"A\x00\xac\x20"
    assert textutil.decode_sc4_text(textutil.encode_sc4_text("Straße \U0001F3E0")) == "Straße \U0001F3E0"


@pytest.mark.parametrize(
    "value, text",
    [
        (None, ""),
        ("", ""),
        ("é", "é"),
        (b"caf\xe9", "café"),
        (bytearray(b"\x80"), "\x80"),
        (memoryview(b"ab"), "ab"),
        (0, "0"),
    ],
)
def test_string_property_payloads_become_text(value, text):
    assert textutil.decode_sc4_string_prop(value) == text


@pytest.mark.parametrize(
    "plain, escaped",
    [("", ""), ("abc", "abc"), ("a\nb\t", "a\\nb\\t"), ("é€", "\\xe9\\u20ac"), ("C:\\x", "C:\\\\x")],
)
def test_unicode_escapes_encode_and_decode(plain, escaped):
    assert textutil.encode_unicode_escape(plain) == escaped
    assert textutil.decode_unicode_escape(escaped) == plain


def ltext_entry(path, payload):
    path.write_bytes(b"pad!" + payload)
    return SC4Entry(struct.pack("<IIIII", 0x2026960B, 1, 2, 4, len(payload)), 0, str(path))


def test_ltext_is_read_after_its_four_byte_header_and_kept(tmp_path):
    path = tmp_path / "t.dat"
    entry = ltext_entry(path, b"\x02\x00\x00\x10" + "Hi".encode("utf-16-le"))

    assert textutil.read_ltext(entry) == "Hi"
    path.unlink()
    assert textutil.read_ltext(entry) == "Hi"


def test_ltext_that_is_missing_or_unreadable_gives_none(tmp_path):
    path = tmp_path / "t.dat"
    entry = ltext_entry(path, b"\x00\x00\x00\x10")
    assert textutil.read_ltext(None) is None
    path.unlink()
    assert textutil.read_ltext(entry) is None

    assert textutil.read_ltext(ltext_entry(path, b"\x00\x00\x00\x10")) == ""


def close(actual, expected):
    numpy.testing.assert_allclose(actual, numpy.asarray(expected, dtype=float), rtol=0, atol=1e-12)


def test_identity_is_a_fresh_copy_each_time():
    first = SC4Matrix.identity()
    close(first, numpy.eye(4))
    first[0, 0] = 9

    close(SC4Matrix.identity(), numpy.eye(4))


def test_translate_and_scale():
    close(SC4Matrix.translate(1, 2, 3), [[1, 0, 0, 1], [0, 1, 0, 2], [0, 0, 1, 3], [0, 0, 0, 1]])
    close(SC4Matrix.scale(2, 3, 4), numpy.diag([2, 3, 4, 1]))
    close(SC4Matrix.translate(1, 2, 3) @ SC4Matrix.scale(2, 2, 2) @ [1, 1, 1, 1], [3, 4, 5, 1])
    close(SC4Matrix.translate(0, 0, 0), numpy.eye(4))


@pytest.mark.parametrize(
    "rotation, source, target",
    [
        (SC4Matrix.rotate_x, (0, 1, 0), (0, 0, 1)),
        (SC4Matrix.rotate_y, (0, 0, 1), (1, 0, 0)),
        (SC4Matrix.rotate_z, (1, 0, 0), (0, 1, 0)),
    ],
    ids=["x", "y", "z"],
)
def test_a_quarter_turn_follows_the_right_hand_rule(rotation, source, target):
    close(rotation(90) @ [*source, 1], [*target, 1])
    close(rotation(-90) @ [*target, 1], [*source, 1])
    close(rotation(0), numpy.eye(4))


def test_rotation_about_an_arbitrary_axis():
    close(SC4Matrix.rotate(120, 1, 1, 1), [[0, 0, 1, 0], [1, 0, 0, 0], [0, 1, 0, 0], [0, 0, 0, 1]])
    close(SC4Matrix.rotate(37, 0, 0, 5), SC4Matrix.rotate_z(37))
    close(SC4Matrix.rotate(37, 0, 2, 0), SC4Matrix.rotate_y(37))
    close(SC4Matrix.rotate(37, 3, 0, 0), SC4Matrix.rotate_x(37))
    close(SC4Matrix.rotate(90, 0, 0, 0), numpy.eye(4))
    close(SC4Matrix.rotate(90, 1e-13, 0, 0), numpy.eye(4))


def test_orthographic_projection():
    close(
        SC4Matrix.ortho(0, 4, 0, 2, 1, 3),
        [[0.5, 0, 0, -1], [0, 1, 0, -1], [0, 0, -1, -2], [0, 0, 0, 1]],
    )
    close(SC4Matrix.ortho(-1, 1, -1, 1, -1, 1), numpy.diag([1, 1, -1, 1]))


def test_normal_matrix_is_the_inverse_transpose_or_the_block_itself():
    close(SC4Matrix.normal_matrix(SC4Matrix.translate(5, 6, 7) @ SC4Matrix.scale(2, 4, 1)), numpy.diag([0.5, 0.25, 1]))
    shear = [[1, 1, 0, 0], [0, 1, 0, 0], [0, 0, 1, 0], [0, 0, 0, 1]]
    close(SC4Matrix.normal_matrix(shear), [[1, 0, 0], [-1, 1, 0], [0, 0, 1]])
    close(SC4Matrix.normal_matrix(SC4Matrix.scale(2, 3, 0)), numpy.diag([2, 3, 0]))


@pytest.mark.parametrize("x, y, expected", [(1, 2, -1), (2, 1, 1), (2, 2, 0), ("a", "b", -1), ("b", "a", 1)])
def test_basic_cmp(x, y, expected):
    assert util.basic_cmp(x, y) == expected


@pytest.mark.parametrize(
    "value, expected",
    [
        (0, 0),
        (0.2, 0.2),
        (8.25, 8.25),
        (15.5, 15.5),
        (15.9, 15.5),
        (16, 16),
        (16.25, 15.5),
        (16.5, 16.5),
        (31.9, 31.5),
        (32, 31.5),
        (32.5, 32.5),
    ],
)
def test_clamp_to_tile(value, expected):
    assert util.clamp_to_tile(value) == pytest.approx(expected)


def test_dict_wrapper_reads_and_writes_its_mapping():
    mapping = {"0x1A2B3C4D": 1, "a": {"b": 2}, 5: "five"}
    wrapper = util.DictWrapper(mapping)

    assert wrapper["0X1a2b3c4d"] == 1
    assert wrapper["a.b"] == 2
    assert wrapper[5] == "five"
    assert wrapper["missing"] == ""
    assert wrapper.a == {"b": 2}
    with pytest.raises(KeyError):
        wrapper[6]
    with pytest.raises(KeyError):
        wrapper["no.b"]
    with pytest.raises(AttributeError):
        wrapper.missing

    wrapper["new"] = 3
    wrapper.Name = "n"
    assert mapping["new"] == 3
    assert mapping["Name"] == "n"
    assert len(wrapper) == 5


def test_dict_wrapper_update_keys_values_and_text():
    wrapper = util.DictWrapper({})
    assert len(wrapper) == 0
    assert str(wrapper) == repr(wrapper) == "{}"

    wrapper.update(util.DictWrapper({"a": 1, "b": 2}))

    assert list(wrapper.keys()) == ["a", "b"]
    assert list(wrapper.values()) == [1, 2]
    assert str(wrapper) == repr(wrapper) == "{'a': 1, 'b': 2}"
