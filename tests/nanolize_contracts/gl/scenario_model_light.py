from sc4pimx.S3DShaders import DAY_PRESET, approximate_model_light
from sc4pimx.SC4OpenGL import rotate_around_x, rotate_around_y


def rounded(values):
    return [round(float(value), 6) + 0.0 for value in values]


def scenario_day_light_on_a_tilted_terrain():
    return rounded(approximate_model_light({**DAY_PRESET, "terrain_normal": (1.0, 1.0, -0.5)}))


def scenario_state_without_terrain_normal():
    state = dict(DAY_PRESET)
    del state["terrain_normal"]
    return approximate_model_light(state)


def scenario_environment_map_needs_no_sun_or_sky():
    return rounded(approximate_model_light({
        "use_environment_map": True,
        "environment_color": ("0.25", 0.5, 0.75),
        "terrain_shadow_amount": "0.5",
        "global_color": (1.0, 0.5, 0.25),
    }))


def scenario_rotate_oblique_vector():
    vector = [0.5, -2.0, 4.0]
    return rounded(rotate_around_x(33.0, vector)), rounded(rotate_around_y(-123.0, vector))
