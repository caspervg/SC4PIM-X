"""The alpha-texture shadow projector and the rule for which materials cast."""
import numpy
import pytest

from sc4pimx.S3DReader import (
    material_casts_shadow,
    project_indexed_shadow_decals,
    project_shadow_decal,
)

# A wall in the x/y plane. Light along (0, -1, 1) lays a point of height y at depth z = y.
WALL = ((0.0, 0.0, 0.0), (2.0, 0.0, 0.0), (0.0, 4.0, 0.0))
WALL_UVS = ((0.0, 0.0), (1.0, 0.0), (0.0, 1.0))
LIGHT = (0.0, -1.0, 1.0)


def check_decal(decal, xs, zs, plane_y, uvs, bounds):
    positions, quad_uvs, uv_bounds = decal
    expected = [[xs[0], plane_y, zs[0]], [xs[1], plane_y, zs[0]],
                [xs[1], plane_y, zs[1]], [xs[0], plane_y, zs[1]]]
    assert positions.shape == (4, 3)
    assert quad_uvs.shape == (4, 2)
    assert positions.dtype == numpy.float32
    assert quad_uvs.dtype == numpy.float32
    numpy.testing.assert_allclose(positions, expected, atol=1e-5)
    numpy.testing.assert_allclose(quad_uvs, uvs, atol=1e-5)
    assert uv_bounds == pytest.approx(bounds)


def test_a_triangle_gives_the_ground_quad_with_the_fitted_uvs():
    decal = project_shadow_decal(WALL, WALL_UVS, LIGHT)

    check_decal(decal, (0, 2), (0, 4), 0.0, [[0, 0], [1, 0], [1, 1], [0, 1]], (0.0, 0.0, 1.0, 1.0))


def test_the_receiver_plane_moves_the_quad():
    decal = project_shadow_decal(WALL, WALL_UVS, LIGHT, -2.0)

    check_decal(decal, (0, 2), (2, 6), -2.0, [[0, 0], [1, 0], [1, 1], [0, 1]], (0.0, 0.0, 1.0, 1.0))


@pytest.mark.parametrize("positions, uvs, direction", [
    (WALL[:2], WALL_UVS[:2], LIGHT),                       # fewer than three points
    ((), (), LIGHT),                                       # nothing at all
    (WALL, WALL_UVS[:2], LIGHT),                           # one UV short
    ([p[:2] for p in WALL], WALL_UVS, LIGHT),              # flat points
    (WALL, WALL_UVS, (0.0, -1.0)),                         # short direction
    (WALL, WALL_UVS, (1.0, 0.0, 1.0)),                     # light parallel to the ground
    (WALL, WALL_UVS, (0.0, -0.5e-6, 1.0)),                 # nearly parallel
    (WALL, WALL_UVS, (0.0, -1.0, 0.0)),                    # the wall seen edge on
    (((0, 0, 0), (1, 1, 0), (2, 2, 0)), WALL_UVS, LIGHT),  # shadow is one line
    (((float("nan"), 0, 0),) + WALL[1:], WALL_UVS, LIGHT),
    (WALL, ((float("inf"), 0),) + WALL_UVS[1:], LIGHT),
    (WALL, WALL_UVS, (0.0, -1.0, float("nan"))),
])
def test_a_degenerate_projection_gives_none(positions, uvs, direction):
    assert project_shadow_decal(positions, uvs, direction) is None


def indices(*values):
    return numpy.asarray(values, dtype=numpy.uint16).tobytes(), len(values)


# Two walls ten metres apart, four corners each.
POSITIONS = numpy.asarray(
    [(x, y, 0.0) for x0 in (0.0, 10.0) for x, y in ((x0, 0), (x0 + 2, 0), (x0 + 2, 4), (x0, 4))])
UVS = numpy.asarray([(0, 0), (1, 0), (1, 1), (0, 1)] * 2, dtype=float)
SQUARE_UVS = [[0, 0], [1, 0], [1, 1], [0, 1]]


def check_walls(decals, *lefts):
    assert len(decals) == len(lefts)
    for decal, left in zip(decals, lefts):
        check_decal(decal, (left, left + 2), (0, 4), 0.0, SQUARE_UVS, (0.0, 0.0, 1.0, 1.0))


@pytest.mark.parametrize("index_values, prims", [
    ((4, 5, 6, 4, 6, 7, 0, 1, 2, 0, 2, 3), [(0, 0, 12)]),       # triangle list
    ((4, 5, 7, 6, 0, 1, 3, 2), [(1, 4, 4), (1, 0, 4)]),         # strips
    ((4, 5, 6, 7, 0, 1, 2, 3), [(2, 0, 8)]),                    # quads
])
def test_each_separate_island_gets_its_own_decal_in_vertex_order(index_values, prims):
    decals = project_indexed_shadow_decals(POSITIONS, UVS, indices(*index_values), prims, LIGHT)

    check_walls(decals, 0.0, 10.0)


def test_primitives_sharing_a_vertex_make_one_island():
    decals = project_indexed_shadow_decals(
        POSITIONS, UVS, indices(0, 1, 2, 2, 4, 5), [(0, 0, 6)], LIGHT)

    assert len(decals) == 1
    positions = decals[0][0]
    assert (positions[:, 0].min(), positions[:, 0].max()) == pytest.approx((0.0, 12.0))


@pytest.mark.parametrize("prims", [
    [],
    [(3, 0, 6)],   # unknown primitive type
    [(0, 0, 2)],   # too short
    [(0, 3, 6)],   # runs past the index block
])
def test_unusable_primitives_give_no_decal(prims):
    assert project_indexed_shadow_decals(POSITIONS, UVS, indices(0, 1, 2, 0, 2, 3), prims, LIGHT) == []


def test_degenerate_and_out_of_range_faces_are_skipped():
    # A repeated vertex and a face with an index past the vertices join nothing.
    decals = project_indexed_shadow_decals(
        POSITIONS, UVS, indices(0, 1, 2, 4, 4, 5, 0, 4, 99), [(0, 0, 9)], LIGHT)

    check_walls(decals, 0.0)


def test_given_components_are_used_instead_of_the_primitives():
    decals = project_indexed_shadow_decals(
        POSITIONS, UVS, indices(), [], LIGHT, components=[[4, 5, 6, 7], [0, 1]])

    check_walls(decals, 10.0)


def test_indexed_decals_use_the_receiver_plane():
    decals = project_indexed_shadow_decals(
        POSITIONS, UVS, indices(0, 1, 2), [(0, 0, 3)], LIGHT, -2.0)

    assert len(decals) == 1
    numpy.testing.assert_allclose(decals[0][0][:, 1], -2.0)


@pytest.mark.parametrize("material, casts", [
    ({}, True),
    ({"flags": 0}, True),
    ({"flags": 15}, True),
    ({"flags": 16, "srcBlend": 4, "dstBlend": 5}, True),
    ({"flags": 0x13, "srcBlend": 1, "dstBlend": 5}, True),
    ({"flags": 16, "srcBlend": 2, "dstBlend": 5}, False),
    ({"flags": 16, "srcBlend": 4, "dstBlend": 1}, False),
    ({"flags": 16}, False),
])
def test_only_unblended_or_ordinary_alpha_materials_cast(material, casts):
    assert material_casts_shadow(material) == casts
