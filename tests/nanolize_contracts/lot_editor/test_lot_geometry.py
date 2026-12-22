"""Lot bounds, rotation, cardinal labels and animation scale of the lot editor."""

import pytest
import wx
from OpenGL import GL

from sc4pimx import SC4LotPreview as preview
from sc4pimx.SC4LotPreview import (
    T21_PROP_REACH,
    LotEditorWin,
    LotObjectExceedsBounds,
    RotCW,
    cardinal_label_points,
)
from sc4pimx.SC4T21Editor import T21EditorMixin


def row(kind, x, z, half=1.0):
    """The 13 values of a lot object centred at (x, z) metres, its box *half* metres round the centre."""
    coords = (x, 0.0, z, x - half, z - half, x + half, z + half)
    return [kind, 0, 0, *(int(round(c * 65536)) & 0xFFFFFFFF for c in coords), 0, 1, 0x1234]


# A lot of 2 x 3 tiles is 32 m by 48 m.
@pytest.mark.parametrize(
    "x, z, outside",
    [
        (1.0, 1.0, False),
        (31.0, 47.0, False),
        (0.5, 24.0, True),
        (16.0, 0.5, True),
        (31.5, 24.0, True),
        (16.0, 47.5, True),
        (16.0, 40.0, False),
        (40.0, 16.0, True),
    ],
)
def test_a_building_is_outside_when_any_part_of_it_leaves_the_lot(x, z, outside):
    assert LotObjectExceedsBounds(row(0, x, z), 2, 3) is outside
    # A T21 tile gives a building no extra room.
    assert LotObjectExceedsBounds(row(0, x, z), 2, 3, is_t21=True) is outside


@pytest.mark.parametrize("kind", [1, 4])
@pytest.mark.parametrize(
    "x, z, outside, outside_t21",
    [
        (0.0, 0.0, False, False),
        (32.0, 48.0, False, False),
        (-0.5, 8.0, True, False),
        (8.0, -0.5, True, False),
        (32.5, 8.0, True, False),
        (8.0, 48.5, True, False),
        (-16.0, -16.0, True, False),
        (48.0, 64.0, True, False),
        (-16.5, 8.0, True, True),
        (8.0, -16.5, True, True),
        (48.5, 8.0, True, True),
        (8.0, 64.5, True, True),
    ],
)
def test_props_and_flora_are_judged_by_their_centre(kind, x, z, outside, outside_t21):
    assert T21_PROP_REACH == 1
    assert LotObjectExceedsBounds(row(kind, x, z, half=4.0), 2, 3) is outside
    assert LotObjectExceedsBounds(row(kind, x, z, half=4.0), 2, 3, True) is outside_t21


@pytest.mark.parametrize("kind", [2, 5, 6, 7])
@pytest.mark.parametrize(
    "x, z, outside",
    [
        (8.0, 8.0, False),
        (0.0, 0.0, False),
        (31.5, 47.5, False),
        (-0.5, 8.0, True),
        (8.0, -0.5, True),
        (32.0, 8.0, True),
        (8.0, 48.0, True),
    ],
)
def test_tile_objects_are_judged_by_the_tile_their_centre_is_in(kind, x, z, outside):
    assert LotObjectExceedsBounds(row(kind, x, z, half=8.0), 2, 3) is outside
    assert LotObjectExceedsBounds(row(kind, x, z, half=8.0), 2, 3, is_t21=True) is outside


def test_a_row_of_an_unknown_kind_is_never_outside():
    assert LotObjectExceedsBounds(row(3, -500.0, 500.0), 1, 1) is False


@pytest.mark.parametrize(
    "point, turned", [((0, 0), (0, 0)), ((1, 0), (0, 1)), ((0, 1), (-1, 0)), ((2.5, -3.0), (3.0, 2.5))]
)
def test_rot_cw_turns_a_point_a_quarter(point, turned):
    assert RotCW(*point) == turned
    assert RotCW(*RotCW(*RotCW(*turned))) == point


def labelled(points):
    return [(label, x, y) for label, x, y in points]


def test_cardinal_labels_sit_a_margin_outside_the_lot():
    assert labelled(cardinal_label_points(16, 24, 6.0)) == [
        ("N", -1.0, -30.0),
        ("S", -1.0, 30.0),
        ("E", 22.0, -1.0),
        ("W", -22.0, -1.0),
    ]


@pytest.mark.parametrize(
    "turns, expected",
    [
        (1, [("N", 30.0, -1.0), ("S", -30.0, -1.0), ("E", 1.0, 22.0), ("W", 1.0, -22.0)]),
        (2, [("N", 1.0, 30.0), ("S", 1.0, -30.0), ("E", -22.0, 1.0), ("W", 22.0, 1.0)]),
        (3, [("N", -30.0, 1.0), ("S", 30.0, 1.0), ("E", -1.0, -22.0), ("W", -1.0, 22.0)]),
    ],
)
def test_cardinal_labels_turn_in_quarter_turns_that_wrap(turns, expected):
    for equivalent in (turns, turns + 4, turns - 4):
        assert labelled(cardinal_label_points(16, 24, 6.0, equivalent)) == expected


def test_an_animation_pixel_covers_half_as_many_metres_at_each_closer_zoom():
    assert [LotEditorWin.atc_world_scale(zoom) for zoom in range(5)] == pytest.approx(
        [1.3, 0.65, 0.325, 0.1625, 0.08125]
    )


def test_the_editor_is_a_wx_frame_with_the_t21_editing():
    assert issubclass(LotEditorWin, wx.Frame)
    assert issubclass(LotEditorWin, preview.wx.Frame)
    assert issubclass(LotEditorWin, T21EditorMixin)
    assert LotEditorWin.atc_world_scale(0) == pytest.approx(1.3)


def test_the_module_offers_the_gl_constants_it_draws_with():
    names = ("GL_ALWAYS", "GL_BLEND", "GL_DEPTH_TEST", "GL_EQUAL", "GL_FALSE", "GL_LEQUAL", "GL_TRUE")
    offered = [
        preview.GL_ALWAYS,
        preview.GL_BLEND,
        preview.GL_DEPTH_TEST,
        preview.GL_EQUAL,
        preview.GL_FALSE,
        preview.GL_LEQUAL,
        preview.GL_TRUE,
    ]
    assert offered == [getattr(GL, name) for name in names]
