"""Colours and icons for surfaces that wxWidgets does not theme itself (SVG art, owner-drawn controls)."""
from __future__ import annotations

import wx

from . import config, paths

APPEARANCE_MODES = ("system", "light", "dark")
_appearance_mode_cache: str | None = None
_app_icon_bundle_cache: wx.IconBundle | None = None


def appearance_mode() -> str:
    """Configured override, cached because every owner-drawn paint asks."""
    global _appearance_mode_cache
    if _appearance_mode_cache is None:
        mode = str(config.load_settings().get("Appearance", "system")).lower()
        _appearance_mode_cache = mode if mode in APPEARANCE_MODES else "system"
    return _appearance_mode_cache


def reset_appearance_cache() -> None:
    global _appearance_mode_cache
    _appearance_mode_cache = None


def is_dark() -> bool:
    mode = appearance_mode()
    if mode == "system":
        return bool(wx.SystemSettings.GetAppearance().IsDark())
    return mode == "dark"


def select(light: tuple[int, int, int], dark: tuple[int, int, int]) -> wx.Colour:
    return wx.Colour(*(dark if is_dark() else light))


def as_html(colour: wx.Colour) -> str:
    return "#%02X%02X%02X" % (colour.Red(), colour.Green(), colour.Blue())


def icon_colour() -> str:
    return as_html(wx.SystemSettings.GetColour(wx.SYS_COLOUR_BTNTEXT))


def app_icon_bundle() -> wx.IconBundle | None:
    global _app_icon_bundle_cache
    if _app_icon_bundle_cache is None:
        for name, kind in (("icons/SC4PIMX.ico", wx.BITMAP_TYPE_ICO), ("icons/SC4PIMX.png", wx.BITMAP_TYPE_PNG)):
            path = paths.asset_path(name)
            if path.is_file():
                bundle = wx.IconBundle(str(path), kind)
                if not bundle.IsEmpty():
                    _app_icon_bundle_cache = bundle
                    break
    return _app_icon_bundle_cache


def apply_app_icon(window: wx.TopLevelWindow) -> None:
    bundle = app_icon_bundle()
    if bundle is not None:
        window.SetIcons(bundle)


def asset_card_colours(selected: bool) -> tuple[wx.Colour, wx.Colour, wx.Colour]:
    """(background, border, text)."""
    system = wx.SystemSettings.GetColour
    if selected:
        return (system(wx.SYS_COLOUR_HIGHLIGHT), system(wx.SYS_COLOUR_HOTLIGHT),
                system(wx.SYS_COLOUR_HIGHLIGHTTEXT))
    return system(wx.SYS_COLOUR_WINDOW), select((209, 214, 219), (75, 80, 86)), system(wx.SYS_COLOUR_WINDOWTEXT)


def unsaved_highlight_colour() -> wx.Colour:
    return select((255, 213, 128), (109, 76, 24))


def read_only_note_colour() -> wx.Colour:
    return select((255, 243, 205), (84, 70, 24))


class UnsavedChangesButton(wx.Button):
    """Highlighted while enabled, i.e. while there is work to save."""

    def Enable(self, enable=True):
        changed = super().Enable(enable)
        self.SetBackgroundColour(unsaved_highlight_colour() if enable else wx.NullColour)
        self.Refresh()
        return changed


def alternating_list_colours() -> tuple[wx.Colour, wx.Colour]:
    return select((255, 228, 181), (57, 49, 36)), select((173, 216, 230), (32, 48, 54))


def property_table_colours() -> dict[str, wx.Colour]:
    return {name: select(light, dark) for name, light, dark in (
        ("metadata", (205, 190, 112), (70, 63, 31)),
        ("invalid", (200, 99, 71), (105, 46, 38)),
        ("family_header", (160, 190, 220), (40, 64, 86)),
        ("family_value", (213, 239, 255), (32, 53, 68)),
        ("inherited_header", (190, 190, 190), (67, 70, 74)),
        ("inherited_value", (255, 239, 213), (68, 56, 42)),
        ("ltext_header", (113, 255, 139), (31, 91, 49)),
        ("ltext_value", (213, 255, 239), (32, 72, 55)),
    )}
