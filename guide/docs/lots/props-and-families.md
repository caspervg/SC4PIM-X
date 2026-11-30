---
title: Props, Flora and Families
---

# Props, Flora and Families

A prop or a flora item is a model with a descriptor. It does not have building values. Families let
several members share one place on a lot.

## Create a Prop or Flora Item

1. Select **BAT Models** in the Category Tree.
2. Drag a `.SC4Model` onto **Prop** or **Flora** in the tree.
3. Enter a name. SC4PIM-X creates the descriptor file.
4. Open the new Property Page and set the properties you need.

| Property | Type | Function |
|---|---|---|
| Light (`0x4A9F188B`) | Bool | Enables night lighting when the model has night textures. |
| Orient To Slope (`0x69F14D33`) | Bool | Tilts the prop to match the terrain slope. |
| AppearanceZoomsFlag (`0x0ABFC024`) | Bits | Sets which zoom levels draw the prop. |
| Prop Time of Day (`0x4A149631`) | Two values | Start and end hour, 0 to 23, when state 0 is visible. Both 0 means always visible. |
| Simulator Date Start (`0xCA7515CC`) | Two values | Month (1-12) and day (1-31) that start the date interval. |
| Simulator Date Duration (`0x4A764564`) | Number | Days the prop stays active once triggered. |
| Simulator Date Interval (`0x0A751675`) | Number | How often the prop becomes active, in days. |
| Prop Random Chance (`0x4A751AD5`) | 0 to 100 | Chance the prop appears. Default is 100. |

## Check a Prop Pack

- In the main window, select **Props** in the Category Tree and filter the Resource List by the pack
  file name.
- In LE-X, set the Asset Catalog to **Library → Props** and search by file name. The grid shows a
  thumbnail for each prop. Hover a card to see its states.

## Time and Season Rules

The temporal preview bar shows what each timed prop does at the selected time and date. The hover card
on a prop shows the behaviour as **Static**, **Day/Night**, **Timed**, or **Seasonal**, with the visible
hours, the start date, the active length, the repeat interval, and the spawn chance.

| Behaviour | What the preview shows |
|---|---|
| Static | Always visible |
| Day/Night | Visible in the day part of the night window in the selected lighting profile |
| Timed | Visible inside its start and end hours |
| Seasonal | Visible inside its active dates |

Random chance is not simulated in the preview. Use **Show inactive** to keep inactive props visible while
you arrange the lot.

## Families

A family gives several members one Family ID (`0x27812870`). The game selects one member of the family
when the lot develops.

1. Open a building or prop Property Page.
2. Right-click the property table and select **Add to a family**. Enter a family ID. Use a range that
   is yours, so it does not clash with another author's content.
3. In LE-X, set the Asset Catalog filter to **Families** to place the family on a lot. Hover a family
   card to see all members.

After you place a family:

- Select it and use **Family variations** in the Inspector to preview another member.
- Press `N` to cycle through the members.

The property table shows the family reference in the **Family properties** section. The Dependency
Scanner reports family members as part of the lot.
