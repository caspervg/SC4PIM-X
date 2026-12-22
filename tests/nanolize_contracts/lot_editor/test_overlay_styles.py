"""Colours, opacities and marker alphas of the lot editor overlays."""

import pytest

from sc4pimx.SC4LotPreview import (
    DEFAULT_PROP_MARKER_COLOR,
    LAYER_CITY_CONTEXT,
    LAYER_FLORA,
    LAYER_PROPS,
    MODE_DISPLAY_FULL,
    MODE_EDIT_FLORA,
    MODE_EDIT_PROP,
    MODE_PROP_ONLY,
    OVERLAY_COLOR_DEFAULTS,
    OVERLAY_COLOR_SPECS,
    OVERLAY_OPACITY_DEFAULTS,
    OVERLAY_OPACITY_SPECS,
    format_prop_marker_color,
    marker_detail_alpha,
    marker_overlay_alpha,
    parse_overlay_color,
    parse_overlay_opacity,
    parse_prop_marker_color,
)

# layer, colour setting, default colour, opacity setting, default opacity
OVERLAYS = [
    ("water_constraints", "WaterConstraintColor", (0.05, 0.3, 0.95), "WaterConstraintOpacity", 1.0),
    ("land_constraints", "LandConstraintColor", (0.95, 0.55, 0.05), "LandConstraintOpacity", 1.0),
    ("road_edges", "RoadEdgeColor", (1.0, 1.0, 1.0), "RoadEdgeOpacity", 1.0),
    ("building", "BuildingMarkerColor", (0.0, 0.0, 1.0), "BuildingMarkerOpacity", 0.9),
    ("props", "PropMarkerColor", (1.0, 1.0, 0.0), "PropMarkerOpacity", 0.65),
    ("flora", "FloraMarkerColor", (0.0, 1.0, 0.0), "FloraMarkerOpacity", 0.65),
    ("snap_grid", "SnapGridColor", (0.5, 0.0, 0.2), "SnapGridOpacity", 1.0),
    ("selection", "SelectionColor", (1.0, 0.0, 0.0), "SelectionOpacity", 1.0),
    ("missing_markers", "MissingMarkerColor", (1.0, 0.0, 0.0), "MissingMarkerOpacity", 1.0),
    ("cardinal_labels", "CardinalLabelColor", (1.0, 0.85, 0.2), "CardinalLabelOpacity", 1.0),
]


@pytest.mark.parametrize(
    "text, expected",
    [
        ("#000000", (0.0, 0.0, 0.0)),
        ("#FFFFFF", (1.0, 1.0, 1.0)),
        ("#3366CC", (0.2, 0.4, 0.8)),
        ("#3366cc", (0.2, 0.4, 0.8)),
        ("  #3366CC\n", (0.2, 0.4, 0.8)),
    ],
)
def test_a_stored_colour_is_read_as_normalized_rgb(text, expected):
    assert parse_overlay_color(text) == pytest.approx(expected)
    assert parse_prop_marker_color(text) == pytest.approx(expected)


@pytest.mark.parametrize(
    "value", [None, 0x3366CC, "", "#", "3366CC", "#12345", "#1234567", "03366CC", "#GG0000", "#0000GG", "yellow"]
)
def test_a_colour_that_cannot_be_read_gives_the_default(value):
    assert DEFAULT_PROP_MARKER_COLOR == (1.0, 1.0, 0.0)
    assert parse_overlay_color(value) == (1.0, 1.0, 0.0)
    assert parse_overlay_color(value, (0.25, 0.5, 0.75)) == (0.25, 0.5, 0.75)


@pytest.mark.parametrize(
    "color, text",
    [
        ((0.0, 0.0, 0.0), "#000000"),
        ((1.0, 1.0, 1.0), "#FFFFFF"),
        ((0.2, 0.4, 0.8), "#3366CC"),
        ((-0.5, 0.5, 1.5), "#0080FF"),
        ((10 / 255, 11 / 255, 12 / 255), "#0A0B0C"),
    ],
)
def test_a_colour_is_written_as_upper_case_hex_with_clamped_channels(color, text):
    assert format_prop_marker_color(color) == text


def test_each_overlay_has_its_settings_and_defaults():
    colours = [(layer, setting, default) for layer, _, setting, default in OVERLAY_COLOR_SPECS]
    assert colours == [(layer, setting, default) for layer, setting, default, _, _ in OVERLAYS]
    assert OVERLAY_COLOR_DEFAULTS == {layer: default for layer, _, default, _, _ in OVERLAYS}
    assert OVERLAY_OPACITY_SPECS == {layer: (setting, default) for layer, _, _, setting, default in OVERLAYS}
    assert OVERLAY_OPACITY_DEFAULTS == {layer: default for layer, _, _, _, default in OVERLAYS}
    for color in OVERLAY_COLOR_DEFAULTS.values():
        # A default survives being saved and read again, to the precision of one byte per channel.
        assert parse_overlay_color(format_prop_marker_color(color), None) == pytest.approx(color, abs=0.5 / 255)


@pytest.mark.parametrize(
    "value, expected",
    [(0, 0.0), (100, 1.0), (65, 0.65), ("40", 0.4), (12.5, 0.125), (-1, 0.0), (101, 1.0), ("250", 1.0)],
)
def test_a_stored_percentage_becomes_a_clamped_opacity(value, expected):
    assert parse_overlay_opacity(value) == pytest.approx(expected)


@pytest.mark.parametrize("value", [None, "", "half", "50%", object()])
def test_an_unreadable_percentage_gives_the_default_opacity(value):
    assert parse_overlay_opacity(value) == 1.0
    assert parse_overlay_opacity(value, 0.65) == 0.65


def test_a_marker_is_twice_as_opaque_while_its_own_edit_mode_is_active():
    assert (MODE_EDIT_PROP, MODE_EDIT_FLORA) == (4, 16)
    assert marker_overlay_alpha(MODE_EDIT_PROP, MODE_EDIT_PROP) == pytest.approx(0.65)
    assert marker_overlay_alpha(MODE_EDIT_FLORA, MODE_EDIT_PROP) == pytest.approx(0.325)
    assert marker_overlay_alpha(MODE_EDIT_PROP, MODE_EDIT_FLORA) == pytest.approx(0.325)
    assert marker_overlay_alpha(MODE_EDIT_FLORA, MODE_EDIT_FLORA, active=0.9) == pytest.approx(0.9)
    assert marker_overlay_alpha(0, MODE_EDIT_FLORA, active=0.9) == pytest.approx(0.45)


@pytest.mark.parametrize(
    "fill, detail", [(-1.0, 0.0), (0.0, 0.0), (0.0625, 0.5), (0.25, 0.5**0.5), (1.0, 1.0), (2.0, 1.0)]
)
def test_marker_details_are_the_fourth_root_of_the_clamped_fill(fill, detail):
    assert marker_detail_alpha(fill) == pytest.approx(detail)


def test_layer_and_display_mode_identifiers():
    assert (LAYER_PROPS, LAYER_FLORA, LAYER_CITY_CONTEXT) == ("props", "flora", "city_context")
    assert MODE_PROP_ONLY == 1
    assert MODE_DISPLAY_FULL == 127
    # The two layers whose colour can be chosen are found under their identifiers.
    assert parse_overlay_color(None, OVERLAY_COLOR_DEFAULTS[LAYER_PROPS]) == (1.0, 1.0, 0.0)
    assert parse_overlay_color(None, OVERLAY_COLOR_DEFAULTS[LAYER_FLORA]) == (0.0, 1.0, 0.0)
