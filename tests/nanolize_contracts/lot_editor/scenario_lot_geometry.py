from sc4pimx.SC4LotPreview import LotEditorWin, LotObjectExceedsBounds, RotCW, cardinal_label_points


def fixed(metres):
    return int(round(metres * 65536)) & 0xFFFFFFFF


def row(kind, x, z, box):
    return [kind, 0, 0, fixed(x), 0, fixed(z), *(fixed(v) for v in box), 0, 1, 0x1234]


def scenario_building_box_on_and_one_step_past_each_edge():
    step = 1.0 / 65536
    boxes = [(0, 0, 16, 16), (-step, 0, 16, 16), (0, -step, 16, 16), (0, 0, 16 + step, 16), (0, 0, 16, 16 + step)]
    return [bool(LotObjectExceedsBounds(row(0, 8, 8, box), 1, 1)) for box in boxes]


def scenario_building_judged_by_its_box_not_its_centre():
    return [
        bool(LotObjectExceedsBounds(row(0, -20, 40, (1, 1, 15, 15)), 1, 1)),
        bool(LotObjectExceedsBounds(row(0, 8, 8, (-4, 1, 15, 15)), 1, 1)),
    ]


def scenario_prop_centre_one_step_past_the_edges():
    step = 1.0 / 65536
    points = [(-step, 8), (8, -step), (16 + step, 8), (8, 16 + step), (-16 - step, 8), (32 + step, 8)]
    return [
        [bool(LotObjectExceedsBounds(row(1, x, z, (0, 0, 0, 0)), 1, 1, t21)) for x, z in points]
        for t21 in (False, True)
    ]


def scenario_tile_object_on_a_tile_border():
    points = [(16, 8), (8, 16), (16 - 1.0 / 65536, 8), (0, 0), (-1.0 / 65536, 0)]
    return [
        [bool(LotObjectExceedsBounds(row(kind, x, z, (-99, -99, 99, 99)), 1, 1)) for x, z in points]
        for kind in (2, 5, 6, 7)
    ]


def scenario_kinds_without_a_bounds_rule():
    return [bool(LotObjectExceedsBounds(row(kind, -99, -99, (-99, -99, 99, 99)), 1, 1)) for kind in (3, 8, 15)]


def scenario_quarter_turns_of_points():
    return [RotCW(0, 0), RotCW(3, 7), RotCW(-3, -7), RotCW(*RotCW(3, 7))]


def scenario_cardinal_points_without_margin_or_size():
    # Adding 0.0 shows a negative zero as zero.
    return [[(label, x + 0.0, y + 0.0) for label, x, y in cardinal_label_points(0, 0, 0.0, turns)] for turns in (0, 1)]


def scenario_cardinal_points_for_negative_and_large_turns():
    return [list(map(list, cardinal_label_points(8, 32, 2.5, turns))) for turns in (-1, -6, 7, 100)]


def scenario_animation_scale_for_every_asset_zoom():
    return [round(LotEditorWin.atc_world_scale(zoom), 9) for zoom in range(8)]
