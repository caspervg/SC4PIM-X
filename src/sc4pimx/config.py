from __future__ import annotations

import tomllib
from pathlib import Path

from .paths import data_file_path, ensure_user_data_dir, user_data_path

CONFIG_FILENAME = "config.toml"

_COLOURS = {
    "WaterConstraint": ("#0D4DF2", 100),
    "LandConstraint": ("#F28C0D", 100),
    "RoadEdge": ("#FFFFFF", 100),
    "BuildingMarker": ("#0000FF", 90),
    "PropMarker": ("#FFFF00", 65),
    "FloraMarker": ("#00FF00", 65),
    "SnapGrid": ("#800033", 100),
    "Selection": ("#FF0000", 100),
    "MissingMarker": ("#FF0000", 100),
    "CardinalLabel": ("#FFD933", 100),
}

DEFAULT_LOT_EDITOR = {
    "BrowserWidth": 330, "InspectorWidth": 280, "Swap2D3D": False, "CatalogOnRight": False,
    "AssetScope": "lot", "AssetFilter": "all", "AssetSort": "name", "AssetSortAscending": True,
    "AssetSearch": "", "AssetCompact": False, "VisibleLayers2D": {}, "VisibleLayers3D": {},
    "UndoLimit": 40, "Favorites": [], "AssetGroups": {}, "ThumbSize": 72,
    "PreviewMonth": 1, "PreviewDay": 1, "PreviewMinutes": 720, "ShowInactiveProps": False,
    **{name + suffix: value
       for name, pair in _COLOURS.items()
       for suffix, value in zip(("Color", "Opacity"), pair)},
    "LightingProfile": "maxis",
    "CityContextStyle": "auto", "CityContextDensity": "auto", "CityContextHeight": "auto",
    "CityContextTraffic": "medium", "CityContextPedestrians": "medium", "CityContextDetail": "high",
    "CityContextSeason": "auto", "CityContextVerticalScale": 1.33,
    "CityContextVisibilityMode": "lens", "CityContextFadeStyle": "smooth",
    "CityContextFadeOpacity": 20, "CityContextLensRadius": 140,
}

DEFAULT_MAIN_WINDOW = {
    "Width": 900, "Height": 800, "X": -1, "Y": -1, "Maximized": False,
    "TreeSash": 300, "ListSash": 400, "ColName": 240, "ColTGI": 195, "ColFile": 260,
    "PropColName": 210, "PropColNameValue": 110, "PropColType": 80, "PropColRep": 45,
    "TreeExpanded": [],
}

DEFAULT_DEPENDENCY_CATALOG = {
    "Enabled": False,
    "BaseUrl": "",
    "TimeoutSeconds": 15,
    "IidBatchSize": 25,
    "UseLocalDatabase": True,
    "DatabaseUrl": (
        "https://raw.githubusercontent.com/noah-severyn/SC4PropTextureCatalog"
        "/main/SC4PropTextureCatalogAPI/data/Catalog.db"
    ),
    "RefreshIntervalDays": 14,
    "DownloadTimeoutSeconds": 60,
}

DEFAULT_RENDERING = {"Samples": 4, "SRGB": True, "Mipmaps": True, "Anisotropy": 8.0}

DEFAULT_STARTUP = {"ShowFileConfigurationAtStartup": True}

DEFAULT_CONVERSION = {
    "ConvertedLotBuildingFilename": "{source}_Converted_{lot_iid}",
    "OverrideLotBuildingFilename": "{source}_Override",
    "OverrideOutputDirectory": "895-my-overrides",
}


def config_path() -> Path:
    return data_file_path(CONFIG_FILENAME)


def user_config_path() -> Path:
    return user_data_path(CONFIG_FILENAME)


def _read(path: Path) -> dict:
    if not path.exists():
        return {}
    with open(path, "rb") as stream:
        return tomllib.load(stream)


def local_config_has_values() -> bool:
    try:
        return bool(_read(user_config_path()))
    except (OSError, tomllib.TOMLDecodeError):
        return False


def load() -> dict:
    return _read(config_path())


def load_settings() -> dict:
    return {key: value for key, value in load().items() if not isinstance(value, (dict, list))}


def load_folders() -> list[tuple[str, int]]:
    """(path, recurse 0/1) pairs of the plugin-scan folders."""
    pairs = ((str(e.get("Path", "")).strip(), int(bool(e.get("Recurse", False)))) for e in load().get("Folders", []))
    return [pair for pair in pairs if pair[0]]


def load_user_plugins_root(default: str = "") -> str:
    paths = load().get("Paths", {})
    if not isinstance(paths, dict):
        return default
    return str(paths.get("UserPluginsRoot", "")).strip() or default


def _section(name: str, defaults: dict) -> dict:
    value = load().get(name, {})
    return {**defaults, **value} if isinstance(value, dict) else defaults.copy()


def load_lot_editor() -> dict:
    return _section("LotEditor", DEFAULT_LOT_EDITOR)


def load_main_window() -> dict:
    return _section("MainWindow", DEFAULT_MAIN_WINDOW)


def load_dependency_catalog() -> dict:
    return _section("DependencyCatalog", DEFAULT_DEPENDENCY_CATALOG)


def load_rendering() -> dict:
    return _section("Rendering", DEFAULT_RENDERING)


def load_startup() -> dict:
    return _section("Startup", DEFAULT_STARTUP)


def load_conversion() -> dict:
    value = load().get("Conversion", {})
    settings = DEFAULT_CONVERSION.copy()
    if isinstance(value, dict):
        for key in settings:
            configured = value.get(key)
            if isinstance(configured, str) and configured.strip():
                settings[key] = configured.strip()
    return settings


def confirm_exit_enabled() -> bool:
    return bool(load_settings().get("ConfirmExit", True))


def should_show_file_configuration() -> bool:
    if not local_config_has_values():
        return True
    try:
        return bool(load_startup()["ShowFileConfigurationAtStartup"])
    except Exception:
        return True


def _save(key: str, make) -> Path:
    """Set one top-level item in the user's config.toml, keeping comments and number formats.

    make(tomlkit, current_value_or_None) returns the new item.
    """
    import tomlkit  # only needed when saving

    source = config_path()
    doc = tomlkit.parse(source.read_text(encoding="utf-8") if source.exists() else "")
    doc[key] = make(tomlkit, doc.get(key))
    target = ensure_user_data_dir() / CONFIG_FILENAME
    target.write_text(tomlkit.dumps(doc), encoding="utf-8")
    return target


def _update_table(name: str, values) -> Path:
    def make(tomlkit, table):
        if table is None or not hasattr(table, "update"):
            table = tomlkit.table()
        for key, value in values(tomlkit).items():
            table[key] = value
        return table

    return _save(name, make)


def _string(tomlkit, text: str):
    # A literal string keeps Windows backslashes unescaped.
    return tomlkit.string(text, literal="'" not in text and "\n" not in text)


def save_main_window(settings: dict) -> Path:
    return _update_table("MainWindow", lambda _: settings)


def save_lot_editor(settings: dict) -> Path:
    return _update_table("LotEditor", lambda _: settings)


def save_startup(settings: dict) -> Path:
    return _update_table("Startup", lambda _: settings)


def save_user_plugins_root(path: str) -> Path:
    return _update_table("Paths", lambda tk: {"UserPluginsRoot": _string(tk, str(path).strip())})


def save_language(code: str) -> Path:
    return _save("Language", lambda *_: str(code))


def save_appearance(mode: str) -> Path:
    return _save("Appearance", lambda *_: str(mode))


def save_confirm_exit(enabled: bool) -> Path:
    return _save("ConfirmExit", lambda *_: bool(enabled))


def save_folders(folders) -> Path:
    """folders: (path, recurse) pairs; blank paths are dropped."""

    def make(tomlkit, _):
        result = tomlkit.aot()
        for path, recurse in folders:
            path = str(path)
            if path.strip():
                table = tomlkit.table()
                table["Path"] = _string(tomlkit, path)
                table["Recurse"] = bool(recurse)
                result.append(table)
        return result

    return _save("Folders", make)
