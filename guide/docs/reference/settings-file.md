---
title: Settings File
---

# Settings File

SC4PIM-X reads one settings file, `config.toml`. It replaces the old `settings.ini`, `config.ini`,
and `config.xml`.

1. The program uses your per-user file first: `%APPDATA%\sc4pimx\config.toml` on Windows, or
   `~/.local/share/sc4pimx/config.toml` on other platforms.
2. If that file does not exist, it uses the factory file in `assets/config.toml`.

When SC4PIM-X saves settings, it writes to the per-user file. It keeps comments and hexadecimal
values as they are.

:::warning
The scalar keys at the top of the file are referenced by name in the category formulas in
`new_properties.xml`. Their names are case-sensitive.
:::

## User Overrides

A file in the per-user data directory takes precedence over the bundled copy. This works for
`config.toml`, `new_properties.xml`, language files (`lang/<code>.toml`), and the Lot Editor
background images. The main window title shows the override name when a user `new_properties.xml` is
active.

## Top-Level Keys

| Key | Function | Default |
|---|---|---|
| `bAdvancedUser` | Shows copy, paste, delete, and add actions on every Property Page. | `true` |
| `Language` | UI language code, for example `en`, `de`, `es`, or `fr`. | `en` |
| `Appearance` | `system`, `light`, or `dark`. | `system` |
| `ConfirmExit` | Ask before quitting. | `true` |
| `SCCS*`, `HCCS*` | School and health capacities used by category formulas. | see file |
| `ItemOrderFor*` | Menu item order written for new buildings. | see file |
| `QueryFor*` | Query exemplar IDs used by category formulas. | see file |

## [Folders]

Each entry names one folder and a recurse flag. The Configuration dialog writes this list.

```toml
[[Folders]]
Path = 'C:\Users\you\Documents\SimCity 4\Plugins'
Recurse = true
```

## [Paths]

| Key | Function |
|---|---|
| `UserPluginsRoot` | Your Plugins folder. An empty value uses the platform default. |

## [Logging]

| Key | Function | Default |
|---|---|---|
| `Enabled` | Turn logging on or off. | `true` |
| `Level` | `DEBUG`, `INFO`, `WARNING`, `ERROR`, or `CRITICAL`. | `INFO` |
| `File` | Write a rotating log file. | `true` |
| `Console` | Write to the console. | `true` |
| `Filename` | Log file name in the per-user data folder. | `sc4pimx.log` |
| `MaxBytes` | Size before rotation. | 2000000 |
| `BackupCount` | Number of kept log files. | 3 |

The environment variable `SC4PIM_LOG_LEVEL` overrides the level. Use it when the settings file is
broken.

## [LotEditor]

This table stores the workbench state: pane widths, catalog scope, filter, sort, search text, view
mode, thumbnail size, undo limit, favorites, asset groups, the temporal preview date and time, show
inactive props, layer visibility for each view, marker colours and opacities, the lighting profile,
and the city context settings.

## [MainWindow]

This table stores the window size and position, the splitter positions, the resource list column
widths, the property table column widths, and the tree nodes that were open at exit.

## [Rendering]

These keys change the OpenGL preview quality. Each value is clamped to what your GPU supports.

| Key | Function | Default |
|---|---|---|
| `Samples` | MSAA sample count. 0 or 1 turns it off. | 4 |
| `SRGB` | Render and blend in a linear (sRGB) colour space. | `true` |
| `Mipmaps` | Generate mipmaps for model textures and filter them trilinearly. | `true` |
| `Anisotropy` | Maximum anisotropic filtering. 1.0 turns it off. Needs `Mipmaps`. | 8.0 |

## [Conversion]

| Key | Function | Default |
|---|---|---|
| `ConvertedLotBuildingFilename` | File name stem for an independent conversion. | `{source}_Converted_{lot_iid}` |
| `OverrideLotBuildingFilename` | File name stem for an override package. | `{source}_Override` |
| `OverrideOutputDirectory` | Output folder, relative to `UserPluginsRoot`. | `895-my-overrides` |

Placeholders: `{name}`, `{source}`, `{category}`, `{gid}`, `{building_iid}`, and `{lot_iid}`.

## [DependencyCatalog]

| Key | Function | Default |
|---|---|---|
| `Enabled` | Turn catalog lookups on or off. | `true` |
| `BaseUrl` | Catalog API address. You can point it to a local instance. | the hosted catalog |
| `TimeoutSeconds` | Request timeout. | 15 |
| `IidBatchSize` | Instance IDs per request. | 25 |
| `UseLocalDatabase` | Download the catalog as one SQLite file and query it locally. | `true` |
| `DatabaseUrl` | Address of the published catalog database. | see file |
| `RefreshIntervalDays` | Age at which the local copy is refreshed. 0 turns automatic refresh off. | 14 |
| `DownloadTimeoutSeconds` | Download timeout. | 60 |

## [Startup]

| Key | Function | Default |
|---|---|---|
| `ShowFileConfigurationAtStartup` | Show the Configuration dialog at start. | `true` |
