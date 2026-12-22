from types import SimpleNamespace

from sc4pimx.SC4LETools import LEAssetItem


def broken_prop(prop_id):
    raise ValueError("unreadable")


def broken_source():
    entry = SimpleNamespace(tgi=(1, 2, 3), fileName=None)
    return SimpleNamespace(exemplar=SimpleNamespace(GetProp=broken_prop, entry=entry))


def shown(item):
    return [item.badge, item.search_text, item.sort_label, item.type_label, item.fav_key,
            item.occupant_size, item.behavior_dots]


def scenario_unreadable_exemplar_properties():
    return shown(LEAssetItem("prop", "Lamp", "s", None, broken_source()))


def scenario_non_ascii_label():
    return shown(LEAssetItem("flora", "Ärger straße", "Ünter", None, None, hex_id="00FF"))


def scenario_source_without_ids():
    return shown(LEAssetItem("overlay texture", "", "", None, SimpleNamespace()))


def scenario_family_with_text_source():
    return shown(LEAssetItem("family", "F", "0x10", None, "not a number", extra_text="Member ONE"))
