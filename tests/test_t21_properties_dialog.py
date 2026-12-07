"""T21 Properties dialog: what get_config() writes, without a wx.App."""

from types import SimpleNamespace

from sc4pimx import translation
from sc4pimx.SC4T21Data import FLIP_ANY, PROBLEM_NO_WEALTHS, PROBLEM_NO_ZONES, ZONE_GROUPS, ZONES, t21_problems
from sc4pimx.T21PropertiesDlg import T21PropertiesDialog


def _ctrl(value):
    return SimpleNamespace(GetValue=lambda: value, IsChecked=lambda: value, GetSelection=lambda: value)


def _fake_dialog(zones=(), wealths=()):
    zone_set, wealth_set = set(zones), set(wealths)
    return SimpleNamespace(
        name_ctrl=_ctrl("Lamps"),
        _tile_ids=(0x5004B00, 0x5004C00),
        rot_checks=[_ctrl(True)] * 4,
        flip_radios={FLIP_ANY: _ctrl(True)},
        zone_checks={z: _ctrl(z in zone_set) for z in range(16)},
        wealth_checks={w: _ctrl(w in wealth_set) for w in range(4)},
        slope_cb=_ctrl(False),
        pattern_panel=SimpleNamespace(grid_size=4, pattern=(0x0F,) * 4),
        min_slope_ctrl=_ctrl(0.0),
        max_slope_ctrl=_ctrl(64.0),
        cfg=SimpleNamespace(has_pattern_size_prop=False),
    )


def test_cleared_zones_and_wealths_stay_empty():
    cfg = T21PropertiesDialog.get_config(_fake_dialog())
    assert cfg.zones == () and cfg.wealths == ()
    assert PROBLEM_NO_ZONES in t21_problems(cfg)
    assert PROBLEM_NO_WEALTHS in t21_problems(cfg)


def test_checked_zones_and_wealths_are_written():
    cfg = T21PropertiesDialog.get_config(_fake_dialog(zones=(0, 1), wealths=(2,)))
    assert cfg.zones == (0, 1) and cfg.wealths == (2,)
    assert cfg.tile_ids == (0x5004B00, 0x5004C00)
    assert cfg.slope_kind == "none"
    assert t21_problems(cfg) == []


def test_zone_rows_cover_every_zone_value_once():
    # 0x00 unzoned to 0x0F civic/plopped, as in the SC4 Evermore T21 tutorial.
    flat = [z for group in ZONE_GROUPS for z in group]
    assert sorted(flat) == list(range(16))
    assert len(translation.LEXT21ZoneGroups) == len(ZONE_GROUPS)
    assert len(translation.LEXT21ZoneLabels) == len(translation.LEXT21ZoneCodes) == len(ZONES) == 16
    assert [z.code for z in ZONES] == list(range(16))
    # Zone 0x07 is agriculture and 0x0F is civic (plopped buildings), as in the game rules page.
    assert translation.LEXT21ZoneCodes[7] == "Ag" and translation.LEXT21ZoneCodes[15] == "Civic"
    assert ZONE_GROUPS[3][0] == 7


def test_tile_picker_helper_returns_the_pick_and_destroys_the_dialog(monkeypatch):
    import wx

    from sc4pimx import T21ManagerDlg

    made = []

    class FakePicker:
        def __init__(self, parent, virtual_dat, initial_tile_id=None):
            self.selected_tile_id = initial_tile_id
            self.result = wx.ID_OK if initial_tile_id else wx.ID_CANCEL
            self.destroyed = False
            made.append(self)

        def ShowModal(self):
            return self.result

        def Destroy(self):
            self.destroyed = True

    monkeypatch.setattr(T21ManagerDlg, "NetworkTilePickerDlg", FakePicker)
    assert T21ManagerDlg.pick_network_tile(None, None, 0x4B00) == 0x4B00
    assert T21ManagerDlg.pick_network_tile(None, None) is None
    assert all(p.destroyed for p in made)


def test_copy_dialog_falls_back_to_the_plugins_folder(monkeypatch, tmp_path):
    import os

    import wx

    from sc4pimx import SC4PIMApp, T21ManagerDlg

    monkeypatch.chdir(tmp_path)
    folder = SC4PIMApp._plugins_folder(SimpleNamespace(rootFolder=""))
    assert os.path.basename(folder) == "Plugins" and not folder.startswith(str(tmp_path))
    assert SC4PIMApp._plugins_folder(SimpleNamespace(rootFolder="P")) == "P"

    seen = {}

    class FakeCopy:
        def __init__(self, parent, **kw):
            seen.update(kw)
            self.mode, self.path, self.iid, self.name = kw["modes"][0], "p.dat", 7, kw["name"]

        def ShowModal(self):
            return wx.ID_OK

        def Destroy(self):
            seen["destroyed"] = True

    monkeypatch.setattr(T21ManagerDlg, "CopyT21Dlg", FakeCopy)
    vdat = SimpleNamespace(maxis_folder=None, TGIIndex={(0x6534284A, 0x10, 5): None}, allEntries=[], cohorts=[])
    monkeypatch.setattr(SC4PIMApp, "allocate_unique_t21_iid", lambda v, gid: 6)
    choice = SC4PIMApp._ask_t21_copy(None, vdat, "P", name="T21 0x00004B00", src_path="", gid=0x10, modes=("new",))
    assert choice == ("new", "p.dat", 7, "T21 0x00004B00")
    assert seen["plugins_dir"] == "P" and seen["src_protected"] is False and seen["destroyed"]
    assert seen["iid_in_use"](5) and not seen["iid_in_use"](6)


def test_each_copy_kind_has_its_own_default_file(tmp_path):
    import os

    from sc4pimx.T21ManagerDlg import (
        COPY_COMPLEMENT,
        COPY_NEW,
        COPY_OVERRIDE,
        COPY_REMOVE,
        COPY_VARIANT,
        copy_default_path,
    )

    src = str(tmp_path / "mod" / "Lamps.dat")
    names = {mode: os.path.relpath(copy_default_path(mode, "Lamps", src, False, "P"), tmp_path)
             for mode in (COPY_OVERRIDE, COPY_VARIANT, COPY_REMOVE, COPY_COMPLEMENT)}
    assert names == {
        COPY_OVERRIDE: os.path.join("mod", "zzz_Lamps_Override.dat"),
        COPY_VARIANT: os.path.join("mod", "Lamps_Variant.dat"),
        COPY_REMOVE: os.path.join("mod", "zzz_Remove_Lamps.dat"),
        COPY_COMPLEMENT: os.path.join("mod", "Lamps_OtherCells.dat"),
    }
    # A base-game source: the copy goes in the Plugins folder.
    assert copy_default_path(COPY_NEW, "Lamps", src, True, "P") == os.path.join("P", "Lamps.dat")


_APP = None


def _copy_dialog(modes, **kw):
    import wx

    from sc4pimx.SC4PIMApp import _safe_conversion_file_stem
    from sc4pimx.T21ManagerDlg import CopyT21Dlg

    global _APP
    _APP = wx.App.Get() or wx.App(False)
    args = dict(name="T21 0x00004B00", src_path="", src_protected=False, plugins_dir="P",
                stem_of=_safe_conversion_file_stem, suggested_iid=7, iid_in_use=lambda iid: False,
                is_protected=lambda path: False, modes=modes)
    args.update(kw)
    return CopyT21Dlg(None, **args)


def test_the_default_file_of_a_new_t21_follows_its_name():
    import os

    from sc4pimx.T21ManagerDlg import COPY_NEW

    dlg = _copy_dialog((COPY_NEW,))
    try:
        assert dlg.file_picker.GetPath() == os.path.join("P", "T21 0x00004B00.dat")
        dlg.name_ctrl.SetValue("Lamps")
        assert dlg.file_picker.GetPath() == os.path.join("P", "Lamps.dat")
    finally:
        dlg.Destroy()


def test_a_copy_goes_only_in_a_file_that_the_game_loads():
    from sc4pimx.T21ManagerDlg import COPY_NEW, copy_path_problem

    never = lambda path: False  # noqa: E731
    assert copy_path_problem(COPY_NEW, "P/Lamps", "", never) == translation.LEXT21CopyNotGameFile
    assert copy_path_problem(COPY_NEW, "P/Lamps.txt", "", never) == translation.LEXT21CopyNotGameFile
    assert copy_path_problem(COPY_NEW, "P/Lamps.DAT", "", never) is None
    assert copy_path_problem(COPY_NEW, "P/Lamps.SC4Lot", "", never) is None
