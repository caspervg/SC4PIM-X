import os

import wx

from sc4pimx import TablerIcons, UITheme, config, paths
from sc4pimx.treeDnD import DropData, DropTarget


def in_config(tmp_path, call):
    before = os.environ.get("APPDATA")
    os.environ["APPDATA"] = str(tmp_path)
    UITheme.reset_appearance_cache()
    try:
        return call()
    finally:
        UITheme.reset_appearance_cache()
        if before is None:
            del os.environ["APPDATA"]
        else:
            os.environ["APPDATA"] = before


def channels(colour):
    return [colour.Red(), colour.Green(), colour.Blue(), colour.Alpha()]


def themed_colours():
    return {
        "is_dark": UITheme.is_dark(),
        "unsaved": channels(UITheme.unsaved_highlight_colour()),
        "note": channels(UITheme.read_only_note_colour()),
        "rows": [channels(colour) for colour in UITheme.alternating_list_colours()],
        "table": [(name, channels(colour)) for name, colour in UITheme.property_table_colours().items()],
    }


def scenario_all_themed_colours_light_and_dark(tmp_path):
    def call():
        shown = {}
        for mode in ("light", "dark"):
            config.save_appearance(mode)
            UITheme.reset_appearance_cache()
            shown[mode] = themed_colours()
        return shown

    return in_config(tmp_path, call)


def scenario_appearance_setting_inside_a_table(tmp_path):
    def call():
        paths.ensure_user_data_dir()
        paths.user_data_path("config.toml").write_text('[Appearance]\nmode = "dark"\n', encoding="utf-8")
        return UITheme.appearance_mode()

    return in_config(tmp_path, call)


def scenario_appearance_key_in_lower_case(tmp_path):
    def call():
        paths.ensure_user_data_dir()
        paths.user_data_path("config.toml").write_text('appearance = "dark"\n', encoding="utf-8")
        return UITheme.appearance_mode()

    return in_config(tmp_path, call)


def scenario_appearance_value_with_spaces(tmp_path):
    def call():
        paths.ensure_user_data_dir()
        paths.user_data_path("config.toml").write_text('Appearance = " dark "\n', encoding="utf-8")
        return UITheme.appearance_mode()

    return in_config(tmp_path, call)


def scenario_icon_size_and_colour_both_invalid():
    return TablerIcons.icon_bundle("check", 0, "r\u00f6d").IsOk()


def scenario_icon_size_is_not_a_number():
    return TablerIcons.icon_bundle("check", "big", "#000000").IsOk()


def scenario_icon_size_with_fraction():
    size = TablerIcons.icon_bundle("check", 16.9, "#000000").GetDefaultSize()
    return [size.width, size.height]


def scenario_dialog_button_with_unsupported_id():
    return TablerIcons.dialog_button(None, wx.ID_APPLY).GetId()


def scenario_drop_data_tuple_and_nested_values():
    data = DropData()
    data.setObject(("a", [1, {2: 3.5}], b"\x00"))
    return data.getObject()


def scenario_drop_data_unpicklable_object_keeps_previous_value():
    data = DropData()
    data.setObject([1])
    try:
        data.setObject(memoryview(b"x"))
    except TypeError:
        return ["TypeError", data.getObject()]
    return ["no error", data.getObject()]


class Tree:
    def __init__(self, selected):
        self.selected = list(selected)
        self.log = []

    def GetSelections(self):
        return list(self.selected)

    def UnselectAll(self):
        self.log.append("unselect all")
        self.selected = []

    def SelectItem(self, item):
        self.log.append("select " + item)
        self.selected.append(item)

    def HitTest(self, point):
        return None, 0


def scenario_drag_entered_twice_then_left():
    tree = Tree(["a", "b"])
    target = DropTarget(tree, None, None)
    results = [target.OnEnter(0, 0, wx.DragCopy), target.OnEnter(0, 0, wx.DragCopy)]
    target.OnLeave()
    return [results == [wx.DragCopy, wx.DragCopy], tree.selected, tree.log]


def scenario_drag_left_without_entering():
    tree = Tree(["a"])
    DropTarget(tree, None, None).OnLeave()
    return [tree.selected, tree.log]
