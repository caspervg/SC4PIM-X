---
title: Convert a Lot and Building
---

# Convert a Lot and Building

This wizard converts a paired `.SC4Lot` and building exemplar to another category. It keeps the
lot layout and the model appearance. It changes only the target-dependent lot fields and the
generated building properties.

Open the wizard from a Property Page:

1. Open the lot's Property Page, or the building's Property Page.
2. Right-click the property table and select **Convert lot and building as…**.

<img src="/SC4PIM-X/img/manual/convert-lot-building-wizard.png" alt="Convert lot and building wizard" className="manual-screenshot manual-screenshot--medium" />

SC4PIM-X shows a chooser first when the building belongs to more than one lot, or when the lot
references a family. Select the lot/building pair, or the family member that supplies the model.

## Step 1: Choose the Target Category

The wizard lists the growable and ploppable Building categories from the loaded category
definitions. Filter the list with **Filter categories…**. Each row shows the type, the category
path, and the category ID.

The target category defines the function of the new building. SC4PIM-X applies that category's
generation rules.

## Step 2: Choose the Output Mode

Enter a name for the new exemplar. The wizard suggests a name with `(Converted)` or `(Override)`.

| Mode | Result |
|---|---|
| **New independent copy** | Writes a separate `.SC4Lot` package with a new Instance ID. Your GID is used for the building and author-scoped text resources. Lot and icon resources keep their standard game groups. |
| **Override package** | Writes a separate `.dat` package that reuses the source lot and building IDs. It goes to the configured override folder (`895-my-overrides` by default). When it loads later than the source, the game uses it. The source file is never edited. |

:::warning
An override package repeats the source TGIs. Its load order decides which file wins. Keep the
source dependency installed, or include every resource the new package needs.
:::

## Step 3: Review and Create

The review page shows the source lot, the source building, the target category, the output mode,
the name, and the transit-switch policy.

| Policy | When it applies |
|---|---|
| Transit switches are preserved | The target is ploppable. |
| Transit switches are removed | The target is growable. A growable transit-enabled lot cannot redevelop or upgrade correctly. |

Click **Create package**. SC4PIM-X reports the file it created.

## File Names

SC4PIM-X builds the file name from a template in `config.toml`:

- `ConvertedLotBuildingFilename` for an independent copy (default `{source}_Converted_{lot_iid}`).
- `OverrideLotBuildingFilename` for an override (default `{source}_Override`).

Available placeholders: `{name}`, `{source}`, `{category}`, `{gid}`, `{building_iid}`, and
`{lot_iid}`. Use stems only; the program adds the package extension. See
[Settings File](../reference/settings-file).

## Checks Before the Wizard Continues

The wizard stops when:

- No target category is selected, or the category is not a supported Building category.
- The name is empty.
- The source building has no Occupant Size (`0x27812810`).
- The source lot has no valid Lot Size property.
- A growable conversion cannot safely remove transit-switch rows inherited from a parent cohort.
  Flatten or remove that parent relationship first.
- The override output path is absolute, or it escapes the Plugins root.
- No collision-free Instance ID is available.
