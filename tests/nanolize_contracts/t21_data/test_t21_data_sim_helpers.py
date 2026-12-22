"""The simulator functions: textures, view frames, layouts and worlds."""

from sc4pimx import SC4T21Sim as S
from sc4pimx.SC4NetworkRules import PlacedCell


def test_run_majority_ignores_zero_and_breaks_ties_low():
    assert S.run_majority([0, 0, 0, 6], 16) == 6
    assert S.run_majority([2, 1, 1, 2], 16) == 1
    assert S.run_majority([3, 3, 1], 4) == 3
    assert S.run_majority([0, 0], 4) == 0
    assert S.run_majority([], 4) == 0


def test_texture_variation_per_zone_and_wealth():
    assert [S.variation_for(0, w) for w in range(4)] == [0, 0, 0, 0]
    assert [S.variation_for(1, w) for w in range(4)] == [1, 1, 2, 3]
    assert [S.variation_for(5, w) for w in (1, 2, 3)] == [4, 5, 6]
    assert [S.variation_for(7, w) for w in (1, 2, 3)] == [7, 7, 7]
    assert [S.variation_for(15, w) for w in (1, 2, 3)] == [1, 1, 1]
    assert S.variation_for(21, 2) == S.variation_for(5, 2) == 5


def test_sidewalk_texture_under_a_flat_tile():
    assert S.under_texture_for(0, 0) == 0
    assert S.under_texture_for(1, 1) == 0x08100000
    assert S.under_texture_for(1, 0) == 0x08200000
    assert S.under_texture_for(6, 3) == 0x08300000
    assert S.under_texture_for(7, 2) == 0x08400000
    assert S.under_texture_for(8, 3) == 0x08200000
    assert S.under_texture_for(14, 0) == 0x08400000
    assert S.under_texture_for(6, 3, rail_only=True) == 0x08400000
    assert S.under_texture_for(0, 0, rail_only=True) == 0


def test_points_and_texture_flags_between_view_frames():
    assert S.view_to_view(0, 0, 2, 1, 0, 2) == (16, 0)
    assert S.view_to_view(2, 5, 2, 0, -1, 2) == (2, -11)
    assert S.view_to_view(2, 5, 0, 0, 0, 2) == (14, 11)
    for rot in range(4):
        assert S.view_to_view(3, 7, rot, 0, 0, rot) == (3, 7)
        assert S.cell_texture_flag(rot, False, rot) == 0
        assert S.cell_texture_flag(rot, True, rot) == 0x80000000


def test_default_layout_of_a_tile():
    assert S.LAYOUTS == ("single", "run", "avenue", "block", "piece")
    assert S.AVENUE_STRAIGHT == 0x04006100
    assert S.default_layout(S.AVENUE_STRAIGHT) == "avenue"
    assert S.default_layout(0x4B00) == "run"
    assert S.default_layout(0x12345678) == "single"


def test_a_piece_without_the_tile_has_no_world():
    cells = [PlacedCell(0, 0, 0x4C00, 0, False, [], True)]
    assert S.build_world("piece", 0x4B00, 0, False, (1, 1), (1, 1)) is None
    assert S.build_world("piece", 0x4B00, 0, False, (1, 1), (1, 1), cells) is None
    assert S.build_world("piece", 0x4C00, 0, False, (1, 1), (1, 1), cells) is not None
