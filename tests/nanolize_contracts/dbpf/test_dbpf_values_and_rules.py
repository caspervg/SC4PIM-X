import datetime
import struct
import xml.dom.minidom

import pytest

from sc4pimx.SC4BaseGame import (
    BASE_GAME_ARCHIVES,
    MAXIS_LOAD_ARCHIVES,
    MAXIS_LOCALE_ARCHIVE,
    is_base_game_entry,
    is_base_game_name,
)
from sc4pimx.SC4Data import (
    GetCategories,
    LotDesc,
    conversion_target_kind,
    list_convertible_categories,
)
from sc4pimx.SC4DataFunctions import (
    FinalizeCategory,
    ToCoord,
    ToTile,
    ToUnsigned,
    model_is_prelit,
    night_state_for,
    readCategoryDef,
    readPropertyDef,
    rkt4_records,
    texture_coords_for_flag,
)
from sc4pimx.SC4DatTools import (
    NoFreeIIDError,
    SC4Entry,
    SC4Exemplar,
    allocate_free_iid,
    format_float_value,
    hex2str,
)
from sc4pimx.SC4PropTiming import (
    MAIN_SIMULATOR_TGI,
    clamp_date,
    effective_night_hours,
    is_night,
    prop_temporal_state,
    timer_hides_prop,
    timer_state_index,
)
from sc4pimx.SC4T21Data import is_protected_archive


def new_entry(lines, tgi=(0x6534284A, 1, 2), file_name="x.dat"):
    head = ["EQZT1###", "ParentCohort=Key:{0x0,0x0,0x0}", "PropCount=0x%08X" % len(lines)]
    body = ("\r\n".join(head + lines) + "\r\n").encode()
    entry = SC4Entry(struct.pack("<IIIII", tgi[0], tgi[1], tgi[2], 0, len(body)), 0, file_name)
    entry.content = entry.rawContent = body
    return entry


def exemplar_with(*props):
    """An exemplar with the given (ID, type, values text) properties."""
    lines = ['0x%08x:{"p"}=%s:%d:{%s}' % (i, kind, len(text.split(",")), text) for i, kind, text in props]
    return SC4Exemplar(new_entry(lines), None)


@pytest.mark.parametrize("args, text", [
    ((0,), "0x00000000"), ((255, 8), "0xff"), ((1, 64), "0x0000000000000001"),
    ((-1,), "0xffffffff"), ((-1, 8), "0xff"), ((-2, 64), "0xfffffffffffffffe"),
    ((0xABCD, 32, True), "0x0000ABCD"),
])
def test_hex2str(args, text):
    assert hex2str(*args) == text


@pytest.mark.parametrize("value, text", [
    (0.0, "0.0"), (22500.0, "22500.0"), (0.0067, "0.0067"), (-1.5, "-1.5"), (1e-9, "0.0"), (1 / 3, "0.33333333"),
])
def test_format_float_value(value, text):
    assert format_float_value(value) == text


@pytest.mark.parametrize("value, unsigned, tile", [
    (0, 0, 0.0), (0x100000, 0x100000, 1.0), (-0x100000, 0xFFF00000, -1.0),
    (0x7FFFFFFF, 0x7FFFFFFF, 2047.99999905), (0x80000000, 0x80000000, -2048.0), (0x100100000, 0x100000, 1.0),
])
def test_coordinate_conversions(value, unsigned, tile):
    assert ToUnsigned(value) == unsigned
    assert ToTile(value) == pytest.approx(tile)
    assert ToCoord(value) == pytest.approx(tile * 16)


def test_coordinate_conversions_reject_a_non_number():
    for convert in (ToTile, ToCoord):
        with pytest.raises(ValueError):
            convert("x")


@pytest.mark.parametrize("flag, coords", [
    (0, [(1, 0), (1, 1), (0, 1), (0, 0)]),
    (1, [(0, 0), (1, 0), (1, 1), (0, 1)]),
    (2, [(0, 1), (0, 0), (1, 0), (1, 1)]),
    (3, [(1, 1), (0, 1), (0, 0), (1, 0)]),
    (0x80000002, [(1, 1), (1, 0), (0, 0), (0, 1)]),
])
def test_texture_coords_for_flag(flag, coords):
    assert list(texture_coords_for_flag(flag)) == coords


def test_rkt4_records_stop_at_an_unknown_or_short_record():
    good = [0, 1, 2, 3, 0x27812820, 7, 8, 9]

    assert list(rkt4_records([])) == []
    assert list(rkt4_records(good + [1, 0, 0, 0, 0x1234, 1, 2, 3])) == [(0, (1, 2, 3), 0x27812820, (7, 8, 9))]
    assert list(rkt4_records(good[:-1])) == []


def test_night_state_and_prelit_flags_come_from_the_exemplar():
    plain = exemplar_with()
    lit = exemplar_with((0x49C9C93C, "Uint8", "0x02"), (0x6A845768, "Bool", "True"))

    assert (night_state_for(lit), model_is_prelit(lit)) == (2, True)
    assert (night_state_for(plain), model_is_prelit(plain)) == (0, False)
    assert (night_state_for(None), model_is_prelit(None)) == (0, False)


@pytest.mark.parametrize("name, base", [
    ("simcity_1.dat", True), ("C:\\Games\\SIMCITY_5.DAT", True), ("/a/English/SimCityLocale.dat", True),
    ("ep1.dat", True), ("simcity_6.dat", False), ("", False), (None, False),
])
def test_base_game_names(name, base):
    assert is_base_game_name(name) is base


def test_base_game_archive_lists():
    assert MAXIS_LOAD_ARCHIVES == ("simcity_1.dat", "simcity_2.dat", "simcity_3.dat", "simcity_4.dat",
                                   "simcity_5.dat", "ep1.dat", "sound.dat")
    assert MAXIS_LOCALE_ARCHIVE == "simcitylocale.dat"
    assert BASE_GAME_ARCHIVES == set(MAXIS_LOAD_ARCHIVES) | {
        "simcitylocale.dat", "sounds.dat", "intro.dat", "loteditor.dat", "merged.dat"}


def test_only_the_archives_of_the_install_folder_are_protected(tmp_path):
    install = str(tmp_path / "SC4")

    assert is_protected_archive(install + "/simcity_1.dat", install) is True
    assert is_protected_archive(install + "/Plugins/simcity_1.dat", install) is False
    assert is_protected_archive(install + "/English/SimCityLocale.dat", install) is True
    assert is_protected_archive(install + "/English/simcity_1.dat", install) is False
    assert is_protected_archive(str(tmp_path / "simcity_1.dat")) is True
    assert is_protected_archive(install + "/mod.dat", install) is False
    assert is_protected_archive(None, install) is False


def test_an_entry_is_from_the_game_if_standard_or_in_a_protected_archive():
    mod = new_entry([], file_name="/p/mod.dat")
    assert is_base_game_entry(mod) is False
    mod.bStandard = True
    assert is_base_game_entry(mod) is True
    assert is_base_game_entry(new_entry([], file_name="/p/simcity_2.dat")) is True
    assert is_base_game_entry(new_entry([], file_name="/p/simcity_2.dat"), "/elsewhere") is False


def test_allocate_free_iid_skips_zero_used_and_forbidden_ids():
    class Used:
        def getEntry(self, t, g, i):
            return object() if (t, g, i) == (1, 2, 5) else None

    candidates = iter([0, 5, 6, 0x100000007])

    assert allocate_free_iid(Used(), [(3, 4), (1, 2)], lambda: next(candidates), forbidden_ids=[6]) == 7
    assert 0 < allocate_free_iid(None, [(1, 2)]) <= 0xFFFFFFFF


def test_allocate_free_iid_gives_up():
    with pytest.raises(NoFreeIIDError) as caught:
        allocate_free_iid(None, [(1, 2), (3, 4)], lambda: 0)

    assert str(caught.value) == "No free Instance ID for 0x00000001-0x00000002, 0x00000003-0x00000004"
    assert isinstance(caught.value, RuntimeError)


def element(text):
    return xml.dom.minidom.parseString(text).documentElement


def test_a_property_definition_is_read_from_xml():
    prop = readPropertyDef(element(
        '<PROPERTY Name="Wealth" ID="0x27812832" Type="Uint8" ShowAsHex="y" MinValue="0">'
        '<OPTION Value="0x01" Name="Low"/><OPTION Value="2" Name="Medium"/></PROPERTY>'))

    assert (prop.ID, prop.Name, prop.Type, prop.Count) == (0x27812832, "Wealth", "Uint8", 1)
    assert prop.ShowAsHex is True and prop.ShowAsMap is False
    assert (prop.minVal, prop.maxVal) == (0, 255)
    assert prop.Options == {1: "Low", 2: "Medium"}


def category(cat_id, name, parent=None, rules=True):
    block = '<PROPERTIES><PROPERTY ID="0x1" Value="1"/></PROPERTIES>' if rules else ""
    parent_id = parent.ID if parent else 0
    node = element('<CATEGORY Name="%s" ID="0x%08x" ParentID="0x%08x">%s</CATEGORY>' % (name, cat_id, parent_id, block))
    result = readCategoryDef(node)
    if parent:
        result.parent = parent
        parent.childs.append(result)
    return result


def test_convertible_categories_are_the_usable_building_leaves():
    root = category(0x0C8FBB55, "Building", rules=False)
    ploppable = category(0xCC8FBC2D, "Ploppable", root, rules=False)
    growable = category(0xAC8FBB73, "Growable", root, rules=False)
    # the game's own categories get translated names, so these two are renamed
    ploppable.Name, growable.Name = "plop", "Zoned"
    park = category(0x00000001, "park", ploppable)
    homes = category(0x00000002, "Homes", growable)
    category(0x00000003, "Empty", growable, rules=False)
    category(0xD30E71DF, "Unused", growable)
    category(0x00000004, "Loose", root)

    found = list_convertible_categories(root)

    assert [item.breadcrumb for item in found] == [("plop", "park"), ("Zoned", "Homes")]
    assert [item.target_kind for item in found] == ["ploppable", "growable"]
    assert [item.category.ID for item in found] == [park.ID, homes.ID]
    assert conversion_target_kind(homes) == "growable"
    assert conversion_target_kind(park) == "ploppable"
    assert conversion_target_kind(root) is None
    assert conversion_target_kind(None) is None
    assert list_convertible_categories(ploppable) == []
    assert list_convertible_categories(None) == []


class Desc:
    def __init__(self, exemplar, file_name="x.dat"):
        self.exemplar = exemplar
        self.fileName = file_name


def test_a_description_is_listed_under_each_matching_leaf_once():
    root = category(0x0C8FBB55, "Building", rules=False)
    leaf = category(0x00000011, "Leaf", root)
    other = category(0x00000012, "Other", root)
    other.filters.needed.append((0x100, 9))
    desc = Desc(exemplar_with((0x100, "Uint32", "1")))

    for _ in range(2):
        matched, names = GetCategories(root, desc)
        assert matched is True
        assert names == [("Leaf", leaf.ID)]

    assert leaf.descriptors == [desc] and root.descriptors == [desc] and other.descriptors == []


def test_finalizing_a_category_gathers_and_sorts_the_descriptions():
    root = category(0x0C8FBB55, "Building", rules=False)
    first = category(0x00000021, "A", root)
    second = category(0x00000022, "B", root)
    b, a = Desc(None, "b.dat"), Desc(None, "a.dat")
    first.descriptors.extend([b, b])
    second.descriptors.append(a)

    FinalizeCategory(root)

    assert root.descriptors == [a, b]
    assert first.descriptors == [b]


def test_a_lot_description_takes_the_exemplar_name_or_its_tgi():
    named = new_entry(['0x00000020:{"Exemplar Name"}=String:1:{"My Lot"}'], file_name="lot.SC4Lot")
    named.exemplar = SC4Exemplar(named, None)
    nameless = new_entry([], tgi=(0x6534284A, 0xAB, 0xCD))
    nameless.exemplar = SC4Exemplar(nameless, None)

    desc = LotDesc(named)

    assert (desc.name, desc.fileName, desc.tgi) == ("My Lot", "lot.SC4Lot", (0x6534284A, 1, 2))
    assert desc.exemplar.GetProp(32) == ["My Lot"]
    assert LotDesc(nameless).name == "Unnamed 0x6534284A-0x000000AB-0x000000CD"


@pytest.mark.parametrize("minutes, night", [
    (20 * 60, True), (20 * 60 - 1, False), (0, True), (59, True), (60, False), (24 * 60 + 30, True),
])
def test_is_night_wraps_midnight_in_whole_hours(minutes, night):
    assert is_night(minutes) is night


class Simulator:
    def __init__(self, entry):
        self.entry = entry

    def getEntry(self, t, g, i):
        return self.entry if (t, g, i) == MAIN_SIMULATOR_TGI else None


def test_night_hours_come_from_the_main_simulator():
    lines = ['0x09b73421:{"Night begin"}=Uint8:0:{0x12}', '0x09b73422:{"Night end"}=Uint8:0:{0x06}']

    assert effective_night_hours(Simulator(new_entry(lines, tgi=MAIN_SIMULATOR_TGI))) == (18, 6)
    assert effective_night_hours(None) == (20, 1)
    assert effective_night_hours(Simulator(None)) == (20, 1)
    out_of_range = ['0x09b73421:{"Night begin"}=Uint8:0:{0x18}']
    assert effective_night_hours(Simulator(new_entry(out_of_range, tgi=MAIN_SIMULATOR_TGI))) == (20, 1)


def test_a_time_of_day_rule_wraps_midnight():
    exemplar = exemplar_with((0x4A149631, "Float32", "18,6"), (0x4A751AD5, "Uint8", "0xc8"))
    date = datetime.date(1, 1, 1)

    on = prop_temporal_state(exemplar, date, 18 * 60)
    off = prop_temporal_state(exemplar, date, 6 * 60)

    assert (on.active, on.has_time_rule, on.has_date_rule, on.random_chance) == (True, True, False, 100)
    assert (off.active, off.time_active, off.date_active) == (False, False, True)
    assert timer_state_index(off, 1) == 0 and timer_hides_prop(off, 1) is True
    assert timer_state_index(off, 2) == 1 and timer_hides_prop(off, 2) is False
    assert timer_state_index(on, 2) == 0 and timer_hides_prop(on, 1) is False


@pytest.mark.parametrize("month, day, active", [
    (12, 20, True), (1, 3, True), (1, 4, False), (12, 19, False), (6, 1, False),
])
def test_a_date_range_runs_over_the_new_year(month, day, active):
    exemplar = exemplar_with((0xCA7515CC, "Uint8", "0x0c,0x14"), (0x4A764564, "Uint32", "15"))

    state = prop_temporal_state(exemplar, clamp_date(month, day), 0)

    assert (state.has_date_rule, state.date_active, state.active) == (True, active, active)


def test_a_date_interval_repeats_the_range():
    exemplar = exemplar_with((0xCA7515CC, "Uint8", "0x01,0x01"), (0x4A764564, "Uint32", "2"),
                             (0x0A751675, "Uint32", "5"))

    shown = [prop_temporal_state(exemplar, datetime.date(1, 1, day), 0).active for day in range(1, 8)]

    assert shown == [True, True, False, False, False, True, True]


def test_no_exemplar_has_no_rule():
    state = prop_temporal_state(None, None, 0)

    assert (state.active, state.has_time_rule, state.has_date_rule, state.random_chance) == (True, False, False, None)
    assert timer_hides_prop(state, 1) is False


@pytest.mark.parametrize("month, day, expected", [
    (0, 0, (1, 1, 1)), (13, 99, (1, 12, 31)), (2, 29, (1, 2, 28)), (4, 31, (1, 4, 30)),
])
def test_clamp_date(month, day, expected):
    assert clamp_date(month, day) == datetime.date(*expected)
