"""Frame transforms, pattern grid helpers and ID text of the T21 data module."""

import pytest

from sc4pimx import SC4T21Data as T


def test_lot_and_world_frames_for_every_rotation_and_flip():
    assert [T.lot_to_world(2, 5, r, False) for r in range(4)] == [(14, 11), (5, 14), (2, 5), (11, 2)]
    assert [T.lot_to_world(2, 5, r, True) for r in range(4)] == [(2, 11), (11, 14), (14, 5), (5, 2)]
    assert [T.world_to_lot(*p, r, False) for r, p in enumerate([(14, 11), (5, 14), (2, 5), (11, 2)])] == [(2, 5)] * 4
    assert [T.world_to_lot(*p, r, True) for r, p in enumerate([(2, 11), (11, 14), (14, 5), (5, 2)])] == [(2, 5)] * 4


def test_view_rotations():
    assert [T.view_rotation(r, False) for r in range(4)] == [0, 1, 2, 3]
    assert [T.view_rotation(r, True) for r in range(4)] == [0, 3, 2, 1]
    assert [T.t21_view_rotation(0, r) for r in range(4)] == [2, 1, 0, 3]
    assert [T.t21_view_rotation(0, r, True) for r in range(4)] == [2, 3, 0, 1]
    assert [T.t21_view_rotation(1, r) for r in range(4)] == [3, 2, 1, 0]
    assert [T.t21_view_rotation(3, r, True) for r in range(4)] == [1, 2, 3, 0]


def test_flip_of_a_lot_object_row_mirrors_x_and_facing_and_undoes_itself():
    fixed = 65536
    # kind, lod, facing, x, y, z, min x, min z, max x, max z, 0, object ID, IID
    row = [1, 0, 1, 3 * fixed, 0, 12 * fixed, 2 * fixed, 11 * fixed, 4 * fixed, 13 * fixed, 0, 7, 0xAABBCCDD]
    original = list(row)
    flipped = T.flip_lot_object_values(row)
    assert flipped == [1, 0, 3, 13 * fixed, 0, 12 * fixed, 12 * fixed, 11 * fixed, 14 * fixed, 13 * fixed, 0, 7,
                       0xAABBCCDD]
    assert row == original
    assert T.flip_lot_object_values(flipped) == original
    # x = -2 m is stored as two's complement and mirrors to 18 m.
    row[3] = 0x100000000 - 2 * fixed
    assert T.flip_lot_object_values(row)[3] == 18 * fixed
    assert T.flip_lot_object_values(T.flip_lot_object_values(row))[3] == 0x100000000 - 2 * fixed
    assert [T.flip_lot_object_values([1, 0, o] + original[3:])[2] for o in range(4)] == [0, 3, 2, 1]


def test_a_row_shorter_than_ten_values_is_returned_as_it_is():
    assert T.flip_lot_object_values([1, 0, 1, 5, 0, 0, 1, 1, 2]) == [1, 0, 1, 5, 0, 0, 1, 1, 2]
    assert T.flip_lot_object_values([]) == []


def test_normalize_pattern_and_size():
    assert T.normalize_pattern(None) == (0, 0, 0, 0)
    assert T.normalize_pattern([]) == (0, 0, 0, 0)
    assert T.normalize_pattern([0x101, 2]) == (1, 2, 0, 0)
    assert T.normalize_pattern([1, 2, 3, 4, 5]) == (1, 2, 3, 4)
    assert [T.normalize_pattern_size(v) for v in (None, [], (), 0, 1, 4, 5, [3], (2, 9))] == [4, 4, 4, 4, 1, 4, 4, 3, 2]


def test_pattern_cells_wrap_at_the_grid_size():
    pattern = (0x01, 0x02, 0x04, 0x08)
    assert T.pattern_cell_active(pattern, 4, 0, 0) is True
    assert T.pattern_cell_active(pattern, 4, 1, 0) is False
    assert T.pattern_cell_active(pattern, 4, 5, 9) is True
    assert T.pattern_cell_active(pattern, 3, 3, 3) is True
    assert T.pattern_cell_active(pattern, 3, 3, 1) is False
    assert T.pattern_cell_active((), 4, 0, 0) is False


def test_setting_and_clearing_a_pattern_cell():
    start = (0, 0, 0, 0)
    on = T.set_pattern_cell(start, 4, 2, 1, True)
    assert on == (0, 0x04, 0, 0)
    assert T.set_pattern_cell(on, 4, 2, 1, True) == (0, 0x04, 0, 0)
    assert T.set_pattern_cell(on, 4, 6, 5, False) == start
    assert T.set_pattern_cell((), 2, 3, 2, True) == (0x02, 0, 0, 0)
    assert start == (0, 0, 0, 0)


def test_invert_and_presets():
    assert T.invert_pattern((0x01, 0x02, 0x04, 0x08)) == (0x0E, 0x0D, 0x0B, 0x07)
    assert T.invert_pattern((0x05, 0x02, 0x05, 0x0F), 3) == (0x02, 0x05, 0x02, 0x00)
    assert T.invert_pattern((0, 0xFF, 0xFF, 0xFF), 1) == (0x01, 0, 0, 0)
    assert T.PATTERN_PRESETS == ("all", "checker", "diagonal", "invert", "clear")
    got = {p: T.pattern_preset(p, (0x01, 0x02, 0x00, 0x00), 3) for p in T.PATTERN_PRESETS}
    assert got == {"all": (7, 7, 7, 0), "checker": (5, 2, 5, 0), "diagonal": (1, 2, 4, 0), "invert": (6, 5, 7, 0),
                   "clear": (0, 0, 0, 0)}
    with pytest.raises(KeyError):
        T.pattern_preset("stripes", (0, 0, 0, 0), 4)


def test_parse_id_accepts_1_to_32_bits_only():
    assert [T.parse_id(s) for s in ("1", " 0x4B00 ", "300", "0xFFFFFFFF")] == [1, 0x4B00, 300, 0xFFFFFFFF]
    assert [T.parse_id(s) for s in ("0", "-1", "0x100000000", "abc", "", "010")] == [None] * 6


def test_tile_id_text_replacement_and_formatting():
    assert T.parse_tile_id_text("0x5004B00, 0x5004B00; 300 ") == ((0x5004B00, 300), [])
    assert T.parse_tile_id_text("0x5004B00,abc;0x1FFFFFFFF 0") == ((0x5004B00,), ["abc", "0x1FFFFFFFF", "0"])
    assert T.parse_tile_id_text("  ") == ((), [])
    assert T.replace_tile_id((0xA, 0xB, 0xC), 0xB, 0xD) == (0xA, 0xD, 0xC)
    assert T.replace_tile_id((0xA, 0xB), 0xB, 0xA) == (0xA,)
    assert T.replace_tile_id((0xA,), 0xF, 0xD) == (0xD, 0xA)
    assert T.replace_tile_id((), 0xF, 0xD) == (0xD,)
    assert T.format_tile_ids(()) == "0x00000000"
    assert T.format_tile_ids((0x4B00,)) == "0x00004B00"
    assert T.format_tile_ids((0x5C500000, 1, 2)) == "0x5C500000 (+2)"


def test_allowed_rotations_of_a_mask():
    assert T.allowed_rotations(0) == ()
    assert T.allowed_rotations(0b0101) == (0, 2)
    assert T.allowed_rotations(0x1F) == (0, 1, 2, 3)
