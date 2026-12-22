"""Reading and writing the rules of a T21 exemplar, and the T21 descriptor."""

import functools
import io
import struct
import xml.dom.minidom

from sc4pimx import SC4PIMApp
from sc4pimx import SC4T21Data as T
from sc4pimx.paths import data_file_path
from sc4pimx.SC4DataFunctions import readPropertyDef
from sc4pimx.SC4DatTools import CreateAProp, DatFile, SC4Entry, SC4Exemplar


@functools.cache
def property_definitions():
    """The property definitions of the bundled new_properties.xml."""
    document = xml.dom.minidom.parse(str(data_file_path("new_properties.xml")))
    sections = [n for n in document.documentElement.childNodes if n.nodeName == "PROPERTIES"]
    definitions = [readPropertyDef(n) for section in sections for n in section.childNodes if n.nodeName == "PROPERTY"]
    return {definition.ID: definition for definition in definitions}


class GameData:
    """The loaded game data, as the public virtual_dat arguments take it."""

    def __init__(self, providers=("a.dat",)):
        self.properties = property_definitions()
        self.entries = {}
        self.providers = list(providers)

    def getEntry(self, t, g, i):
        return self.entries.get((t, g, i))

    def providerFiles(self, tgi):
        return list(self.providers)


def make_t21(data, props=(), *, iid=0x5E54B900, file_name="test.dat", cohort=(0, 0, 0), magic=b"EQZB1###"):
    """An entry and its exemplar with the properties *props*."""
    body = magic + struct.pack("IIII", cohort[0], cohort[1], cohort[2], 0)
    header = struct.pack("IIIII", T.EXEMPLAR_TYPE_ID, T.T21_GROUP_ID, iid, 0, len(body))
    entry = SC4Entry(header, 0, file_name)
    entry.read_file(io.BytesIO(body), True, True)
    exemplar = SC4Exemplar(entry, data)
    for prop_id, values in props:
        exemplar.AddTextProp(CreateAProp(data.properties[prop_id], values))
    exemplar.Maj()
    return entry, exemplar


def described(entry, exemplar, data=None, **options):
    """A T21Desc of *entry* with the rules of *exemplar*."""
    desc = T.T21Desc(entry, data, **options)
    desc.refresh_from_exemplar(exemplar)
    return desc


def rules(cfg):
    return (cfg.name, cfg.has_name_prop, cfg.tile_ids, cfg.pattern, cfg.has_pattern_prop, cfg.pattern_size,
            cfg.has_pattern_size_prop, cfg.rotations, cfg.flips, cfg.zones, cfg.wealths, cfg.min_slope,
            cfg.max_slope, cfg.slope_kind)


FULL = [(T.PROP_NETWORK_TILE_ID, [0x5C500000, 0x5C500001]), (T.PROP_PATTERN, [5, 2, 5, 0]),
        (T.PROP_PATTERN_SIZE, [3]), (T.PROP_ROTATIONS, [0x05]), (T.PROP_FLIPS, [1]), (T.PROP_ZONES, [3, 1, 2]),
        (T.PROP_WEALTH, [3, 2]), (T.PROP_NET_MIN_SLOPE, [2.5]), (T.PROP_NET_MAX_SLOPE, [18.0])]
FULL_RULES = ("", False, (0x5C500000, 0x5C500001), (5, 2, 5, 0), True, 3, True, 5, 1, (1, 2, 3), (2, 3), 2.5, 18.0,
              "network")
EMPTY_RULES = ("", False, (0,), (15, 15, 15, 15), False, 4, False, 15, 0, (), (), 0.0, 64.0, "none")


def test_parse_reads_every_rule():
    _, exemplar = make_t21(GameData(), FULL)
    assert rules(T.parse_t21_config(exemplar)) == FULL_RULES


def test_parse_of_an_exemplar_without_rules_gives_the_game_defaults():
    _, exemplar = make_t21(GameData())
    assert rules(T.parse_t21_config(exemplar)) == EMPTY_RULES


def test_parse_ignores_a_short_pattern_and_unknown_codes_but_keeps_a_large_size():
    _, exemplar = make_t21(GameData(), [(T.PROP_PATTERN, [1, 2]), (T.PROP_PATTERN_SIZE, [6]),
                                             (T.PROP_ZONES, [20, 1, 1]), (T.PROP_WEALTH, [4, 0]),
                                             (T.PROP_NET_MIN_SLOPE, [3.0])])
    cfg = T.parse_t21_config(exemplar)
    assert (cfg.pattern, cfg.has_pattern_prop, cfg.pattern_size) == ((15, 15, 15, 15), True, 6)
    assert (cfg.zones, cfg.wealths) == ((1,), (0,))
    assert (cfg.slope_kind, cfg.min_slope, cfg.max_slope) == ("network", 3.0, 64.0)


def test_apply_writes_the_rules_and_a_second_apply_removes_the_cleared_ones():
    data = GameData()
    _, exemplar = make_t21(data)
    T.apply_t21_config(exemplar, T.T21Config(
        name="  Crosswalk ", tile_ids=(0x4B00,), pattern=(1, 2, 4, 8), pattern_size=2, rotations=3, flips=2,
        zones=(1, 2), wealths=(3,), min_slope=2.0, max_slope=8.0, slope_kind="network"), data.properties)
    assert rules(T.parse_t21_config(exemplar)) == (
        "Crosswalk", True, (0x4B00,), (1, 2, 4, 8), True, 2, True, 3, 2, (1, 2), (3,), 2.0, 8.0, "network")

    T.apply_t21_config(exemplar, T.T21Config(name="", has_name_prop=True, tile_ids=()), data.properties)
    # A blank name keeps the name of an exemplar that had one.
    assert rules(T.parse_t21_config(exemplar)) == (
        "Crosswalk", True, (0,), (15, 15, 15, 15), True, 4, False, 15, 0, (), (), 0.0, 64.0, "none")
    for prop_id in (T.PROP_PATTERN_SIZE, T.PROP_ZONES, T.PROP_WEALTH, T.PROP_NET_MIN_SLOPE, T.PROP_NET_MAX_SLOPE):
        assert exemplar.GetProp(prop_id) is None

    T.apply_t21_config(exemplar, T.T21Config(name="", has_name_prop=False), data.properties)
    assert exemplar.GetProp(T.PROP_EXEMPLAR_NAME) is None


def test_cleared_rules_stay_cleared_when_the_parent_cohort_has_them():
    data = GameData()
    cohort_tgi = (0x05342849, T.T21_GROUP_ID, 0x11113333)
    cohort, _ = make_t21(data, [(T.PROP_EXEMPLAR_NAME, ["Cohort name"]), (T.PROP_PATTERN_SIZE, [3]),
                                (T.PROP_ZONES, [1, 2]), (T.PROP_WEALTH, [3]), (T.PROP_NET_MIN_SLOPE, [5.0]),
                                (T.PROP_NET_MAX_SLOPE, [9.0])], magic=b"CQZB1###")
    data.entries[cohort_tgi] = cohort
    _, exemplar = make_t21(data, cohort=cohort_tgi)
    assert T.parse_t21_config(exemplar).zones == (1, 2)
    T.apply_t21_config(exemplar, T.T21Config(name="", has_name_prop=False), data.properties)
    cfg = T.parse_t21_config(exemplar)
    assert (cfg.name, cfg.pattern_size, cfg.zones, cfg.wealths) == ("", 4, (), ())
    assert (cfg.min_slope, cfg.max_slope) == (0.0, 64.0)


def test_pattern_size_to_write_and_whether_it_needs_the_property():
    large = T.T21Config(pattern_size=6)
    assert [T.edited_pattern_size(large, n) for n in (4, 3)] == [6, 3]
    assert T.edited_pattern_size(T.T21Config(pattern_size=2), 4) == 4
    assert T.pattern_size_prop_needed(T.T21Config(has_pattern_size_prop=False), 4) is False
    assert T.pattern_size_prop_needed(T.T21Config(has_pattern_size_prop=False), 2) is True
    assert T.pattern_size_prop_needed(T.T21Config(has_pattern_size_prop=True), 4) is True


def test_display_name_falls_back_to_the_instance_id():
    data = GameData()
    entry, named = make_t21(data, [(T.PROP_EXEMPLAR_NAME, ["Lamps"])], iid=0x1A)
    assert T.t21_display_name(named) == "Lamps"
    blank_entry, blank = make_t21(data, [(T.PROP_EXEMPLAR_NAME, ["   "])], iid=0x1B)
    assert T.t21_display_name(blank) == "T21 0x0000001B"
    assert T.t21_display_name(blank, blank_entry) == "T21 0x0000001B"
    assert T.t21_display_name(None, entry) == "T21 0x0000001A"
    assert T.t21_display_name(None) == "Unnamed T21"


def test_descriptor_holds_the_rules_and_the_origin_of_the_entry():
    entry, exemplar = make_t21(GameData(), FULL, iid=0x20, file_name="mod.dat")
    desc = described(entry, exemplar)
    assert isinstance(desc, T.T21Config)
    assert desc.name == "T21 0x00000020"
    assert rules(desc)[1:] == FULL_RULES[1:]
    assert desc.primary_tile_id == 0x5C500000
    assert desc.tgi == (T.EXEMPLAR_TYPE_ID, T.T21_GROUP_ID, 0x20)
    assert desc.fileName == "mod.dat"
    assert desc.status == T.STATUS_PLUGIN
    assert rules(desc.to_config()) == FULL_RULES


def test_descriptor_reads_the_exemplar_that_the_entry_has(tmp_path):
    data = GameData()
    entry, _ = T.build_new_t21((0x4B00,), data, str(tmp_path / "new.dat"), name="Lamps", new_iid=0x22)
    desc = T.T21Desc(entry, data)
    assert (desc.name, desc.tile_ids, desc.zones) == ("Lamps", (0x4B00,), tuple(range(16)))
    assert desc.exemplar.GetProp(T.PROP_EXEMPLAR_NAME) == ["Lamps"]


def test_descriptor_follows_a_refresh_after_an_edit():
    data = GameData()
    entry, exemplar = make_t21(data, [(T.PROP_EXEMPLAR_NAME, ["T21 0xDEADBEEF trees"]),
                                      (T.PROP_NETWORK_TILE_ID, [0x4B00])], iid=0x21)
    desc = described(entry, exemplar, data)
    assert (desc.name, desc.tile_ids, desc.to_config().name) == ("T21 0xDEADBEEF trees", (0x4B00,),
                                                                 "T21 0xDEADBEEF trees")
    exemplar.RemoveProp(T.PROP_EXEMPLAR_NAME)
    exemplar.AddTextProp(CreateAProp(data.properties[T.PROP_NETWORK_TILE_ID], [0x5000]))
    desc.refresh_from_exemplar(exemplar)
    assert (desc.name, desc.tile_ids) == ("T21 0x00000021", (0x5000,))
    assert (desc.to_config().name, desc.to_config().has_name_prop) == ("", False)


def test_descriptor_status_by_origin_and_load_order():
    data = GameData()
    base, base_ex = make_t21(data, file_name="SimCity_1.dat")
    assert described(base, base_ex, data).status == T.STATUS_BASE
    assert described(base, base_ex, data, is_shadowed=True).status == T.STATUS_BASE_OVERRIDDEN
    plugin, plugin_ex = make_t21(data, file_name="zzz.dat")
    assert described(plugin, plugin_ex, data).status == T.STATUS_PLUGIN
    assert described(plugin, plugin_ex, data, is_shadowed=True).status == T.STATUS_SHADOWED
    assert described(plugin, plugin_ex, GameData(providers=("old.dat", "zzz.dat"))).status == T.STATUS_OVERRIDE


def test_a_base_archive_name_outside_the_install_folder_is_a_plugin(tmp_path):
    entry, _ = make_t21(GameData(), file_name=str(tmp_path / "Plugins" / "SimCity_1.dat"))
    assert T.T21Desc(entry, maxis_folder=str(tmp_path)).status == T.STATUS_PLUGIN
    entry, _ = make_t21(GameData(), file_name=str(tmp_path / "SimCity_1.dat"))
    assert T.T21Desc(entry, maxis_folder=str(tmp_path)).status == T.STATUS_BASE


def test_the_exemplar_is_read_from_the_file_and_again_after_a_release(tmp_path):
    data = GameData()
    path = str(tmp_path / "pack.dat")
    T.build_new_t21((0x4B00,), data, path, name="Lamps", new_iid=0x31)
    [entry] = DatFile(path, None, True).entries
    first = T.T21Desc(entry, data)
    assert first.exemplar.GetProp(T.PROP_EXEMPLAR_NAME) == ["Lamps"]
    released = T.T21Desc(entry, data, release_exemplar=True)
    assert (released.name, released.tile_ids) == ("Lamps", (0x4B00,))
    assert released.exemplar.GetProp(T.PROP_EXEMPLAR_NAME) == ["Lamps"]
    assert released.exemplar.GetProp(T.PROP_NETWORK_TILE_ID) == [0x4B00]


def test_the_app_module_offers_the_descriptor_and_the_rules_summary():
    entry, exemplar = make_t21(GameData(), FULL)
    desc = SC4PIMApp.T21Desc(entry)
    desc.refresh_from_exemplar(exemplar)
    assert (desc.status, desc.to_config().tile_ids) == ("plugin", (0x5C500000, 0x5C500001))
    assert SC4PIMApp.t21_rules_summary(desc) == "02 Flipped R-L R-M R-H $$,$$$ 3x3"
