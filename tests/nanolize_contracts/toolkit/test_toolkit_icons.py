import pytest
import wx

from sc4pimx import TablerIcons


def opaque_colours(bitmap):
    image = bitmap.ConvertToImage()
    return {
        (image.GetRed(x, y), image.GetGreen(x, y), image.GetBlue(x, y))
        for x in range(image.GetWidth())
        for y in range(image.GetHeight())
        if image.GetAlpha(x, y) == 255
    }


def alpha_of(bitmap):
    return bytes(bitmap.ConvertToImage().GetAlpha())


class RecordingButton:
    def __init__(self):
        self.bitmaps = []
        self.margins = []

    def SetBitmap(self, bundle, position):
        self.bitmaps.append((bundle, position))

    def SetBitmapMargins(self, x, y):
        self.margins.append((x, y))


class MarginlessButton:
    def __init__(self):
        self.bitmaps = []

    def SetBitmap(self, bundle, position):
        self.bitmaps.append((bundle, position))


def test_icon_bundle_has_the_requested_size():
    default = TablerIcons.icon_bundle("check", colour="#000000")
    large = TablerIcons.icon_bundle("check", 48, "#000000")
    smallest = TablerIcons.icon_bundle("check", 1, "#000000")

    assert default.GetDefaultSize() == wx.Size(18, 18)
    assert large.GetDefaultSize() == wx.Size(48, 48)
    assert smallest.GetDefaultSize() == wx.Size(1, 1)


def test_icon_bitmap_is_drawn_in_the_requested_colour_each_time():
    red = TablerIcons.icon_bitmap("check", 48, "#FF0000")
    blue = TablerIcons.icon_bitmap("check", 48, "#0000FF")
    red_again = TablerIcons.icon_bitmap("check", 48, "#FF0000")

    assert opaque_colours(red) == {(255, 0, 0)}
    assert opaque_colours(blue) == {(0, 0, 255)}
    assert opaque_colours(red_again) == {(255, 0, 0)}
    assert red.GetSize() == wx.Size(48, 48)


def test_icon_bitmap_draws_the_named_icon():
    check = TablerIcons.icon_bitmap("check", 48, "#000000")
    cross = TablerIcons.icon_bitmap("x", 48, "#000000")

    assert alpha_of(check) != alpha_of(cross)


def test_icon_bitmap_default_size_and_numeric_text_size():
    assert TablerIcons.icon_bitmap("check", colour="#000000").GetSize() == wx.Size(18, 18)
    assert TablerIcons.icon_bitmap("check", "16", "#000000").GetSize() == wx.Size(16, 16)


@pytest.mark.parametrize("size", [0, -1, 0.5])
def test_icon_bundle_rejects_a_size_that_is_not_positive(size):
    with pytest.raises(ValueError, match="^Icon size must be positive$"):
        TablerIcons.icon_bundle("check", size, "#000000")


def test_icon_bundle_rejects_a_non_ascii_colour():
    with pytest.raises(ValueError, match="^Icon colour must be an ASCII SVG colour$"):
        TablerIcons.icon_bundle("check", 16, "r\u00f6d")


def test_icon_bundle_of_an_unknown_icon_raises_file_not_found():
    with pytest.raises(FileNotFoundError):
        TablerIcons.icon_bundle("no-such-icon", 16, "#000000")


def test_set_button_icon_sets_a_left_16px_icon_with_margins_and_returns_the_button():
    button = RecordingButton()

    result = TablerIcons.set_button_icon(button, "check", colour="#FF0000")

    assert result is button
    assert len(button.bitmaps) == 1
    bundle, position = button.bitmaps[0]
    assert position == wx.LEFT
    assert bundle.GetDefaultSize() == wx.Size(16, 16)
    assert opaque_colours(bundle.GetBitmap(wx.Size(48, 48))) == {(255, 0, 0)}
    assert button.margins == [(4, 0)]


def test_set_button_icon_passes_size_and_position_and_tolerates_no_margin_support():
    button = MarginlessButton()

    result = TablerIcons.set_button_icon(button, "check", size=24, colour="#000000", position=wx.RIGHT)

    assert result is button
    assert [(bundle.GetDefaultSize(), position) for bundle, position in button.bitmaps] == [
        (wx.Size(24, 24), wx.RIGHT)
    ]


@pytest.mark.parametrize("window_id", [wx.ID_YES, wx.ID_ANY])
def test_dialog_button_rejects_other_ids_than_ok_and_cancel(window_id):
    with pytest.raises(ValueError, match="^Unsupported standard dialog button ID$"):
        TablerIcons.dialog_button(None, window_id)
