---
title: Editing Exemplar Properties
---

# Editing Exemplar Properties

Double-click any item in the **Resource List** to open its Property Page.

## Edit Property Values

1. Double-click a row in the property table to edit it.
2. Structured properties open dedicated dialogs:
   - **OccupantGroups (`0xAA1DD396`)**: Searchable checklist of building styles, menus, and groups.

     <img src="/SC4PIM-X/img/manual/occupant-groups.png" alt="The OccupantGroups dialog" className="manual-screenshot manual-screenshot--medium" />

   - **Building Submenus (`0xAA1DD399`)**: Picker for built-in and scanned Submenus DLL menus.

     <img src="/SC4PIM-X/img/manual/building-submenus-picker.png" alt="The Building Submenus picker" className="manual-screenshot manual-screenshot--medium" />
   - **Wealth, Growth Stage, Zone Types, Booleans**: Dropdown lists and checkboxes.
3. Use `Ctrl+C`, `Ctrl+V`, `Delete`, `Insert`, or the right-click menu to copy, paste, delete, or add properties.

## Save Changes

- Click **Save** at the bottom of the Property Page. The button highlights when unsaved changes exist.
- Select **Compress on save** to QFS-compress the modified exemplar. Other entries in the same package remain unchanged.

## Recommended Checks Before Release

1. **Add Item Name and Description (`LTEXT`)**: Right-click the property table to add `User Visible Name Key` (`UVNK`) and `Item Description Key` (`IDK`) entries.
2. **Rebuild `OccupantSize`**: If the `.SC4Model` dimensions changed, right-click and select **Rebuild the OccupantSize from model**.
3. **Verify Dependencies**: Right-click the `.SC4Lot` Property Page and select **List Dependencies**.
