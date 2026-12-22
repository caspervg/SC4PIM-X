import tomllib

import pytest

from sc4pimx import config, paths

LOT_EDITOR = {
    "BrowserWidth": 330,
    "InspectorWidth": 280,
    "Swap2D3D": False,
    "CatalogOnRight": False,
    "AssetScope": "lot",
    "AssetFilter": "all",
    "AssetSort": "name",
    "AssetSortAscending": True,
    "AssetSearch": "",
    "AssetCompact": False,
    "VisibleLayers2D": {},
    "VisibleLayers3D": {},
    "UndoLimit": 40,
    "Favorites": [],
    "AssetGroups": {},
    "ThumbSize": 72,
    "PreviewMonth": 1,
    "PreviewDay": 1,
    "PreviewMinutes": 720,
    "ShowInactiveProps": False,
    "WaterConstraintColor": "#0D4DF2",
    "WaterConstraintOpacity": 100,
    "LandConstraintColor": "#F28C0D",
    "LandConstraintOpacity": 100,
    "RoadEdgeColor": "#FFFFFF",
    "RoadEdgeOpacity": 100,
    "BuildingMarkerColor": "#0000FF",
    "BuildingMarkerOpacity": 90,
    "PropMarkerColor": "#FFFF00",
    "PropMarkerOpacity": 65,
    "FloraMarkerColor": "#00FF00",
    "FloraMarkerOpacity": 65,
    "SnapGridColor": "#800033",
    "SnapGridOpacity": 100,
    "SelectionColor": "#FF0000",
    "SelectionOpacity": 100,
    "MissingMarkerColor": "#FF0000",
    "MissingMarkerOpacity": 100,
    "CardinalLabelColor": "#FFD933",
    "CardinalLabelOpacity": 100,
    "LightingProfile": "maxis",
    "CityContextStyle": "auto",
    "CityContextDensity": "auto",
    "CityContextHeight": "auto",
    "CityContextTraffic": "medium",
    "CityContextPedestrians": "medium",
    "CityContextDetail": "high",
    "CityContextSeason": "auto",
    "CityContextVerticalScale": 1.33,
    "CityContextVisibilityMode": "lens",
    "CityContextFadeStyle": "smooth",
    "CityContextFadeOpacity": 20,
    "CityContextLensRadius": 140,
}

MAIN_WINDOW = {
    "Width": 900,
    "Height": 800,
    "X": -1,
    "Y": -1,
    "Maximized": False,
    "TreeSash": 300,
    "ListSash": 400,
    "ColName": 240,
    "ColTGI": 195,
    "ColFile": 260,
    "PropColName": 210,
    "PropColNameValue": 110,
    "PropColType": 80,
    "PropColRep": 45,
    "TreeExpanded": [],
}

DEPENDENCY_CATALOG = {
    "Enabled": False,
    "BaseUrl": "",
    "TimeoutSeconds": 15,
    "IidBatchSize": 25,
    "UseLocalDatabase": True,
    "DatabaseUrl": "https://raw.githubusercontent.com/noah-severyn/SC4PropTextureCatalog"
    "/main/SC4PropTextureCatalogAPI/data/Catalog.db",
    "RefreshIntervalDays": 14,
    "DownloadTimeoutSeconds": 60,
}

RENDERING = {"Samples": 4, "SRGB": True, "Mipmaps": True, "Anisotropy": 8.0}

SECTIONS = [
    (config.load_lot_editor, "LotEditor", LOT_EDITOR),
    (config.load_main_window, "MainWindow", MAIN_WINDOW),
    (config.load_dependency_catalog, "DependencyCatalog", DEPENDENCY_CATALOG),
    (config.load_rendering, "Rendering", RENDERING),
    (config.load_startup, "Startup", {"ShowFileConfigurationAtStartup": True}),
]


@pytest.fixture
def user_file(monkeypatch, tmp_path):
    monkeypatch.setenv("APPDATA", str(tmp_path))
    return tmp_path / "sc4pimx" / "config.toml"


def write(user_file, text):
    user_file.parent.mkdir(parents=True, exist_ok=True)
    user_file.write_text(text, encoding="utf-8")


def parsed(path):
    return tomllib.loads(path.read_text(encoding="utf-8"))


@pytest.mark.parametrize("loader, table, defaults", SECTIONS, ids=[s[1] for s in SECTIONS])
def test_section_loader_merges_the_user_table_over_the_defaults(user_file, loader, table, defaults):
    write(user_file, "")
    first = loader()
    assert first == defaults

    first["Extra"] = 1
    assert loader() == defaults

    write(user_file, f"{table} = 3\n")
    assert loader() == defaults

    key = next(iter(defaults))
    write(user_file, f'[{table}]\n{key} = "changed"\nUnknownKey = 7\n')
    assert loader() == {**defaults, key: "changed", "UnknownKey": 7}


def test_factory_config_is_read_until_a_user_file_replaces_it_whole(user_file):
    factory = config.load_settings()
    assert factory["SCCSElementary"] == 500
    assert factory["ItemOrderForElementary"] == 2
    assert factory["QueryForResidential"] == 0x4A5672BF
    assert factory["Language"] == "en"
    assert factory["bAdvancedUser"] is True
    assert "Paths" not in factory and "Logging" not in factory
    assert config.load_folders() == []
    assert config.load_dependency_catalog()["Enabled"] is True

    write(user_file, "")
    assert config.load_settings() == {}
    assert config.load_dependency_catalog()["Enabled"] is False


def test_settings_are_the_top_level_scalars_only(user_file):
    write(user_file, 'a = 1\nB = "x"\nc = false\nd = 1.5\ne = [1, 2]\n[T]\nk = 1\n[[Folders]]\nPath = "p"\n')

    assert config.load_settings() == {"a": 1, "B": "x", "c": False, "d": 1.5}


def test_folders_are_stripped_and_blank_ones_dropped(user_file):
    write(
        user_file,
        "[[Folders]]\nPath = '  C:\\One  '\nRecurse = true\n"
        "[[Folders]]\nPath = '   '\nRecurse = true\n"
        "[[Folders]]\nRecurse = true\n"
        "[[Folders]]\nPath = '/two'\n",
    )

    assert config.load_folders() == [("C:\\One", 1), ("/two", 0)]


def test_user_plugins_root_falls_back_to_the_given_default(user_file):
    write(user_file, "")
    assert config.load_user_plugins_root() == ""
    assert config.load_user_plugins_root("fallback") == "fallback"
    write(user_file, "[Paths]\nUserPluginsRoot = '   '\n")
    assert config.load_user_plugins_root("fallback") == "fallback"
    write(user_file, "Paths = 3\n")
    assert config.load_user_plugins_root("fallback") == "fallback"
    write(user_file, "[Paths]\nUserPluginsRoot = '  D:\\Plugins  '\n")
    assert config.load_user_plugins_root("fallback") == "D:\\Plugins"


def test_conversion_values_that_are_blank_or_not_text_keep_the_default(user_file):
    write(
        user_file,
        "[Conversion]\nConvertedLotBuildingFilename = '   '\nOverrideLotBuildingFilename = 5\n"
        "OverrideOutputDirectory = '  here  '\nUnknown = 'x'\n",
    )

    assert config.load_conversion() == {
        "ConvertedLotBuildingFilename": "{source}_Converted_{lot_iid}",
        "OverrideLotBuildingFilename": "{source}_Override",
        "OverrideOutputDirectory": "here",
    }


def test_file_configuration_is_shown_until_a_user_file_opts_out(user_file):
    assert config.should_show_file_configuration() is True
    write(user_file, "")
    assert config.should_show_file_configuration() is True
    write(user_file, "not valid toml =")
    assert config.should_show_file_configuration() is True
    write(user_file, "x = 1\n")
    assert config.should_show_file_configuration() is True

    config.save_startup({"ShowFileConfigurationAtStartup": False})
    assert config.should_show_file_configuration() is False

    config.save_startup({"ShowFileConfigurationAtStartup": True})
    assert config.should_show_file_configuration() is True


def test_first_save_creates_the_user_file_from_the_factory_settings(user_file):
    factory_path = paths.asset_path("config.toml")
    factory_bytes = factory_path.read_bytes()

    target = config.save_language("de")

    assert target == user_file
    assert paths.data_file_path("config.toml") == user_file
    assert config.load_settings()["Language"] == "de"
    assert config.load_settings()["SCCSElementary"] == 500
    text = user_file.read_text(encoding="utf-8")
    assert "QueryForResidential   = 0x4A5672BF" in text
    assert "# --- School capacities (SCCS) ---" in text
    assert factory_path.read_bytes() == factory_bytes


ORIGINAL = "# keep me\nGuid = 0x4A5672BF\n\n[Paths]\nOther = 'kept'\n"


@pytest.mark.parametrize(
    "save, argument, expected",
    [
        (config.save_language, "fr", {"Language": "fr"}),
        (config.save_appearance, "dark", {"Appearance": "dark"}),
        (config.save_confirm_exit, 0, {"ConfirmExit": False}),
        (config.save_main_window, {"Width": 10}, {"MainWindow": {"Width": 10}}),
        (config.save_startup, {"ShowFileConfigurationAtStartup": False},
         {"Startup": {"ShowFileConfigurationAtStartup": False}}),
        (config.save_lot_editor, {"UndoLimit": 3}, {"LotEditor": {"UndoLimit": 3}}),
    ],
)
def test_each_save_changes_only_its_own_value(user_file, save, argument, expected):
    write(user_file, ORIGINAL)

    assert save(argument) == user_file

    assert parsed(user_file) == {"Guid": 0x4A5672BF, "Paths": {"Other": "kept"}, **expected}
    text = user_file.read_text(encoding="utf-8")
    assert "# keep me" in text
    assert "Guid = 0x4A5672BF" in text


@pytest.mark.parametrize(
    "save, table",
    [
        (config.save_main_window, "MainWindow"),
        (config.save_startup, "Startup"),
        (config.save_lot_editor, "LotEditor"),
    ],
)
def test_table_saves_merge_into_an_existing_table(user_file, save, table):
    write(user_file, f"{table} = 3\n")
    save({"a": 1, "b": 2})
    assert parsed(user_file)[table] == {"a": 1, "b": 2}

    save({"b": 5, "c": 6})
    assert parsed(user_file)[table] == {"a": 1, "b": 5, "c": 6}


def test_repeated_saves_overwrite_the_earlier_value(user_file):
    write(user_file, "")
    config.save_confirm_exit(False)
    assert config.confirm_exit_enabled() is False
    config.save_confirm_exit(True)
    assert config.confirm_exit_enabled() is True
    config.save_appearance("light")
    config.save_appearance("system")
    assert config.load_settings() == {"ConfirmExit": True, "Appearance": "system"}


def test_saved_folders_replace_the_list_and_keep_backslashes_literal(user_file):
    write(user_file, ORIGINAL + "[[Folders]]\nPath = 'old'\nRecurse = true\n")

    assert config.save_folders([("C:\\Games\\Plugins", 1), ("   ", 1), ("it's here", 0)]) == user_file

    assert config.load_folders() == [("C:\\Games\\Plugins", 1), ("it's here", 0)]
    assert parsed(user_file)["Folders"] == [
        {"Path": "C:\\Games\\Plugins", "Recurse": True},
        {"Path": "it's here", "Recurse": False},
    ]
    text = user_file.read_text(encoding="utf-8")
    assert "Path = 'C:\\Games\\Plugins'" in text
    assert "# keep me" in text
    assert "Guid = 0x4A5672BF" in text

    config.save_folders([])
    assert config.load_folders() == []
    assert parsed(user_file)["Paths"] == {"Other": "kept"}


def test_saved_plugins_root_is_stripped_and_keeps_other_path_settings(user_file):
    write(user_file, ORIGINAL)

    assert config.save_user_plugins_root("  C:\\Sim\\Plugins  ") == user_file
    assert parsed(user_file)["Paths"] == {"Other": "kept", "UserPluginsRoot": "C:\\Sim\\Plugins"}
    assert "'C:\\Sim\\Plugins'" in user_file.read_text(encoding="utf-8")

    config.save_user_plugins_root("C:\\Bob's\\Plugins")
    assert config.load_user_plugins_root() == "C:\\Bob's\\Plugins"

    config.save_user_plugins_root("")
    assert config.load_user_plugins_root("fallback") == "fallback"


def test_a_broken_user_file_is_reported_and_never_overwritten(user_file):
    write(user_file, "not valid toml =")

    with pytest.raises(ValueError):
        config.load_settings()
    with pytest.raises(ValueError):
        config.save_language("de")

    assert user_file.read_text(encoding="utf-8") == "not valid toml ="
