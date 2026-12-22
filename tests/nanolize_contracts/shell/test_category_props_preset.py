from types import SimpleNamespace
from xml.dom.minidom import parseString

import pytest

from sc4pimx.SC4DataFunctions import readCategoryDef, readPropertyDef
from sc4pimx.SC4PIMApp import build_category_props_for_preset

ITEM_NAME = 0x899AFBAD
DESCRIPTION = 0x8A2602A9
UVNK = 0x8A416A99
IDK = 0xCA416AB5


class Exemplar:
    def __init__(self, props=()):
        self.props = dict(props)

    def GetProp(self, prop_id):
        return self.props.get(prop_id)


def make_virtual_dat(*definitions):
    props = {}
    for prop_id, name, attributes in definitions:
        xml = '<PROPERTY ID="0x%08x" Name="%s" %s/>' % (prop_id, name, attributes)
        prop = readPropertyDef(parseString(xml).documentElement)
        props[prop.ID] = prop
    return SimpleNamespace(properties=props)


def make_category(body):
    xml = '<CATEGORY ID="0x00001000" ParentID="0x00000000" Name="c">%s</CATEGORY>' % body
    return readCategoryDef(parseString(xml).documentElement)


def test_a_category_without_properties_gives_no_lines():
    assert build_category_props_for_preset(make_virtual_dat(), Exemplar(), make_category(""), {}) == []


def test_eval_set_and_program_properties_are_sorted_by_property_id():
    virtual_dat = make_virtual_dat(
        (0x30000000, "Eval", 'Type="Uint32"'),
        (0x10000000, "Set", 'Type="Uint8"'),
        (0x20000000, "Program", 'Type="String"'),
        (0x40000000, "Wide", 'Type="Sint64"'),
        (0x50000000, "Pair", 'Type="Uint32" Count="2"'),
    )
    category = make_category(
        '<PROPERTIES><eval name="Base" value="Height*2"/>'
        '<PROPERTY ID="0x50000000" Eval="(1, -1)"/>'
        '<PROPERTY ID="0x40000000" Eval="Base"/>'
        '<PROPERTY ID="0x30000000" Eval="Base+1"/>'
        '<PROPERTY ID="0x20000000" Set="exemplarName-GID-IID"/>'
        '<PROPERTY ID="0x10000000" Value="0x05"/></PROPERTIES>'
    )
    scope = {"Height": 8, "IID": 0xAB, "GID": 0xCD, "exemplarName": "Bakery"}

    lines = build_category_props_for_preset(virtual_dat, Exemplar(), category, scope)

    assert lines == [
        '0x10000000:{"Set"}=Uint8:0:(0x05)',
        '0x20000000:{"Program"}=String:1:("Bakery-0x000000CD-0x000000AB")',
        '0x30000000:{"Eval"}=Uint32:0:(0x00000011)',
        '0x40000000:{"Wide"}=Sint64:0:(0x0000000000000010)',
        '0x50000000:{"Pair"}=Uint32:2:(0x00000001,0xffffffff)',
    ]


def test_factors_multiply_the_volume_within_the_limits_of_the_property():
    virtual_dat = make_virtual_dat(
        (0x10000000, "Floats", 'Type="Float32" Count="2" MinValue="0"'),
        (0x20000000, "Capped", 'Type="Float32" MinValue="10" MaxValue="100"'),
        (0x30000000, "Pairs", 'Type="Uint32" Count="4" MinValue="0"'),
    )
    category = make_category(
        '<PROPERTIES><PROPERTY ID="0x10000000" Factor="0.5,2"/>'
        '<PROPERTY ID="0x20000000" Factor="3"/>'
        '<PROPERTY ID="0x30000000" PairedFactor="0x00001010,0.5,0x00001020,0.25"/></PROPERTIES>'
    )

    def lines(scope):
        return build_category_props_for_preset(virtual_dat, Exemplar(), category, scope)

    assert lines({"volume": 8}) == [
        '0x10000000:{"Floats"}=Float32:2:(4.0,16.0)',
        '0x20000000:{"Capped"}=Float32:0:(24.0)',
        '0x30000000:{"Pairs"}=Uint32:4:(0x00001010,0x04,0x00001020,0x02)',
    ]
    # "Volume" serves when "volume" is absent. Each limit holds.
    assert lines({"Volume": 2})[1] == '0x20000000:{"Capped"}=Float32:0:(10)'
    assert lines({"Volume": 200})[1] == '0x20000000:{"Capped"}=Float32:0:(100)'


def test_a_preset_wins_over_its_category_and_uses_its_variables():
    virtual_dat = make_virtual_dat(
        (0x10000000, "Shared", 'Type="Float32"'),
        (0x20000000, "Inherited", 'Type="Float32"'),
    )
    category = make_category(
        '<PROPERTIES><eval name="Own" value="1.5"/><eval name="Other" value="7.0"/>'
        '<PROPERTY ID="0x10000000" Eval="Own"/>'
        '<PROPERTY ID="0x20000000" Eval="Own+Other"/></PROPERTIES>'
        '<PRESET Name="p"><PROPERTIES><eval name="Own" value="2.5"/>'
        '<PROPERTY ID="0x10000000" Eval="Own*2"/></PROPERTIES></PRESET>'
    )
    preset = category.presets[0]

    assert build_category_props_for_preset(virtual_dat, Exemplar(), preset, {}) == [
        '0x10000000:{"Shared"}=Float32:0:(5.0)',
        '0x20000000:{"Inherited"}=Float32:0:(9.5)',
    ]
    # The preset does not change what the category itself gives, also after it was used.
    assert build_category_props_for_preset(virtual_dat, Exemplar(), category, {}) == [
        '0x10000000:{"Shared"}=Float32:0:(1.5)',
        '0x20000000:{"Inherited"}=Float32:0:(8.5)',
    ]


def test_removed_properties_are_left_out():
    virtual_dat = make_virtual_dat((0x1000000A, "Gone", 'Type="Uint8"'), (0x20000000, "Kept", 'Type="Uint8"'))
    category = make_category(
        '<PROPERTIES><PROPERTY ID="0x1000000A" Value="1" Remove="1000000A"/>'
        '<PROPERTY ID="0x20000000" Value="2"/></PROPERTIES>'
    )

    assert build_category_props_for_preset(virtual_dat, Exemplar(), category, {}) == [
        '0x20000000:{"Kept"}=Uint8:0:(2)']


def test_a_program_property_that_the_exemplar_has_is_not_generated():
    virtual_dat = make_virtual_dat((0x20000000, "Program", 'Type="String"'))
    category = make_category('<PROPERTIES><PROPERTY ID="0x20000000" Set="exemplarName"/></PROPERTIES>')
    scope = {"IID": 1, "GID": 2, "exemplarName": "New"}

    assert build_category_props_for_preset(virtual_dat, Exemplar({0x20000000: ["Old"]}), category, scope) == []
    assert build_category_props_for_preset(virtual_dat, Exemplar(), category, scope) == [
        '0x20000000:{"Program"}=String:1:("New")']


@pytest.mark.parametrize("key_prop, kept", [(UVNK, "Description"), (IDK, "Item Name")])
def test_a_localised_text_key_replaces_the_plain_text_property(key_prop, kept):
    virtual_dat = make_virtual_dat((ITEM_NAME, "Item Name", 'Type="String"'),
                               (DESCRIPTION, "Description", 'Type="String"'))
    by_value = make_category(
        '<PROPERTIES><PROPERTY ID="0x899AFBAD" Value="n"/><PROPERTY ID="0x8A2602A9" Value="d"/></PROPERTIES>')
    by_eval = make_category(
        """<PROPERTIES><PROPERTY ID="0x899AFBAD" Eval="1"/><PROPERTY ID="0x8A2602A9" Eval="1"/></PROPERTIES>""")

    def names(category, exemplar):
        lines = build_category_props_for_preset(virtual_dat, exemplar, category, {})
        return [line.split('"')[1] for line in lines]

    assert names(by_value, Exemplar()) == ["Item Name", "Description"]
    assert names(by_eval, Exemplar()) == ["Item Name", "Description"]
    assert names(by_eval, Exemplar({key_prop: [1]})) == [kept]
    # A fixed value gives neither of the two texts when the exemplar has one of the keys.
    assert names(by_value, Exemplar({key_prop: [1]})) == []


def test_emit_prop_ids_limits_what_is_generated_and_evaluated():
    virtual_dat = make_virtual_dat((0x10000000, "Good", 'Type="Float32"'), (0x20000000, "Broken", 'Type="Float32"'),
                               (0x30000000, "Set", 'Type="Uint8"'))
    category = make_category(
        '<PROPERTIES><PROPERTY ID="0x10000000" Eval="4.0"/>'
        '<PROPERTY ID="0x20000000" Eval="NoSuchVariable"/>'
        '<PROPERTY ID="0x30000000" Value="3"/></PROPERTIES>'
    )

    def build(**options):
        return build_category_props_for_preset(virtual_dat, Exemplar(), category, {}, **options)

    assert build(emit_prop_ids=[0x10000000]) == ['0x10000000:{"Good"}=Float32:0:(4.0)']
    assert build(emit_prop_ids=set()) == []
    with pytest.raises(NameError):
        build()
