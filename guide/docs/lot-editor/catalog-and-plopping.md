---
title: Asset Catalog, Groups and Click-to-Plop
---

# Asset Catalog, Groups and Click-to-Plop

The Asset Catalog lists the assets you can place on a lot. It shows only the folders you loaded in
the [Configuration dialog](../getting-started/startup-configuration).

<img src="/SC4PIM-X/img/manual/le-catalog-props.png" alt="The Asset Catalog in the Library scope with the Base textures filter" className="manual-screenshot manual-screenshot--narrow" />

## Scopes

| Scope | Shows |
|---|---|
| **Current lot** | Assets already placed on this lot. |
| **Library** | All loaded assets. |
| **Favorites** | The assets you marked, or one named group. |

## Filter and Sort

1. Type text in the filter box to match an asset name or an ID.
2. Select a category: All, Textures, Base textures, Overlay textures, Props, Effects, Flora, or
   Families.
3. Select a sort key: Name, Type, or ID. Use the arrow button to change the order.
4. Select **Grid** for thumbnails, or **Compact** for a list. In Grid view, use the slider to set
   the thumbnail size.

Each card shows the asset type badge, the name, and the ID. A hover card adds the states of a
multi-state prop, the members of a family, the behaviour type, the active time or date range, and
the spawn chance.

## Favorites and Named Groups

<img src="/SC4PIM-X/img/manual/le-catalog-groups.png" alt="The Favorites scope with the group selector bar" className="manual-screenshot manual-screenshot--narrow" />

1. Right-click an asset.
2. Select **Add to favorites** or **Remove from favorites**.
3. Open the **Groups** submenu to add the asset to a group, remove it from a group, or create a
   **New group…**.
4. Switch the scope to **Favorites** and use the group bar: All favorites, a named group,
   **New group…**, or **Delete selected group**.

SC4PIM-X stores favorites and groups in `config.toml`. Deleting a group does not delete the assets.

## Place an Asset

You can place an asset in three ways:

1. **Drag and drop**: Drag an asset from the catalog onto the 2D view.
2. **Double-click or Enter**: Places the selected asset at the centre of the lot.
3. **Click-to-Plop mode**:
   1. Select an asset in the catalog.
   2. Click the Click-to-Plop toggle, or right-click the asset and select **Click to plop in 2D
      view**.
   3. Press `Home` or `End` to rotate before placement, or press `M` to mirror a texture.
   4. Click the 2D view to place copies. For base and overlay textures, drag across tiles to paint.
      The snap grid applies when it is on.
   5. Press `Esc`, or click the toggle again, to exit.

After you place an object, select it and edit it in the Inspector: position, height, facing, and
family variation. Use **Apply** to write the change. See [Lot Properties and Transit](./lot-properties-and-transit).
