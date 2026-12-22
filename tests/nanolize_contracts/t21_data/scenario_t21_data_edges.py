"""Constants and edge inputs of the T21 data module, recorded from the original."""

from sc4pimx import SC4T21Data as T
from sc4pimx import SC4T21Labels as L
from sc4pimx import SC4T21Sim as S


def scenario_constants_of_the_rules():
    return {
        "exemplar": [T.EXEMPLAR_TYPE_ID, T.EXEMPLAR_TYPE_T21, T.T21_GROUP_ID, T.T21_CATEGORY_ID],
        "props": [T.PROP_NETWORK_TILE_ID, T.PROP_PATTERN, T.PROP_PATTERN_SIZE, T.PROP_ROTATIONS, T.PROP_FLIPS,
                  T.PROP_ZONES, T.PROP_WEALTH, T.PROP_NET_MIN_SLOPE, T.PROP_NET_MAX_SLOPE],
        "rule_props": sorted(T.T21_RULE_PROPS),
        "flips": [T.FLIP_ANY, T.FLIP_FLIPPED_ONLY, T.FLIP_UNFLIPPED_ONLY, list(T.FLIP_VALUES)],
        "defaults": [list(T.DEFAULT_PATTERN), T.DEFAULT_PATTERN_SIZE, T.DEFAULT_MAX_SLOPE],
        "all": [list(T.ALL_ZONES), list(T.ALL_WEALTHS)],
        "zone_groups": [list(group) for group in T.ZONE_GROUPS],
        "problems": [T.PROBLEM_TILE_ZERO, T.PROBLEM_SIZE_ZERO, T.PROBLEM_SIZE_LARGE, T.PROBLEM_SHADOWED,
                     T.PROBLEM_NO_ZONES, T.PROBLEM_NO_WEALTHS, T.PROBLEM_NO_ROTATIONS, T.PROBLEM_EMPTY_PATTERN,
                     T.PROBLEM_EMPTY_SLOPE],
        "statuses": [T.STATUS_BASE_OVERRIDDEN, T.STATUS_BASE, T.STATUS_SHADOWED, T.STATUS_OVERRIDE, T.STATUS_PLUGIN],
        "labels_of_zones": [L.zone_label(z) for z in T.ALL_ZONES],
    }


def scenario_sidewalk_table_and_rail():
    return {
        "rail": S.RAIL,
        "table": list(S.UNDER_TEXTURE),
        "textures": [[S.under_texture_for(z, w) for w in range(4)] for z in range(16)],
        "variations": [[S.variation_for(z, w) for w in range(4)] for z in range(16)],
    }


def scenario_texture_flags_between_all_views():
    return [[S.cell_texture_flag(a, f, b) for b in range(4)] for a in range(4) for f in (False, True)]


def scenario_one_problem_after_another_on_one_config():
    cfg = T.T21Config(tile_ids=(0, 1), pattern=(0, 0, 0, 0), pattern_size=9, rotations=0, min_slope=2.0,
                      max_slope=1.0)
    return [T.t21_problems(cfg), T.pick_odds([cfg]), T.pattern_claims([cfg]) == [[[]]]]


def scenario_pattern_cells_with_negative_and_large_coordinates():
    pattern = (1, 2, 4, 8)
    return [[T.pattern_cell_active(pattern, size, x, z) for x in (-5, -1, 0, 7) for z in (-5, -1, 0, 7)]
            for size in (0, 1, 3, 4, 9)]


def scenario_set_cell_outside_the_grid():
    return [T.set_pattern_cell((1, 2, 3, 4), 3, -1, -1, True), T.set_pattern_cell((15, 15, 15, 15), 9, 5, 6, False)]


def scenario_unknown_preset():
    return T.pattern_preset("ring", (0, 0, 0, 0), 4)


def scenario_tile_text_with_only_separators():
    return T.parse_tile_id_text(",;, ; ")
