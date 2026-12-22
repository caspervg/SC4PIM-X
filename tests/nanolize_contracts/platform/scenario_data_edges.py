import contextlib
import os

from sc4pimx import SC4Matrix, config, paths, textutil, util


@contextlib.contextmanager
def user_config(tmp_path, text):
    """A user whose APPDATA is tmp_path and whose config.toml holds text."""
    before = os.environ.get("APPDATA")
    os.environ["APPDATA"] = str(tmp_path)
    try:
        path = paths.ensure_user_data_dir() / "config.toml"
        path.write_text(text, encoding="utf-8")
        yield path
    finally:
        if before is None:
            del os.environ["APPDATA"]
        else:
            os.environ["APPDATA"] = before


HAND_WRITTEN = """# My settings
Guid = 0x4A5672BF   # hex stays hex

[MainWindow]
Width = 1_000 # wide
Height = 700

[[Folders]]
Path = 'C:\\Old'
Recurse = false
"""


def scenario_save_language_into_hand_written_file(tmp_path):
    with user_config(tmp_path, HAND_WRITTEN) as path:
        config.save_language("de")
        return path.read_text(encoding="utf-8")


def scenario_save_main_window_twice(tmp_path):
    with user_config(tmp_path, HAND_WRITTEN) as path:
        config.save_main_window({"Width": 640, "Maximized": True, "TreeExpanded": ["a", "b"]})
        config.save_main_window({"Width": 800})
        return path.read_text(encoding="utf-8"), config.load_main_window()


def scenario_save_folders_with_quote_and_blank_paths(tmp_path):
    with user_config(tmp_path, HAND_WRITTEN) as path:
        config.save_folders([("C:\\Plugins", True), ("", True), ("D:\\it's", 0)])
        return path.read_text(encoding="utf-8"), config.load_folders()


def scenario_save_plugins_root_into_empty_file(tmp_path):
    with user_config(tmp_path, "") as path:
        config.save_user_plugins_root("  C:\\Sim  ")
        first = path.read_text(encoding="utf-8")
        config.save_user_plugins_root("")
        return first, path.read_text(encoding="utf-8")


def scenario_load_folders_with_values_of_other_types(tmp_path):
    text = '[[Folders]]\nPath = 5\nRecurse = "no"\n[[Folders]]\nPath = "a"\nRecurse = 0\n'
    with user_config(tmp_path, text):
        return config.load_folders()


def scenario_load_settings_of_a_broken_file(tmp_path):
    with user_config(tmp_path, "a =\n"):
        return config.load_settings()


def scenario_load_rendering_of_a_broken_file(tmp_path):
    with user_config(tmp_path, "[Rendering\n"):
        return config.load_rendering()


def scenario_confirm_exit_with_non_boolean_values(tmp_path):
    seen = []
    for text in ("ConfirmExit = 0\n", "ConfirmExit = 'false'\n", "ConfirmExit = ''\n", "[ConfirmExit]\na = 1\n"):
        with user_config(tmp_path, text):
            seen.append(config.confirm_exit_enabled())
    return seen


def scenario_show_file_configuration_with_odd_startup_values(tmp_path):
    seen = []
    for text in ("Startup = 3\n", "[Startup]\nShowFileConfigurationAtStartup = 0\n",
                 "[Startup]\nShowFileConfigurationAtStartup = 'no'\n", "[Startup]\nOther = 1\n"):
        with user_config(tmp_path, text):
            seen.append(config.should_show_file_configuration())
    return seen


def scenario_decode_unicode_escape_of_non_ascii_text():
    return textutil.decode_unicode_escape("é \\u00e9 \\x41 \\101 \\q")


def scenario_decode_unicode_escape_of_a_cut_escape():
    return textutil.decode_unicode_escape("\\x4")


def scenario_decode_string_prop_of_other_types():
    return [textutil.decode_sc4_string_prop(value) for value in (True, 1.5, [1, "a"], b"")]


def scenario_clamp_to_tile_below_zero_and_far_out():
    return [util.clamp_to_tile(value) for value in (-1, -0.25, -16, -17.5, 47.75, 48.25, 255.9, 256.1)]


def scenario_dict_wrapper_keys_that_start_with_0x():
    wrapper = util.DictWrapper({"0xABCDEF12ff": "suffix kept", "0xAB": "short"})
    return [wrapper["0Xabcdef12ff"], wrapper["0xab"], wrapper["0xABCDEF12FF"], wrapper[""]]


def scenario_dict_wrapper_nested_key_that_is_missing():
    return util.DictWrapper({"a": {}})["a.b"]


def scenario_ortho_with_no_width():
    return SC4Matrix.ortho(1, 1, 0, 1, 0, 1).tolist()
