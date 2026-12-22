from dataclasses import replace

import numpy
import pytest

from sc4pimx.SC4CityContext import (
    MAT_LAMP,
    MAX_CONTEXT_VERTICES,
    MAX_NIGHT_LIGHTS,
    STYLE_URBAN,
    Box,
    build_context_ambient_mesh,
    build_context_mesh,
    generate_city_context,
    light_context_vertices,
    road_edges_from_flags,
)


def empty_scene():
    """A generated 2 x 4 tile lot with every piece of geometry taken out."""
    scene = generate_city_context(2, 4, road_edges_from_flags(8), STYLE_URBAN, 12345)
    return replace(scene, rects=(), boxes=(), roofs=(), trees=(), detail_rects=(), detail_boxes=(), detail_quads=())


def test_a_scene_without_geometry_gives_empty_batches():
    mesh = build_context_mesh(empty_scene())
    assert mesh.vertex_count == 0
    for vertices in (mesh.vertices, mesh.detail_vertices, mesh.night_vertices, mesh.shadow_vertices):
        assert vertices.shape == (0, 9)
        assert vertices.dtype == numpy.float32
    assert mesh.normals.shape == mesh.detail_normals.shape == (0, 3)


def test_a_block_is_centred_on_the_lot_scaled_vertically_and_open_at_the_bottom():
    # The lot is 32 m x 64 m, so its centre is (16, 32).
    block = Box("wall", 10.0, 20.0, 14.0, 28.0, 1.0, 5.0)
    mesh = build_context_mesh(replace(empty_scene(), boxes=(block,), vertical_scale=2.0))
    assert mesh.positions.shape == (30, 3)
    assert mesh.positions.min(axis=0).tolist() == [-6.0, 2.0, -12.0]
    assert mesh.positions.max(axis=0).tolist() == [-2.0, 10.0, -4.0]
    assert sorted(set(map(tuple, mesh.normals.tolist()))) == [
        (-1.0, 0.0, 0.0),
        (0.0, 0.0, -1.0),
        (0.0, 0.0, 1.0),
        (0.0, 1.0, 0.0),
        (1.0, 0.0, 0.0),
    ]
    assert numpy.all(mesh.colors[:, 3] == 1.0)
    darker = build_context_mesh(replace(empty_scene(), boxes=(replace(block, tint=0.5),)))
    assert darker.colors[:, :3] == pytest.approx(mesh.colors[:, :3] * 0.5, abs=1e-6)
    assert mesh.vertex_count == 30
    assert len(mesh.night_vertices) == 0


def test_only_the_first_lamps_glow_at_night():
    lamps = tuple(Box(MAT_LAMP, 15.0, 31.0, 17.0, 33.0, 4.0, 5.0) for _ in range(MAX_NIGHT_LIGHTS + 1))
    assert MAX_NIGHT_LIGHTS == 800
    one = build_context_mesh(replace(empty_scene(), detail_boxes=lamps[:1]))
    assert len(one.night_vertices) == 30
    many = build_context_mesh(replace(empty_scene(), detail_boxes=lamps))
    assert len(many.detail_vertices) == 801 * 30
    assert len(many.night_vertices) == 800 * 30


def test_the_vertex_ceiling_cuts_whole_triangles_and_leaves_nothing_for_later_batches():
    assert MAX_CONTEXT_VERTICES == 500_000
    block = Box("wall", 0.0, 0.0, 1.0, 1.0, 0.0, 1.0)
    lamp = Box(MAT_LAMP, 0.0, 0.0, 1.0, 1.0, 0.0, 1.0)
    mesh = build_context_mesh(replace(empty_scene(), boxes=(block,) * 17_000, detail_boxes=(lamp,)))
    assert len(mesh.vertices) == len(mesh.normals) == 499_998
    assert len(mesh.detail_vertices) == len(mesh.detail_normals) == 0
    assert len(mesh.night_vertices) == 0


@pytest.mark.parametrize(
    ("traffic", "pedestrians", "cars", "walkers"),
    [
        ("low", "off", 8, 0),
        ("medium", "off", 18, 0),
        ("high", "off", 34, 0),
        ("off", "low", 0, 6),
        ("off", "medium", 0, 14),
        ("off", "high", 0, 28),
        ("unknown", "unknown", 18, 14),
    ],
)
def test_activity_levels_set_the_number_of_moving_actors(traffic, pedestrians, cars, walkers):
    scene = generate_city_context(4, 4, road_edges_from_flags(8), STYLE_URBAN, 12345)
    bike_lanes = sum(len(route.bike_lanes) for route in scene.actor_routes)
    assert bike_lanes > 0
    cyclists = min(bike_lanes * 3, walkers // 3)
    frame = build_context_ambient_mesh(scene, 3.0, traffic, pedestrians)
    # A car is ten blocks with its headlight, a walker four, a cyclist five; a block is 30 vertices.
    assert len(frame.vertices) == 30 * (10 * cars + 4 * walkers + 5 * cyclists)
    assert len(frame.emissive_vertices) == 30 * cars
    assert len(frame.normals) == len(frame.vertices)


def test_ambient_frames_depend_only_on_the_time_and_are_read_only():
    scene = generate_city_context(4, 4, road_edges_from_flags(8), STYLE_URBAN, 12345)
    first = build_context_ambient_mesh(scene, 0.0)
    later = build_context_ambient_mesh(scene, 25.0)
    again = build_context_ambient_mesh(scene, 0.0)
    assert numpy.array_equal(first.vertices, again.vertices)
    assert numpy.array_equal(first.emissive_vertices, again.emissive_vertices)
    assert first.vertices.shape == later.vertices.shape
    assert not numpy.array_equal(first.vertices, later.vertices)
    assert numpy.array_equal(first.shadow_vertices, first.vertices)
    for array in (first.vertices, first.normals, first.emissive_vertices, first.shadow_vertices):
        assert not array.flags.writeable

    empty = build_context_ambient_mesh(replace(scene, actor_routes=()), 0.0, "high", "high")
    assert empty.vertices.shape == empty.emissive_vertices.shape == (0, 9)
    assert empty.normals.shape == (0, 3)


def batch(*normals):
    vertices = numpy.zeros((len(normals), 9), dtype=numpy.float32)
    vertices[:, :3] = (1.0, 2.0, 3.0)
    vertices[:, 3:7] = (0.5, 0.8, 1.0, 0.25)
    vertices[:, 7:] = (7.0, 8.0)
    return vertices, numpy.asarray(normals, dtype=numpy.float32)


def test_sun_and_sky_light_each_face_by_its_normal():
    vertices, normals = batch((0, 1, 0), (1, 0, 0), (0, -1, 0))
    original = vertices.copy()
    state = {
        "use_environment_map": False,
        "sun_dir": (0, 10, 0),
        "sky_dir": (3, 0, 0),
        "ambient_color": (0.1, 0.2, 0.3),
        "sun_color": (0.5, 0.5, 0.9),
        "sky_color": (0.3, 0.2, 0.1),
        "terrain_shadow_amount": 0.5,
        "global_color": (1.0, 0.5, 2.0),
    }
    lit = light_context_vertices(vertices, normals, state)
    # base = ambient + sun + sky, clipped; then half lifted to white, times the global colour.
    assert lit[0, 3:6] == pytest.approx((0.5 * 0.8, 0.8 * 0.425, 1.0), abs=1e-6)
    assert lit[1, 3:6] == pytest.approx((0.5 * 0.7, 0.8 * 0.35, 1.0), abs=1e-6)
    assert lit[2, 3:6] == pytest.approx((0.5 * 0.55, 0.8 * 0.3, 1.0), abs=1e-6)
    assert numpy.array_equal(lit[:, :3], original[:, :3])
    assert numpy.array_equal(lit[:, 6:], original[:, 6:])
    assert numpy.array_equal(vertices, original)
    assert not lit.flags.writeable


def test_environment_colour_lights_all_faces_alike_without_a_profile():
    vertices, normals = batch((0, 1, 0), (1, 0, 0))
    state = {
        "use_environment_map": True,
        "environment_color": (0.5, 0.25, 1.0),
        "terrain_shadow_amount": 1.0,
        "global_color": (1.0, 1.0, 0.5),
    }
    lit = light_context_vertices(vertices, normals, state)
    assert lit[:, 3:6] == pytest.approx(numpy.array([(0.25, 0.2, 0.5)] * 2), abs=1e-6)

    del state["environment_color"]
    white = light_context_vertices(vertices, normals, state)
    assert white[:, 3:6] == pytest.approx(numpy.array([(0.5, 0.8, 0.5)] * 2), abs=1e-6)


def test_an_empty_batch_needs_no_lighting_state():
    lit = light_context_vertices(numpy.zeros((0, 9), dtype=numpy.float32), numpy.zeros((0, 3)), {})
    assert lit.shape == (0, 9)


def test_a_tree_is_a_trunk_with_a_crown_and_loses_its_leaves_in_winter_unless_conifer():
    scene = generate_city_context(4, 4, road_edges_from_flags(8), STYLE_URBAN, 12345)
    conifer = next(tree for tree in scene.trees if tree.conifer)
    broadleaf = next(tree for tree in scene.trees if not tree.conifer)
    for season, broadleaf_vertices in (("spring", 60), ("summer", 60), ("autumn", 60), ("winter", 42)):
        for tree, expected in ((conifer, 60), (broadleaf, broadleaf_vertices)):
            alone = replace(empty_scene(), trees=(tree,), season=season)
            assert len(build_context_mesh(alone).detail_vertices) == expected
