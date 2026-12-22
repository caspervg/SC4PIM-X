"""Which T21s the game can place on a cell, their odds and their problems."""

import functools
import io
import struct
import xml.dom.minidom

from sc4pimx import SC4T21Data as T
from sc4pimx.paths import data_file_path
from sc4pimx.SC4DataFunctions import readPropertyDef
from sc4pimx.SC4DatTools import CreateAProp, SC4Entry, SC4Exemplar


def config(**rules):
    base = dict(tile_ids=(0x4B00,), zones=(1,), wealths=(1,))
    base.update(rules)
    return T.T21Config(**base)


@functools.cache
def property_definitions():
    """The property definitions of the bundled new_properties.xml."""
    document = xml.dom.minidom.parse(str(data_file_path("new_properties.xml")))
    sections = [n for n in document.documentElement.childNodes if n.nodeName == "PROPERTIES"]
    definitions = [readPropertyDef(n) for section in sections for n in section.childNodes if n.nodeName == "PROPERTY"]
    return {definition.ID: definition for definition in definitions}


def descriptor(iid, shadowed=False, zones=(1,)):
    """A T21Desc of a T21 for tile 0x4B00 with the zones *zones* and wealth 1."""
    body = b"EQZB1###" + struct.pack("IIII", 0, 0, 0, 0)
    header = struct.pack("IIIII", T.EXEMPLAR_TYPE_ID, T.T21_GROUP_ID, iid, 0, len(body))
    entry = SC4Entry(header, 0, "mod.dat")
    entry.read_file(io.BytesIO(body), True, True)
    exemplar = SC4Exemplar(entry, None)
    values = {T.PROP_NETWORK_TILE_ID: [0x4B00], T.PROP_WEALTH: [1]}
    if zones:
        values[T.PROP_ZONES] = list(zones)
    for prop_id, found in values.items():
        exemplar.AddTextProp(CreateAProp(property_definitions()[prop_id], found))
    desc = T.T21Desc(entry, is_shadowed=shadowed)
    desc.refresh_from_exemplar(exemplar)
    return desc


def test_config_defaults_and_primary_tile():
    cfg = T.T21Config()
    assert (cfg.name, cfg.tile_ids, cfg.pattern, cfg.pattern_size) == ("", (0,), (15, 15, 15, 15), 4)
    assert (cfg.rotations, cfg.flips, cfg.zones, cfg.wealths) == (15, 0, (), ())
    assert (cfg.min_slope, cfg.max_slope, cfg.slope_kind) == (0.0, 64.0, "none")
    assert T.T21Config(tile_ids=()).primary_tile_id == 0
    assert T.T21Config(tile_ids=(7, 8)).primary_tile_id == 7


def test_new_config_lists_every_zone_and_wealth():
    cfg = T.new_t21_config([0x4B00, 0x4C00], "New")
    assert (cfg.name, cfg.tile_ids) == ("New", (0x4B00, 0x4C00))
    assert cfg.zones == tuple(range(16)) and cfg.wealths == (0, 1, 2, 3)
    assert (cfg.has_pattern_size_prop, cfg.slope_kind, cfg.min_slope, cfg.max_slope) == (True, "network", 0.0, 64.0)


def test_failed_tests_skip_the_values_not_given():
    cfg = config(rotations=0b0001, flips=T.FLIP_UNFLIPPED_ONLY, min_slope=2.0, max_slope=8.0)
    assert cfg.failed_tests() == []
    assert cfg.failed_tests(zone=2, wealth=0, rotation=5, flipped=True, slope=9.0) == [
        ("zone", 2), ("wealth", 0), ("rotation", 5), ("flip", True), ("slope", 9.0)]
    assert cfg.failed_tests(zone=1, wealth=1, rotation=4, flipped=False, slope=2.0) == []
    assert cfg.failed_tests(slope=8.0) == []
    assert config(flips=T.FLIP_FLIPPED_ONLY).failed_tests(flipped=False) == [("flip", False)]
    assert config(flips=T.FLIP_ANY).failed_tests(flipped=True) == []


def test_why_not_at_reports_the_pattern_first():
    cfg = config(pattern=(0x01, 0x02, 0x04, 0x08))
    assert cfg.why_not_at(5, 9, 1, 1, 0, False) == []
    assert cfg.applies_at(5, 9, 1, 1, 0, False) is True
    assert cfg.why_not_at(5, 10, 2, 1, 0, False) == [("pattern", (5, 10)), ("zone", 2)]
    assert cfg.applies_at(5, 10, 1, 1, 0, False) is False
    steep = config(min_slope=5.0)
    assert steep.why_not_at(0, 0, 1, 1, 0, False) == [("slope", 0.0)]
    assert steep.applies_at(0, 0, 1, 1, 0, False, 5.0) is True


def test_network_zone_of_a_cell():
    assert T.network_zone(2, [6, 0, 0, 0]) == 2
    assert T.network_zone(0, [1, 6, 0, 0]) == 6
    assert T.network_zone(0, []) == 0
    assert T.network_zone(0, [0, 0, 0, 0], [9, 0, 0, 0]) == 9
    assert T.network_zone(0, [1, 0, 0, 0], [9, 0, 0, 0]) == 1
    assert T.network_zone(0, [7, 0, 0, 0], [0, 9, 0, 0]) == 9
    assert T.network_zone(0, [0, 0, 14, 0], [2, 0, 0, 0]) == 2
    assert T.network_zone(0, [7, 0, 0, 0], [14, 0, 0, 0]) == 7
    assert T.network_zone(0, [10, 0, 0, 0], [9, 0, 0, 0]) == 10
    assert T.network_zone(0, [1, 5, 0, 0]) == 1
    assert T.network_zone(0, [5, 1, 0, 0]) == 5


def test_network_wealth_of_a_cell():
    assert T.network_wealth([1, 1, 2]) == 1
    assert T.network_wealth([1, 2]) == 2
    assert T.network_wealth([0, 0, 0, 3]) == 0
    assert T.network_wealth([0, 3]) == 3
    assert T.network_wealth([0, 0, 2, 3]) == 0
    assert T.network_wealth([0], [3]) == 0
    assert T.network_wealth([], [2]) == 2
    assert T.network_wealth([]) == 0


def test_cell_candidates_are_the_active_t21s_that_apply():
    class Data:
        def __init__(self, found):
            self.found = found

        def FindT21sByTileId(self, tile_id):
            return list(self.found) if tile_id == 0x4B00 else []

    hit = descriptor(1)
    other_zone = descriptor(2, zones=(3,))
    hidden = descriptor(3, shadowed=True)
    data = Data([hidden, hit, other_zone])
    assert T.cell_candidates(data, 0x4B00, 0, 0, 1, 1, 0, False) == [hit]
    assert T.cell_candidates(data, 0x4B00, 0, 0, 3, 1, 0, False) == [other_zone]
    assert T.cell_candidates(data, 0x4B00, 0, 0, 1, 1, 0, False, 65.0) == []
    assert T.cell_candidates(data, 0x9999, 0, 0, 1, 1, 0, False) == []


def test_problems_of_a_t21():
    assert T.t21_problems(config()) == []
    assert T.t21_problems(config(tile_ids=(0, 0x4B00))) == [T.PROBLEM_TILE_ZERO]
    assert T.t21_problems(T.T21Config()) == []  # a Remove entry
    assert T.t21_problems(config(zones=())) == [T.PROBLEM_NO_ZONES]
    assert T.t21_problems(config(wealths=())) == [T.PROBLEM_NO_WEALTHS]
    assert T.t21_problems(config(rotations=0)) == [T.PROBLEM_NO_ROTATIONS]
    assert T.t21_problems(config(pattern=(0, 0, 0, 0))) == [T.PROBLEM_EMPTY_PATTERN]
    assert T.t21_problems(config(pattern=(0x08, 0, 0, 0), pattern_size=3)) == [T.PROBLEM_EMPTY_PATTERN]
    assert T.t21_problems(config(pattern_size=0)) == [T.PROBLEM_SIZE_ZERO]
    assert T.t21_problems(config(pattern_size=1)) == []
    assert T.t21_problems(config(pattern_size=5)) == [T.PROBLEM_SIZE_LARGE]
    assert T.t21_problems(config(min_slope=20.0, max_slope=10.0)) == [T.PROBLEM_EMPTY_SLOPE]
    assert T.t21_problems(config(min_slope=10.0, max_slope=10.0)) == []
    assert T.t21_problems(descriptor(1, shadowed=True)) == [T.PROBLEM_SHADOWED]


def test_odds_count_the_t21s_that_can_meet_on_a_cell():
    diag = config(pattern=(1, 2, 4, 8))
    anti = config(pattern=(8, 4, 2, 1))
    full = config(zones=(1, 2))
    zone2 = config(zones=(2,))
    assert T.pick_odds([]) == []
    assert T.pick_odds([diag]) == [1]
    assert T.pick_odds([diag, anti]) == [1, 1]
    assert T.pick_odds([diag, anti, full, zone2]) == [2, 2, 2, 2]
    assert T.pick_odds([diag, config(pattern=(1, 0, 0, 0), pattern_size=3), full]) == [3, 3, 3]
    assert T.pick_odds([config(rotations=0b0011), config(rotations=0b1100)]) == [1, 1]
    assert T.pick_odds([config(flips=1), config(flips=2)]) == [1, 1]
    assert T.pick_odds([config(wealths=(1,)), config(wealths=(2,))]) == [1, 1]
    assert T.pick_odds([config(max_slope=10.0), config(min_slope=15.0)]) == [1, 1]
    assert T.pick_odds([config(max_slope=20.0), config(min_slope=10.0)]) == [2, 2]
    assert T.pick_odds([diag, config(zones=()), diag]) == [2, 0, 2]
    assert T.pick_odds([config(zones=())]) == [0]


def test_pattern_claims_span_the_common_period_of_the_sizes():
    three = config(pattern=(1, 0, 0, 0), pattern_size=3)
    four = config(pattern=(8, 0, 0, 0))
    broken = config(zones=())
    claims = T.pattern_claims([three, broken, four])
    assert (len(claims), len(claims[0])) == (12, 12)
    assert claims[0][0] == [three]
    assert claims[0][3] == [three, four]
    assert claims[0][7] == [four]
    assert claims[1][1] == []
    assert T.pattern_claims([]) == [[[]]]
    assert T.pattern_claims([broken]) == [[[]]]


def test_conflict_report_of_a_tile():
    first, second = descriptor(1), descriptor(2)
    empty = descriptor(3, zones=())
    old = descriptor(4, shadowed=True)
    listed_old = descriptor(5, shadowed=True)
    report = T.analyze_tile_conflicts([first, old, second, empty], tile_id=0x4B00, shadowed_list=[listed_old])
    assert report.tile_id == 0x4B00
    assert report.active == [first, second, empty]
    assert report.shadowed == [listed_old, old]
    assert report.odds == {first: 2, second: 2, empty: 0}
    assert report.problems == {empty: [T.PROBLEM_NO_ZONES], old: [T.PROBLEM_SHADOWED],
                               listed_old: [T.PROBLEM_SHADOWED]}
    assert (report.problem_count, report.max_odds) == (3, 2)


def test_an_empty_conflict_report():
    report = T.analyze_tile_conflicts([])
    assert (report.tile_id, report.active, report.shadowed, report.odds, report.problems) == (0, [], [], {}, {})
    assert (report.problem_count, report.max_odds) == (0, 0)
    bare = T.TileConflictReport(5)
    assert (bare.tile_id, bare.problem_count, bare.max_odds) == (5, 0, 0)
