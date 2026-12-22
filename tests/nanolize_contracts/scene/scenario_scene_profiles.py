from sc4pimx.SC4LightingProfiles import lighting_profile, lighting_profiles


def rounded(color):
    return None if color is None else [round(float(value), 5) for value in color]


def day_of_light(profile_id, month):
    profile = lighting_profile(profile_id)
    return [
        (minutes, rounded(profile.sample_global_light(minutes, month)), profile.is_graphical_night(minutes, month))
        for minutes in range(0, 1440, 55)
    ]


def scenario_maxis_global_light_through_a_day():
    return day_of_light("maxis", 3)


def scenario_simfox_global_light_through_a_day():
    return day_of_light("simfox", 9)


def scenario_global_light_with_unusual_time_and_month():
    profile = lighting_profile("simfox")
    cases = ((-1440, 1), (100000, 6), (375.9, "7"), ("390", 2.8), (1439, -5), (1170, 400))
    return [rounded(profile.sample_global_light(minutes, month)) for minutes, month in cases]


def scenario_environment_colors_over_many_normals():
    steps = (-2.0, -0.9, -0.3, 0.0, 0.3, 0.9, 0.999, 2.0)
    return [
        (profile.profile_id, [rounded(profile.sample_environment_color((x, 1.0, z))) for x in steps for z in steps])
        for profile in lighting_profiles()
    ]


def scenario_profile_settings():
    return [
        (
            profile.profile_id,
            profile.display_name,
            profile.night_begin_hour,
            profile.night_end_hour,
            rounded(profile.day_color),
            rounded(profile.night_color),
            profile.night_threshold,
            profile.terrain_shadow_amount,
            profile.model_shadow_amount,
            profile.flora_shadow_amount,
            rounded(profile.shadow_color),
            profile.shadow_strength,
            profile.use_environment_map,
            profile.map_width,
            profile.map_height,
            profile.environment_width,
            profile.environment_height,
        )
        for profile in lighting_profiles()
    ]


def scenario_clock_night_minutes_that_are_not_whole_hours():
    profile = lighting_profile("maxis")
    return [profile.is_clock_night(minutes) for minutes in (-61, -1441, 1199.9, "1200", 2880, 1500)]
