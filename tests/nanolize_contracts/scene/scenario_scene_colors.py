from dataclasses import replace

import numpy

from sc4pimx.SC4CityContext import (
    TILE_M,
    Box,
    build_context_mesh,
    generate_city_context,
    light_context_vertices,
)

MATERIALS = (
    "ground road sidewalk park plaza parking parking_aisle yard wall roof roof_pitched trunk canopy marking contact "
    "curb window door storefront awning metal dark_metal brick hedge field vehicle_red vehicle_blue vehicle_neutral "
    "lamp bench water horizon bike_lane pedestrian island accessible"
).split()


def blocks(boxes, style="mixed", season="summer"):
    """A 2 x 2 tile lot that holds only the given blocks."""
    scene = generate_city_context(2, 2, (), "mixed", 1)
    return replace(
        scene,
        style=style,
        season=season,
        rects=(),
        boxes=tuple(boxes),
        roofs=(),
        trees=(),
        detail_rects=(),
        detail_boxes=(),
        detail_quads=(),
    )


def rounded(values):
    return [round(float(value), 4) for value in values]


def side_and_top(style, season, material):
    mesh = build_context_mesh(blocks([Box(material, 15.0, 15.0, 17.0, 17.0, 0.0, 1.0)], style, season))
    side = mesh.colors[mesh.normals[:, 1] == 0.0][0]
    top = mesh.colors[mesh.normals[:, 1] == 1.0][0]
    return rounded(side[:3]), rounded(top[:3])


def palette(style, season):
    return {material: side_and_top(style, season, material) for material in MATERIALS}


def scenario_colors_urban_summer():
    return palette("urban", "summer")


def scenario_colors_suburban_spring():
    return palette("suburban", "spring")


def scenario_colors_industrial_autumn():
    return palette("industrial", "autumn")


def scenario_colors_civic_winter():
    return palette("civic", "winter")


def scenario_colors_rural_autumn():
    return palette("rural", "autumn")


def scenario_colors_mixed_winter():
    return palette("mixed", "winter")


def scenario_colors_fade_with_distance_from_the_lot():
    shown = []
    edge = 2 * TILE_M
    for distance in (0.0, 100.0, 150.0, 200.0, 250.0, 288.0, 400.0):
        x = edge + distance
        mesh = build_context_mesh(blocks([Box("wall", x, 15.0, x + 1.0, 17.0, 0.0, 1.0)]))
        # The top face and the side facing the lot, each taken at its own smallest x.
        nearest = []
        for face in (mesh.normals[:, 1] == 1.0, mesh.normals[:, 0] == -1.0):
            vertices = mesh.vertices[face]
            at_edge = vertices[vertices[:, 0] == vertices[:, 0].min()]
            nearest.append(sorted({tuple(rounded(vertex[3:7])) for vertex in at_edge}))
        shown.append((distance, *nearest))
    return shown


def scenario_lighting_without_sun_direction_key():
    vertices = numpy.ones((1, 9), dtype=numpy.float32)
    normals = numpy.asarray(((0.0, 1.0, 0.0),), dtype=numpy.float32)
    state = {
        "sky_dir": (1, 0, 0),
        "ambient_color": (0.2, 0.2, 0.2),
        "sun_color": (0.8, 0.8, 0.8),
        "sky_color": (0.0, 0.0, 0.0),
        "terrain_shadow_amount": 1.0,
        "global_color": (1.0, 1.0, 1.0),
    }
    light_context_vertices(vertices, normals, state)


def scenario_lighting_with_zero_directions_and_negative_colors():
    vertices = numpy.ones((2, 9), dtype=numpy.float32)
    normals = numpy.asarray(((0.0, 1.0, 0.0), (1.0, 0.0, 0.0)), dtype=numpy.float32)
    state = {
        "sun_dir": (0, 0, 0),
        "sky_dir": (0, 0, 0),
        "ambient_color": (-0.5, 0.4, 2.0),
        "sun_color": (1.0, 1.0, 1.0),
        "sky_color": (1.0, 1.0, 1.0),
        "terrain_shadow_amount": 0.75,
        "global_color": (1.0, 1.0, -1.0),
    }
    return [rounded(row) for row in light_context_vertices(vertices, normals, state)]
