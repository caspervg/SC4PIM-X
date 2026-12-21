"""Unit tests for T21 conflict detection, heatmap, cloning, and cancellation."""

import pytest
from conftest import add_cohort, lot_object_row, make_exemplar_entry, make_vdat

from sc4pimx import SC4T21Data as T
from sc4pimx.SC4DataFunctions import LOT_CONFIG_PROPERTY_FIRST
from sc4pimx.SC4DatTools import DatFile, SC4Exemplar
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
    T21Config,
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
    max_slope=T.DEFAULT_MAX_SLOPE,
    props=(),
    file_name="mod.dat",
):
    props_list = [
        (PROP_EXEMPLAR_TYPE, [EXEMPLAR_TYPE_T21]),
        (PROP_EXEMPLAR_NAME, [name]),
        (PROP_EXEMPLAR_ID, [iid]),
        (PROP_NETWORK_TILE_ID, [tile_id]),
        (PROP_PATTERN, list(pattern)),
    ]
    if pattern_size != 4:
        props_list.append((PROP_PATTERN_SIZE, [pattern_size]))
    props_list += [
        (PROP_ROTATIONS, [rotations]),
        (PROP_FLIPS, [flips]),
        (PROP_ZONES, list(zones)),
        (PROP_WEALTH, list(wealths)),
        (PROP_NET_MIN_SLOPE, [min_slope]),
        (PROP_NET_MAX_SLOPE, [max_slope]),
    ]
    props_list += [(LOT_CONFIG_PROPERTY_FIRST + idx, lot_object_row(prop_iid, object_id=idx))
                   for idx, prop_iid in enumerate(props)]
    entry, _ex = make_exemplar_entry(vdat, (EXEMPLAR_TYPE_ID, T21_GROUP_ID, iid), props_list, file_name=file_name)
    return entry, T21Desc(entry, vdat)


def test_odds_follow_every_rule_dimension_and_the_pattern_lcm():
    vdat = make_vdat()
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
    _, rot01 = _make_t21(vdat, 0x1008, rotations=0b0011, zones=(1,), wealths=(1,))
    _, rot23 = _make_t21(vdat, 0x1009, rotations=0b1100, zones=(1,), wealths=(1,))
    _, rot12 = _make_t21(vdat, 0x100A, rotations=0b0110, zones=(1,), wealths=(1,))
    assert pick_odds([rot01, rot23]) == [1, 1]
    assert pick_odds([rot01, rot23, rot12]) == [2, 2, 2]
    # Slope 0 to 20 and slope 10 to 30 share 10 to 20.
    _, low = _make_t21(vdat, 0x100B, zones=(1,), wealths=(1,), min_slope=0.0, max_slope=20.0)
    _, high = _make_t21(vdat, 0x100C, zones=(1,), wealths=(1,), min_slope=10.0, max_slope=30.0)
    _, steep = _make_t21(vdat, 0x100D, zones=(1,), wealths=(1,), min_slope=25.0, max_slope=40.0)
    assert pick_odds([low, high]) == [2, 2]
    assert pick_odds([low, steep]) == [1, 1]
    assert pick_odds([low, high, steep]) == [2, 2, 2]

    # 3x3 vs 4x4: cell (3, 0) is on in both (3 % 3 == 0, bit 3 of a 4x4 row).
    _, p3 = _make_t21(vdat, 0x2001, pattern=(0x01, 0x00, 0x00, 0x00), pattern_size=3)
    _, p4 = _make_t21(vdat, 0x2002, pattern=(0x08, 0x00, 0x00, 0x00), pattern_size=4)
    assert pick_odds([p3, p4]) == [2, 2]
    claims = pattern_claims([p3, p4])
    assert len(claims) == 12 and len(claims[0]) == 12
    assert claims[0][3] == [p3, p4]
    assert claims[0][0] == [p3] and claims[0][7] == [p4]

    rep = analyze_tile_conflicts([a, b_overlap], tile_id=0x4B00)
    assert rep.problem_count == 0
    assert rep.odds == {a: 2, b_overlap: 2}


def _read_dat(path, vdat):
    """{tgi: {property ID: values}} of the exemplars in the file *path*, read from disk."""
    out = {}
    for entry in DatFile(path, None, True).entries:
        entry.read_file(None, True, True)
        out[tuple(entry.tgi)] = {p.id: p.values for p in SC4Exemplar(entry, vdat).props}
    return out


def test_clone_override_variant_complement_and_cancellation(tmp_path):
    vdat = make_vdat()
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
    src_tgi = tuple(src_entry.tgi)
    source = _read_dat(src_path, vdat)[src_tgi]

    # 1. Override: a copy with the same TGI and 0x00000021 in its own file
    ov_path = str(tmp_path / "zzz_override.dat")
    ov_entry, _ov_ex = build_override_t21(src_entry, vdat, ov_path)
    assert ov_entry is not src_entry
    assert _read_dat(ov_path, vdat) == {src_tgi: source}

    # Refuses overriding onto same path
    with pytest.raises(ValueError):
        build_override_t21(src_entry, vdat, src_path)

    # 2. Variant: a new IID and 0x00000021, added to the file next to the override
    var_tgi = (EXEMPLAR_TYPE_ID, T21_GROUP_ID, 0x5EC4B101)
    build_variant_t21(src_entry, vdat, ov_path, new_iid=0x5EC4B101, append_existing=True)
    on_disk = _read_dat(ov_path, vdat)
    assert set(on_disk) == {src_tgi, var_tgi}
    assert on_disk[src_tgi] == source
    assert on_disk[var_tgi][PROP_EXEMPLAR_ID] == [0x5EC4B101]
    assert on_disk[var_tgi][PROP_NETWORK_TILE_ID] == [0x5C500000]

    # 3. Complement: the inverted pattern
    comp_path = str(tmp_path / "comp.dat")
    build_complementary_t21(src_entry, vdat, comp_path, new_iid=0x5EC4B102)
    comp = _read_dat(comp_path, vdat)[(EXEMPLAR_TYPE_ID, T21_GROUP_ID, 0x5EC4B102)]
    assert comp[PROP_PATTERN] == [0x0E, 0x0D, 0x0B, 0x07]

    # A full pattern has no other cells: no empty T21 is written
    full_entry, _ = _make_t21(vdat, 0x5EC4B103, file_name=src_path)
    full_path = tmp_path / "full_comp.dat"
    with pytest.raises(ValueError):
        build_complementary_t21(full_entry, vdat, str(full_path), new_iid=0x5EC4B104)
    assert not full_path.exists()

    # 4. Remove: the same TGI with only type, name and ID, as Jondor's Cancellation Entry.
    # Without a tile ID the game does not load it, so it leaves the random pick.
    cancel_path = str(tmp_path / "zzz_cancel.dat")
    can_entry, _can_ex = build_cancellation_t21(src_entry, vdat, cancel_path)
    removed = _read_dat(cancel_path, vdat)
    assert list(removed) == [src_tgi]
    assert removed[src_tgi] == {PROP_EXEMPLAR_TYPE: [EXEMPLAR_TYPE_T21], PROP_EXEMPLAR_NAME: ["[Removed] RHW-6C-Barrier"],
                                PROP_EXEMPLAR_ID: [0x5EC4B100]}
    removal = T21Desc(can_entry, vdat, release_exemplar=False)
    assert t21_problems(removal) == []
    vdat.RegisterT21Descriptor(removal)
    assert 0 not in vdat.t21TileIndex

    # The source stays as it was, in its own file.
    assert src_entry.fileName == src_path
    assert _read_dat(src_path, vdat) == {src_tgi: source}


def test_override_and_remove_copies_get_the_exemplar_id_of_their_tgi(tmp_path):
    vdat = make_vdat()
    src_path = str(tmp_path / "src.dat")
    tgi = (EXEMPLAR_TYPE_ID, T21_GROUP_ID, 0x5EC4B500)
    entry, _ = make_exemplar_entry(vdat, tgi, [(PROP_EXEMPLAR_TYPE, [EXEMPLAR_TYPE_T21]), (PROP_EXEMPLAR_ID, [0x1234]),
                                               (PROP_NETWORK_TILE_ID, [0x4B00])], file_name=src_path)
    for build, name in ((build_override_t21, "zzz_o.dat"), (build_cancellation_t21, "zzz_r.dat")):
        build(entry, vdat, str(tmp_path / name))
        assert _read_dat(str(tmp_path / name), vdat)[tgi][PROP_EXEMPLAR_ID] == [0x5EC4B500]


def test_append_existing_preserves_unloaded_and_shadowed_disk_entries(tmp_path):
    vdat = make_vdat()
    dat_path = str(tmp_path / "pack.dat")
    e1, _ = _make_t21(vdat, 0x9001, name="Sibling1", file_name=dat_path)
    e2, _ = _make_t21(vdat, 0x9002, name="Sibling2", file_name=dat_path)
    write_t21_entries_to_dat(dat_path, [e1, e2], None)

    # Append e3 with virtual_dat=None (simulating shadowed/unloaded entries in pack.dat)
    e3, _ = _make_t21(vdat, 0x9003, name="NewEntry", file_name=dat_path)
    write_t21_entries_to_dat(dat_path, [e3], None, append_existing=True)

    disk_iids = {e.tgi[2] for e in DatFile(dat_path, None, True).entries}
    assert disk_iids == {0x9001, 0x9002, 0x9003}


def test_cancellation_and_flatten_cohort_do_not_leak_cohort_props(tmp_path):
    vdat = make_vdat()
    # Parent cohort carries ExemplarType=0x21, Pattern, AND a LotObject prop
    cohort_tgi = (0x05342849, T21_GROUP_ID, 0x33334444)
    c_row = lot_object_row(0xCAFEBABE)
    add_cohort(vdat, cohort_tgi, [
        (PROP_EXEMPLAR_TYPE, [EXEMPLAR_TYPE_T21]),
        (PROP_PATTERN, [0x0A, 0x05, 0x0A, 0x05]),
        (LOT_CONFIG_PROPERTY_FIRST, c_row),
    ], file_name=str(tmp_path / "cohort.dat"))

    # Child T21 linked to cohort
    src_path = str(tmp_path / "src.dat")
    child_entry, _child_ex = make_exemplar_entry(
        vdat, (EXEMPLAR_TYPE_ID, T21_GROUP_ID, 0x55556666), [(PROP_NETWORK_TILE_ID, [0x00004B00])],
        cohort_tgi=cohort_tgi, file_name=src_path)

    # A variant keeps the cohort link: it inherits the pattern and the lot object, with no local copies.
    var_path = str(tmp_path / "var.dat")
    _ve, var_ex = build_variant_t21(child_entry, vdat, var_path, new_iid=0x55556667)
    assert var_ex.parentCohort == cohort_tgi
    assert parse_t21_config(var_ex).pattern == (0x0A, 0x05, 0x0A, 0x05)
    assert var_ex.GetProp(LOT_CONFIG_PROPERTY_FIRST) == c_row
    assert not [p for p in var_ex.props if p.id in (PROP_PATTERN, LOT_CONFIG_PROPERTY_FIRST)]

    # A Remove copy has its own Exemplar Type from the cohort, and no cohort link, rules or lot objects.
    can_path = str(tmp_path / "zzz_cancel.dat")
    _ce, can_ex = build_cancellation_t21(child_entry, vdat, can_path)
    assert can_ex.parentCohort == (0, 0, 0) and can_ex.link is None
    assert [p.values for p in can_ex.props if p.id == PROP_EXEMPLAR_TYPE] == [[EXEMPLAR_TYPE_T21]]
    assert can_ex.GetProp(PROP_PATTERN) is None
    assert can_ex.GetProp(LOT_CONFIG_PROPERTY_FIRST) is None


def test_shadowed_t21_is_reported_as_replaced():
    vdat = make_vdat()
    _, winner = _make_t21(vdat, 0x3001, name="New")
    _, old = _make_t21(vdat, 0x3001, name="Old", file_name="old.dat")
    old.is_shadowed = True
    rep = analyze_tile_conflicts([winner], tile_id=0x4B00, shadowed_list=[old])
    assert rep.odds == {winner: 1}
    assert rep.problems == {old: [T.PROBLEM_SHADOWED]}


def test_pick_odds_counts_the_most_t21s_sharing_a_cell():
    vdat = make_vdat()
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
    vdat = make_vdat()
    _, ok = _make_t21(vdat, 0xA001, zones=(1,), wealths=(1,))
    _, no_zone = _make_t21(vdat, 0xA002, zones=(), wealths=(1,))
    _, masked = _make_t21(vdat, 0xA003, rotations=0, zones=(1,), wealths=(1,))
    _, empty = _make_t21(vdat, 0xA004, pattern=(0, 0, 0, 0), zones=(1,), wealths=(1,))
    _, size0 = _make_t21(vdat, 0xA005, pattern_size=0, zones=(1,), wealths=(1,))
    _, no_slope = _make_t21(vdat, 0xA006, zones=(1,), wealths=(1,), min_slope=20.0, max_slope=10.0)
    assert t21_problems(no_slope) == [T.PROBLEM_EMPTY_SLOPE]
    assert size0.pattern_size == 0
    assert parse_t21_config(size0.exemplar).pattern_size == 0
    assert t21_problems(ok) == []
    assert t21_problems(no_zone) == [T.PROBLEM_NO_ZONES]
    assert t21_problems(masked) == [T.PROBLEM_NO_ROTATIONS]
    assert t21_problems(empty) == [T.PROBLEM_EMPTY_PATTERN]
    assert t21_problems(size0) == [T.PROBLEM_SIZE_ZERO]
    rep = analyze_tile_conflicts([ok, no_zone, masked, empty, size0], tile_id=0x4B00)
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

    vdat = make_vdat()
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
    vdat = make_vdat()
    path = str(tmp_path / "new.dat")
    entry, ex = build_new_t21((0x5C500000, 0x5C500100), vdat, path, name="Lamps", new_iid=0x5EC40001)
    assert {p.id for p in ex.props} == maxis_ids
    assert tuple(entry.tgi) == (EXEMPLAR_TYPE_ID, T21_GROUP_ID, 0x5EC40001)
    assert ex.GetProp(PROP_EXEMPLAR_TYPE) == [EXEMPLAR_TYPE_T21] and ex.GetProp(PROP_EXEMPLAR_ID) == [0x5EC40001]
    cfg = parse_t21_config(ex)
    assert cfg.tile_ids == (0x5C500000, 0x5C500100) and cfg.zones == tuple(range(16)) and cfg.wealths == (0, 1, 2, 3)
    assert t21_problems(cfg) == []
    assert len(DatFile(path, None, True).entries) == 1


def test_t21_iid_allocator_raises_when_every_id_is_taken():
    from types import SimpleNamespace

    from sc4pimx.SC4DatTools import NoFreeIIDError
    from sc4pimx.SC4T21Data import allocate_unique_t21_iid

    free = SimpleNamespace(getEntry=lambda t, g, i: None)
    assert allocate_unique_t21_iid(free, T21_GROUP_ID) != 0
    full = SimpleNamespace(getEntry=lambda t, g, i: object())
    with pytest.raises(NoFreeIIDError):
        allocate_unique_t21_iid(full, T21_GROUP_ID)


def test_loaded_entries_read_the_right_bytes_after_a_t21_write(tmp_path):
    vdat = make_vdat()
    dat_path = str(tmp_path / "pack.dat")
    e1, _ = _make_t21(vdat, 0x9001, name="A", file_name=dat_path)
    e2, _ = _make_t21(vdat, 0x9002, name="B", file_name=dat_path)
    write_t21_entries_to_dat(dat_path, [e1, e2], None)

    # Load the file as the startup scan does; T21Desc frees the exemplar.
    vdat.addEntries(DatFile(dat_path, None, True).entries, None, False, False)
    loaded = T21Desc(vdat.getEntry(*e2.tgi), vdat, release_exemplar=True)
    old_offset = loaded.entry.initialFileLocation

    # A longer first entry moves the second one in the file.
    bigger, _ = _make_t21(vdat, 0x9001, name="A" * 400, file_name=dat_path)
    write_t21_entries_to_dat(dat_path, [bigger], vdat, append_existing=True)

    assert loaded.entry.initialFileLocation != old_offset
    assert loaded.exemplar.GetProp(PROP_EXEMPLAR_NAME) == ["B"]


def test_t21_write_refuses_a_file_that_is_not_dbpf(tmp_path):
    vdat = make_vdat()
    path = tmp_path / "notes.dat"
    path.write_bytes(b"These are my notes.")
    entry, _ = _make_t21(vdat, 0x9001, file_name=str(path))
    with pytest.raises(ValueError, match="not a DBPF file"):
        write_t21_entries_to_dat(str(path), [entry], vdat, append_existing=True)
    assert path.read_bytes() == b"These are my notes."


def test_copy_mode_picks_its_builder_and_refuses_an_unknown_mode(tmp_path):
    vdat = make_vdat()
    src_path = str(tmp_path / "src.dat")
    src_entry, _desc = _make_t21(vdat, 0x5EC4B200, pattern=(0x01, 0x02, 0x04, 0x08), file_name=src_path)
    write_t21_entries_to_dat(src_path, [src_entry], vdat)
    vdat.addEntries([src_entry], None, False, False)

    comp_entry, comp_ex = T.build_t21_copy(T.COPY_COMPLEMENT, src_entry, vdat, str(tmp_path / "c.dat"),
                                           new_iid=0x5EC4B201)
    assert comp_entry.tgi[2] == 0x5EC4B201
    assert parse_t21_config(comp_ex).pattern == (0x0E, 0x0D, 0x0B, 0x07)
    ov_entry, _ex = T.build_t21_copy(T.COPY_OVERRIDE, src_entry, vdat, str(tmp_path / "o.dat"), new_iid=0x1)
    assert tuple(ov_entry.tgi) == tuple(src_entry.tgi)
    # An unknown mode made a complement before.
    with pytest.raises(ValueError):
        T.build_t21_copy("Complement", src_entry, vdat, str(tmp_path / "x.dat"), new_iid=0x5EC4B202)
    with pytest.raises(ValueError):
        T.build_t21_copy(T.COPY_NEW, src_entry, vdat, str(tmp_path / "x.dat"), new_iid=0x5EC4B202)
    assert not (tmp_path / "x.dat").exists()


def test_complement_refuses_a_pattern_size_that_is_not_valid(tmp_path):
    # Size 0 crashes the game: an inverted 4x4 pattern with size 0 is no complement.
    vdat = make_vdat()
    src_path = str(tmp_path / "src.dat")
    entry, desc = _make_t21(vdat, 0x5EC4B300, pattern=(0x01, 0x02, 0x04, 0x08), pattern_size=0, file_name=src_path)
    assert T.complement_pattern(desc) is None
    out = tmp_path / "comp.dat"
    with pytest.raises(ValueError, match="Pattern size 0"):
        build_complementary_t21(entry, vdat, str(out), new_iid=0x5EC4B301)
    assert not out.exists()

    assert T.complement_pattern(T21Config(pattern=(0x01, 0, 0, 0), pattern_size=5)) is None
    assert T.complement_pattern(T21Config(pattern=(0x01, 0, 0, 0), pattern_size=2)) == (0x02, 0x03, 0, 0)
    assert T.complement_pattern(T21Config(pattern=(0x03, 0x03, 0, 0), pattern_size=2)) is None


def test_reindex_moves_only_the_local_lot_objects():
    # A T21 save reindexes the lot objects. The objects of the cohort must stay in the cohort.
    vdat = make_vdat()
    cohort_tgi = (0x05342849, T21_GROUP_ID, 0x33335555)
    add_cohort(vdat, cohort_tgi, [(PROP_EXEMPLAR_TYPE, [EXEMPLAR_TYPE_T21]),
                                  (LOT_CONFIG_PROPERTY_FIRST, lot_object_row(0xCAFEBABE))])
    _entry, bare = make_exemplar_entry(vdat, (EXEMPLAR_TYPE_ID, T21_GROUP_ID, 0x7001), [], cohort_tgi=cohort_tgi)
    bare.ReindexLotConfig(False)
    assert not [p for p in bare.props if p.id >= LOT_CONFIG_PROPERTY_FIRST]

    own = lot_object_row(0xAABB0001)
    _entry, ex = make_exemplar_entry(vdat, (EXEMPLAR_TYPE_ID, T21_GROUP_ID, 0x7002),
                                     [(LOT_CONFIG_PROPERTY_FIRST + 3, own)], cohort_tgi=cohort_tgi)
    ex.ReindexLotConfig(False)
    assert [(p.id, p.values) for p in ex.props if p.id >= LOT_CONFIG_PROPERTY_FIRST] == [(LOT_CONFIG_PROPERTY_FIRST, own)]


def test_copies_are_named_after_the_source_or_their_own_id(tmp_path):
    vdat = make_vdat()
    src_path = str(tmp_path / "src.dat")
    unnamed, _ = make_exemplar_entry(vdat, (EXEMPLAR_TYPE_ID, T21_GROUP_ID, 0x55556666), [
        (PROP_EXEMPLAR_TYPE, [EXEMPLAR_TYPE_T21]), (PROP_NETWORK_TILE_ID, [0x4B00]),
        (PROP_PATTERN, [0x01, 0x02, 0x04, 0x08])], file_name=src_path)
    _e, var_ex = build_variant_t21(unnamed, vdat, str(tmp_path / "v.dat"), new_iid=0x2222)
    _e, comp_ex = build_complementary_t21(unnamed, vdat, str(tmp_path / "c.dat"), new_iid=0x2223)
    assert var_ex.GetProp(PROP_EXEMPLAR_NAME) == ["T21 0x00002222 (Variant)"]
    assert comp_ex.GetProp(PROP_EXEMPLAR_NAME) == ["T21 0x00002223 (Complement)"]

    named, _ = _make_t21(vdat, 0x5EC4B400, name="Lamps", pattern=(0x01, 0x02, 0x04, 0x08), file_name=src_path)
    _e, var_ex = build_variant_t21(named, vdat, str(tmp_path / "v2.dat"), new_iid=0x2224)
    _e, comp_ex = build_complementary_t21(named, vdat, str(tmp_path / "c2.dat"), new_iid=0x2225)
    _e, can_ex = build_cancellation_t21(named, vdat, str(tmp_path / "zzz.dat"))
    assert var_ex.GetProp(PROP_EXEMPLAR_NAME) == ["Lamps (Variant)"]
    assert comp_ex.GetProp(PROP_EXEMPLAR_NAME) == ["Lamps (Complement)"]
    assert can_ex.GetProp(PROP_EXEMPLAR_NAME) == ["[Removed] Lamps"]


def test_pattern_cells_leave_out_the_t21s_that_the_odds_leave_out():
    vdat = make_vdat()
    _, ok = _make_t21(vdat, 0xB001, pattern=(0x01, 0, 0, 0), zones=(1,), wealths=(1,))
    _, no_zone = _make_t21(vdat, 0xB002, zones=(), wealths=(1,))
    _, size0 = _make_t21(vdat, 0xB003, pattern_size=0, zones=(1,), wealths=(1,))
    assert pick_odds([ok, no_zone, size0]) == [1, 0, 0]
    claims = pattern_claims([ok, no_zone, size0])
    assert len(claims) == 4
    assert claims[0][0] == [ok] and claims[1][1] == []


def test_a_save_of_a_shadowed_t21_changes_only_its_own_file(tmp_path):
    from dataclasses import replace
    from types import SimpleNamespace

    from sc4pimx.SC4PIMApp import NoteBookPanel

    vdat = make_vdat()
    paths = [str(tmp_path / name) for name in ("lhd.dat", "rhd.dat")]
    for path, name in zip(paths, ("LHD", "RHD")):
        entry, _ = _make_t21(vdat, 0x9001, name=name, file_name=path)
        sibling, _ = _make_t21(vdat, 0x9002, name=name + " sibling", file_name=path)
        write_t21_entries_to_dat(path, [entry, sibling], None)
        vdat.addEntries(DatFile(path, None, True).entries, None, False, False)
    tgi = (EXEMPLAR_TYPE_ID, T21_GROUP_ID, 0x9001)
    [old] = vdat.shadowed_entries[tgi]
    desc = vdat.AddT21Entry(old, shadowed=True)

    def nothing(*_args):
        return None

    frame = SimpleNamespace(listItems=SimpleNamespace(Refresh=nothing),
                            tree=SimpleNamespace(GetSelection=nothing, GetItemData=nothing))
    page = SimpleNamespace(
        is_shadowed_copy=True, descriptor=desc, exemplar=desc.exemplar, virtual_dat=vdat, lotEditorWin=None,
        parent=SimpleNamespace(parent=frame), _maxis_folder=nothing, bSave=SimpleNamespace(Enable=nothing),
        cbCompressOnSave=SimpleNamespace(GetValue=lambda: False, SetValue=nothing),
        listProperties=SimpleNamespace(DeleteAllItems=nothing), FillTheList=nothing, _show_name_in_tab=nothing)
    page._safe_exemplar_name = lambda: NoteBookPanel._safe_exemplar_name(page)
    page.InternalSave = lambda path: NoteBookPanel.InternalSave(page, path)
    T.apply_t21_config(desc.exemplar, replace(desc.to_config(), name="LHD edited"), vdat.properties)

    NoteBookPanel.OnSaveTab(page, None)

    names = [{tgi[2]: props[PROP_EXEMPLAR_NAME] for tgi, props in _read_dat(path, vdat).items()} for path in paths]
    assert names == [{0x9001: ["LHD edited"], 0x9002: ["LHD sibling"]}, {0x9001: ["RHD"], 0x9002: ["RHD sibling"]}]
    assert vdat.t21ShadowedDescriptors == [desc] and desc.name == "LHD edited"
