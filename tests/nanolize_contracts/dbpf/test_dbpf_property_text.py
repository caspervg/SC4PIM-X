import struct
import xml.dom.minidom

import pytest

from sc4pimx.SC4Data import ConvertAPropToReadable, CreateAPropFromString
from sc4pimx.SC4DataFunctions import readPropertyDef
from sc4pimx.SC4DatTools import CreateAProp, SC4Entry, SC4Exemplar


def definition(prop_id=0x100, kind="Uint32", count=1, extra="", children=""):
    xml_text = '<PROPERTY Name="N" ID="0x%08x" Type="%s" Count="%d" %s>%s</PROPERTY>' % (
        prop_id, kind, count, extra, children)
    return readPropertyDef(xml.dom.minidom.parseString(xml_text).documentElement)


def parsed(line, prop_id=0x100):
    """The property object that a text exemplar with this one line holds."""
    body = ("EQZT1###\r\nParentCohort=Key:{0x0,0x0,0x0}\r\nPropCount=0x00000001\r\n%s\r\n" % line).encode()
    entry = SC4Entry(struct.pack("<IIIII", 0x6534284A, 1, 2, 0, len(body)), 0, "x.dat")
    entry.content = body
    return SC4Exemplar(entry, None).GetPropObject(prop_id)


@pytest.mark.parametrize("kind, count, values, text", [
    ("Uint32", 1, [5], 'Uint32:0:(0x00000005)'),
    ("Uint32", 1, [], 'Uint32:0:()'),
    ("Uint32", 1, [5, 6], 'Uint32:2:(0x00000005,0x00000006)'),
    ("Uint32", 2, [5], 'Uint32:1:(0x00000005)'),
    ("Uint8", 1, [-1], 'Uint8:0:(0xff)'),
    ("Sint64", 1, [-1], 'Sint64:0:(0xffffffffffffffff)'),
    ("Sint32", 1, [-2], 'Sint32:0:(0xfffffffe)'),
    ("Float32", 3, [1, 2.5, -0.5], 'Float32:3:(1.00000000,2.50000000,-0.50000000)'),
    ("Bool", 2, [1, 0], 'Bool:2:(True,False)'),
    ("String", 1, ["a b"], 'String:0:("a b")'),
])
def test_create_a_prop(kind, count, values, text):
    assert CreateAProp(definition(kind=kind, count=count), values) == '0x00000100:{"N"}=' + text


@pytest.mark.parametrize("kind, count, value, text", [
    ("Uint32", 1, "7", 'Uint32:0:(7)'),
    ("Uint32", 1, "", 'Uint32:0:()'),
    ("Uint32", 1, "1,,2, ", 'Uint32:2:(1,2)'),
    ("Uint32", 3, "7", 'Uint32:1:(7)'),
    ("Uint32", 1, 12, 'Uint32:0:(12)'),
    ("Bool", 4, "true,FALSE,0x0,3", 'Bool:4:(True,False,False,True)'),
    ("String", 1, "a,,b", 'String:1:("a,,b")'),
    ("String", 1, b"caf\xc3\xa9", 'String:1:("caf\u00e9")'),
])
def test_create_a_prop_from_a_string(kind, count, value, text):
    assert CreateAPropFromString(definition(kind=kind, count=count), value) == '0x00000100:{"N"}=' + text


@pytest.mark.parametrize("line, kind, extra, text", [
    ('Uint32:2:{1,20}', "Uint32", "", "1 20"),
    ('Uint32:2:{1,20}', "Uint32", 'ShowAsHex="Y"', "0x00000001 0x00000014"),
    ('Sint32:0:{-3}', "Sint32", "", "-3"),
    ('Sint32:0:{-3}', "Sint32", 'ShowAsHex="Y"', "0xfffffffd"),
    ('Sint64:0:{-3}', "Sint64", 'ShowAsHex="Y"', "0xfffffffffffffffd"),
    ('Bool:2:{True,False}', "Bool", "", "True False"),
    ('Float32:2:{0.25,3}', "Float32", "", "0.25 3.0"),
    ('String:1:{"hi there"}', "String", "", "hi there"),
    ('Uint32:0:{}', "Uint32", "", ""),
])
def test_a_property_is_shown_by_its_type(line, kind, extra, text):
    prop = parsed('0x00000100:{"N"}=' + line)

    assert ConvertAPropToReadable(prop, definition(kind=kind, extra=extra)) == text


def test_named_options_and_column_labels_replace_values():
    options = '<OPTION Value="1" Name="One"/><OPTION Value="COL:1" Name="Second"/>'
    prop = parsed('0x00000100:{"N"}=Uint32:2:{1,2}')

    assert ConvertAPropToReadable(prop, definition(children=options)) == "One Second:2"


def test_a_lot_object_is_shown_field_by_field():
    values = "1,0x10,2,0x00180000,0,0xfff00000,0x00010000,0,0x00020000,0x00030000,0,5,0xabc"
    prop = parsed('0x88edc900:{"N"}=Uint32:13:{%s}' % values, 0x88EDC900)

    assert ConvertAPropToReadable(prop, definition(0x88EDC900)) == (
        "Type: Prop - LOD: med only - Orientation: North"
        " - X Pos: 1 / 8.000 - Z Pos: 0 / 0.000 - Y Pos: -1 / 0.000"
        " - xmin: 1.000 - ymin: 0.000 - xmax: 2.000 - ymax: 3.000"
        " - Usage: 0x00000000 - ObjectID: 0x00000005 - RefID: 0x00000abc")
