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
        pattern_grid=SimpleNamespace(grid_size=4, pattern=(0x0F,) * 4),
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
