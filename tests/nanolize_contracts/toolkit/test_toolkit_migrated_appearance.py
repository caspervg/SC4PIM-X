import pytest

from sc4pimx import UITheme, config, paths


@pytest.fixture(autouse=True)
def isolated_config(tmp_path, monkeypatch):
    monkeypatch.setenv("APPDATA", str(tmp_path))
    UITheme.reset_appearance_cache()
    yield
    UITheme.reset_appearance_cache()


def write_user_config(text):
    paths.ensure_user_data_dir()
    paths.user_data_path("config.toml").write_text(text, encoding="utf-8")


def test_appearance_mode_defaults_to_system():
    write_user_config("")
    assert config.load_settings() == {}

    assert UITheme.appearance_mode() == "system"


def test_appearance_mode_reads_override():
    write_user_config('Appearance = "Dark"\n')

    assert UITheme.appearance_mode() == "dark"


def test_appearance_mode_reads_settings_once():
    write_user_config('Appearance = "dark"\n')
    assert UITheme.appearance_mode() == "dark"

    write_user_config('Appearance = "light"\n')

    assert UITheme.appearance_mode() == "dark"
