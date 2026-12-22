from sc4pimx import SC4CityContext as context


def outcome(function, *args):
    try:
        return function(*args)
    except (TypeError, ValueError, KeyError) as error:
        return "raises " + type(error).__name__


def scenario_season_for_unusual_months():
    months = (3.9, "3", " 11 ", True, False, "3.5", float("nan"), [], 100)
    return [outcome(context.season_for_month, month) for month in months]


def scenario_style_for_unusual_purposes():
    cases = (
        ([], []),
        ((True,), None),
        ((2.9,), None),
        ((4, 9), None),
        ((4,), {6}),
        ({1, 5}, 2),
        ((), ""),
        ((), "3"),
        ((), [None, None]),
        ((0,), [1, 1, 1]),
    )
    return [context.infer_context_style(types, purpose) for types, purpose in cases]


def scenario_levels_for_unusual_descriptors():
    cases = (
        (("x",), (5,)),
        ((2.9,), ((1, "12"),)),
        (("2",), ((1,), (1, 45))),
        ((0,), ((0, 0, 0),)),
        ((-4,), ((0, -1, 0),)),
        ((15,), ((0, 1, 0),)),
    )
    return [context.infer_context_levels(stages, sizes) for stages, sizes in cases]


def scenario_road_flags_of_unusual_values():
    values = (-1, -16, 3.7, True, "0x3", " 6 ", [1], 256, 257)
    return [sorted(context.road_edges_from_flags(value)) for value in values]


def scenario_seeds_from_unusual_and_rejected_values():
    return [
        context.default_context_seed(("1", "2", "3")),
        context.default_context_seed((1, 2, 3), "4"),
        context.context_seed((0, 0, 0), "7"),
        context.variation_seed("12", 3.9),
        context.variation_seed(-1, -1),
        outcome(context.default_context_seed, (1, 2)),
        outcome(context.default_context_seed, (1, 2, 3, 4)),
        outcome(context.default_context_seed, None),
        outcome(context.variation_seed, "x", 1),
        outcome(context.context_seed, (1, 2, 3), "x"),
    ]


def scenario_public_constants():
    return {
        "BAT_VERTICAL_SCALE": context.BAT_VERTICAL_SCALE,
        "TREE_MATURITY_SCALE": context.TREE_MATURITY_SCALE,
        "TILE_M": context.TILE_M,
        "ROADWAY_M": context.ROADWAY_M,
        "SIDEWALK_M": context.SIDEWALK_M,
        "PARKING_STALL_M": context.PARKING_STALL_M,
        "PARKING_DEPTH_M": context.PARKING_DEPTH_M,
        "PARKING_AISLE_M": context.PARKING_AISLE_M,
        "EDGE_XMIN": context.EDGE_XMIN,
        "EDGE_ZMIN": context.EDGE_ZMIN,
        "EDGE_XMAX": context.EDGE_XMAX,
        "EDGE_ZMAX": context.EDGE_ZMAX,
        "ROAD_FLAG_EDGES": context.ROAD_FLAG_EDGES,
        "STYLE_URBAN": context.STYLE_URBAN,
        "STYLE_SUBURBAN": context.STYLE_SUBURBAN,
        "STYLE_INDUSTRIAL": context.STYLE_INDUSTRIAL,
        "STYLE_CIVIC": context.STYLE_CIVIC,
        "STYLE_RURAL": context.STYLE_RURAL,
        "STYLE_MIXED": context.STYLE_MIXED,
        "ROAD_STREET": context.ROAD_STREET,
        "ROAD_AVENUE": context.ROAD_AVENUE,
        "ROAD_BIKE": context.ROAD_BIKE,
        "ROAD_PEDESTRIAN": context.ROAD_PEDESTRIAN,
        "SEASON_SPRING": context.SEASON_SPRING,
        "SEASON_SUMMER": context.SEASON_SUMMER,
        "SEASON_AUTUMN": context.SEASON_AUTUMN,
        "SEASON_WINTER": context.SEASON_WINTER,
        "CONTEXT_LEVELS": context.CONTEXT_LEVELS,
        "MAX_BOXES": context.MAX_BOXES,
        "MAX_TREES": context.MAX_TREES,
        "MAX_LIT_WINDOWS": context.MAX_LIT_WINDOWS,
        "MAX_DETAIL_BOXES": context.MAX_DETAIL_BOXES,
        "MAX_FACADE_QUADS": context.MAX_FACADE_QUADS,
        "MAX_NIGHT_LIGHTS": context.MAX_NIGHT_LIGHTS,
        "MAX_CONTEXT_VERTICES": context.MAX_CONTEXT_VERTICES,
        "MAT_BIKE_LANE": context.MAT_BIKE_LANE,
        "MAT_CONTACT": context.MAT_CONTACT,
        "MAT_CURB": context.MAT_CURB,
        "MAT_DOOR": context.MAT_DOOR,
        "MAT_FIELD": context.MAT_FIELD,
        "MAT_HEDGE": context.MAT_HEDGE,
        "MAT_HORIZON": context.MAT_HORIZON,
        "MAT_ISLAND": context.MAT_ISLAND,
        "MAT_LAMP": context.MAT_LAMP,
        "MAT_MARKING": context.MAT_MARKING,
        "MAT_METAL": context.MAT_METAL,
        "MAT_PARKING_AISLE": context.MAT_PARKING_AISLE,
        "MAT_PEDESTRIAN": context.MAT_PEDESTRIAN,
        "MAT_STOREFRONT": context.MAT_STOREFRONT,
        "MAT_WINDOW": context.MAT_WINDOW,
    }
