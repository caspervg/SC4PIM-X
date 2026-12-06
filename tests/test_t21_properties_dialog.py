"""T21 Properties dialog: what get_config() writes, without a wx.App."""

from types import SimpleNamespace

from sc4pimx.SC4T21Data import FLIP_ANY, t21_problems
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
        zone_list=SimpleNamespace(IsChecked=lambda idx: idx in zone_set),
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
    assert "zone list is empty" in t21_problems(cfg)
    assert "wealth list is empty" in t21_problems(cfg)


def test_checked_zones_and_wealths_are_written():
    cfg = T21PropertiesDialog.get_config(_fake_dialog(zones=(0, 1), wealths=(2,)))
    assert cfg.zones == (0, 1) and cfg.wealths == (2,)
    assert cfg.tile_ids == (0x5004B00, 0x5004C00)
    assert cfg.slope_kind == "none"
    assert t21_problems(cfg) == []
