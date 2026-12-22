from types import SimpleNamespace

from sc4pimx.ConvertLotBuildingDlg import MODE_OVERRIDE, suggested_conversion_name
from sc4pimx.SC4LETools import LEAssetItem


def make_source(values, tgi=(10, 20, 30), file_name="First.dat"):
    entry = SimpleNamespace(tgi=tgi, fileName=file_name)
    return SimpleNamespace(exemplar=SimpleNamespace(GetProp=values.get, entry=entry))


def read(item):
    return [item.search_text, item.behavior_dots, item.occupant_size, item.fav_key]


def scenario_two_props_from_different_entries():
    first = make_source({0x27812810: [1.0, 2.0, 3.0], 0x49C9C93C: [1]})
    second = make_source(
        {0x27812810: [4.0, 5.0, 6.0], 0x49C9C93C: [1], 0x4A751AD5: [10]},
        tgi=(11, 21, 31),
        file_name="Second.dat",
    )
    return [read(LEAssetItem("prop", "Lamp", "s", None, source)) for source in (first, second)]


def scenario_flora_without_and_with_properties():
    bare = make_source({})
    filled = make_source({0x27812810: [4.0, 5.0, 6.0], 0x49C9C93C: [1]})
    return [read(LEAssetItem("flora", "Oak", "s", None, source)) for source in (bare, filled)]


def scenario_empty_property_values():
    values = {prop_id: [] for prop_id in (
        0x27812810, 0x49C9C93C, 0x4A149631, 0xCA7515CC, 0x4A764564, 0x0A751675, 0x4A751AD5)}
    return read(LEAssetItem("prop", "Lamp", "s", None, make_source(values)))


def scenario_three_times_of_day_and_zero_chance():
    values = {0x4A149631: [1.0, 2.0, 3.0], 0x4A751AD5: [0]}
    return read(LEAssetItem("prop", "Lamp", "s", None, make_source(values)))


def scenario_occupant_size_as_numeric_text():
    item = LEAssetItem("effect", "Fx", "s", None, make_source({0x27812810: ["1", "2.5", "3"]}))
    return item.occupant_size


def scenario_occupant_size_as_words():
    item = LEAssetItem("prop", "Lamp", "s", None, make_source({0x27812810: ["wide", "tall", "deep"]}))
    return item.occupant_size


def scenario_exemplar_with_too_few_ids():
    return LEAssetItem("prop", "Lamp", "0x1E", None, make_source({}, tgi=(1, 2))).fav_key


def scenario_source_whose_file_name_cannot_be_read():
    class Source:
        @property
        def fileName(self):
            raise RuntimeError("closed")

    return LEAssetItem("icon", "Star", "s", None, Source()).search_text


def scenario_conversion_name_mode_in_capitals():
    return suggested_conversion_name("Town Hall", MODE_OVERRIDE.upper())


def scenario_conversion_name_without_a_mode():
    return suggested_conversion_name("Town Hall", None)


def scenario_conversion_name_from_a_number():
    return [suggested_conversion_name(7, MODE_OVERRIDE), suggested_conversion_name(0, "clone")]


def scenario_conversion_name_with_braces_and_non_ascii():
    return suggested_conversion_name("  Ärger {0}\n", MODE_OVERRIDE)
