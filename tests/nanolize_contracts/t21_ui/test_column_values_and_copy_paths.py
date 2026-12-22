"""Values and order of the T21 list columns, the scope choice, and where a T21 copy can go."""

import os
import struct

import pytest

from sc4pimx.SC4DatTools import SC4Entry
from sc4pimx.SC4T21Data import (
    PROP_NETWORK_TILE_ID,
    PROP_PATTERN,
    PROP_PATTERN_SIZE,
    PROP_WEALTH,
    PROP_ZONES,
    T21Desc,
)
from sc4pimx.SC4T21Editor import SimBase
from sc4pimx.T21ListColumns import (
    COLUMN_FILTER_MAX_VALUES,
    T21_RULE_COLUMNS,
    T21_SCOPES,
    column_token_sort_key,
    t21_column_text,
    t21_column_tokens,
)
from sc4pimx.T21ManagerDlg import (
    COPY_COMPLEMENT,
    COPY_NEW,
    COPY_OVERRIDE,
    COPY_REMOVE,
    COPY_VARIANT,
    copy_default_path,
    copy_path_problem,
)


def int_prop(prop_id, type_code, fmt, values):
    head = struct.pack("<IHHBHH", prop_id, type_code, 0x80, 0, len(values), 0)
    return head + struct.pack("<%d%s" % (len(values), fmt), *values)


def make_desc(tmp_path, file_name="mod.dat", tiles=(0x05004B00,), zones=(1,), wealths=(1,), size=4, **ctor):
    props = [
        int_prop(PROP_NETWORK_TILE_ID, 0x300, "I", tiles),
        int_prop(PROP_PATTERN, 0x100, "B", [15, 15, 15, 15]),
        int_prop(PROP_PATTERN_SIZE, 0x100, "B", [size]),
        int_prop(PROP_ZONES, 0x100, "B", zones),
        int_prop(PROP_WEALTH, 0x100, "B", wealths),
    ]
    body = b"EQZB1###" + struct.pack("<IIII", 0, 0, 0, len(props)) + b"".join(props)
    path = tmp_path / file_name
    path.write_bytes(body)
    header = struct.pack("IIIII", 0x6534284A, 0x89AC5643, 0x1001, 0, len(body))
    desc = T21Desc(SC4Entry(header, 0, str(path)), **ctor)
    desc.refresh_from_exemplar(desc.exemplar)
    return desc


def test_only_zones_and_wealth_are_rule_columns_with_a_text(tmp_path):
    assert tuple(T21_RULE_COLUMNS) == ("zones", "wealth")
    assert COLUMN_FILTER_MAX_VALUES == 60
    desc = make_desc(tmp_path, zones=(15, 0), wealths=(3, 1))
    assert t21_column_text(desc, "zones") == "None Plopped"
    assert t21_column_text(desc, "wealth") == "$,$$$"
    assert [t21_column_text(desc, key) for key in ("name", "tile_id", "status", "file", "rot")] == [""] * 5
    empty = make_desc(tmp_path, "empty.dat", zones=(), wealths=())
    assert t21_column_text(empty, "zones") == ""
    assert t21_column_text(empty, "wealth") == ""
    almost = make_desc(tmp_path, "almost.dat", zones=tuple(range(15)), wealths=(0, 1, 2))
    assert t21_column_text(almost, "zones") == "None R-L R-M R-H C-L C-M C-H Ag I-M I-H Military Airport Seaport Spaceport Landfill"
    assert t21_column_text(almost, "wealth") == "None,$,$$"
    every = make_desc(tmp_path, "every.dat", zones=tuple(range(16)), wealths=(0, 1, 2, 3))
    assert [t21_column_text(every, key) for key in T21_RULE_COLUMNS] == ["All", "All"]


def test_a_row_has_one_filter_value_per_zone_wealth_and_tile_id(tmp_path):
    desc = make_desc(tmp_path, tiles=(0x05004B00, 0x05004B10), zones=(1, 7), wealths=(0, 2))
    assert t21_column_tokens(desc, "zones") == {"R-L", "Ag"}
    assert t21_column_tokens(desc, "wealth") == {"None", "$$"}
    assert t21_column_tokens(desc, "tile_id") == {"0x05004B00", "0x05004B10"}
    assert t21_column_tokens(desc, "name") == {""}
    empty = make_desc(tmp_path, "empty.dat", zones=(), wealths=())
    assert t21_column_tokens(empty, "zones") == set()
    assert t21_column_tokens(empty, "wealth") == set()


@pytest.mark.parametrize("key, ordered", [
    # Zone, wealth and status values keep the order of the game and of the guide; other values come after.
    ("zones", ["None", "R-L", "R-M", "C-H", "Ag", "I-M", "Military", "Plopped", "aaa", "Zzz"]),
    ("wealth", ["None", "$", "$$", "$$$", "#", "a"]),
    ("status", ["Base", "Base (Overridden)", "Plugin", "Override", "Shadowed", "Aaa"]),
    # Other columns sort by text without regard to case.
    ("name", ["apple", "Banana", "cherry", "Date"]),
    ("tile_id", ["0x00000010", "0x00004B00", "0x05004B00"]),
])
def test_filter_values_sort_in_the_order_of_their_column(key, ordered):
    for start in (ordered[::-1], ordered[1::2] + ordered[::2]):
        assert sorted(start, key=lambda token: column_token_sort_key(key, token)) == ordered


def test_the_scope_choice_lists_five_scopes_and_finds_replaced_and_broken_t21s(tmp_path):
    assert [label for label, test in T21_SCOPES] == [
        "All", "Base Game Only", "Plugins Only", "Overrides Only", "Errors Only"]
    assert T21_SCOPES[0][1] is None
    good = make_desc(tmp_path, "good.dat")
    crash = make_desc(tmp_path, "crash.dat", size=0)
    shadowed = make_desc(tmp_path, "shadowed.dat", is_shadowed=True)
    base = make_desc(tmp_path, "SimCity_1.dat", maxis_folder=str(tmp_path), is_shadowed=True)
    rows = [good, crash, shadowed, base, "a model row"]
    shown = {label: [row for row in rows if test(row)] for label, test in T21_SCOPES[1:]}
    assert shown == {
        "Base Game Only": [base],
        "Plugins Only": [good, crash, shadowed],
        "Overrides Only": [shadowed, base],
        "Errors Only": [crash, shadowed, base],
    }


def test_the_suggested_file_of_each_kind_of_copy():
    src = os.path.join("mods", "lamps.dat")
    expected = {
        COPY_OVERRIDE: "zzz_Lamps_Override.dat",
        COPY_REMOVE: "zzz_Remove_Lamps.dat",
        COPY_VARIANT: "Lamps_Variant.dat",
        COPY_COMPLEMENT: "Lamps_OtherCells.dat",
        COPY_NEW: "Lamps.dat",
    }
    for mode, name in expected.items():
        # Next to the source; in Plugins for a base-game source or for no source.
        assert copy_default_path(mode, "Lamps", src, False, "Plugins") == os.path.join("mods", name)
        assert copy_default_path(mode, "Lamps", src, True, "Plugins") == os.path.join("Plugins", name)
        assert copy_default_path(mode, "Lamps", "", False, "Plugins") == os.path.join("Plugins", name)
    assert copy_default_path(COPY_NEW, "Lamps", "", False, "") == "Lamps.dat"


def test_a_copy_file_is_refused_with_the_first_reason_that_holds(tmp_path):
    def yes(path):
        return True

    def no(path):
        return False

    src = str(tmp_path / "lamps.dat")
    other = str(tmp_path / "other.dat")
    assert copy_path_problem(COPY_NEW, "", "", no) == "Select a .dat file."
    assert copy_path_problem(COPY_NEW, "   ", "", no) == "Select a .dat file."
    for name in ("a.dat", "a.sc4desc", "a.SC4Lot", "a.SC4MODEL"):
        assert copy_path_problem(COPY_NEW, str(tmp_path / name), "", no, yes) is None
    assert copy_path_problem(COPY_NEW, str(tmp_path / "a.zip"), "", yes, no) == (
        "The game loads only .dat, .SC4Lot, .SC4Desc and .SC4Model files.")
    assert copy_path_problem(COPY_NEW, other, "", yes, no) == "SC4PIM-X does not load files from this folder."
    protected = "This file is a SimCity 4 base-game file. Select a file in your Plugins folder."
    assert copy_path_problem(COPY_NEW, other, "", yes, yes) == protected
    assert copy_path_problem(COPY_OVERRIDE, src, src, yes) == protected

    same = "A copy with the same ID must go in a different file than the original."
    again = os.path.join(str(tmp_path), ".", "lamps.dat")
    for mode in (COPY_OVERRIDE, COPY_REMOVE):
        assert copy_path_problem(mode, src, src, no) == same
        assert copy_path_problem(mode, again, src, no) == same
        assert copy_path_problem(mode, other, src, no) is None
    for mode in (COPY_VARIANT, COPY_COMPLEMENT, COPY_NEW):
        assert copy_path_problem(mode, src, src, no) is None


def test_the_base_of_a_simulated_world_holds_the_tile_and_the_cell_of_the_edited_tile():
    base = SimBase(0x05004B00, 3, True, None, (2, 1))
    assert (base.tile, base.rotation, base.flipped, base.anchor, base.offset) == (0x05004B00, 3, True, None, (2, 1))
    tile, rotation, flipped, anchor, offset = SimBase(tile=1, rotation=0, flipped=False, anchor=(4, 5), offset=(0, 0))
    assert (tile, rotation, flipped, anchor, offset) == (1, 0, False, (4, 5), (0, 0))
