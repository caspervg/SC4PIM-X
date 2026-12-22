from types import SimpleNamespace
from xml.dom.minidom import parseString

from sc4pimx.SC4DataFunctions import readCategoryDef, readPropertyDef
from sc4pimx.SC4PIMApp import (
    T21_EDITOR_SIZE,
    LEXColumnFilterMark,
    build_category_props_for_preset,
    load_order_key,
    model_state_choices,
    startupFailed,
    startupLogDetails,
)


def build(definitions, body, scope):
    props = {}
    for xml in definitions:
        prop = readPropertyDef(parseString(xml).documentElement)
        props[prop.ID] = prop
    category = readCategoryDef(parseString(
        '<CATEGORY ID="0x00001000" ParentID="0x00000000" Name="c">%s</CATEGORY>' % body).documentElement)
    exemplar = SimpleNamespace(GetProp=lambda prop: None)
    return build_category_props_for_preset(SimpleNamespace(properties=props), exemplar, category, scope)


def scenario_window_texts_and_sizes():
    return [list(T21_EDITOR_SIZE), LEXColumnFilterMark, startupFailed, startupLogDetails]


def scenario_bool_and_hex_eval_values():
    return build(
        ['<PROPERTY ID="0x10000000" Name="Flags" Type="Bool" Count="3"/>',
         '<PROPERTY ID="0x20000000" Name="Byte" Type="Uint8"/>',
         '<PROPERTY ID="0x30000000" Name="Signed" Type="Sint32"/>'],
        '<PROPERTIES><PROPERTY ID="0x10000000" Value="true,0,1"/>'
        '<PROPERTY ID="0x20000000" Eval="-1"/>'
        '<PROPERTY ID="0x30000000" Eval="ceil(2.2)-10"/></PROPERTIES>',
        {})


def scenario_factor_of_integer_types_with_no_volume():
    return build(
        ['<PROPERTY ID="0x10000000" Name="Word" Type="Uint32" Count="2" MinValue="0"/>',
         '<PROPERTY ID="0x20000000" Name="Wide" Type="Sint64" MinValue="0"/>'],
        '<PROPERTIES><PROPERTY ID="0x10000000" Factor="1,1000"/>'
        '<PROPERTY ID="0x20000000" Factor="2"/></PROPERTIES>',
        {})


def scenario_factor_of_integer_types_with_a_fractional_result():
    return build(
        ['<PROPERTY ID="0x10000000" Name="Word" Type="Uint32" Count="2" MinValue="0"/>',
         '<PROPERTY ID="0x20000000" Name="Wide" Type="Sint64" MinValue="0"/>'],
        '<PROPERTIES><PROPERTY ID="0x10000000" Factor="0.3,1000"/>'
        '<PROPERTY ID="0x20000000" Factor="2.5"/></PROPERTIES>',
        {"volume": 7})


def scenario_model_states_with_a_gap():
    return model_state_choices([3, 0, 0, 0, 0x27812820, 1, 2, 3])


def scenario_load_order_without_jobs():
    return load_order_key("a.dat", [])
