---
title: Troubleshooting
---

# Troubleshooting

## A Save Does Not Work

- **Legacy file error**: SC4PIM-X cannot write the game files `simcity_1.dat` to `simcity_5.dat`,
  `ep1.dat`, `sounds.dat`, `intro.dat`, or `loteditor.dat`. Create your own package and save there.
- **A `.SC4Lot` file changed name**: When one lot is inside the file, SC4PIM-X writes the file with
  the lot name and the Instance ID, then removes the old file. This is normal.
- **The entry stayed uncompressed after save**: A small value cannot shrink with QFS compression. The
  checkbox shows the real result.

## An Item Is Missing or Empty

- **Empty preview**: The model or the ATC is not in a loaded folder. Add that folder in the
  Configuration dialog, or check the dependencies of the item.
- **Red rows in the property table**: A reference does not resolve. Check the LTEXT, icon, family, or
  model reference for that row.
- **Missing markers in the 2D view**: Turn on the Missing markers layer and filter the Dependency
  Scanner to Missing.

## Catalog Lookups Do Not Return Results

- The status shows **Disabled**: set `Enabled = true` under `[DependencyCatalog]`.
- The status shows **Offline**: there is no network and no usable local copy. Use **Update catalog**
  when you have a connection.
- A failed download keeps the online API as the fallback. The first download is about 23 MB.

## Startup Problems

- **Startup paused**: No folder is configured. Open **File → Configuration…** and select the folders.
- **Startup failed**: Read `sc4pimx.log` in the per-user data folder. Set `SC4PIM_LOG_LEVEL=DEBUG` to
  get more detail.

## Language or Appearance Does Not Change

Both settings apply after a restart. SC4PIM-X tells you this when you select a new value.

## A Conversion Stops with an Error

| Message | What to do |
|---|---|
| No Occupant Size | Set Width, Height, and Depth on the building first. The message prints `0x27812820`; the property is Occupant Size `0x27812810`. `0x27812820` is Resource Key Type 0. |
| Inherited transit switches | Flatten or remove the parent cohort before the conversion can remove those rows. |
| Override output directory is absolute or escapes the Plugins root | Use a path relative to `UserPluginsRoot`. |
| No collision-free Instance ID | Try again, or change the name so a new ID is allocated. |
| Unknown placeholder in the filename template | Use only `{name}`, `{source}`, `{category}`, `{gid}`, `{building_iid}`, and `{lot_iid}`. |

## The Lot Cannot Shrink

An object falls outside the new size. Move or delete the objects listed in the message, then change
the size again.

## Transit Switch Rows

- **At least one edge must be checked**: Check one edge before you apply the row.
- **A row shows (expert)**: Its bytes are outside the known values. Turn on **Edit raw hex bytes** to
  change them.
- **Byte count must be a multiple of 4**: Each switch row is four bytes. Remove extra bytes.

## Submenu Actions

- **Cannot modify source**: The source file is not writable, for example a read-only package or a game
  file.
- **This submenu has no icon this app can edit**: Only submenus found in the plugins folder have an
  editable icon file.
- **Remove from Submenu fails**: The source file cannot be written. Copy the item to a writable
  package first.

## Value Editor Errors

| Message | What to do |
|---|---|
| Enter a valid numeric value | Use a number for that field. |
| Value must be between X and Y | The value must fit the data type of the property. |
| Expected N value(s) | The property needs exactly N values. Add or remove entries. |
| Add at least one value / pair | The editor cannot save an empty list. |
| Enter a 32-bit hexadecimal value | Use the `0x` prefix and eight digits. |
