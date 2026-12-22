import pytest
import wx

from sc4pimx import UITheme, paths

SIZES = [(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)]


@pytest.fixture(scope="module")
def wx_app():
    """A bare wx application object: icon bundles need one, but no display."""
    return wx.GetApp() or wx.PyApp()


class Window:
    """The top-level window a caller hands to apply_app_icon."""

    def __init__(self):
        self.received = []

    def SetIcons(self, bundle):
        self.received.append(bundle)


def icon_sizes(bundle):
    icons = [bundle.GetIconByIndex(index) for index in range(bundle.GetIconCount())]
    return sorted((icon.GetWidth(), icon.GetHeight()) for icon in icons)


def icon_pixels(bundle, size):
    bitmap = wx.Bitmap()
    bitmap.CopyFromIcon(bundle.GetIcon(wx.Size(size, size)))
    return bytes(bitmap.ConvertToImage().GetData())


def test_app_icon_bundle_holds_every_size_of_the_shipped_icon_on_each_call(wx_app):
    shipped = wx.IconBundle(str(paths.asset_path("icons/SC4PIMX.ico")), wx.BITMAP_TYPE_ICO)

    first = UITheme.app_icon_bundle()
    second = UITheme.app_icon_bundle()

    assert icon_sizes(first) == SIZES
    assert icon_sizes(second) == SIZES
    assert icon_pixels(first, 32) == icon_pixels(shipped, 32)


def test_apply_app_icon_gives_the_bundle_to_every_window_it_is_applied_to(wx_app):
    first = Window()
    second = Window()

    assert UITheme.apply_app_icon(first) is None
    UITheme.apply_app_icon(second)
    UITheme.apply_app_icon(second)

    assert [icon_sizes(bundle) for bundle in first.received] == [SIZES]
    assert [icon_sizes(bundle) for bundle in second.received] == [SIZES, SIZES]
