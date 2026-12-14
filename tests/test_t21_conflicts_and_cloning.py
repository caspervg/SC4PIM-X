"""Unit tests for T21 conflict detection, heatmap, cloning, and cancellation."""

import struct

import pytest

from sc4pimx.SC4DataFunctions import LOT_CONFIG_PROPERTY_FIRST, ToUnsigned
from sc4pimx.SC4DatTools import CreateAProp, DatFile, SC4Entry, SC4Exemplar
from sc4pimx.SC4T21Data import (
    EXEMPLAR_TYPE_ID,
    EXEMPLAR_TYPE_T21,
    FLIP_ANY,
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
    T21_GROUP_ID,
    T21Desc,
    analyze_tile_conflicts,
    build_cancellation_t21,
    build_complementary_t21,
    build_new_t21,
    build_override_t21,
    build_variant_t21,
    parse_t21_config,
    pattern_claims,
    pick_odds,
    t21_problems,
    write_t21_entries_to_dat,
)
from sc4pimx.SC4VirtualDat import VirtualDat


def _make_t21(
    vdat,
    iid,
    *,
    name="T21",
    tile_id=0x00004B00,
    pattern=(0x0F, 0x0F, 0x0F, 0x0F),
    pattern_size=4,
    rotations=0x0F,
    flips=FLIP_ANY,
    zones=(0x00,),
    wealths=(0x00,),
    min_slope=0.0,
    max_slope=64.0,
    props=(),
    file_name="mod.dat",
):
    body = b"EQZB1###" + struct.pack("IIII", 0, 0, 0, 0)
    tgi = (EXEMPLAR_TYPE_ID, T21_GROUP_ID, iid)
    header = struct.pack("IIIII", tgi[0], tgi[1], tgi[2], 0, len(body))
    entry = SC4Entry(header, 0, file_name)
    entry.content = body
    entry.rawContent = body
    entry.virtual_dat = vdat
    ex = SC4Exemplar(entry, vdat)
    entry.exemplar = ex
    ex.AddTextProp(CreateAProp(vdat.properties[PROP_EXEMPLAR_TYPE], [EXEMPLAR_TYPE_T21]))
    ex.AddTextProp(CreateAProp(vdat.properties[PROP_EXEMPLAR_NAME], [name]))
    ex.AddTextProp(CreateAProp(vdat.properties[PROP_EXEMPLAR_ID], [iid]))
    ex.AddTextProp(CreateAProp(vdat.properties[PROP_NETWORK_TILE_ID], [tile_id]))
    ex.AddTextProp(CreateAProp(vdat.properties[PROP_PATTERN], list(pattern)))
    if pattern_size != 4:
        ex.AddTextProp(CreateAProp(vdat.properties[PROP_PATTERN_SIZE], [pattern_size]))
    ex.AddTextProp(CreateAProp(vdat.properties[PROP_ROTATIONS], [rotations]))
    ex.AddTextProp(CreateAProp(vdat.properties[PROP_FLIPS], [flips]))
    ex.AddTextProp(CreateAProp(vdat.properties[PROP_ZONES], list(zones)))
    ex.AddTextProp(CreateAProp(vdat.properties[PROP_WEALTH], list(wealths)))
    ex.AddTextProp(CreateAProp(vdat.properties[PROP_NET_MIN_SLOPE], [min_slope]))
    ex.AddTextProp(CreateAProp(vdat.properties[PROP_NET_MAX_SLOPE], [max_slope]))
    for idx, prop_iid in enumerate(props):
        row = [
            1, 0, 0,
            ToUnsigned(int(8.0 * 65536)),
            0,
            ToUnsigned(int(8.0 * 65536)),
            ToUnsigned(int(7.0 * 65536)),
            ToUnsigned(int(7.0 * 65536)),
            ToUnsigned(int(9.0 * 65536)),
            ToUnsigned(int(9.0 * 65536)),
            0, idx, prop_iid,
        ]
        ex.AddTextProp(CreateAProp(vdat.properties[LOT_CONFIG_PROPERTY_FIRST + idx], row))
    ex.Maj()
    return entry, T21Desc(entry, vdat)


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


def test_odds_follow_every_rule_dimension_and_the_pattern_lcm():
    vdat = _make_vdat()
    _, a = _make_t21(vdat, 0x1001, name="A", pattern=(0x01, 0x02, 0x04, 0x08), flips=FLIP_UNFLIPPED_ONLY, wealths=(1,))
    _, b_comp_pat = _make_t21(vdat, 0x1002, name="B_pat", pattern=(0x0E, 0x0D, 0x0B, 0x07), flips=FLIP_UNFLIPPED_ONLY, wealths=(1,))
    _, b_comp_flip = _make_t21(vdat, 0x1003, name="B_flip", pattern=(0x01, 0x02, 0x04, 0x08), flips=FLIP_FLIPPED_ONLY, wealths=(1,))
    _, b_comp_wealth = _make_t21(vdat, 0x1004, name="B_wealth", pattern=(0x01, 0x02, 0x04, 0x08), flips=FLIP_UNFLIPPED_ONLY, wealths=(2,))
    _, b_comp_slope = _make_t21(vdat, 0x1005, name="B_slope", pattern=(0x01, 0x02, 0x04, 0x08), flips=FLIP_UNFLIPPED_ONLY, wealths=(1,), min_slope=15.0, max_slope=45.0)
    _, a_flat = _make_t21(vdat, 0x1006, name="A_flat", pattern=(0x01, 0x02, 0x04, 0x08), flips=FLIP_UNFLIPPED_ONLY, wealths=(1,), min_slope=0.0, max_slope=10.0)
    _, b_overlap = _make_t21(vdat, 0x1007, name="B_overlap", pattern=(0x0F, 0x0F, 0x0F, 0x0F), flips=FLIP_ANY, wealths=(1, 2))

    # Each pair differs in one dimension, so the game never has to choose between them.
    assert pick_odds([a, b_comp_pat]) == [1, 1]
    assert pick_odds([a, b_comp_flip]) == [1, 1]
    assert pick_odds([a, b_comp_wealth]) == [1, 1]
    assert pick_odds([a_flat, b_comp_slope]) == [1, 1]
    assert pick_odds([a, b_overlap]) == [2, 2]

    # 3x3 vs 4x4: cell (3, 0) is on in both (3 % 3 == 0, bit 3 of a 4x4 row).
    _, p3 = _make_t21(vdat, 0x2001, pattern=(0x01, 0x00, 0x00, 0x00), pattern_size=3)
    _, p4 = _make_t21(vdat, 0x2002, pattern=(0x08, 0x00, 0x00, 0x00), pattern_size=4)
    assert pick_odds([p3, p4]) == [2, 2]
    claims = pattern_claims([p3, p4])
    assert len(claims) == 12 and len(claims[0]) == 12
    assert claims[0][3] == [p3, p4]
    assert claims[0][0] == [p3] and claims[0][7] == [p4]

    rep = analyze_tile_conflicts([a, b_overlap])
    assert rep.problem_count == 0
    assert rep.odds == {a: 2, b_overlap: 2}


def test_clone_override_variant_complement_and_cancellation(tmp_path):
    vdat = _make_vdat()
    src_path = str(tmp_path / "source.dat")
    src_entry, _src_desc = _make_t21(
        vdat,
        0x5EC4B100,
        name="RHW-6C-Barrier",
        tile_id=0x5C500000,
        pattern=(0x01, 0x02, 0x04, 0x08),
        props=(0xAABB0001,),
        file_name=src_path,
    )
    write_t21_entries_to_dat(src_path, [src_entry], vdat)
    vdat.addEntries([src_entry], None, False, False)

    # 1. Override preserves exact TGI and 0x00000021
    ov_path = str(tmp_path / "zzz_override.dat")
    ov_entry, ov_ex = build_override_t21(src_entry, vdat, ov_path)
    assert tuple(ov_entry.tgi) == tuple(src_entry.tgi)
    assert ov_ex.GetProp(PROP_EXEMPLAR_ID) == [0x5EC4B100]
    assert len(DatFile(ov_path, None, True).entries) == 1

    # Refuses overriding onto same path
    with pytest.raises(ValueError):
        build_override_t21(src_entry, vdat, src_path)

    # 2. Variant allocates new IID and syncs 0x00000021, preserving sibling when appended
    var_entry, var_ex = build_variant_t21(src_entry, vdat, ov_path, new_iid=0x5EC4B101)
    assert var_entry.tgi[2] == 0x5EC4B101
    assert var_ex.GetProp(PROP_EXEMPLAR_ID) == [0x5EC4B101]

    # 3. Complementary pattern inverts active bits
    comp_path = str(tmp_path / "comp.dat")
    comp_entry, comp_ex = build_complementary_t21(src_entry, vdat, comp_path, new_iid=0x5EC4B102)
    assert comp_entry.tgi[2] == 0x5EC4B102
    assert parse_t21_config(comp_ex).pattern == (0x0E, 0x0D, 0x0B, 0x07)

    # A full pattern has no other cells: no empty T21 is written
    full_entry, _ = _make_t21(vdat, 0x5EC4B103, file_name=src_path)
    full_path = tmp_path / "full_comp.dat"
    with pytest.raises(ValueError):
        build_complementary_t21(full_entry, vdat, str(full_path), new_iid=0x5EC4B104)
    assert not full_path.exists()

    # 4. Cancellation T21 keeps the exact TGI and only type, name and ID, as Jondor's Cancellation Entry:
    # without a tile ID the game does not load it, so it leaves the random pick.
    cancel_path = str(tmp_path / "zzz_cancel.dat")
    can_entry, can_ex = build_cancellation_t21(src_entry, vdat, cancel_path)
    assert tuple(can_entry.tgi) == tuple(src_entry.tgi)
    assert {p.id for p in can_ex.props} == {PROP_EXEMPLAR_TYPE, PROP_EXEMPLAR_NAME, 0x00000021}
    assert can_ex.GetProp(PROP_EXEMPLAR_NAME)[0].startswith("[Removed] ")
    removal = T21Desc(can_entry, vdat, release_exemplar=False)
    assert t21_problems(removal) == []
    vdat.RegisterT21Descriptor(removal)
    assert 0 not in vdat.t21TileIndex


def test_append_existing_preserves_unloaded_and_shadowed_disk_entries(tmp_path):
    vdat = _make_vdat()
    dat_path = str(tmp_path / "pack.dat")
    e1, _ = _make_t21(vdat, 0x9001, name="Sibling1", file_name=dat_path)
    e2, _ = _make_t21(vdat, 0x9002, name="Sibling2", file_name=dat_path)
    write_t21_entries_to_dat(dat_path, [e1, e2], None)

    # Append e3 with virtual_dat=None (simulating shadowed/unloaded entries in pack.dat)
    e3, _ = _make_t21(vdat, 0x9003, name="NewEntry", file_name=dat_path)
    write_t21_entries_to_dat(dat_path, [e3], None)

    disk_iids = {e.tgi[2] for e in DatFile(dat_path, None, True).entries}
    assert disk_iids == {0x9001, 0x9002, 0x9003}


def test_rewrite_moves_the_loaded_siblings_to_their_new_offsets(tmp_path):
    vdat = _make_vdat()
    dat_path = str(tmp_path / "pack.dat")
    e1, _ = _make_t21(vdat, 0x9001, name="Short", file_name=dat_path)
    e2, _ = _make_t21(vdat, 0x9002, name="Sibling2", file_name=dat_path)
    write_t21_entries_to_dat(dat_path, [e1, e2], None, compress=False)
    loaded = DatFile(dat_path, None, True).entries
    vdat.allEntries = list(loaded)

    # A larger copy of the first entry pushes the second entry further into the file.
    big, _ = _make_t21(vdat, 0x9001, name="A much longer name " * 20, file_name=dat_path)
    write_t21_entries_to_dat(dat_path, [big], vdat, compress=False)

    sibling = next(e for e in loaded if e.tgi[2] == 0x9002)
    sibling.rawContent = sibling.content = None
    sibling.read_file(None, True, True)
    assert SC4Exemplar(sibling, vdat).GetProp(PROP_EXEMPLAR_NAME) == ["Sibling2"]


def test_cancellation_and_flatten_cohort_do_not_leak_cohort_props(tmp_path):
    vdat = _make_vdat()
    # Parent cohort carries ExemplarType=0x21, Pattern, AND a LotObject prop
    cohort_tgi = (0x05342849, T21_GROUP_ID, 0x33334444)
    c_body = b"CQZB1###" + struct.pack("IIII", 0, 0, 0, 0)
    c_hdr = struct.pack("IIIII", cohort_tgi[0], cohort_tgi[1], cohort_tgi[2], 0, len(c_body))
    c_entry = SC4Entry(c_hdr, 0, str(tmp_path / "cohort.dat"))
    c_entry.content = c_body
    c_entry.rawContent = c_body
    c_ex = SC4Exemplar(c_entry, vdat)
    c_ex.AddTextProp(CreateAProp(vdat.properties[PROP_EXEMPLAR_TYPE], [EXEMPLAR_TYPE_T21]))
    c_ex.AddTextProp(CreateAProp(vdat.properties[PROP_PATTERN], [0x0A, 0x05, 0x0A, 0x05]))
    c_row = [1, 0, 0, ToUnsigned(8 * 65536), 0, ToUnsigned(8 * 65536), ToUnsigned(7 * 65536), ToUnsigned(7 * 65536), ToUnsigned(9 * 65536), ToUnsigned(9 * 65536), 0, 0, 0xCAFEBABE]
    c_ex.AddTextProp(CreateAProp(vdat.properties[LOT_CONFIG_PROPERTY_FIRST], c_row))
    c_ex.Maj()
    c_entry.exemplar = c_ex
    vdat.addEntries([c_entry], None, False, False)
    vdat.cohorts.append(c_entry)

    # Child T21 linked to cohort
    src_path = str(tmp_path / "src.dat")
    body = b"EQZB1###" + struct.pack("IIII", cohort_tgi[0], cohort_tgi[1], cohort_tgi[2], 0)
    hdr = struct.pack("IIIII", EXEMPLAR_TYPE_ID, T21_GROUP_ID, 0x55556666, 0, len(body))
    child_entry = SC4Entry(hdr, 0, src_path)
    child_entry.content = body
    child_entry.rawContent = body
    child_ex = SC4Exemplar(child_entry, vdat)
    child_ex.AddTextProp(CreateAProp(vdat.properties[PROP_NETWORK_TILE_ID], [0x00004B00]))
    child_ex.Maj()
    child_entry.exemplar = child_ex

    # Flatten cohort on variant clone
    var_path = str(tmp_path / "var.dat")
    _ve, var_ex = build_variant_t21(child_entry, vdat, var_path, new_iid=0x55556667, flatten_cohort=True)
    assert var_ex.parentCohort == (0, 0, 0)
    assert var_ex.GetProp(PROP_PATTERN) == [0x0A, 0x05, 0x0A, 0x05]
    assert var_ex.GetProp(LOT_CONFIG_PROPERTY_FIRST) is not None

    # Cancellation T21 must strip cohort-inherited LotObjects and unlink cohort
    can_path = str(tmp_path / "zzz_cancel.dat")
    _ce, can_ex = build_cancellation_t21(child_entry, vdat, can_path)
    assert can_ex.parentCohort == (0, 0, 0)
    assert can_ex.GetProp(PROP_PATTERN) is None
    assert can_ex.GetProp(LOT_CONFIG_PROPERTY_FIRST) is None


def test_shadowed_t21_is_reported_as_replaced():
    vdat = _make_vdat()
    _, winner = _make_t21(vdat, 0x3001, name="New")
    _, old = _make_t21(vdat, 0x3001, name="Old", file_name="old.dat")
    old.is_shadowed = True
    rep = analyze_tile_conflicts([winner], shadowed_list=[old])
    assert rep.odds == {winner: 1}
    assert rep.problems == {old: ["a file that loads later has the same TGI"]}


def test_pick_odds_counts_the_most_t21s_sharing_a_cell():
    vdat = _make_vdat()
    _, diag = _make_t21(vdat, 0x9001, pattern=(0x01, 0x02, 0x04, 0x08), zones=(1,), wealths=(1,))
    _, anti = _make_t21(vdat, 0x9002, pattern=(0x08, 0x04, 0x02, 0x01), zones=(1,), wealths=(1,))
    _, full = _make_t21(vdat, 0x9003, zones=(1, 2), wealths=(1,))
    _, other = _make_t21(vdat, 0x9004, zones=(2,), wealths=(1,))
    # diag and anti never share a cell; each meets full, other meets full on zone 2 only.
    assert pick_odds([diag, anti, full, other]) == [2, 2, 2, 2]
    _, size3 = _make_t21(vdat, 0x9005, pattern=(0x01, 0x00, 0x00, 0x00), pattern_size=3, zones=(1,), wealths=(1,))
    # (3, 3) is on diag (3 % 4) and size3 (3 % 3 == 0), and on full.
    assert pick_odds([diag, size3, full]) == [3, 3, 3]


def test_problems_flag_t21s_that_never_appear_or_crash():
    vdat = _make_vdat()
    _, ok = _make_t21(vdat, 0xA001, zones=(1,), wealths=(1,))
    _, no_zone = _make_t21(vdat, 0xA002, zones=(), wealths=(1,))
    _, masked = _make_t21(vdat, 0xA003, rotations=0, zones=(1,), wealths=(1,))
    _, empty = _make_t21(vdat, 0xA004, pattern=(0, 0, 0, 0), zones=(1,), wealths=(1,))
    _, size0 = _make_t21(vdat, 0xA005, pattern_size=0, zones=(1,), wealths=(1,))
    assert size0.pattern_size == 0
    assert parse_t21_config(size0.exemplar).pattern_size == 0
    assert t21_problems(ok) == []
    assert t21_problems(no_zone) == ["zone list is empty"]
    assert t21_problems(masked) == ["no rotation is permitted"]
    assert t21_problems(empty) == ["pattern is empty"]
    assert t21_problems(size0) == ["pattern size 0 causes the game to crash"]
    rep = analyze_tile_conflicts([ok, no_zone, masked, empty, size0])
    assert rep.problem_count == 4
    assert rep.odds[ok] == 1 and rep.odds[size0] == 0


def test_tile_rows_list_every_tile_with_odds_errors_and_search_text():
    from sc4pimx.T21ManagerDlg import (
        TILE_FILTER_ALL,
        TILE_FILTER_ERRORS,
        TILE_FILTER_SHARED,
        build_tile_rows,
        filter_tile_rows,
    )

    vdat = _make_vdat()
    _, lamps = _make_t21(vdat, 0xA001, name="Lamps", tile_id=0x4B00, zones=(1,), wealths=(1,))
    _, trees = _make_t21(vdat, 0xA002, name="Trees", tile_id=0x4B00, zones=(1,), wealths=(1,))
    _, broken = _make_t21(vdat, 0xA003, name="Broken", tile_id=0x5700, zones=())
    for d in (lamps, trees, broken):
        vdat.RegisterT21Descriptor(d)
    _, old = _make_t21(vdat, 0xA004, name="Old", tile_id=0x6300, file_name="old.dat")
    old.is_shadowed = True
    vdat.RegisterT21Descriptor(old, shadowed=True)

    rows = {r.tile_id: r for r in build_tile_rows(vdat)}
    assert sorted(rows) == [0x4B00, 0x5700, 0x6300]
    assert rows[0x4B00].max_odds == 2 and rows[0x4B00].errors == 0
    assert rows[0x5700].errors == 1 and rows[0x6300].errors == 1
    assert rows[0x6300].t21s == [old]

    all_rows = list(rows.values())
    assert [r.tile_id for r in filter_tile_rows(all_rows, "", TILE_FILTER_ERRORS)] == [0x5700, 0x6300]
    assert [r.tile_id for r in filter_tile_rows(all_rows, "", TILE_FILTER_SHARED)] == [0x4B00]
    assert [r.tile_id for r in filter_tile_rows(all_rows, "trees", TILE_FILTER_ALL)] == [0x4B00]
    assert [r.tile_id for r in filter_tile_rows(all_rows, "5700", TILE_FILTER_ALL)] == [0x5700]


def test_new_t21_has_the_property_set_of_a_maxis_t21(tmp_path):
    # Property IDs of AvenueRC$$LD_2 (SimCity_1.dat 6534284A-89AC5643-6C3E6FB5) without its lot object.
    maxis_ids = {0x00000010, 0x00000020, 0x00000021, 0x49D55951, 0x88EDC789, 0x88EDC793, 0x88EDC795,
                 0xAA120972, 0xAA120973, 0xC9A5A1BE, 0xCA81B8D4, 0xCC3E4755, 0xEC3BD470}
    vdat = _make_vdat()
    path = str(tmp_path / "new.dat")
    entry, ex = build_new_t21((0x5C500000, 0x5C500100), vdat, path, name="Lamps", new_iid=0x5EC40001)
    assert {p.id for p in ex.props} == maxis_ids
    assert tuple(entry.tgi) == (EXEMPLAR_TYPE_ID, T21_GROUP_ID, 0x5EC40001)
    assert ex.GetProp(PROP_EXEMPLAR_TYPE) == [EXEMPLAR_TYPE_T21] and ex.GetProp(PROP_EXEMPLAR_ID) == [0x5EC40001]
    cfg = parse_t21_config(ex)
    assert cfg.tile_ids == (0x5C500000, 0x5C500100) and cfg.zones == tuple(range(16)) and cfg.wealths == (0, 1, 2, 3)
    assert t21_problems(cfg) == []
    assert len(DatFile(path, None, True).entries) == 1


def test_copy_default_path_and_path_problem(tmp_path):
    from sc4pimx.T21ManagerDlg import (
        COPY_OVERRIDE,
        COPY_REMOVE,
        COPY_VARIANT,
        copy_default_path,
        copy_path_problem,
    )

    src = str(tmp_path / "net" / "Roads.dat")
    plugins = str(tmp_path / "Plugins")
    assert copy_default_path(COPY_VARIANT, "Roads", src, False, plugins) == src
    assert copy_default_path(COPY_OVERRIDE, "Roads", src, False, plugins) == str(tmp_path / "net" / "zzz_Roads_Override.dat")
    assert copy_default_path(COPY_VARIANT, "Roads", src, True, plugins) == str(tmp_path / "Plugins" / "Roads_Variant.dat")

    def never(_path):
        return False

    assert copy_path_problem(COPY_OVERRIDE, " ", src, never) is not None
    assert copy_path_problem(COPY_OVERRIDE, src, src, never) is not None
    assert copy_path_problem(COPY_REMOVE, src, src, never) is not None
    assert copy_path_problem(COPY_VARIANT, src, src, never) is None
    assert copy_path_problem(COPY_VARIANT, src, src, lambda _p: True) is not None


def test_copy_iid_problem():
    from sc4pimx.T21ManagerDlg import copy_iid_problem

    def used(iid):
        return iid == 0x1234

    assert copy_iid_problem(" 0x5EC4B101 ", used) == (0x5EC4B101, None)
    assert copy_iid_problem("4660", used)[0] is None
    for bad in ("", "zz", "0", "0x100000000"):
        assert copy_iid_problem(bad, used)[0] is None


def test_filter_browse_tiles():
    from types import SimpleNamespace

    from sc4pimx.T21ManagerDlg import filter_browse_tiles

    a = SimpleNamespace(tile_id=0x5C572D10, kind="fsh", has_sc4path=True, t21_count=0, source_file="C:/x/NAM.dat")
    b = SimpleNamespace(tile_id=0x00004B00, kind="s3d", has_sc4path=False, t21_count=2, source_file="")
    calls = []

    def names():
        calls.append(1)
        return {0x00004B00: ["Road straight"]}

    items = [a, b]
    assert filter_browse_tiles(items, "", None, False, False, names) == items
    assert not calls
    assert filter_browse_tiles(items, "", "s3d", False, False, names) == [b]
    assert filter_browse_tiles(items, "", None, True, False, names) == [a]
    assert filter_browse_tiles(items, "", None, False, True, names) == [b]
    assert filter_browse_tiles(items, " 5C57 ", None, False, False, names) == [a]
    assert filter_browse_tiles(items, "nam.dat", None, False, False, names) == [a]
    assert filter_browse_tiles(items, "STRAIGHT", None, False, False, names) == [b]
