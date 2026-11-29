---
title: Submenu Manager
---

# Submenu Manager

SC4PIM-X manages menus for **memo's Submenus DLL**. Use the **Submenus** menu in the main window to browse, create, and edit submenus.

## Browse the Submenu Tree

Select **Submenus → Browse Submenu Tree…**.

<img src="/SC4PIM-X/img/manual/submenu-tree.png" alt="Submenu Tree dialog" className="manual-screenshot" />

- Select **Show items** to display member buildings and flora under each submenu. Each item shows `Assigned in exemplar` or `Assigned by patch`.
- Type text in the search box to filter submenus and items by name or hex ID.
- Select a submenu or member and use the buttons or right-click menu:
  - **New Submenu Here…**: Create a child submenu under the selected menu.
  - **Edit Building Exemplars…**: Add or remove direct-exemplar building assignments.
  - **Create Patch Cohort…**: Assign buildings or flora with a separate `.SC4Desc` patch file.
  - **Change Icon…**: Replace or add the submenu button icon.
  - **Open Exemplar**: Open the selected building, flora, or submenu button in the Property Editor.
  - **Remove from Submenu**: Remove the selected member from the submenu (updates the source exemplar or patch cohort).

## Create a New Submenu

Select **Submenus → Create New Submenu…** or click **New Submenu Here…** in the Submenu Tree.

<img src="/SC4PIM-X/img/manual/new-submenu.png" alt="New Submenu dialog" className="manual-screenshot" />

1. Enter **Name** and optional **Description**.
2. Select the **Parent menu**.
3. Keep the generated **Button ID**, or click **Randomize** to generate a new ID.
4. Set **Item order**.
5. Click **Template…** or **Choose Image…** to assign a 4-state icon.
6. Click **OK** to save the submenu file.

## Add or Remove Items

### Method 1: Edit Building Exemplars

Click **Edit Building Exemplars…** to modify `Building Submenus` (`0xAA1DD399`) directly in source files.

<img src="/SC4PIM-X/img/manual/submenu-assignment.png" alt="Assign to Submenu by Editing Exemplars dialog" className="manual-screenshot" />

1. Existing direct-exemplar buildings in the selected submenu load checked.
2. Clear checkboxes to remove existing buildings from the submenu.
3. Search and select checkboxes to add new buildings.
4. Keep **Create a backup of each modified package** selected to write `.bak` backups before saving.
5. Click **Update Exemplars**.

### Method 2: Create Patch Cohort

Click **Create Patch Cohort…** to assign buildings or flora without modifying their original files.

1. Search for buildings or flora and select their checkboxes.
2. Select the **Parent menu** and click **Create Patch Cohort**.
3. SC4PIM-X writes a `SubmenuPatch_0xXXXXXXXX.SC4Desc` file containing an `Exemplar Patch Targets` cohort (`0x0062E78A`).
4. To remove a patched item later, select it in the **Submenu Tree** and click **Remove from Submenu**. If no targets remain in a patch file, SC4PIM-X deletes that patch file.
