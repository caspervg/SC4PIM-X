"""Unit tests for SC4T21Data parsing, transforms, and cohort inheritance."""

import struct

from sc4pimx.SC4DataFunctions import ToCoord, ToUnsigned
from sc4pimx.SC4DatTools import (
    PARSED_EXEMPLAR_KINDS,
    T21_EXEMPLAR_KIND,
    CreateAProp,
    SC4Entry,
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
    T21_CATEGORY_ID,
    T21_GROUP_ID,
    T21Config,
    T21Desc,
    apply_t21_config,
    flip_lot_object_values,
    invert_pattern,
    parse_t21_config,
    parse_tile_id_text,
    pattern_cell_active,
    replace_tile_id,
    set_pattern_cell,
    t21_display_name,
    t21_prop_warnings,
    t21_view_rotation,
)
from sc4pimx.SC4VirtualDat import VirtualDat


def _make_vdat():
    vdat = VirtualDat.__new__(VirtualDat)
    vdat.allEntries = []
    vdat.shadowed = {}
    vdat.shadowed_entries = {}
    vdat.t21TileIndex = {}
    vdat.t21Descriptors = []
    vdat.t21ShadowedDescriptors = []
    vdat._networkTileResolver = None
    vdat.cohorts = []
    vdat.TGIIndex = {}
    vdat.properties = {}
    vdat.categories = {}
    vdat.builtin_family_names = {}
    vdat.lotStages = {}
    vdat.baseTex = {}
    vdat.zoning = {}
    vdat.rootCategory = None
    vdat.ReadProperties()
    return vdat


def _make_exemplar(vdat, props_list, *, tgi=(EXEMPLAR_TYPE_ID, T21_GROUP_ID, 0x5E54B900), cohort_tgi=(0, 0, 0), file_name="test.dat"):
    body = b"EQZB1###" + struct.pack("IIII", cohort_tgi[0], cohort_tgi[1], cohort_tgi[2], 0)
    header = struct.pack("IIIII", tgi[0], tgi[1], tgi[2], 0, len(body))
    entry = SC4Entry(header, 0, file_name)
    entry.content = body
    entry.rawContent = body
    entry.virtual_dat = vdat
    ex = SC4Exemplar(entry, vdat)
    entry.exemplar = ex
    for prop_id, vals in props_list:
        ex.AddTextProp(CreateAProp(vdat.properties[prop_id], vals))
    ex.Maj()
    return entry, ex


def test_t21_in_parsed_exemplar_kinds_and_xml_schema():
    assert T21_EXEMPLAR_KIND == 33
    assert T21_EXEMPLAR_KIND in PARSED_EXEMPLAR_KINDS
    vdat = _make_vdat()
    assert PROP_PATTERN_SIZE in vdat.properties
    assert T21_CATEGORY_ID in vdat.categories
    assert vdat.categories[T21_CATEGORY_ID].Name == "Network Lots (T21)"


def test_new_t21_defaults_match_every_zone_and_wealth_like_maxis():
    # Maxis T21s list zones 0-15 and wealths 0-3. Zone 0 alone only matches unzoned land.
    defaults = _make_vdat().categories[T21_CATEGORY_ID].setProperties
    assert [int(v, 16) for v in defaults[PROP_ZONES].split(",")] == list(range(16))
    assert [int(v, 16) for v in defaults[PROP_WEALTH].split(",")] == [0, 1, 2, 3]


def test_cohort_inherited_t21_does_not_stub_properties():
    vdat = _make_vdat()
    # Parent cohort carries ExemplarType=0x21 and default pattern
    cohort_tgi = (0x05342849, T21_GROUP_ID, 0x11112222)
    c_body = b"CQZB1###" + struct.pack("IIII", 0, 0, 0, 0)
    c_header = struct.pack("IIIII", cohort_tgi[0], cohort_tgi[1], cohort_tgi[2], 0, len(c_body))
    c_entry = SC4Entry(c_header, 0, "cohort.dat")
    c_entry.content = c_body
    c_entry.rawContent = c_body
    c_ex = SC4Exemplar(c_entry, vdat)
    c_ex.AddTextProp(CreateAProp(vdat.properties[PROP_EXEMPLAR_TYPE], [EXEMPLAR_TYPE_T21]))
    c_ex.AddTextProp(CreateAProp(vdat.properties[PROP_PATTERN], [0x0A, 0x05, 0x0A, 0x05]))
    c_ex.Maj()
    c_entry.exemplar = c_ex
    vdat.addEntries([c_entry], None, False, False)
    vdat.cohorts.append(c_entry)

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
    vdat = _make_vdat()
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

    # LotObject row flip involution
    row = [
        1, 0, 1,
        ToUnsigned(int(3.0 * 65536)),
        ToUnsigned(int(-1.5 * 65536)),
        ToUnsigned(int(12.0 * 65536)),
        ToUnsigned(int(2.0 * 65536)),
        ToUnsigned(int(11.0 * 65536)),
        ToUnsigned(int(4.0 * 65536)),
        ToUnsigned(int(13.0 * 65536)),
        0, 7, 0xAABBCCDD,
    ]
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
    vdat = _make_vdat()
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
    assert desc.status_badge() == "Plugin"
    # T21Desc must expose .cats (matching LotDesc/PropDesc/SC4Data.Categorize)
    desc.cats.append(T21_CATEGORY_ID)
    assert desc.cats == [T21_CATEGORY_ID]


def test_create_prop_from_string_multi_iid_network_tile_id():
    from sc4pimx.SC4Data import CreateAPropFromString

    vdat = _make_vdat()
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

    vdat = _make_vdat()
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


def test_prop_warnings_report_each_kind_once():
    from types import SimpleNamespace

    def prop(*rkts):
        return SimpleNamespace(GetProp=lambda pid: [0] if pid in rkts else None)

    props = [("lamp", prop(0x27812820)), ("tree", prop(0x27812824)), ("bench", prop(0x27812820))]
    # An RKT0 prop once hid every RKT4 warning after it.
    assert t21_prop_warnings(T21Config(), props) == ("lamp", "tree")
    assert t21_prop_warnings(T21Config(rotations=0x01, flips=FLIP_UNFLIPPED_ONLY), props) == (None, None)
    assert t21_prop_warnings(T21Config(), [("tree", prop(0x27812824, 0x27812825))]) == (None, None)


def test_pattern_presets():
    from sc4pimx.SC4T21Data import preset_pattern

    assert preset_pattern("all", 4) == (0x0F, 0x0F, 0x0F, 0x0F)
    assert preset_pattern("all", 2) == (0x03, 0x03, 0, 0)
    assert preset_pattern("checker", 4) == (0x05, 0x0A, 0x05, 0x0A)
    assert preset_pattern("diagonal", 3) == (0x01, 0x02, 0x04, 0)


def test_t21_scopes_follow_the_scope_choice():
    from types import SimpleNamespace

    from sc4pimx.SC4T21Data import T21_SCOPES

    base = SimpleNamespace(is_base_game=True, is_override=False, is_shadowed=True, tile_ids=(0,))
    mine = SimpleNamespace(is_base_game=False, is_override=False, is_shadowed=False, tile_ids=(0,))
    assert T21_SCOPES[0] is None
    assert [bool(rule(base)) for rule in T21_SCOPES[1:4]] == [True, False, True]
    assert [bool(rule(mine)) for rule in T21_SCOPES[1:4]] == [False, True, False]
    assert not T21_SCOPES[4](mine)  # a removal has no problems
