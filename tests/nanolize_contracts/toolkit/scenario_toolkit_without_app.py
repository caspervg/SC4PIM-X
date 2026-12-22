import os

import wx

from sc4pimx import TablerIcons, UITheme, config


def in_mode(tmp_path, mode, call):
    before = os.environ.get("APPDATA")
    os.environ["APPDATA"] = str(tmp_path)
    try:
        config.save_appearance(mode)
        UITheme.reset_appearance_cache()
        return call()
    finally:
        UITheme.reset_appearance_cache()
        if before is None:
            del os.environ["APPDATA"]
        else:
            os.environ["APPDATA"] = before


def channels(colour):
    return [colour.Red(), colour.Green(), colour.Blue(), colour.Alpha()]


def scenario_icon_bundle_default_colour_before_wx_app():
    return TablerIcons.icon_bundle("check", 16).IsOk()


def scenario_icon_bundle_invalid_size_and_default_colour():
    return TablerIcons.icon_bundle("check", 0).IsOk()


def scenario_icon_colour_before_wx_app():
    return UITheme.icon_colour()


def scenario_is_dark_in_system_mode_before_wx_app(tmp_path):
    return in_mode(tmp_path, "system", UITheme.is_dark)


def scenario_select_in_system_mode_before_wx_app(tmp_path):
    return in_mode(tmp_path, "system", lambda: channels(UITheme.select((1, 2, 3), (4, 5, 6))))


def scenario_select_in_dark_mode_before_wx_app(tmp_path):
    return in_mode(tmp_path, "dark", lambda: channels(UITheme.select((1, 2, 3), (4, 5, 6))))


def scenario_asset_card_colours_selected_before_wx_app(tmp_path):
    return in_mode(tmp_path, "light", lambda: [channels(c) for c in UITheme.asset_card_colours(True)])


def scenario_dialog_button_ok_before_wx_app():
    return TablerIcons.dialog_button(None, wx.ID_OK).GetId()
