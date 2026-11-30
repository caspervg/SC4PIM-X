---
title: Icon Maker and Templates
---

# Icon Maker and Templates

A menu icon is a 176 × 44 pixel image. It holds four states of one 44 × 44 picture: disabled,
normal, hovered, and pressed. Ploppable lots and Submenus DLL buttons use it.

## Open the Icon Maker

| Where | Action |
|---|---|
| In LE-X | Click **Lot icon** on the toolbar. The Lot Editor renders the current lot view into the four states. |
| On a lot Property Page | Right-click the property table and select **Change Icon**. |
| In the Submenu tools | Use **Template…** or **Choose Image…** in **New Submenu**, or **Change Icon…** in the Submenu Tree. |

The plain **Icon maker** dialog takes one picture file. It resizes the picture to 44 × 44 and tiles
it across the four states.

## Build an Icon from a Template

<img src="/SC4PIM-X/img/manual/icon-maker.png" alt="Icon Template dialog" className="manual-screenshot" />

1. Pick a **Preset**, or set the **Style**, **Colour**, and **Accent** yourself. Use **Surprise me**
   for a random combination. Turn on **Draw border** if you want an outline. Set the **Size**.
2. Search the icon gallery, for example `tree`, `bus`, or `home`. Click **Add Icon** to add the
   selected icon as a layer. A template holds at most four glyphs and eight layers.
3. Click **Add Text** to add a text layer. Set the **Text**, **Font**, **Colour**, **Bold**,
   **Italic**, and the X / Y position.
4. Drag a layer on the canvas to move it, or use the **Selected layer** controls. Use **Centre** or
   **Auto-arrange icons** to lay out several glyphs.
5. Click **OK**. SC4PIM-X generates the four-state icon.

Styles: Folder, Solid, Gradient, Diagonal, Radial, Circle, Ring, Rounded, Plate, Bevel, Stripes, and
Banner. Presets: Parks green, Transit blue, Utility amber, Civic violet, Landmark red, Industry grey,
Classic folder, Night ring, and Teal banner.

## Lot Icon Preview

The **Lot icon** button in LE-X opens a preview of the icon that would be saved.

<img src="/SC4PIM-X/img/manual/lot-icon-preview.png" alt="Lot icon preview with the four states" className="manual-screenshot manual-screenshot--medium" />

- If the exemplar can hold a generated lot icon, click **Update lot icon** to write it.
- If the exemplar cannot hold an icon, the dialog says so and offers no apply action.

A lot icon needs a building exemplar with an icon reference. A `.SC4Lot` that points to a family or
to a non-building descriptor cannot get a generated icon.
