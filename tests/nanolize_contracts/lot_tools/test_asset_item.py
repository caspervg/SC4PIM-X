from types import SimpleNamespace

import pytest

from sc4pimx.SC4LETools import BEHAVIOR_DOT_COLOURS, LEAssetItem

DAY_NIGHT = (0x63, 0x66, 0xF1)
TIMED = (0xF5, 0x9E, 0x0B)
SEASONAL = (0x10, 0xB9, 0x81)
CHANCE = (0xF4, 0x3F, 0x5E)


def exemplar_source(props=None, tgi=(1697917002, 2, 3), file_name="Props.dat"):
    values = props or {}
    entry = SimpleNamespace(tgi=tgi, fileName=file_name)
    return SimpleNamespace(exemplar=SimpleNamespace(GetProp=values.get, entry=entry))


def item(kind, source=None, label="Label", sublabel="Sub", **extra):
    return LEAssetItem(kind, label, sublabel, None, source, **extra)


@pytest.mark.parametrize("badge, shown", [(None, "flora"), ("", "flora"), ("Tree", "tree")])
def test_badge_falls_back_to_the_kind(badge, shown):
    built = LEAssetItem("flora", "Oak", "s", None, badge=badge)
    assert built.search_text == "flora " + shown + " oak s   "


def test_search_text_is_the_lower_case_fields_and_the_file_name_of_the_source():
    built = LEAssetItem(
        "prop", "Park BENCH", "Sub A", None, SimpleNamespace(fileName="My Props.DAT"),
        badge="Seat", extra_text="Oak Elm", hex_id="0000ABCD",
    )
    assert built.search_text == "prop seat park bench sub a 0000abcd oak elm my props.dat"
    assert built.search_text == "prop seat park bench sub a 0000abcd oak elm my props.dat"


def test_search_text_takes_the_file_name_of_an_exemplar_source():
    built = item("prop", exemplar_source(file_name="Deep.SC4Desc"))
    assert built.search_text == "prop prop label sub   deep.sc4desc"


@pytest.mark.parametrize("source", [None, 17, SimpleNamespace(fileName=None), SimpleNamespace(exemplar=None)])
def test_search_text_without_a_file_name_ends_empty(source):
    assert item("icon", source).search_text == "icon icon label sub   "


def test_sort_label_is_the_label_in_upper_case():
    built = item("prop", label="park bench 2")
    assert built.sort_label == "PARK BENCH 2"
    assert built.sort_label == "PARK BENCH 2"
    assert item("prop", label="").sort_label == ""


@pytest.mark.parametrize("kind, shown", [
    ("base texture", "Base texture"),
    ("overlay texture", "Overlay texture"),
    ("prop", "Prop"),
    ("effect", "Effect"),
    ("flora", "Flora"),
    ("family", "Family"),
    ("icon", "Icon"),
    ("something else", "something else"),
])
def test_type_label_names_the_kind(kind, shown):
    assert item(kind).type_label == shown


@pytest.mark.parametrize("kind", ["base texture", "overlay texture"])
def test_favorite_key_of_a_texture_uses_its_instance(kind):
    assert item(kind, SimpleNamespace(tgi=(1, 2, 4099))).fav_key == kind + ":4099"


@pytest.mark.parametrize("kind", ["prop", "effect", "flora"])
def test_favorite_key_of_an_exemplar_uses_its_three_ids(kind):
    assert item(kind, exemplar_source(tgi=(10, 20, 30))).fav_key == kind + ":10-20-30"


def test_favorite_key_of_a_family_uses_the_family_id():
    assert item("family", 0x1234).fav_key == "family:4660"


@pytest.mark.parametrize("kind", ["base texture", "prop", "family", "icon"])
def test_favorite_key_falls_back_to_the_sublabel(kind):
    assert item(kind, None, sublabel="0xAB").fav_key == kind + ":0xAB"


@pytest.mark.parametrize("kind", ["prop", "effect", "flora"])
def test_occupant_size_is_the_first_three_values_as_floats(kind):
    size = item(kind, exemplar_source({0x27812810: [2, 3.5, 4, 9]})).occupant_size
    assert size == (2.0, 3.5, 4.0)
    assert [isinstance(value, float) for value in size] == [True, True, True]


@pytest.mark.parametrize("value", [None, [], [1.0, 2.0]])
def test_occupant_size_needs_three_values(value):
    assert item("prop", exemplar_source({0x27812810: value})).occupant_size is None


def test_occupant_size_is_none_for_other_kinds_and_missing_sources():
    sized = exemplar_source({0x27812810: [1.0, 2.0, 3.0]})
    assert item("base texture", sized).occupant_size is None
    assert item("family", sized).occupant_size is None
    assert item("prop", None).occupant_size is None


def test_dot_colours():
    assert BEHAVIOR_DOT_COLOURS == {
        "day_night": DAY_NIGHT, "timed": TIMED, "seasonal": SEASONAL, "chance": CHANCE,
    }


@pytest.mark.parametrize("props, dots", [
    ({}, ()),
    ({0x49C9C93C: [1]}, (DAY_NIGHT,)),
    ({0x49C9C93C: [0]}, ()),
    ({0x4A149631: [6.0, 18.0]}, (TIMED,)),
    ({0x4A149631: [6.0]}, ()),
    ({0xCA7515CC: [3, 1]}, (SEASONAL,)),
    ({0x4A764564: [30]}, (SEASONAL,)),
    ({0x0A751675: [365]}, (SEASONAL,)),
    ({0x4A751AD5: [99]}, (CHANCE,)),
    ({0x4A751AD5: [100]}, ()),
    ({0x4A751AD5: [50], 0x0A751675: [365], 0x4A149631: [6.0, 18.0], 0x49C9C93C: [1],
      0xCA7515CC: [3, 1]}, (DAY_NIGHT, TIMED, SEASONAL, CHANCE)),
])
def test_behavior_dots_follow_the_exemplar_properties_in_fixed_order(props, dots):
    built = item("prop", exemplar_source(props))
    assert built.behavior_dots == dots
    assert built.behavior_dots == dots


def test_behavior_dots_are_for_props_and_flora_only():
    source = exemplar_source({0x49C9C93C: [1]})
    assert item("flora", source).behavior_dots == (DAY_NIGHT,)
    for kind in ("effect", "family", "base texture", "icon"):
        assert item(kind, source).behavior_dots == ()
    assert item("prop", None).behavior_dots == ()
