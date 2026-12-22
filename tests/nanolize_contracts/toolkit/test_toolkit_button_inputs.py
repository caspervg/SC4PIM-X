import pytest
import wx

from sc4pimx import TablerIcons


class Button:
    """The button a caller hands to set_button_icon."""

    def __init__(self):
        self.calls = []

    def SetBitmap(self, bundle, position):
        self.calls.append("bitmap")

    def SetBitmapMargins(self, x, y):
        self.calls.append("margins")


def make_icon_button(name, size, colour):
    return TablerIcons.icon_button(None, name, icon_size=size, colour=colour)


def make_icon_toggle_button(name, size, colour):
    return TablerIcons.icon_toggle_button(None, name, icon_size=size, colour=colour)


def make_icon_bitmap(name, size, colour):
    return TablerIcons.icon_bitmap(name, size, colour)


def put_icon_on_button(name, size, colour):
    return TablerIcons.set_button_icon(Button(), name, size, colour)


HELPERS = [make_icon_button, make_icon_toggle_button, make_icon_bitmap, put_icon_on_button]


@pytest.mark.parametrize("helper", HELPERS)
@pytest.mark.parametrize("size", [0, -16])
def test_icon_helpers_reject_a_size_that_is_not_positive(helper, size):
    with pytest.raises(ValueError, match="^Icon size must be positive$"):
        helper("check", size, "#000000")


@pytest.mark.parametrize("helper", HELPERS)
def test_icon_helpers_reject_a_non_ascii_colour(helper):
    with pytest.raises(ValueError, match="^Icon colour must be an ASCII SVG colour$"):
        helper("check", 16, "r\u00f6d")


@pytest.mark.parametrize("helper", HELPERS)
def test_icon_helpers_reject_an_unknown_icon(helper):
    with pytest.raises(FileNotFoundError):
        helper("no-such-icon", 16, "#000000")


def test_set_button_icon_leaves_the_button_untouched_when_the_icon_is_rejected():
    button = Button()

    with pytest.raises(ValueError):
        TablerIcons.set_button_icon(button, "check", 0, "#000000")
    assert button.calls == []

    assert TablerIcons.set_button_icon(button, "check", 16, "#000000") is button
    assert button.calls == ["bitmap", "margins"]


@pytest.mark.parametrize("flags", [0, wx.YES, wx.NO | wx.HELP])
def test_dialog_button_sizer_without_ok_or_cancel_flags_has_no_button(flags):
    sizer = TablerIcons.dialog_button_sizer(None, flags)

    assert isinstance(sizer, wx.StdDialogButtonSizer)
    assert [item.GetWindow() for item in sizer.GetChildren() if item.GetWindow()] == []
    assert sizer.GetAffirmativeButton() is None
    assert sizer.GetCancelButton() is None
