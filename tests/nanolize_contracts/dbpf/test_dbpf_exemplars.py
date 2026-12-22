import struct
import xml.dom.minidom

import pytest

from sc4pimx.SC4DataFunctions import readPropertyDef
from sc4pimx.SC4DatTools import CreateAProp, Prop, SC4Entry, SC4Exemplar

COHORT_TGI = (0x05342861, 0x00000011, 0x00000022)
TGI = (0x6534284A, 0x00000001, 0x00000002)


def definition(prop_id, name, kind, count):
    xml_text = '<PROPERTY Name="%s" ID="0x%08x" Type="%s" Count="%d"/>' % (name, prop_id, kind, count)
    return readPropertyDef(xml.dom.minidom.parseString(xml_text).documentElement)


class LoadedData:
    """What an exemplar asks of the loaded plugins: property definitions and entries by TGI."""

    def __init__(self, *entries):
        self.entries = {entry.tgi: entry for entry in entries}
        self.problems = []
        defs = [definition(0x10, "Exemplar Type", "Uint32", 1), definition(0x20, "Exemplar Name", "String", 1),
                definition(0x100, "Scalar", "Uint32", 1), definition(0x101, "Pair", "Uint8", 2)]
        defs += [definition(0x88EDC900 + n, "LotObject", "Uint32", 13) for n in range(4)]
        self.properties = {d.ID: d for d in defs}

    def getEntry(self, t, g, i):
        return self.entries.get((t, g, i))

    def record_problem(self, entry, reason):
        self.problems.append((entry.tgi, reason))


def new_entry(body, tgi=TGI):
    entry = SC4Entry(struct.pack("<IIIII", tgi[0], tgi[1], tgi[2], 0, len(body)), 0, "x.dat")
    entry.content = entry.rawContent = body
    return entry


def text_body(lines, parent="0x00000000,0x00000000,0x00000000", signature="EQZT1###"):
    head = [signature, "ParentCohort=Key:{%s}" % parent, "PropCount=0x%08X" % len(lines)]
    return ("\r\n".join(head + lines) + "\r\n").encode("latin-1")


LINES = [
    '0x00000010:{"Exemplar Type"}=Uint32:0:{0x00000002}',
    '0x00000020:{"Exemplar Name"}=String:1:{"Town: Hall"}',
    '0x00000101:{"Pair"}=Uint8:2:{0x01,0xff}',
]


def test_a_text_exemplar_is_parsed_and_written_back_unchanged():
    body = text_body(LINES)
    exemplar = SC4Exemplar(new_entry(body), LoadedData())

    assert exemplar.GetProp(0x10) == [2]
    assert exemplar.GetProp(0x20) == ["Town: Hall"]
    assert exemplar.GetProp(0x101) == [1, 255]
    assert exemplar.GetProp(0x999) is None
    assert exemplar.modified is False
    assert exemplar.TextRep() == body
    assert exemplar.Rep() == body


def test_a_binary_exemplar_has_the_documented_layout_and_round_trips():
    data = LoadedData()
    exemplar = SC4Exemplar(new_entry(text_body(LINES, signature="EQZT1###")), data)
    binary = exemplar.BinaryRep()

    assert binary == (
        b"EQZB1###" + struct.pack("<IIII", 0, 0, 0, 3)
        + struct.pack("<IHHBI", 0x10, 0x0300, 0, 0, 2)
        + struct.pack("<IHHBI", 0x20, 0x0C00, 0x80, 0, 10) + b"Town: Hall"
        + struct.pack("<IHHBHH", 0x101, 0x0100, 0x80, 0, 2, 0) + b"\x01\xff"
    )
    again = SC4Exemplar(new_entry(binary), data)
    assert [again.GetProp(k) for k in (0x10, 0x20, 0x101)] == [[2], ["Town: Hall"], [1, 255]]
    assert again.Rep() == binary


def test_a_cohort_keeps_its_signature_letter():
    data = LoadedData()
    cohort = SC4Exemplar(new_entry(text_body([], signature="CQZT1###")), data)

    assert cohort.BinaryRep() == b"CQZB1###" + struct.pack("<IIII", 0, 0, 0, 0)
    assert cohort.TextRep() == text_body([], signature="CQZT1###")


@pytest.mark.parametrize("line, values", [
    ('0x00000100:{"n"}=Uint32:0:{-5}', [0]),
    ('0x00000100:{"n"}=Uint32:0:{4294967296}', [4294967295]),
    ('0x00000100:{"n"}=Uint8:2:{256,-1}', [255, 0]),
    ('0x00000100:{"n"}=Sint32:0:{0xffffffff}', [-1]),
    ('0x00000100:{"n"}=Sint32:2:{2147483648,-2147483649}', [2147483647, -2147483648]),
    ('0x00000100:{"n"}=Bool:3:{True,False,yes}', [True, False, False]),
    ('0x00000100:{"n"}=Float32:2:{Width: 0.5,-2}', [0.5, -2.0]),
    ('0x00000100:{"n"}=Uint32:2:{Width: 7,0A}', [7, 10]),
    ('0x00000100:{"n"}=Sint64:0:{-9}', [-9]),
    ('0x00000100:{"n"}=Uint32:0:{}', []),
])
def test_text_values_are_read_by_type_and_clamped_to_its_range(line, values):
    exemplar = SC4Exemplar(new_entry(text_body([line])), LoadedData())

    assert exemplar.GetProp(0x100) == values


def test_an_unreadable_text_line_is_skipped_but_refused_when_added():
    exemplar = SC4Exemplar(new_entry(text_body(["garbage", LINES[0]])), LoadedData())

    assert exemplar.GetProp(0x10) == [2]
    with pytest.raises(Exception):
        exemplar.AddTextProp("garbage")
    assert exemplar.GetProp(0x10) == [2]


def test_add_replace_and_remove_properties():
    data = LoadedData()
    exemplar = SC4Exemplar(new_entry(text_body([LINES[2]])), data)

    assert exemplar.AddTextProp(CreateAProp(data.properties[0x10], [2])) is True
    assert exemplar.modified is True
    exemplar.AddTextProp(CreateAProp(data.properties[0x101], [3, 4]))
    assert exemplar.GetProp(0x101) == [3, 4]
    assert exemplar.TextRep().decode().split("\r\n")[2:5] == [
        "PropCount=0x00000002",
        '0x00000010:{"Exemplar Type"}=Uint32:0:{0x00000002}',
        '0x00000101:{"Pair"}=Uint8:2:{0x03,0x04}',
    ]
    exemplar.RemoveProp(0x101)
    assert exemplar.GetProp(0x101) is None
    exemplar.RemoveProp(0x101)
    assert exemplar.GetProp(0x10) == [2]


def test_maj_stores_the_edit_in_the_entry_in_the_format_it_was_read():
    data = LoadedData()
    for body, start in ((text_body(LINES), b"EQZT1###"),
                        (SC4Exemplar(new_entry(text_body(LINES)), data).BinaryRep(), b"EQZB1###")):
        entry = new_entry(body)
        exemplar = SC4Exemplar(entry, data)
        exemplar.AddTextProp(CreateAProp(data.properties[0x101], [9, 8]))

        exemplar.Maj()

        assert exemplar.modified is False
        assert entry.dirty is True
        assert entry.content.startswith(start)
        assert entry.filesize == len(entry.content)
        assert SC4Exemplar(new_entry(entry.content), data).GetProp(0x101) == [9, 8]


def cohort_entry(lines):
    return new_entry(text_body(lines, signature="CQZT1###"), COHORT_TGI)


@pytest.mark.parametrize("key", [
    "0x00000011,0x00000022,0x05342861",  # Group, Instance, Type
    "0x05342861,0x00000011,0x00000022",  # written by older builds
])
def test_properties_are_inherited_from_the_parent_cohort(key):
    parent = cohort_entry([LINES[0], '0x00000100:{"Scalar"}=Uint32:0:{5}', '0x00000101:{"Pair"}=Uint8:2:{1,2}'])
    data = LoadedData(parent)
    child = SC4Exemplar(new_entry(text_body(['0x00000101:{"Pair"}=Uint8:2:{3,4}'], parent=key)), data)

    assert child.parentCohort == COHORT_TGI
    assert child.GetProp(0x100) == [5]
    assert child.GetProp(0x101) == [3, 4]
    assert child.GetPropObject(0x100).values == [5]
    assert child.GetPropObject(0x999) is None
    assert child.GetPropRange(0x100, 0x102) == {0x100: [5], 0x101: [3, 4]}
    assert child.GetPropRange(0x101, 0x101) == {}
    assert b"ParentCohort=Key:{0x00000011,0x00000022,0x05342861}" in child.TextRep()


def test_a_missing_parent_cohort_gives_no_inherited_value():
    child = SC4Exemplar(new_entry(text_body([], parent="0x11,0x22,0x05342861")), LoadedData())

    assert child.GetProp(0x10) is None


def test_a_detached_parse_uses_only_a_cohort_that_is_loaded():
    parent = cohort_entry(['0x00000100:{"Scalar"}=Uint32:0:{5}'])
    data = LoadedData(parent)
    body = text_body([], parent="0x11,0x22,0x05342861")

    assert SC4Exemplar(new_entry(body), data, detached=True).GetProp(0x100) is None
    assert SC4Exemplar(new_entry(body), data).GetProp(0x100) == [5]  # loads the cohort
    assert SC4Exemplar(new_entry(body), data, detached=True).GetProp(0x100) == [5]


@pytest.mark.parametrize("kind, is_t21", [(0x21, True), (2, False)])
def test_t21_is_told_by_the_exemplar_type(kind, is_t21):
    line = '0x00000010:{"Exemplar Type"}=Uint32:0:{%d}' % kind

    assert SC4Exemplar(new_entry(text_body([line])), LoadedData()).IsT21() is is_t21


def test_properties_of_an_unparsed_exemplar_type_are_not_read():
    lines = ['0x00000010:{"Exemplar Type"}=Uint32:0:{5}', '0x00000100:{"Scalar"}=Uint32:0:{5}']
    data = LoadedData(cohort_entry(lines[:1]))
    child = SC4Exemplar(new_entry(text_body(lines[1:], parent="0x11,0x22,0x05342861")), data)

    assert child.GetProp(0x100) is None


def test_a_truncated_binary_exemplar_keeps_the_complete_properties():
    data = LoadedData()
    binary = SC4Exemplar(new_entry(text_body(LINES)), data).BinaryRep()

    cut = SC4Exemplar(new_entry(binary[:-4]), data)

    assert cut.GetProp(0x10) == [2]
    assert cut.GetProp(0x20) == ["Town: Hall"]
    assert cut.GetProp(0x101) is None


@pytest.mark.parametrize("body, reason", [
    (b"????junk", "unrecognized body (8 bytes, magic b'????')"),
    (b"", "unrecognized body (0 bytes, magic b'')"),
])
def test_an_unrecognized_body_is_reported_and_has_no_properties(body, reason):
    data = LoadedData()

    exemplar = SC4Exemplar(new_entry(body), data)

    assert exemplar.GetProp(0x10) is None
    assert data.problems == [(TGI, reason)]


def test_reread_drops_unsaved_edits():
    data = LoadedData()
    entry = new_entry(text_body(LINES))
    exemplar = SC4Exemplar(entry, data)
    exemplar.RemoveProp(0x101)

    exemplar.Reread()

    assert exemplar.GetProp(0x101) == [1, 255]
    assert exemplar.modified is False


@pytest.mark.parametrize("renum, object_ids", [(False, [7, 9]), (True, [0, 1])])
def test_reindex_lot_config_closes_the_gaps(renum, object_ids):
    data = LoadedData()
    exemplar = SC4Exemplar(new_entry(text_body([])), data)
    for slot, object_id in ((1, 7), (3, 9)):
        row = [1] * 11 + [object_id, 100 + slot]
        exemplar.AddTextProp(CreateAProp(data.properties[0x88EDC900 + slot], row))

    exemplar.ReindexLotConfig(renum)

    rows = exemplar.GetPropRange(0x88EDC900, 0x88EDD000)
    assert sorted(rows) == [0x88EDC900, 0x88EDC901]
    assert [rows[k][11] for k in sorted(rows)] == object_ids
    assert [rows[k][12] for k in sorted(rows)] == [101, 103]


def test_an_array_under_a_scalar_definition_is_written_as_an_array(caplog):
    data = LoadedData()
    exemplar = SC4Exemplar(new_entry(text_body([])), data)
    exemplar.AddTextProp(CreateAProp(data.properties[0x100], [3, 4]))

    binary = exemplar.BinaryRep()

    assert binary[24:] == struct.pack("<IHHBHHII", 0x100, 0x0300, 0x80, 0, 2, 0, 3, 4)
    assert "declared scalar but has 2 values" in caplog.text


@pytest.mark.parametrize("line, to_str, reps", [
    ('0x00000100:{"n"}=Uint32:2:{1,2}', "0x00000001,0x00000002", ["0x00000001", "0x00000002"]),
    ('0x00000100:{"n"}=Uint8:0:{5}', "0x05", ["0x05"]),
    ('0x00000100:{"n"}=Bool:2:{True,False}', "True,False", ["True", "False"]),
    ('0x00000100:{"n"}=Float32:0:{1.5}', "1.50000000", ["1.5"]),
    ('0x00000100:{"n"}=Sint32:0:{-1}', "0xffffffff", ["0xffffffff"]),
    ('0x00000100:{"n"}=Sint64:0:{-1}', "0xffffffffffffffff", ["0xffffffffffffffff"]),
    ('0x00000100:{"n"}=String:1:{"a,b"}', "a,b", ["a,b"]),
])
def test_a_property_formats_its_values(line, to_str, reps):
    exemplar = SC4Exemplar(new_entry(text_body([])), LoadedData())

    prop = Prop(line, False, exemplar)

    assert prop.ToStr() == to_str
    assert [prop.RepValue(v) for v in prop.values] == reps


def test_prop_str_lists_id_type_count_and_values():
    exemplar = SC4Exemplar(new_entry(text_body([])), LoadedData())

    assert str(Prop('0x00000100:{"n"}=Uint32:2:{1,2}', False, exemplar)) == "0x100 0x300 2 [1, 2]"


def test_set_prop_and_flatten_props_are_not_implemented():
    exemplar = SC4Exemplar(new_entry(text_body([])), LoadedData())

    with pytest.raises(NotImplementedError):
        exemplar.SetProp(0x10, [1])
    with pytest.raises(NotImplementedError):
        exemplar.FlattenProps()
