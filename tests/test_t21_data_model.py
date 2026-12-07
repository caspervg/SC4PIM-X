"""Unit tests for SC4T21Data parsing, transforms, and cohort inheritance."""

from conftest import add_cohort, lot_object_row, make_exemplar_entry, make_vdat

from sc4pimx.SC4DataFunctions import ToCoord
from sc4pimx.SC4DatTools import (
    PARSED_EXEMPLAR_KINDS,
    T21_EXEMPLAR_KIND,
    SC4Exemplar,
)
from sc4pimx.SC4T21Data import (
    EXEMPLAR_TYPE_ID,
    EXEMPLAR_TYPE_T21,
    FLIP_FLIPPED_ONLY,
    FLIP_UNFLIPPED_ONLY,
    PROP_EXEMPLAR_ID,
    PROP_EXEMPLAR_NAME,
    PROP_EXEMPLAR_TYPE,
    PROP_FLIPS,
    PROP_NET_MAX_SLOPE,
    PROP_NET_MIN_SLOPE,
    PROP_NETWORK_TILE_ID,
    PROP_PATTERN,
    PROP_PATTERN_SIZE,
    PROP_ROTATIONS,
    PROP_WEALTH,
    PROP_ZONES,
    STATUS_PLUGIN,
    T21_CATEGORY_ID,
    T21_GROUP_ID,
    T21Config,
    T21Desc,
    apply_t21_config,
    flip_lot_object_values,
    flip_prop_coords,
    invert_pattern,
    parse_t21_config,
    parse_tile_id_text,
    pattern_cell_active,
    replace_tile_id,
    set_pattern_cell,
    t21_display_name,
    t21_view_rotation,
)


def _make_exemplar(vdat, props_list, *, tgi=(EXEMPLAR_TYPE_ID, T21_GROUP_ID, 0x5E54B900), cohort_tgi=(0, 0, 0), file_name="test.dat"):
    return make_exemplar_entry(vdat, tgi, props_list, cohort_tgi=cohort_tgi, file_name=file_name)


def test_t21_in_parsed_exemplar_kinds_and_xml_schema():
    assert T21_EXEMPLAR_KIND == 33
    assert T21_EXEMPLAR_KIND in PARSED_EXEMPLAR_KINDS
    vdat = make_vdat()
    assert PROP_PATTERN_SIZE in vdat.properties
    assert T21_CATEGORY_ID in vdat.categories
    assert vdat.categories[T21_CATEGORY_ID].Name == "Network Lots (T21)"


def test_t21_category_offers_no_recompute():
    # A recompute from the category would write tile ID 0 and the default rules: New T21 makes T21s.
    from types import SimpleNamespace

    from sc4pimx.SC4Data import GetCategories

    vdat = make_vdat()
    _entry, ex = _make_exemplar(vdat, [(PROP_EXEMPLAR_TYPE, [EXEMPLAR_TYPE_T21]), (PROP_NETWORK_TILE_ID, [0x4B00])])
    assert not vdat.categories[T21_CATEGORY_ID].setProperties
    assert GetCategories(vdat.rootCategory, SimpleNamespace(exemplar=ex)) == (False, [])


def test_new_t21_defaults_match_every_zone_and_wealth_like_maxis():
    # Maxis T21s list zones 0-15 and wealths 0-3. Zone 0 alone only matches unzoned land.
    from sc4pimx.SC4T21Data import new_t21_config

    cfg = new_t21_config((0x4B00,), "New")
    assert cfg.zones == tuple(range(16))
    assert cfg.wealths == (0, 1, 2, 3)


def test_cohort_inherited_t21_does_not_stub_properties():
    vdat = make_vdat()
    # Parent cohort carries ExemplarType=0x21 and default pattern
    cohort_tgi = (0x05342849, T21_GROUP_ID, 0x11112222)
    add_cohort(vdat, cohort_tgi, [(PROP_EXEMPLAR_TYPE, [EXEMPLAR_TYPE_T21]), (PROP_PATTERN, [0x0A, 0x05, 0x0A, 0x05])])

    # Child T21 inherits 0x10 and 0x49D55951 from parent cohort
    child_entry, child_ex = _make_exemplar(
        vdat,
        [
            (PROP_EXEMPLAR_ID, [0x5E54B901]),
            (PROP_NETWORK_TILE_ID, [0x00004B00]),
        ],
        tgi=(EXEMPLAR_TYPE_ID, T21_GROUP_ID, 0x5E54B901),
        cohort_tgi=cohort_tgi,
    )
    # Re-parse from binary to exercise SC4Exemplar.DecodeBinary + PARSED_EXEMPLAR_KINDS
    child_entry.content = child_ex.BinaryRep()
    reparsed = SC4Exemplar(child_entry, vdat)
    assert reparsed.IsT21()
    assert all(p.id != 0 for p in reparsed.props)
    cfg = parse_t21_config(reparsed)
    assert cfg.tile_ids == (0x00004B00,)
    assert cfg.pattern == (0x0A, 0x05, 0x0A, 0x05)


def test_parse_and_apply_t21_config_roundtrip():
    vdat = make_vdat()
    entry, ex = _make_exemplar(
        vdat,
        [
            (PROP_EXEMPLAR_TYPE, [EXEMPLAR_TYPE_T21]),
            (PROP_EXEMPLAR_ID, [0x5E54B900]),
            (PROP_NETWORK_TILE_ID, [0x5C500000, 0x5C500001]),
            (PROP_PATTERN, [0x05, 0x02, 0x05, 0x00]),
            (PROP_PATTERN_SIZE, [3]),
            (PROP_ROTATIONS, [0x05]),
            (PROP_FLIPS, [FLIP_FLIPPED_ONLY]),
            (PROP_ZONES, [0x01, 0x02, 0x03]),
            (PROP_WEALTH, [0x02, 0x03]),
            (PROP_NET_MIN_SLOPE, [2.5]),
            (PROP_NET_MAX_SLOPE, [18.0]),
        ],
    )
    # Missing 0x20 (Exemplar Name) must not crash
    assert t21_display_name(ex, entry) == "T21 0x5E54B900"

    cfg = parse_t21_config(ex)
    assert cfg.tile_ids == (0x5C500000, 0x5C500001)
    assert cfg.pattern == (0x05, 0x02, 0x05, 0x00)
    assert cfg.pattern_size == 3
    assert cfg.rotations == 0x05
    assert cfg.flips == FLIP_FLIPPED_ONLY
    assert cfg.zones == (1, 2, 3)
    assert cfg.wealths == (2, 3)
    assert cfg.slope_kind == "network"
    assert abs(cfg.min_slope - 2.5) < 1e-4
    assert abs(cfg.max_slope - 18.0) < 1e-4

    # Dropping the slope pair and zones falls back to the game defaults
    new_cfg = T21Config(
        name="Road Crosswalk",
        has_name_prop=True,
        tile_ids=(0x5C500000,),
        pattern=(0x0F, 0x0F, 0x0F, 0x0F),
        pattern_size=4,
        rotations=0x0F,
        flips=FLIP_UNFLIPPED_ONLY,
        zones=(),
        wealths=(0x01,),
        slope_kind="none",
    )
    apply_t21_config(ex, new_cfg, vdat.properties)
    assert ex.GetProp(PROP_NET_MIN_SLOPE) is None
    assert ex.GetProp(PROP_ZONES) is None
    assert ex.GetProp(PROP_PATTERN_SIZE) is None
    cfg2 = parse_t21_config(ex)
    assert cfg2.name == "Road Crosswalk"
    assert cfg2.flips == FLIP_UNFLIPPED_ONLY
    assert cfg2.zones == ()
    assert (cfg2.slope_kind, cfg2.min_slope, cfg2.max_slope) == ("none", 0.0, 64.0)


def test_coordinate_and_flip_involution():
    # View rotation formula aligns FSH North-top and RKT1 slots (o + R) % 4
    assert t21_view_rotation(0, 0) == 2
    assert t21_view_rotation(0, 1) == 1
    assert t21_view_rotation(0, 2) == 0
    assert t21_view_rotation(0, 3) == 3

    # Self-inverse flip transform (16 - lx, lz, (-o) & 3)
    for o in range(4):
        fx, fz, fo = flip_prop_coords(4.25, 11.5, o)
        assert fx == 11.75
        assert fz == 11.5
        assert fo == (-o) & 3
        bx, bz, bo = flip_prop_coords(fx, fz, fo)
        assert (bx, bz, bo) == (4.25, 11.5, o)

    # LotObject row flip involution
    row = lot_object_row(0xAABBCCDD, 3.0, 12.0, y=-1.5, orient=1, object_id=7)
    flipped = flip_lot_object_values(row)
    assert flipped[2] == 3
    assert abs(ToCoord(flipped[3]) - 13.0) < 1e-4
    assert abs(ToCoord(flipped[6]) - 12.0) < 1e-4
    assert abs(ToCoord(flipped[8]) - 14.0) < 1e-4
    restored = flip_lot_object_values(flipped)
    assert restored == row


def test_pattern_helpers():
    pat = (0x01, 0x02, 0x04, 0x08)
    assert pattern_cell_active(pat, 4, 0, 0)
    assert pattern_cell_active(pat, 4, 1, 1)
    assert not pattern_cell_active(pat, 4, 1, 0)

    inv = invert_pattern(pat, 4)
    assert inv == (0x0E, 0x0D, 0x0B, 0x07)

    inv3 = invert_pattern((0x05, 0x02, 0x05, 0x0F), 3)
    assert inv3 == (0x02, 0x05, 0x02, 0x00)

    updated = set_pattern_cell((0, 0, 0, 0), 4, 2, 1, True)
    assert updated == (0x00, 0x04, 0x00, 0x00)


def test_tile_id_text_reports_bad_tokens_instead_of_writing_zero():
    assert parse_tile_id_text("0x5004B00, 0x5004B00; 300 ") == ((0x5004B00, 300), [])
    assert parse_tile_id_text("0x5004B00, abc, 0x1FFFFFFFF") == ((0x5004B00,), ["abc", "0x1FFFFFFFF"])
    assert parse_tile_id_text("  ") == ((), [])


def test_replacing_one_tile_id_keeps_the_others():
    assert replace_tile_id((0xA, 0xB, 0xC), 0xB, 0xD) == (0xA, 0xD, 0xC)
    assert replace_tile_id((0xA, 0xB), 0xB, 0xA) == (0xA,)
    assert replace_tile_id((0xA,), 0xF, 0xD) == (0xD, 0xA)


def test_t21_desc_compact_extraction_and_release():
    vdat = make_vdat()
    entry, ex = _make_exemplar(
        vdat,
        [
            (PROP_EXEMPLAR_TYPE, [EXEMPLAR_TYPE_T21]),
            (PROP_EXEMPLAR_NAME, ["Test Streetlight"]),
            (PROP_EXEMPLAR_ID, [0x5E54B900]),
            (PROP_NETWORK_TILE_ID, [0x00004B00]),
            (PROP_PATTERN, [0x0A, 0x05, 0x0A, 0x05]),
        ],
    )
    desc = T21Desc(entry, vdat, release_exemplar=True)
    assert "exemplar" not in entry.__dict__
    assert desc.name == "Test Streetlight"
    assert desc.tile_ids == (0x00004B00,)
    assert desc.pattern == (0x0A, 0x05, 0x0A, 0x05)
    assert desc.status == STATUS_PLUGIN
    # T21Desc must expose .cats (matching LotDesc/PropDesc/SC4Data.Categorize)
    desc.cats.append(T21_CATEGORY_ID)
    assert desc.cats == [T21_CATEGORY_ID]


def test_create_prop_from_string_multi_iid_network_tile_id():
    from sc4pimx.SC4Data import CreateAPropFromString

    vdat = make_vdat()
    prop_def = vdat.properties[PROP_NETWORK_TILE_ID]
    single = CreateAPropFromString(prop_def, "0x5C500000")
    multi = CreateAPropFromString(prop_def, "0x5C500000,0x5C500001")
    assert "=Uint32:0:(0x5C500000)" in single
    assert "=Uint32:2:(0x5C500000,0x5C500001)" in multi


def test_engine_cell_rules():
    from sc4pimx.SC4T21Data import network_wealth, network_zone

    # own zone wins; else best edge by priority (C-high beats R-low); diagonals only after none/ag/landfill
    assert network_zone(2, [6, 0, 0, 0]) == 2
    assert network_zone(0, [1, 6, 0, 0]) == 6
    assert network_zone(0, [0, 0, 0, 0], [9, 0, 0, 0]) == 9
    assert network_zone(0, [1, 0, 0, 0], [9, 0, 0, 0]) == 1
    assert network_wealth([1, 1, 2]) == 1
    assert network_wealth([1, 2]) == 2
    # Lots without wealth (parks) count: a wealth must reach their number.
    assert network_wealth([0, 0, 0, 3]) == 0
    assert network_wealth([0, 3]) == 3
    assert network_wealth([0, 0, 2, 3]) == 0
    assert network_wealth([0], [3]) == 0
    assert network_wealth([], [2]) == 2
    assert network_wealth([]) == 0

    vdat = make_vdat()
    entry, _ex = _make_exemplar(
        vdat,
        [
            (PROP_EXEMPLAR_TYPE, [EXEMPLAR_TYPE_T21]),
            (PROP_NETWORK_TILE_ID, [0x00004B00]),
            (PROP_PATTERN, [0x01, 0x02, 0x04, 0x08]),
            (PROP_ZONES, [1, 2, 3]),
            (PROP_WEALTH, [1]),
            (PROP_FLIPS, [FLIP_FLIPPED_ONLY]),
        ],
    )
    desc = T21Desc(entry, vdat)
    assert desc.applies_at(5, 9, zone=2, wealth=1, rotation=0, flipped=True)  # (9 % 4) row, (5 % 4) bit
    assert not desc.applies_at(5, 10, zone=2, wealth=1, rotation=0, flipped=True)
    assert not desc.applies_at(5, 9, zone=2, wealth=1, rotation=0, flipped=False)
    assert not desc.applies_at(5, 9, zone=4, wealth=1, rotation=0, flipped=True)

    entry2, _ = _make_exemplar(vdat, [(PROP_EXEMPLAR_TYPE, [EXEMPLAR_TYPE_T21]), (PROP_PATTERN, [1, 2])],
                               tgi=(EXEMPLAR_TYPE_ID, T21_GROUP_ID, 0x1))
    bare = T21Desc(entry2, vdat)
    assert bare.pattern == (0x0F,) * 4  # non-4-byte pattern is ignored by the game
    assert not bare.applies_at(0, 0, zone=0, wealth=0, rotation=0, flipped=False)  # no zones/wealth: never


def test_to_config_keeps_a_name_that_looks_like_the_fallback():
    vdat = make_vdat()
    named, _ = _make_exemplar(vdat, [(PROP_EXEMPLAR_TYPE, [EXEMPLAR_TYPE_T21]),
                                     (PROP_EXEMPLAR_NAME, ["T21 0xDEADBEEF trees"])])
    cfg = T21Desc(named, vdat).to_config()
    assert cfg.has_name_prop and cfg.name == "T21 0xDEADBEEF trees"

    unnamed, _ = _make_exemplar(vdat, [(PROP_EXEMPLAR_TYPE, [EXEMPLAR_TYPE_T21])], tgi=(EXEMPLAR_TYPE_ID, T21_GROUP_ID, 2))
    desc = T21Desc(unnamed, vdat)
    assert desc.name == "T21 0x00000002"
    assert not desc.to_config().has_name_prop and desc.to_config().name == ""


def test_configs_are_keys_of_the_conflict_report():
    from sc4pimx.SC4T21Data import TileConflictReport, pick_odds

    a = T21Config(tile_ids=(0x4B00,), zones=(1,), wealths=(1,))
    b = T21Config(tile_ids=(0x4B00,), zones=(1,), wealths=(1,))
    report = TileConflictReport(0x4B00, active=[a, b], odds=dict(zip((a, b), pick_odds([a, b]))))
    assert report.odds == {a: 2, b: 2}


def test_desc_holds_the_parsed_rules():
    from dataclasses import fields

    vdat = make_vdat()
    entry, ex = _make_exemplar(vdat, [(PROP_EXEMPLAR_TYPE, [EXEMPLAR_TYPE_T21]), (PROP_NETWORK_TILE_ID, [0x4B00]),
                                      (PROP_PATTERN_SIZE, [3]), (PROP_ZONES, [5]), (PROP_NET_MAX_SLOPE, [9.0])])
    cfg = parse_t21_config(ex)
    desc = T21Desc(entry, vdat)
    assert isinstance(desc, T21Config)
    assert all(getattr(desc, f.name) == getattr(cfg, f.name) for f in fields(T21Config) if f.name != "name")


def test_problem_and_status_codes_have_texts():
    from sc4pimx import SC4T21Data as T
    from sc4pimx import translation
    from sc4pimx.SC4T21Labels import problem_text, status_label

    codes = [v for k, v in vars(T).items() if k.startswith("PROBLEM_")]
    assert problem_text(T.PROBLEM_SIZE_ZERO) == translation.LEXT21SimSizeZero
    assert all(problem_text(c) for c in codes)
    desc = T21Desc.__new__(T21Desc)
    desc.is_base_game, desc.is_shadowed, desc.is_override = True, True, False
    assert status_label(desc) == translation.LEXT21BadgeBaseOverridden


def test_tile_id_zero_is_refused_and_flagged():
    from sc4pimx.SC4T21Data import PROBLEM_TILE_ZERO, parse_id, t21_problems

    assert parse_id("0") is None and parse_id(" 0x4B00 ") == 0x4B00 and parse_id("0x1FFFFFFFF") is None
    assert parse_tile_id_text("0, 0x4B00") == ((0x4B00,), ["0"])
    rules = dict(zones=(1,), wealths=(1,))
    assert t21_problems(T21Config(tile_ids=(0, 0x4B00), **rules)) == [PROBLEM_TILE_ZERO]
    assert t21_problems(T21Config(tile_ids=(0,), **rules)) == [PROBLEM_TILE_ZERO]
    assert t21_problems(T21Config(tile_ids=(0,))) == []  # a Remove entry


def test_pattern_presets_in_a_3_by_3_grid():
    from sc4pimx.SC4T21Data import PATTERN_PRESETS, pattern_preset

    got = {p: pattern_preset(p, (0x01, 0x02, 0x00, 0x00), 3) for p in PATTERN_PRESETS}
    assert got == {
        "all": (0x07, 0x07, 0x07, 0x00),
        "checker": (0x05, 0x02, 0x05, 0x00),
        "diagonal": (0x01, 0x02, 0x04, 0x00),
        "invert": (0x06, 0x05, 0x07, 0x00),
        "clear": (0x00, 0x00, 0x00, 0x00),
    }


def test_the_pattern_size_property_is_kept_or_needed():
    from sc4pimx.SC4T21Data import T21Config, pattern_size_prop_needed

    assert not pattern_size_prop_needed(T21Config(has_pattern_size_prop=False), 4)
    assert pattern_size_prop_needed(T21Config(has_pattern_size_prop=False), 2)
    assert pattern_size_prop_needed(T21Config(has_pattern_size_prop=True), 4)


def test_a_pattern_size_larger_than_4_is_kept_and_flagged():
    from sc4pimx.SC4T21Data import PROBLEM_SIZE_LARGE, edited_pattern_size, t21_problems

    vdat = make_vdat()
    entry, ex = _make_exemplar(vdat, [(PROP_EXEMPLAR_TYPE, [EXEMPLAR_TYPE_T21]), (PROP_NETWORK_TILE_ID, [0x4B00]),
                                      (PROP_PATTERN_SIZE, [6]), (PROP_ZONES, [1]), (PROP_WEALTH, [1])])
    cfg = parse_t21_config(ex)
    assert cfg.pattern_size == 6
    assert t21_problems(cfg) == [PROBLEM_SIZE_LARGE]
    # The grid shows 4 for size 6. Without a change of the grid size, a save keeps 6.
    assert edited_pattern_size(cfg, 4) == 6
    assert edited_pattern_size(cfg, 3) == 3
    apply_t21_config(ex, cfg, vdat.properties)
    ex.Maj()
    entry.content = ex.BinaryRep()
    assert parse_t21_config(SC4Exemplar(entry, vdat)).pattern_size == 6


def test_cleared_rules_stay_cleared_when_the_cohort_has_them():
    vdat = make_vdat()
    cohort_tgi = (0x05342849, T21_GROUP_ID, 0x11113333)
    add_cohort(vdat, cohort_tgi, [
        (PROP_EXEMPLAR_TYPE, [EXEMPLAR_TYPE_T21]), (PROP_EXEMPLAR_NAME, ["Cohort name"]), (PROP_PATTERN_SIZE, [3]),
        (PROP_ZONES, [1, 2]), (PROP_WEALTH, [3]), (PROP_NET_MIN_SLOPE, [5.0]), (PROP_NET_MAX_SLOPE, [9.0]),
    ])
    entry, ex = _make_exemplar(vdat, [(PROP_NETWORK_TILE_ID, [0x4B00])], cohort_tgi=cohort_tgi)
    user = T21Config(name="", has_name_prop=False, tile_ids=(0x4B00,), pattern_size=4, has_pattern_size_prop=False,
                     zones=(), wealths=(), slope_kind="none")
    apply_t21_config(ex, user, vdat.properties)
    ex.Maj()
    entry.content = ex.BinaryRep()
    cfg = parse_t21_config(SC4Exemplar(entry, vdat))
    assert cfg.name == ""
    assert cfg.pattern_size == 4
    assert cfg.zones == () and cfg.wealths == ()
    assert (cfg.min_slope, cfg.max_slope) == (0.0, 64.0)
