import math

import pytest

from sc4pimx.S3DShaders import DAY_PRESET, NIGHT_PRESET, approximate_model_light
from sc4pimx.SC4OpenGL import rotate_around_x, rotate_around_y


def state(**overrides):
    values = {
        "global_color": (1.0, 1.0, 1.0),
        "ambient_color": (0.1, 0.2, 0.3),
        "sun_dir": (0.0, 1.0, 0.0),
        "sun_color": (0.4, 0.3, 0.2),
        "sky_dir": (1.0, 0.0, 0.0),
        "sky_color": (0.5, 0.5, 0.5),
        "terrain_normal": (0.0, 1.0, 0.0),
        "terrain_shadow_amount": 1.0,
    }
    values.update(overrides)
    return values


def test_day_preset_values():
    third, half = 1.0 / math.sqrt(3.0), 1.0 / math.sqrt(2.25)
    assert DAY_PRESET["global_color"] == (1.0, 1.0, 1.0)
    assert DAY_PRESET["ambient_color"] == (0.05, 0.05, 0.05)
    assert DAY_PRESET["sun_dir"] == pytest.approx((-third, third, third))
    assert DAY_PRESET["sun_color"] == (1.0, 1.0, 0.8)
    assert DAY_PRESET["sky_dir"] == pytest.approx((half, 0.5 * half, -half))
    assert DAY_PRESET["sky_color"] == (0.0, 0.1, 0.5)
    assert DAY_PRESET["terrain_normal"] == (0.0, 1.0, 0.0)
    assert DAY_PRESET["terrain_shadow_amount"] == 0.40
    assert DAY_PRESET["use_environment_map"] is False
    assert DAY_PRESET["environment_color"] == (1.0, 1.0, 1.0)


def test_night_preset_differs_from_day_in_the_global_colour_only():
    assert NIGHT_PRESET == {**DAY_PRESET, "global_color": (0.5, 0.5, 0.5)}


def test_light_of_the_presets():
    day = (0.8509401, 0.8642734, 0.8714188)
    assert approximate_model_light(DAY_PRESET) == pytest.approx(day, abs=1e-6)
    assert approximate_model_light(NIGHT_PRESET) == pytest.approx([c / 2 for c in day], abs=1e-6)


def test_sun_and_sky_add_by_the_cosine_to_the_terrain_normal():
    # The sky lies on the horizon, so only ambient and sun count.
    assert approximate_model_light(state()) == pytest.approx((0.5, 0.5, 0.5))
    # Directions and the normal count by direction, not by length.
    tilted = state(sun_dir=(0.0, 3.0, 4.0), sky_dir=(0.0, 9.0, 0.0), terrain_normal=(0.0, 7.0, 0.0))
    assert approximate_model_light(tilted) == pytest.approx((0.84, 0.88, 0.92))


def test_light_from_below_adds_nothing():
    below = state(sun_dir=(0.0, -1.0, 0.0), sky_dir=(0.0, -1.0, 0.0))
    assert approximate_model_light(below) == pytest.approx((0.1, 0.2, 0.3))


def test_a_direction_of_no_length_points_up():
    zero = state(sun_dir=(0.0, 0.0, 0.0))
    assert approximate_model_light(zero) == pytest.approx((0.5, 0.5, 0.5))


def test_base_light_is_clamped_before_the_global_colour():
    bright = state(sun_color=(5.0, -5.0, 0.0), global_color=(0.5, 1.0, 2.0))
    assert approximate_model_light(bright) == pytest.approx((0.5, 0.0, 0.6))
    assert approximate_model_light(state(global_color=(4.0, -1.0, 1.0))) == pytest.approx((1.0, 0.0, 0.5))


@pytest.mark.parametrize("shadow_amount, expected", [
    (0.0, (0.8, 0.8, 0.8)),
    (0.5, (0.6, 0.6, 0.6)),
    (1.0, (0.4, 0.4, 0.4)),
])
def test_terrain_shadow_amount_lifts_the_light_towards_white(shadow_amount, expected):
    values = state(terrain_shadow_amount=shadow_amount, global_color=(0.8, 0.8, 0.8))
    assert approximate_model_light(values) == pytest.approx(expected)


def test_environment_map_replaces_sun_and_sky_and_is_clamped():
    values = state(use_environment_map=True, environment_color=(-1.0, 0.25, 3.0))
    assert approximate_model_light(values) == pytest.approx((0.0, 0.25, 1.0))
    assert approximate_model_light(state(use_environment_map=True)) == pytest.approx((1.0, 1.0, 1.0))


@pytest.mark.parametrize("rotate, angle, vector, expected", [
    (rotate_around_x, 0.0, (1.0, 2.0, 3.0), (1.0, 2.0, 3.0)),
    (rotate_around_x, 90.0, (1.0, 2.0, 3.0), (1.0, 3.0, -2.0)),
    (rotate_around_x, -90.0, (1.0, 2.0, 3.0), (1.0, -3.0, 2.0)),
    (rotate_around_x, 30.0, (0.0, 1.0, 0.0), (0.0, 0.8660254, -0.5)),
    (rotate_around_y, 0.0, (1.0, 2.0, 3.0), (1.0, 2.0, 3.0)),
    (rotate_around_y, 90.0, (1.0, 2.0, 3.0), (-3.0, 2.0, 1.0)),
    (rotate_around_y, -90.0, (1.0, 2.0, 3.0), (3.0, 2.0, -1.0)),
    (rotate_around_y, 30.0, (1.0, 0.0, 0.0), (0.8660254, 0.0, 0.5)),
])
def test_rotations_about_the_x_and_y_axes(rotate, angle, vector, expected):
    assert rotate(angle, vector) == pytest.approx(expected, abs=1e-6)
