from dataclasses import replace

import numpy
import pytest

from sc4pimx.SC4CityContext import (
    MAT_CONTACT,
    MAT_CURB,
    MAT_HORIZON,
    MAT_MARKING,
    MAT_PARKING_AISLE,
    PARKING_AISLE_M,
    PARKING_DEPTH_M,
    PARKING_STALL_M,
    ROAD_STREET,
    STYLE_MIXED,
    STYLE_RURAL,
    STYLE_SUBURBAN,
    STYLE_URBAN,
    TILE_M,
    Box,
    build_context_mesh,
    generate_city_context,
    road_edges_from_flags,
)


def palette_color(scene, material):
    """The colour the mesh gives a material, read from a side face of one block on the lot centre."""
    x, z = scene.lot_w * TILE_M / 2.0, scene.lot_d * TILE_M / 2.0
    probe = replace(
        scene,
        rects=(),
        boxes=(Box(material, x - 1.0, z - 1.0, x + 1.0, z + 1.0, 0.0, 1.0),),
        roofs=(),
        trees=(),
        detail_rects=(),
        detail_boxes=(),
        detail_quads=(),
    )
    mesh = build_context_mesh(probe)
    sides = mesh.colors[mesh.normals[:, 1] == 0.0, :3]
    assert len(sides) > 0
    return sides[0]


def straight_street_tiles(scene):
    roads = set(scene.road_tiles)
    profiles = {(axis, coordinate): kind for axis, coordinate, kind in scene.road_profiles}
    for tx, tz in scene.road_tiles:
        across_x = (tx - 1, tz) in roads or (tx + 1, tz) in roads
        across_z = (tx, tz - 1) in roads or (tx, tz + 1) in roads
        if across_x and not across_z and profiles.get(("h", tz)) == ROAD_STREET:
            yield tx, tz
        elif across_z and not across_x and profiles.get(("v", tx)) == ROAD_STREET:
            yield tx, tz


def inside(inner, outer):
    return (
        outer[0] - 1e-6 <= inner.x0
        and inner.x1 <= outer[2] + 1e-6
        and outer[1] - 1e-6 <= inner.z0
        and inner.z1 <= outer[3] + 1e-6
    )


def test_road_and_parking_markings_use_real_world_dimensions():
    assert (PARKING_STALL_M, PARKING_DEPTH_M, PARKING_AISLE_M) == (2.7, 5.2, 6.0)

    scene = generate_city_context(1, 1, road_edges_from_flags(15), STYLE_SUBURBAN, 3)
    tiles = list(straight_street_tiles(scene))
    assert tiles
    curbs = [rect for rect in scene.detail_rects if rect.material == MAT_CURB]
    assert curbs
    for tx, tz in tiles:
        tile = (tx * TILE_M, tz * TILE_M, (tx + 1) * TILE_M, (tz + 1) * TILE_M)
        dashes = [rect for rect in scene.detail_rects if rect.material == MAT_MARKING and inside(rect, tile)]
        assert dashes
        assert all(sorted((rect.x1 - rect.x0, rect.z1 - rect.z0)) == pytest.approx([0.2, 4.0]) for rect in dashes)

    lots_checked = 0
    for seed in range(12):
        parked = generate_city_context(2, 2, road_edges_from_flags(15), STYLE_SUBURBAN, seed)
        for lot in parked.rects:
            if lot.material != "parking" or (lot.x1 - lot.x0, lot.z1 - lot.z0) != (32.0, 32.0):
                continue
            bounds = (lot.x0, lot.z0, lot.x1, lot.z1)
            markings = [rect for rect in parked.detail_rects if rect.material == MAT_MARKING and inside(rect, bounds)]
            upright = [rect for rect in markings if rect.z1 - rect.z0 == pytest.approx(PARKING_DEPTH_M)]
            sideways = [rect for rect in markings if rect.x1 - rect.x0 == pytest.approx(PARKING_DEPTH_M)]
            assert bool(upright) != bool(sideways)
            rows = {}
            for rect in upright or sideways:
                if upright:
                    row, center = rect.z0, (rect.x0 + rect.x1) * 0.5
                else:
                    row, center = rect.x0, (rect.z0 + rect.z1) * 0.5
                rows.setdefault(round(row, 3), []).append(round(center, 3))
            # A 32 m deep lot has a bay row on each side of its aisle.
            assert len(rows) == 2
            first, second = (sorted(centers) for centers in rows.values())
            assert first == second
            assert len(first) >= 3
            assert all(b - a == pytest.approx(PARKING_STALL_M) for a, b in zip(first, first[1:]))
            assert any(rect.material == MAT_PARKING_AISLE and inside(rect, bounds) for rect in parked.rects)
            lots_checked += 1
    assert lots_checked

    suburban = replace(scene, style=STYLE_SUBURBAN)
    materials = (
        "ground",
        "road",
        "sidewalk",
        "park",
        "plaza",
        "parking",
        "parking_aisle",
        "yard",
        "wall",
        "roof",
        "roof_pitched",
        "trunk",
        "canopy",
        "marking",
        "contact",
        "curb",
        "window",
        "door",
        "storefront",
        "awning",
        "metal",
        "dark_metal",
        "brick",
        "hedge",
        "field",
        "vehicle_red",
        "vehicle_blue",
        "vehicle_neutral",
        "lamp",
        "bench",
        "water",
        "horizon",
        "bike_lane",
        "pedestrian",
        "island",
        "accessible",
    )
    palette = {name: palette_color(suburban, name) for name in materials}
    architectural = ("ground", "road", "sidewalk", "park", "yard", "wall", "roof")
    assert max(max(palette[name]) - min(palette[name]) for name in architectural) < 0.07
    assert max(max(color) - min(color) for color in palette.values()) < 0.15


def test_outer_context_colors_converge_on_the_horizon_palette():
    scene = generate_city_context(4, 4, road_edges_from_flags(8), STYLE_MIXED, 2468)
    mesh = build_context_mesh(scene)
    horizon = numpy.asarray(palette_color(scene, MAT_HORIZON))
    distance = numpy.maximum(numpy.abs(mesh.positions[:, 0]), numpy.abs(mesh.positions[:, 2]))
    far = mesh.colors[distance >= numpy.percentile(distance, 98), :3]
    near = mesh.colors[distance <= numpy.percentile(distance, 30), :3]
    assert numpy.linalg.norm(far.mean(axis=0) - horizon) < numpy.linalg.norm(near.mean(axis=0) - horizon)


def test_visual_refinements_are_cached_geometry_not_draw_time_work():
    scene = generate_city_context(8, 8, road_edges_from_flags(15), STYLE_MIXED, 444)
    ground_boxes = [box for box in scene.boxes if box.y0 <= -0.079]
    contacts = [rect for rect in scene.rects if rect.material == MAT_CONTACT]
    assert len(contacts) == len(ground_boxes)

    urban = build_context_mesh(replace(scene, style=STYLE_URBAN))
    rural = build_context_mesh(replace(scene, style=STYLE_RURAL))
    assert not numpy.array_equal(urban.colors, rural.colors)
