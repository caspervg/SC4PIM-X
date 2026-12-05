"""Shared wxPython helpers for the vendored Tabler SVG icon set."""


from functools import lru_cache

import wx

from .paths import asset_path
from .translation import dialogCancel, dialogOK
from .UITheme import icon_colour

COMPACT_ICON_SIZE = 18
COMPACT_BUTTON_SIZE = (34, 30)


def dialog_button(parent, window_id):
    """Create an application-localized standard OK or Cancel button."""
    labels = {wx.ID_OK: dialogOK, wx.ID_CANCEL: dialogCancel}
    try:
        label = labels[window_id]
    except KeyError as exc:
        raise ValueError("Unsupported standard dialog button ID") from exc
    return wx.Button(parent, window_id, label)


def dialog_button_sizer(parent, flags=wx.OK | wx.CANCEL):
    """Create a standard platform-ordered, localized OK/Cancel footer."""
    buttons = wx.StdDialogButtonSizer()
    ok_button = None
    if flags & wx.OK:
        ok_button = dialog_button(parent, wx.ID_OK)
        ok_button.SetDefault()
        buttons.AddButton(ok_button)
    if flags & wx.CANCEL:
        cancel_button = dialog_button(parent, wx.ID_CANCEL)
        if ok_button is None:
            cancel_button.SetDefault()
        buttons.AddButton(cancel_button)
    buttons.Realize()
    return buttons


@lru_cache(maxsize=None)
def _icon_bundle(name, size, colour):
    path = asset_path("vendor", "tabler-icons", "svg", str(name) + ".svg")
    svg = path.read_bytes().replace(b"currentColor", colour.encode("ascii"))
    bundle = wx.BitmapBundle.FromSVG(svg, wx.Size(size, size))
    if not bundle.IsOk():
        raise ValueError("Unable to load Tabler icon: %s" % path)
    return bundle


def icon_bundle(name, size=COMPACT_ICON_SIZE, colour=None):
    """Return a cached, DPI-aware bitmap bundle for a Tabler outline icon."""
    size = int(size)
    if size <= 0:
        raise ValueError("Icon size must be positive")
    if colour is None:
        colour = icon_colour()
    try:
        colour = str(colour)
        colour.encode("ascii")
    except UnicodeEncodeError as exc:
        raise ValueError("Icon colour must be an ASCII SVG colour") from exc
    return _icon_bundle(str(name), size, colour)


def icon_bitmap(name, size=COMPACT_ICON_SIZE, colour=None, window=None):
    """Return a concrete bitmap, scaled for ``window`` when one is supplied."""
    bundle = icon_bundle(name, size, colour)
    if window is not None:
        return bundle.GetBitmapFor(window)
    return bundle.GetBitmap(wx.Size(int(size), int(size)))


def set_button_icon(button, name, size=16, colour=None, position=wx.LEFT):
    """Add an icon to a normal text or toggle button and return the button."""
    button.SetBitmap(icon_bundle(name, size, colour), position)
    try:
        button.SetBitmapMargins(4, 0)
    except AttributeError:
        pass
    return button


def icon_button(parent, name, tooltip="", icon_size=COMPACT_ICON_SIZE,
                button_size=COMPACT_BUTTON_SIZE, window_id=wx.ID_ANY, colour=None):
    """Create a compact icon-only push button."""
    button = wx.BitmapButton(
        parent, window_id, icon_bundle(name, icon_size, colour=colour), size=button_size,
    )
    if tooltip:
        button.SetToolTip(tooltip)
    return button


def icon_toggle_button(parent, name, tooltip="", icon_size=COMPACT_ICON_SIZE,
                       button_size=COMPACT_BUTTON_SIZE, window_id=wx.ID_ANY, colour=None):
    """Create a compact icon-only toggle button."""
    button = wx.BitmapToggleButton(
        parent, window_id, icon_bundle(name, icon_size, colour=colour), size=button_size,
    )
    if tooltip:
        button.SetToolTip(tooltip)
    return button
