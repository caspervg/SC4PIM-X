from sc4pimx.SC4LotPreview import (
    format_prop_marker_color,
    marker_detail_alpha,
    marker_overlay_alpha,
    parse_overlay_color,
    parse_overlay_opacity,
)


def shown(color):
    return None if color is None else [round(channel, 9) for channel in color]


def scenario_color_texts_at_the_edges_of_the_format():
    texts = ["#000000", "#010203", "#FeDcBa", "\t#808080  ", "##00000",
             "#0000000", "#00000", "00000000", "0x123456"]
    return [(text, shown(parse_overlay_color(text, None))) for text in texts]


def scenario_color_values_that_are_not_text():
    return [shown(parse_overlay_color(value, None)) for value in (None, 0, 1.5, b"#000000", ["#000000"], (0, 0, 0))]


def scenario_color_channels_rounded_and_clamped():
    colors = [(0.5, 0.25, 0.75), (0.0019, 0.0021, 0.998), (-1.0, 2.0, 1.0), [1, 0, 1], ("0.2", "0.4", "1")]
    return [format_prop_marker_color(color) for color in colors]


def scenario_color_written_from_a_read_color():
    return [format_prop_marker_color(parse_overlay_color(text)) for text in ("#abcdef", "#010101", "bad")]


def scenario_opacity_percentages_and_unreadable_values():
    values = [0, 1, 50, 99.9, 100, 100.1, -0.1, " 75 ", "1e2", "inf", "-inf", "", "x", None, [], {}]
    return [round(parse_overlay_opacity(value, -5.0), 9) for value in values]


def scenario_marker_alphas_with_a_chosen_active_value():
    return [
        round(marker_overlay_alpha(mode, target, active), 9)
        for mode, target, active in ((4, 4, 0.0), (0, 4, 0.0), (4, 4, 1.0), (16, 4, 1.0), (8, 8, 0.5))
    ]


def scenario_marker_detail_over_the_fill_range():
    return [round(marker_detail_alpha(fill), 9) for fill in (-0.5, 0, 0.0001, 0.325, 0.65, 0.9, 1, 1.5)]
