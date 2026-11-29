---
title: Startup Configuration
---

# Startup Configuration

The Startup Configuration dialog opens on first launch. You can also open it at any time from **File → Configuration…**.

<img src="/SC4PIM-X/img/manual/startup-configuration.png" alt="Startup Configuration dialog" className="manual-screenshot" />

## Group ID (GID)

**Your GID** appears at the top of the dialog (for example, `0x5A3E91C4`). SC4PIM-X assigns this Group ID to new exemplars and lots to prevent ID conflicts.

## Select Folders to Load

Load only the folders required for your current task. Loading a large Plugins folder increases startup time and fills the Lot Editor catalog.

1. Keep the Maxis game `Plugins` folder selected so base game assets load.
2. Set **User plugins root** to your Plugins directory, or click **Browse…** to select it.
3. Type text in **Filter folders…** to search subfolders by name. Checked folders stay checked while hidden.
4. Select the checkboxes for the folders you want to load.
5. Click **OK** to save and start loading.

:::note
Clear **Show this file configuration at startup** to skip this dialog on future launches.
:::

## Application Settings

Use the **File** menu in the main window to change these settings:

- **Language**: Select a UI language. Restart SC4PIM-X to apply the change.
- **Appearance**: Select **System**, **Light**, or **Dark**. Restart SC4PIM-X to apply the change.
- **Confirm before exiting**: Turn the exit prompt on or off.
