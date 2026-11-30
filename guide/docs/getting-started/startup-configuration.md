---
title: Startup Configuration
---

# Startup Configuration

The Configuration dialog selects the folders that SC4PIM-X loads. Only items in a loaded
folder appear in the Category Tree, the Resource List, and the Lot Editor catalog.

Open the dialog at startup, or open it at any time from **File → Configuration…**.

<img src="/SC4PIM-X/img/manual/startup-configuration.png" alt="Startup Configuration dialog" className="manual-screenshot" />

## Group ID (GID)

The dialog shows your GID at the top, for example `0x5A3E91C4`. SC4PIM-X uses this Group ID
for new exemplars. A shared GID prevents an ID conflict with content from another author.

- SC4PIM-X reads the GID from the Windows registry when a SimCity 4 installation sets one.
- If no GID exists, the program creates one and keeps it for the session.

## Select Folders

Load only the folders you need. A large Plugins folder increases startup time and fills the
Lot Editor catalog.

1. Keep the Maxis game `Plugins` folder checked. Base game assets must load.
2. Set **User plugins root** to your Plugins folder, or click **Browse…**.
3. Type text in **Filter folders…** to find subfolders by name. Clear the filter to show all
   folders again. A hidden folder keeps its check state.
4. Check the folders to load.
5. Click **OK**. SC4PIM-X saves the list and starts the load.

Each saved folder keeps its own recurse flag in `config.toml`. See [Settings File](../reference/settings-file).

:::note
Clear **Show this file configuration at startup** to skip this dialog on later runs. The program
then uses the stored folder list. You can still open the dialog from **File → Configuration…**.
:::

## Startup Load

SC4PIM-X shows progress in a startup window. It scans each selected folder, reads the DBPF
entries, builds the resource index, and generates model thumbnails. The preview cache finishes
in the background after the main window opens.

If the folder list is empty, loading pauses. Open **File → Configuration…** to continue.

## Application Settings

Use the **File** menu for these settings:

| Menu item | Effect |
|---|---|
| **Language** | Select a UI language. Restart SC4PIM-X to apply it. |
| **Appearance** | Select **System**, **Light**, or **Dark**. Restart SC4PIM-X to apply it. |
| **Confirm before quitting** | Turn the exit prompt on or off. |
| **Quit** | Close the program. SC4PIM-X warns you when unsaved changes exist. |
| **Help → About SC4PIM-X…** | Shows the version and the program description. |

The main window title shows the version. It also names a user override of `new_properties.xml` when
one is active.

## Where Settings Are Stored

SC4PIM-X stores settings in one `config.toml` file:

1. The per-user file in `%APPDATA%\sc4pimx` (Windows) or `~/.local/share/sc4pimx` (other platforms).
2. The factory file in `assets/config.toml`, used only when no per-user file exists.

The program writes the folder list, window layout, Lot Editor state, and menu settings to the
per-user file. It keeps comments and hex values in that file when it saves.
