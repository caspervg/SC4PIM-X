import pytest
import wx

from sc4pimx import UITheme, config, paths


@pytest.fixture(autouse=True)
def isolated_config(tmp_path, monkeypatch):
    monkeypatch.setenv("APPDATA", str(tmp_path))
    UITheme.reset_appearance_cache()
    yield
    UITheme.reset_appearance_cache()


def use_mode(mode):
    config.save_appearance(mode)
    UITheme.reset_appearance_cache()


def rgb(colour):
    return (colour.Red(), colour.Green(), colour.Blue())


@pytest.mark.parametrize(
    "written, expected",
    [
        ('"system"', "system"),
        ('"light"', "light"),
        ('"LIGHT"', "light"),
        ('"DaRk"', "dark"),
        ('"blue"', "system"),
        ('""', "system"),
        ("5", "system"),
    ],
)
def test_appearance_mode_normalises_the_configured_value(written, expected):
    paths.ensure_user_data_dir()
    paths.user_data_path("config.toml").write_text("Appearance = %s\n" % written, encoding="utf-8")

    assert UITheme.appearance_mode() == expected


def test_reset_appearance_cache_makes_the_next_call_read_the_new_setting():
    use_mode("dark")
    assert UITheme.appearance_mode() == "dark"
    assert UITheme.is_dark() is True
    config.save_appearance("light")
    assert UITheme.appearance_mode() == "dark"
    assert UITheme.is_dark() is True

    assert UITheme.reset_appearance_cache() is None
    UITheme.reset_appearance_cache()

    assert UITheme.appearance_mode() == "light"
    assert UITheme.is_dark() is False


def test_select_follows_the_configured_appearance():
    use_mode("light")
    assert rgb(UITheme.select((0, 0, 0), (255, 255, 255))) == (0, 0, 0)
    assert rgb(UITheme.select((1, 2, 3), (4, 5, 6))) == (1, 2, 3)

    use_mode("dark")
    assert rgb(UITheme.select((0, 0, 0), (255, 255, 255))) == (255, 255, 255)
    assert rgb(UITheme.select((1, 2, 3), (4, 5, 6))) == (4, 5, 6)


@pytest.mark.parametrize(
    "channels, expected",
    [
        ((0, 0, 0), "#000000"),
        ((255, 255, 255), "#FFFFFF"),
        ((1, 171, 5), "#01AB05"),
        ((10, 20, 30, 0), "#0A141E"),
    ],
)
def test_as_html_writes_upper_case_rrggbb_without_alpha(channels, expected):
    assert UITheme.as_html(wx.Colour(*channels)) == expected


@pytest.mark.parametrize(
    "mode, unsaved, note, rows",
    [
        ("light", (255, 213, 128), (255, 243, 205), [(255, 228, 181), (173, 216, 230)]),
        ("dark", (109, 76, 24), (84, 70, 24), [(57, 49, 36), (32, 48, 54)]),
    ],
)
def test_highlight_note_and_list_colours(mode, unsaved, note, rows):
    use_mode(mode)

    assert rgb(UITheme.unsaved_highlight_colour()) == unsaved
    assert rgb(UITheme.read_only_note_colour()) == note
    assert [rgb(colour) for colour in UITheme.alternating_list_colours()] == rows


@pytest.mark.parametrize(
    "mode, expected",
    [
        (
            "light",
            {
                "metadata": (205, 190, 112),
                "invalid": (200, 99, 71),
                "family_header": (160, 190, 220),
                "family_value": (213, 239, 255),
                "inherited_header": (190, 190, 190),
                "inherited_value": (255, 239, 213),
                "ltext_header": (113, 255, 139),
                "ltext_value": (213, 255, 239),
            },
        ),
        (
            "dark",
            {
                "metadata": (70, 63, 31),
                "invalid": (105, 46, 38),
                "family_header": (40, 64, 86),
                "family_value": (32, 53, 68),
                "inherited_header": (67, 70, 74),
                "inherited_value": (68, 56, 42),
                "ltext_header": (31, 91, 49),
                "ltext_value": (32, 72, 55),
            },
        ),
    ],
)
def test_property_table_colours(mode, expected):
    use_mode(mode)

    colours = UITheme.property_table_colours()

    assert {name: rgb(colour) for name, colour in colours.items()} == expected
