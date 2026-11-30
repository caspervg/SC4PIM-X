---
title: Layers, Lighting and City Context
---

# Layers, Lighting and City Context

These controls change what the Lot Editor draws. They do not change the lot file. SC4PIM-X stores
the settings in `config.toml`.

## Temporal Preview and Lighting

Use the bar above the viewport to test a time and a date:

<img src="/SC4PIM-X/img/manual/le-temporal-bar.png" alt="The temporal preview bar" className="manual-screenshot" />

| Control | Function |
|---|---|
| **Lighting** | Select a lighting profile. Maxis gives the base game lighting. SimFox gives the Day 'n' Nite (DarkNite) lighting. |
| **Day** | Select a day, 1 to 31. |
| **Month** | Select a month. |
| **Time slider** | Set the time of day. |
| **Play / Pause / Loop** | Run the cycle. Choose Time, Date, or Time + Date as the loop range. |
| **Show inactive** | Show props that are not active at this time or date. |

The preview reports the state of each timed prop: visible now, hidden outside its active hours,
hidden outside its active dates, or showing its off-season look. Random spawn chance is not
simulated. A prop can be Static, Day/Night, Timed, or Seasonal.

Night begins and ends at the hours recorded in the selected profile. The Main Simulator clock is a
separate value; this preview uses the profile window.

## Layers

Open **Layers** on the toolbar. The menu has one list for the 2D view and one list for the 3D view.
Use **Show all** or **Hide all** in each list.

| Layer | Drawn in |
|---|---|
| Base textures, Overlay textures | 2D and 3D |
| Water constraints, Land constraints, Road edges | 2D and 3D |
| Transit, SC4 paths | 2D and 3D |
| Building, Props, Flora | 2D and 3D |
| Snap grid, Selection, Missing markers, Cardinal labels | 2D and 3D |
| Shadows, City context | 3D only |

The menu also has **Night lighting**, **Lock shadows to view**, and **FPS counter**.

For each tintable layer you can choose a colour, an opacity, or reset it to the default. The values
are stored under `[LotEditor]` in `config.toml`.

## City Context

City context draws a generated neighbourhood around the lot: streets, blocks, parcels, building
masses, parks, and trees. It uses no game assets. The result is stable for the lot's TGI, so the
same lot gives the same neighbourhood.

Click **City context** on the toolbar, or press `Shift+B`. The context is 3D only.

Zoom out until the surrounding blocks are in frame. At close zoom only the lot shows, so the
neighbourhood is not visible.

<img src="/SC4PIM-X/img/manual/lot-editor-context.png" alt="The Lot Editor 3D view with generated city context around the lot" className="manual-screenshot" />

### Settings

Open **City context settings** to choose:

| Setting | Options |
|---|---|
| Style | Auto, Urban, Suburban, Industrial, Civic, Rural, Mixed |
| Density, Building height, Season | Auto, Off, Low, Medium, High |
| Moving traffic, Pedestrians | Off, Low, Medium, High |
| Detail quality | Low, Medium, High |

The status line shows the current style, density, and traffic.

### Visibility

| Mode | Effect |
|---|---|
| Normal | Context draws normally. |
| Cursor x-ray lens | The lot stays clear under the pointer. Choose the style: Smooth transparency, Fine grain, Ordered dither, or Clear cutaway. Set the opacity and the lens radius. |
| Ghost context | All context is faded. |

### Regenerate and Reset

- **Regenerate context**: Creates a new variation for this session only. The lot is not modified.
- **Reset context**: Returns to the stable result for the lot's TGI.
- **Restore automatic settings**: Uses automatic style and season with balanced activity and detail.
