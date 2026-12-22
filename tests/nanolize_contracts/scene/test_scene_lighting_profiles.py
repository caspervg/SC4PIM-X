import numpy
import pytest

from sc4pimx.SC4CityContext import light_context_vertices
from sc4pimx.SC4LightingProfiles import lighting_profile, lighting_profiles


def rgb(*channels):
    return pytest.approx(tuple(channel / 255.0 for channel in channels), abs=1e-6)


def test_the_bundled_profiles_come_in_a_fixed_order_with_their_settings():
    first = lighting_profiles()
    assert [profile.profile_id for profile in first] == ["maxis", "simfox"]
    assert [profile.display_name for profile in first] == ["Maxis", "SimFox DarkNite"]
    assert [profile.directory.name for profile in first] == ["maxis", "simfox"]
    assert [(profile.night_begin_hour, profile.night_end_hour) for profile in first] == [(20, 1), (20, 1)]
    assert [profile.night_threshold for profile in first] == [0.8, 0.8]
    assert [profile.terrain_shadow_amount for profile in first] == [0.8, 0.8]
    assert [profile.day_color for profile in first] == [(1.0, 1.0, 1.0), (1.0, 1.0, 1.0)]
    assert [profile.night_color for profile in first] == [(0.5, 0.5, 0.78), (0.5, 0.5, 0.5)]
    assert lighting_profiles() == first


def test_a_profile_is_found_by_id_with_a_fallback():
    assert lighting_profile("simfox").profile_id == "simfox"
    assert lighting_profile("nothing").profile_id == "maxis"
    assert lighting_profile("nothing", "simfox").profile_id == "simfox"
    assert lighting_profile("nothing", "nothing either").profile_id == "maxis"
    assert lighting_profile("").profile_id == "maxis"
    assert lighting_profile(None, fallback="simfox").profile_id == "simfox"
    assert lighting_profile("maxis", "simfox").profile_id == "maxis"


def test_global_light_is_interpolated_along_the_time_of_day_and_wraps_at_midnight():
    simfox = lighting_profile("simfox")
    assert simfox.sample_global_light(360, 7) == rgb(49, 50, 72)
    assert simfox.sample_global_light(375, 7) == rgb(51, 51 + 2 / 3, 73 + 2 / 3)
    assert simfox.sample_global_light(720, 1) == rgb(254, 254, 254)
    assert simfox.sample_global_light(1170, 4) == rgb(201, 121, 77)
    assert simfox.sample_global_light(1440, 1) == rgb(49, 50, 72)
    assert simfox.sample_global_light(-1, 6) == rgb(49, 50, 72)
    maxis = lighting_profile("maxis")
    assert maxis.sample_global_light(1080, 6) == rgb(255, 255, 255)
    assert maxis.sample_global_light(1170, 4) == rgb(247, 215, 185)
    for month in (0, 13):
        assert maxis.sample_global_light(1170, month) == rgb(247, 215, 185)


def test_clock_night_and_graphical_night_are_separate_rules():
    maxis, simfox = lighting_profile("maxis"), lighting_profile("simfox")
    night_minutes = [minutes for minutes in (1199, 1200, 1439, 0, 59, 60, -1) if maxis.is_clock_night(minutes)]
    assert night_minutes == [1200, 1439, 0, 59, -1]
    assert [hour for hour in range(24) if simfox.is_clock_night(hour * 60)] == [0, 20, 21, 22, 23]
    assert simfox.is_graphical_night(1170, 4)
    assert not maxis.is_graphical_night(1170, 4)


def test_environment_colour_follows_the_x_and_z_of_the_normal():
    maxis = lighting_profile("maxis")
    assert maxis.sample_environment_color() == rgb(255, 255, 255)
    assert maxis.sample_environment_color((1.0, 0.0, 0.0)) == rgb(71, 69, 139)
    assert maxis.sample_environment_color((-1.0, 0.0, 0.0)) == rgb(232, 217, 219)
    assert maxis.sample_environment_color((0.0, 0.0, 1.0)) == rgb(253, 239, 238)
    assert maxis.sample_environment_color((0.0, 0.0, -1.0)) == rgb(12, 10, 85)
    assert maxis.sample_environment_color((0.5, 0.0, 0.5)) == rgb(223, 206, 229)
    assert maxis.sample_environment_color((5.0, 9.0, 0.0)) == rgb(71, 69, 139)
    assert lighting_profile("simfox").sample_environment_color((1.0, 0.0, 0.0)) == rgb(108, 106, 170)


def test_context_faces_are_lit_from_the_profiles_environment_map():
    maxis = lighting_profile("maxis")
    normals = numpy.asarray(((0, 1, 0), (1, 0, 0), (0, 0, -1)), dtype=numpy.float32)
    vertices = numpy.zeros((3, 9), dtype=numpy.float32)
    vertices[:, 3:7] = 1.0
    state = {
        "use_environment_map": True,
        "environment_color": (0.0, 0.0, 0.0),
        "terrain_shadow_amount": 1.0,
        "global_color": (1.0, 1.0, 1.0),
    }
    lit = light_context_vertices(vertices, normals, state, maxis)
    expected = numpy.array(((255, 255, 255), (71, 69, 139), (12, 10, 85))) / 255.0
    assert lit[:, 3:6] == pytest.approx(expected, abs=1e-6)
    flat = light_context_vertices(vertices, normals, state)
    assert numpy.all(flat[:, 3:6] == 0.0)
