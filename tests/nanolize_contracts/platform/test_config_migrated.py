import tomllib

from sc4pimx import config, paths


def user_config_file(monkeypatch, tmp_path):
    """The per-user config.toml of a user whose APPDATA is tmp_path."""
    monkeypatch.setenv("APPDATA", str(tmp_path))
    return paths.ensure_user_data_dir() / "config.toml"


def test_startup_dialog_defaults_to_visible_when_key_is_missing(monkeypatch, tmp_path):
    path = user_config_file(monkeypatch, tmp_path)
    path.write_text("[Paths]\nUserPluginsRoot = 'C:\\Plugins'\n", encoding="utf-8")

    assert config.load_startup()["ShowFileConfigurationAtStartup"] is True


def test_local_config_requires_at_least_one_valid_toml_value(monkeypatch, tmp_path):
    path = user_config_file(monkeypatch, tmp_path)

    assert not config.local_config_has_values()
    path.write_text("", encoding="utf-8")
    assert not config.local_config_has_values()
    path.write_text("not valid toml =", encoding="utf-8")
    assert not config.local_config_has_values()
    path.write_text("[Startup]\nShowFileConfigurationAtStartup = false\n", encoding="utf-8")
    assert config.local_config_has_values()


def test_save_startup_preference_preserves_existing_config(monkeypatch, tmp_path):
    path = user_config_file(monkeypatch, tmp_path)
    path.write_text("[Paths]\nUserPluginsRoot = 'C:\\Plugins'\n", encoding="utf-8")

    config.save_startup({"ShowFileConfigurationAtStartup": False})

    with open(path, "rb") as fh:
        saved = tomllib.load(fh)
    assert saved["Paths"]["UserPluginsRoot"] == "C:\\Plugins"
    assert saved["Startup"]["ShowFileConfigurationAtStartup"] is False


def test_confirm_exit_defaults_to_enabled(monkeypatch, tmp_path):
    path = user_config_file(monkeypatch, tmp_path)
    path.write_text("[Paths]\nUserPluginsRoot = 'C:\\Plugins'\n", encoding="utf-8")

    assert config.confirm_exit_enabled() is True


def test_save_confirm_exit_round_trips(monkeypatch, tmp_path):
    path = user_config_file(monkeypatch, tmp_path)
    path.write_text("[Paths]\nUserPluginsRoot = 'C:\\Plugins'\n", encoding="utf-8")

    config.save_confirm_exit(False)

    assert config.confirm_exit_enabled() is False
    with open(path, "rb") as fh:
        saved = tomllib.load(fh)
    assert saved["ConfirmExit"] is False
    assert saved["Paths"]["UserPluginsRoot"] == "C:\\Plugins"


def test_save_language_preserves_existing_config(monkeypatch, tmp_path):
    path = user_config_file(monkeypatch, tmp_path)
    path.write_text("[Paths]\nUserPluginsRoot = 'C:\\Plugins'\n", encoding="utf-8")

    config.save_language("de")

    with open(path, "rb") as fh:
        saved = tomllib.load(fh)
    assert saved["Language"] == "de"
    assert saved["Paths"]["UserPluginsRoot"] == "C:\\Plugins"


def test_lot_editor_asset_groups_round_trip(monkeypatch, tmp_path):
    user_config_file(monkeypatch, tmp_path)

    groups = {
        "Trees": ["flora:1-2-3", "prop:4-5-6"],
        "Parking": ["overlay texture:0x12345678"],
    }
    config.save_lot_editor({"AssetGroups": groups})
    loaded = config.load_lot_editor()

    assert loaded["AssetGroups"] == groups


def test_conversion_config_defaults_and_user_overrides(monkeypatch, tmp_path):
    path = user_config_file(monkeypatch, tmp_path)
    path.write_text(
        '[Conversion]\nOverrideLotBuildingFilename = "Custom_{source}"\n',
        encoding="utf-8",
    )

    settings = config.load_conversion()

    assert settings["ConvertedLotBuildingFilename"] == "{source}_Converted_{lot_iid}"
    assert settings["OverrideLotBuildingFilename"] == "Custom_{source}"
    assert settings["OverrideOutputDirectory"] == "895-my-overrides"
