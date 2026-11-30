---
title: Dependency Scanner
---

# Dependency Scanner

The Dependency Scanner lists the resources a lot uses and shows whether SC4PIM-X can find them in
the loaded folders.

Open a lot's Property Page, right-click the property table, and select **Dependencies listing**.

<img src="/SC4PIM-X/img/manual/dependencies.png" alt="The Dependencies dialog for a Maxis lot" className="manual-screenshot" />

## What Is Checked

SC4PIM-X checks every reference in the lot and in its building: buildings, building foundations,
props, flora, models, textures, icons, LTEXT entries, queries, sounds, and SC4Paths.

| Status | Meaning |
|---|---|
| Found | The file is present in a loaded folder. The local file name is shown. |
| Missing | No loaded file contains the resource. |
| Ignored | The resource is a built-in game item or is not needed. |
| Built-in game file | The reference points to a Maxis game file. |
| Disabled | Catalog lookups are off in `config.toml`. |
| Offline | No network, and no usable local catalog copy. |
| Pending | The lookup has not run yet. |

## Filter the List

Use **Show:** to select one view: All, Missing, Catalog, Found, Overridden, Unmatched, Ignored,
Models, Textures, Props, or Buildings. **Overridden** shows resources that more than one loaded file
provides. Type text in the filter box to match a name, a file, a package, or an ID.

The dialog groups the results:

- **Files contributing to this lot**.
- **Loaded files providing** a shared resource.
- **Missing dependencies with catalog suggestions**.
- **Installed dependencies identified from catalog**.
- **Packages to list** — the packages you should publish with the lot.

## Identify Packages

1. Click **Identify packages**. SC4PIM-X looks up each dependency in the SC4 Prop & Texture Catalog.
2. A match is reported as **Exact resource match** or **Instance ID match**. No match is reported as
   **No catalog match** or **No catalog link**.
3. Read the summary panel on the right.

Lookups use the local SQLite copy of the catalog when it exists. The hosted API is the fallback. Use
**Update catalog** to download a new copy. The settings are under `[DependencyCatalog]` in
`config.toml`. See [Settings File](../reference/settings-file).

The data comes from the SC4 Prop & Texture Catalog project: [GitHub](https://github.com/noah-severyn/SC4PropTextureCatalog),
[online catalog](https://sc4proptexturecatalog.net), and the [Simtropolis thread](https://community.simtropolis.com/forums/topic/758501-simcity-4-prop-and-texture-catalog/).

Click **Copy to clipboard** (`Ctrl+C`) to copy the formatted dependency list.
