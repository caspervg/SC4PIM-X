import tomllib

from sc4pimx import config


def test_startup_dialog_defaults_to_visible_when_key_is_missing(monkeypatch, tmp_path):
    path = tmp_path / "config.toml"
    path.write_text("[Paths]\nUserPluginsRoot = 'C:\\Plugins'\n", encoding="utf-8")
    monkeypatch.setattr(config, "config_path", lambda: path)

    assert config.load_startup()["ShowFileConfigurationAtStartup"] is True


def test_local_config_requires_at_least_one_valid_toml_value(monkeypatch, tmp_path):
    path = tmp_path / "config.toml"
    monkeypatch.setattr(config, "user_config_path", lambda: path)

    assert not config.local_config_has_values()
    path.write_text("", encoding="utf-8")
    assert not config.local_config_has_values()
    path.write_text("not valid toml =", encoding="utf-8")
    assert not config.local_config_has_values()
    path.write_text("[Startup]\nShowFileConfigurationAtStartup = false\n", encoding="utf-8")
    assert config.local_config_has_values()


def test_save_startup_preference_preserves_existing_config(monkeypatch, tmp_path):
    path = tmp_path / "config.toml"
    path.write_text("[Paths]\nUserPluginsRoot = 'C:\\Plugins'\n", encoding="utf-8")
    monkeypatch.setattr(config, "config_path", lambda: path)
    monkeypatch.setattr(config, "ensure_user_data_dir", lambda: tmp_path)

    config.save_startup({"ShowFileConfigurationAtStartup": False})

    with open(path, "rb") as fh:
        saved = tomllib.load(fh)
    assert saved["Paths"]["UserPluginsRoot"] == "C:\\Plugins"
    assert saved["Startup"]["ShowFileConfigurationAtStartup"] is False


def test_confirm_exit_defaults_to_enabled(monkeypatch, tmp_path):
    path = tmp_path / "config.toml"
    path.write_text("[Paths]\nUserPluginsRoot = 'C:\\Plugins'\n", encoding="utf-8")
    monkeypatch.setattr(config, "config_path", lambda: path)

    assert config.confirm_exit_enabled() is True


def test_save_confirm_exit_round_trips(monkeypatch, tmp_path):
    path = tmp_path / "config.toml"
    path.write_text("[Paths]\nUserPluginsRoot = 'C:\\Plugins'\n", encoding="utf-8")
    monkeypatch.setattr(config, "config_path", lambda: path)
    monkeypatch.setattr(config, "ensure_user_data_dir", lambda: tmp_path)

    config.save_confirm_exit(False)

    assert config.confirm_exit_enabled() is False
    with open(path, "rb") as fh:
        saved = tomllib.load(fh)
    assert saved["ConfirmExit"] is False
    assert saved["Paths"]["UserPluginsRoot"] == "C:\\Plugins"


def test_save_language_preserves_existing_config(monkeypatch, tmp_path):
    path = tmp_path / "config.toml"
    path.write_text("[Paths]\nUserPluginsRoot = 'C:\\Plugins'\n", encoding="utf-8")
    monkeypatch.setattr(config, "config_path", lambda: path)
    monkeypatch.setattr(config, "ensure_user_data_dir", lambda: tmp_path)

    config.save_language("de")

    with open(path, "rb") as fh:
        saved = tomllib.load(fh)
    assert saved["Language"] == "de"
    assert saved["Paths"]["UserPluginsRoot"] == "C:\\Plugins"


def test_first_use_forces_dialog_even_if_fallback_preference_is_false(monkeypatch):
    monkeypatch.setattr(config, "local_config_has_values", lambda: False)
    monkeypatch.setattr(
        config,
        "load_startup",
        lambda: {"ShowFileConfigurationAtStartup": False},
    )

    assert config.should_show_file_configuration()


def test_saved_opt_out_skips_dialog(monkeypatch):
    monkeypatch.setattr(config, "local_config_has_values", lambda: True)
    monkeypatch.setattr(
        config,
        "load_startup",
        lambda: {"ShowFileConfigurationAtStartup": False},
    )

    assert not config.should_show_file_configuration()


def test_configure_dialog_filters_folder_paths_case_insensitively():
    from sc4pimx.SC4PIMApp import ConfigureDialog

    folders = [
        r"C:\Plugins",
        r"C:\Plugins\NAM",
        r"C:\Plugins\BSC_Props",
        r"C:\Plugins\MyLots",
    ]
    assert ConfigureDialog._filter_folder_paths(folders, "") == folders
    assert ConfigureDialog._filter_folder_paths(folders, "bsc") == [
        r"C:\Plugins\BSC_Props",
    ]
    assert ConfigureDialog._filter_folder_paths(folders, "  nam ") == [
        r"C:\Plugins\NAM",
    ]


def test_lot_editor_asset_groups_round_trip(monkeypatch, tmp_path):
    path = tmp_path / "config.toml"
    monkeypatch.setattr(config, "config_path", lambda: path)
    monkeypatch.setattr(config, "ensure_user_data_dir", lambda: tmp_path)

    groups = {
        "Trees": ["flora:1-2-3", "prop:4-5-6"],
        "Parking": ["overlay texture:0x12345678"],
    }
    config.save_lot_editor({"AssetGroups": groups})
    loaded = config.load_lot_editor()

    assert loaded["AssetGroups"] == groups
