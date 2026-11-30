---
title: Submenu Manager
---

# Submenu Manager

SC4PIM-X manages menus for memo's Submenus DLL. Use the **Submenus** menu in the main window. The
menus only appear in the game when the DLL is loaded.

- [memo33/submenus-dll](https://github.com/memo33/submenus-dll) on GitHub
- [Submenus DLL download](https://community.simtropolis.com/files/file/36142-submenus-dll/) and the
  [discussion thread](https://community.simtropolis.com/forums/topic/763010-submenus-dll/) on Simtropolis
- Batch submenu patches run through the [Resource Loading Hooks DLL](https://github.com/0xC0000054/sc4-resource-loading-hooks),
  which took over exemplar patching in Submenus DLL 2.0.0.

The model has two sources:

1. The curated Building Submenus (`0xAA1DD399`) option list in `new_properties.xml`, grouped into
   the game root toolbars.
2. A scan of the loaded plugins for submenu button exemplars. These carry their own parent and
   order, so they show real nesting.

## Browse the Submenu Tree

Select **Submenus → Browse Submenu Tree…**. This window is modeless. You can keep it open while you
work.

<img src="/SC4PIM-X/img/manual/submenu-tree.png" alt="Submenu Tree dialog" className="manual-screenshot" />

| Control | Function |
|---|---|
| **Filter submenus and items** | Find a submenu or a member by name or hex ID |
| **Show items** | Show member buildings and flora under each submenu |
| **Expand all** / **Collapse all** | Open or close every branch |
| **Rescan** | Read the loaded plugins again |
| Detail line | Shows the menu ID, parent, order, item count, and the source (bundled list or found in plugins) |

The tree also shows **Ungrouped** items and game menus that have no parent. Each member shows
`Assigned in exemplar`, `Assigned by patch`, or `Assigned by both`.

Right-click a submenu or a member:

- **New Submenu Here…**: Create a child submenu under the selected menu.
- **Edit Building Exemplars…**: Add or remove direct-exemplar assignments.
- **Create Patch Cohort…**: Assign items with a separate `.SC4Desc` patch file.
- **Change Icon…**: Replace or add the submenu button icon.
- **Open Exemplar**: Open the item in the Property Editor.
- **Copy Button ID**: Copy the ID to the clipboard.
- **Remove from Submenu**: Remove the member. SC4PIM-X updates the source exemplar or the patch
  cohort. It deletes a patch file when no targets remain. A source file that is not writable cannot
  be changed.

## Create a New Submenu

Select **Submenus → Create New Submenu…**, or use **New Submenu Here…** in the tree.

<img src="/SC4PIM-X/img/manual/new-submenu.png" alt="New Submenu dialog" className="manual-screenshot" />

1. Enter a **Name** and an optional **Description**.
2. Select the **Parent menu**.
3. Keep the suggested **Button ID**, or click **Randomize**. The ID must not already be used as a
   Button ID or as an Occupant Group.
4. Set the **Item order**.
5. Assign an icon with **Template…**, **Choose Image…**, or **From This Lot** when a lot is open.
6. Click **OK**. SC4PIM-X writes the button exemplar, the LTEXT entries, and the icon.

After you create a submenu, SC4PIM-X asks how to assign items: **Edit Building Exemplars…**,
**Create Patch Cohort…**, or **Not Now**.

## Add or Remove Items

Use either method. Both appear in the tree with their status.

### Method 1: Edit Building Exemplars

Select **Submenus → Assign to Submenu → Edit Building Exemplars…**, or use the same action in the
tree. This changes `Building Submenus` (`0xAA1DD399`) in the source files.

<img src="/SC4PIM-X/img/manual/submenu-assignment.png" alt="Assign to Submenu by Editing Exemplars dialog" className="manual-screenshot" />

1. Existing direct assignments load checked. Clear a checkbox to remove a building.
2. Search for buildings and check them to add.
3. Keep **Create a backup of each modified package** on to write `.bak` files before saving.
4. Click **Update Exemplars**. SC4PIM-X confirms the number of packages it will change, then reports
   the result and any failure.

### Method 2: Create Patch Cohort

Select **Submenus → Assign to Submenu → Create Batch Submenu Patch…**, or use **Create Patch
Cohort…** in the tree. This does not change the source exemplars.

1. Search for buildings or flora and select them.
2. Select the parent menu. The dialog shows how many items that menu already holds.
3. Click **Create Patch Cohort**. SC4PIM-X writes a `SubmenuPatch_0xXXXXXXXX.SC4Desc` file with an
   Exemplar Patch Targets cohort (`0x0062E78A`).

Items already assigned by this method are marked **Already in menu**.

## Change a Submenu Icon

Use **Change Icon…** in the tree. Only submenus found in the plugins folder can be changed. The
bundled submenu list has no editable icon file.
