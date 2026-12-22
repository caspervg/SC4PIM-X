"""Buttons with the vendored Tabler SVG icons, and the localized OK/Cancel footer."""
from functools import lru_cache

import wx

from .paths import asset_path
from .translation import dialogCancel, dialogOK
from .UITheme import icon_colour

COMPACT_ICON_SIZE = 18
COMPACT_BUTTON_SIZE = (34, 30)


def dialog_button(parent, window_id):
    labels = {wx.ID_OK: dialogOK, wx.ID_CANCEL: dialogCancel}
    if window_id not in labels:
        raise ValueError("Unsupported standard dialog button ID")
    return wx.Button(parent, window_id, labels[window_id])


def dialog_button_sizer(parent, flags=wx.OK | wx.CANCEL):
    """Platform-ordered footer; OK is the default button, else Cancel."""
    buttons = wx.StdDialogButtonSizer()
    default_pending = True
    for flag, window_id in ((wx.OK, wx.ID_OK), (wx.CANCEL, wx.ID_CANCEL)):
        if flags & flag:
            button = dialog_button(parent, window_id)
            if default_pending:
                button.SetDefault()
                default_pending = False
            buttons.AddButton(button)
    buttons.Realize()
    return buttons


def load_svg_bundle(path, size, colour):
    """BitmapBundle of an SVG file with "currentColor" replaced by the ASCII colour."""
    svg = path.read_bytes().replace(b"currentColor", str(colour).encode("ascii"))
    bundle = wx.BitmapBundle.FromSVG(svg, wx.Size(int(size), int(size)))
    if not bundle.IsOk():
        raise ValueError("Unable to load Tabler icon: %s" % path)
    return bundle


@lru_cache(maxsize=None)
def _icon_bundle(name, size, colour):
    return load_svg_bundle(asset_path("vendor", "tabler-icons", "svg", name + ".svg"), size, colour)


def icon_bundle(name, size=COMPACT_ICON_SIZE, colour=None):
    size = int(size)
    if size <= 0:
        raise ValueError("Icon size must be positive")
    colour = str(icon_colour() if colour is None else colour)
    if not colour.isascii():
        raise ValueError("Icon colour must be an ASCII SVG colour")
    return _icon_bundle(str(name), size, colour)


def icon_bitmap(name, size=COMPACT_ICON_SIZE, colour=None, window=None):
    """Concrete bitmap, scaled for `window` when given."""
    bundle = icon_bundle(name, size, colour)
    if window is not None:
        return bundle.GetBitmapFor(window)
    return bundle.GetBitmap(wx.Size(int(size), int(size)))


def set_button_icon(button, name, size=16, colour=None, position=wx.LEFT):
    button.SetBitmap(icon_bundle(name, size, colour), position)
    try:
        button.SetBitmapMargins(4, 0)
    except AttributeError:
        pass
    return button


def _icon_only(kind, parent, name, tooltip, icon_size, button_size, window_id, colour):
    button = kind(parent, window_id, icon_bundle(name, icon_size, colour=colour), size=button_size)
    if tooltip:
        button.SetToolTip(tooltip)
    return button


def icon_button(parent, name, tooltip="", icon_size=COMPACT_ICON_SIZE, button_size=COMPACT_BUTTON_SIZE,
                window_id=wx.ID_ANY, colour=None):
    return _icon_only(wx.BitmapButton, parent, name, tooltip, icon_size, button_size, window_id, colour)


def icon_toggle_button(parent, name, tooltip="", icon_size=COMPACT_ICON_SIZE, button_size=COMPACT_BUTTON_SIZE,
                       window_id=wx.ID_ANY, colour=None):
    return _icon_only(wx.BitmapToggleButton, parent, name, tooltip, icon_size, button_size, window_id, colour)
