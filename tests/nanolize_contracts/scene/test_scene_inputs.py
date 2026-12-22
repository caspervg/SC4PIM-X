from itertools import combinations

import pytest

from sc4pimx.SC4CityContext import (
    BAT_VERTICAL_SCALE,
    CONTEXT_LEVELS,
    EDGE_XMAX,
    EDGE_XMIN,
    EDGE_ZMAX,
    EDGE_ZMIN,
    MAX_BOXES,
    MAX_DETAIL_BOXES,
    MAX_FACADE_QUADS,
    MAX_TREES,
    ROAD_FLAG_EDGES,
    SEASON_AUTUMN,
    SEASON_SPRING,
    SEASON_SUMMER,
    SEASON_WINTER,
    STYLE_CIVIC,
    STYLE_INDUSTRIAL,
    STYLE_MIXED,
    STYLE_RURAL,
    STYLE_SUBURBAN,
    STYLE_URBAN,
    TILE_M,
    context_seed,
    default_context_seed,
    generate_city_context,
    infer_context_levels,
    infer_context_style,
    road_edges_from_flags,
    scene_stats,
    season_for_month,
    variation_seed,
)

TGI = (0x6534284A, 0xA8FBD372, 0x12345678)


def test_every_month_has_its_season_and_unreadable_months_count_as_july():
    expected = [SEASON_WINTER] * 2 + [SEASON_SPRING] * 3 + [SEASON_SUMMER] * 3 + [SEASON_AUTUMN] * 3 + [SEASON_WINTER]
    assert [season_for_month(month) for month in range(1, 13)] == expected
    assert season_for_month("12") == SEASON_WINTER
    for unreadable in (None, "soon", 0, 13, -1):
        assert season_for_month(unreadable) == SEASON_SUMMER
    assert (SEASON_SPRING, SEASON_SUMMER, SEASON_AUTUMN, SEASON_WINTER) == ("spring", "summer", "autumn", "winter")


def test_road_flag_bits_map_to_lot_sides():
    assert ROAD_FLAG_EDGES == ((1, EDGE_XMIN), (2, EDGE_ZMIN), (4, EDGE_XMAX), (8, EDGE_ZMAX))
    assert road_edges_from_flags(0) == frozenset()
    for bit, edge in ((1, EDGE_XMIN), (2, EDGE_ZMIN), (4, EDGE_XMAX), (8, EDGE_ZMAX)):
        assert road_edges_from_flags(bit) == {edge}
    assert road_edges_from_flags(5) == {EDGE_XMIN, EDGE_XMAX}
    assert road_edges_from_flags("10") == {EDGE_ZMIN, EDGE_ZMAX}
    assert road_edges_from_flags(255) == {EDGE_XMIN, EDGE_ZMIN, EDGE_XMAX, EDGE_ZMAX}
    assert road_edges_from_flags(16) == frozenset()


@pytest.mark.parametrize(
    ("purpose_types", "building_purpose", "expected"),
    [
        ((3,), None, STYLE_URBAN),
        ((6,), None, STYLE_INDUSTRIAL),
        ((8,), None, STYLE_INDUSTRIAL),
        ((2, 3), None, STYLE_URBAN),
        (("1",), None, STYLE_SUBURBAN),
        ((None, 5), None, STYLE_RURAL),
        ((1,), 7, STYLE_SUBURBAN),
        ((5, 6), 1, STYLE_MIXED),
        ((4,), 1, STYLE_SUBURBAN),
        (None, 1, STYLE_SUBURBAN),
        (None, 4, STYLE_URBAN),
        (None, 5, STYLE_RURAL),
        (None, 8, STYLE_INDUSTRIAL),
        (None, [2, 3], STYLE_URBAN),
        (None, (1, 6), STYLE_MIXED),
        (None, ["x", 6], STYLE_INDUSTRIAL),
        (None, 9, STYLE_MIXED),
        (None, None, STYLE_MIXED),
    ],
)
def test_style_comes_from_lot_purposes_first_then_building_purposes(purpose_types, building_purpose, expected):
    assert infer_context_style(purpose_types, building_purpose) == expected


def test_park_and_civic_membership_override_purposes():
    assert infer_context_style((6,), 6, park=True) == STYLE_CIVIC
    assert infer_context_style((1, 2), None, civic=True) == STYLE_CIVIC
    assert infer_context_style() == STYLE_MIXED


@pytest.mark.parametrize(
    ("stages", "sizes", "expected"),
    [
        ((), (), ("medium", "medium")),
        (None, None, ("medium", "medium")),
        ((2,), ((8, 12.0, 8),), ("low", "low")),
        ((2,), ((8, 12.1, 8),), ("low", "medium")),
        ((3,), ((8, 12.0, 8),), ("medium", "low")),
        ((4,), ((8, 12.0, 8),), ("medium", "medium")),
        ((5,), ((8, 39.9, 8),), ("medium", "medium")),
        ((5,), ((8, 40.0, 8),), ("medium", "high")),
        ((6,), (), ("high", "medium")),
        ((7,), (), ("high", "high")),
        ((1, "6", "none"), ((8, 5.0, 8), (8, 44.0, 8)), ("high", "high")),
        ((1,), ((8,), None, (8, "tall", 8)), ("low", "medium")),
    ],
)
def test_levels_come_from_the_highest_stage_and_the_tallest_building(stages, sizes, expected):
    assert infer_context_levels(stages, sizes) == expected


def test_default_seed_is_fixed_per_lot_and_variations_follow_the_nonce():
    default = default_context_seed(TGI)
    assert default == 3821391923230007028
    assert default_context_seed(TGI, 8) == default
    assert default_context_seed(TGI, 7) == 9273559772859626857
    assert context_seed(TGI) == default
    assert variation_seed(default, 1) == 13206479977618144045
    assert context_seed(TGI, 1) == 13206479977618144045
    assert context_seed(TGI, 0) == 10627039316239616476
    assert context_seed(TGI) == default
    assert variation_seed(0, 0) == 13708444339056896715
    # Only the low 32 bits of each TGI part count.
    assert default_context_seed((-1, 0, 1 << 32)) == default_context_seed((0xFFFFFFFF, 0, 0)) == 11545189607233748930


def test_out_of_range_generation_inputs_fall_back_to_defaults():
    odd = generate_city_context(
        0, -3, None, "ambiguous", 5, season="monsoon", density="huge", height=None, detail="all", vertical_scale="tall"
    )
    plain = generate_city_context(1, 1, frozenset(), STYLE_MIXED, 5)
    assert odd == plain
    assert (plain.lot_w, plain.lot_d, plain.seed, plain.style, plain.season) == (1, 1, 5, STYLE_MIXED, SEASON_SUMMER)
    assert plain.detail_level == "high"
    assert plain.vertical_scale == BAT_VERTICAL_SCALE == 1.33
    assert CONTEXT_LEVELS == ("low", "medium", "high")
    for given, kept in ((0.1, 0.5), (0.5, 0.5), (1.5, 1.5), (2.0, 2.0), (9, 2.0)):
        assert generate_city_context(1, 1, (), STYLE_MIXED, 5, vertical_scale=given).vertical_scale == kept


def test_margin_shrinks_for_huge_lots_but_never_below_twelve_tiles():
    assert generate_city_context(1, 1, (), STYLE_RURAL, 1).margin == 18
    assert generate_city_context(105, 105, (), STYLE_RURAL, 1, detail="low").margin == 18
    assert generate_city_context(106, 106, (), STYLE_RURAL, 1, detail="low").margin == 17
    assert generate_city_context(200, 200, (), STYLE_RURAL, 1, detail="low").margin == 12


@pytest.mark.parametrize(
    ("detail", "tree_limit", "detail_box_limit", "facade_limit"),
    [("low", 350, 600, 1000), ("medium", 800, 1600, 3500), ("high", 1400, 3000, 6500)],
)
def test_large_lots_stay_under_the_ceilings_of_their_detail_level(detail, tree_limit, detail_box_limit, facade_limit):
    assert (MAX_BOXES, MAX_TREES, MAX_DETAIL_BOXES, MAX_FACADE_QUADS) == (2500, 1400, 3000, 6500)
    scene = generate_city_context(64, 64, road_edges_from_flags(15), STYLE_URBAN, 1, detail=detail)
    assert 0 < len(scene.boxes) <= MAX_BOXES
    assert 0 < len(scene.trees) <= tree_limit
    assert 0 < len(scene.detail_boxes) <= detail_box_limit
    assert 0 < len(scene.detail_quads) <= facade_limit


@pytest.mark.parametrize(
    "style", [STYLE_URBAN, STYLE_SUBURBAN, STYLE_INDUSTRIAL, STYLE_CIVIC, STYLE_RURAL, STYLE_MIXED]
)
def test_every_style_keeps_buildings_off_the_lot_the_roads_and_each_other(style):
    def overlap(a, b):
        return min(a[2], b[2]) > max(a[0], b[0]) + 1e-9 and min(a[3], b[3]) > max(a[1], b[1]) + 1e-9

    for seed in range(3):
        scene = generate_city_context(3, 2, road_edges_from_flags(9), style, seed)
        assert scene.boxes
        keep_clear = [(0.0, 0.0, 3 * TILE_M, 2 * TILE_M)]
        keep_clear += [(x * TILE_M, z * TILE_M, (x + 1) * TILE_M, (z + 1) * TILE_M) for x, z in scene.road_tiles]
        footprints = [(box.x0, box.z0, box.x1, box.z1) for box in scene.boxes]
        assert not any(overlap(footprint, clear) for footprint in footprints for clear in keep_clear)
        for first, second in combinations(scene.boxes, 2):
            flat = overlap((first.x0, first.z0, first.x1, first.z1), (second.x0, second.z0, second.x1, second.z1))
            assert not (flat and min(first.y1, second.y1) > max(first.y0, second.y0))


def test_stats_count_the_parts_of_the_scene():
    scene = generate_city_context(2, 3, road_edges_from_flags(8), STYLE_CIVIC, 77, SEASON_WINTER)
    assert scene_stats(scene) == {
        "rects": len(scene.rects) + len(scene.detail_rects),
        "boxes": len(scene.boxes),
        "roofs": len(scene.roofs),
        "trees": len(scene.trees),
        "detail_boxes": len(scene.detail_boxes),
        "facade_quads": len(scene.detail_quads),
        "style": STYLE_CIVIC,
        "season": SEASON_WINTER,
        "seed": 77,
        "margin": 18,
    }
