from types import SimpleNamespace

import pytest

from sc4pimx.ConvertLotBuildingDlg import MODE_CLONE, MODE_OVERRIDE, suggested_conversion_name
from sc4pimx.SC4LotPreview import PropProxy


def test_mode_values():
    assert MODE_CLONE == "clone"
    assert MODE_OVERRIDE == "override"


@pytest.mark.parametrize("source, mode, expected", [
    ("Town Hall", MODE_CLONE, "Town Hall (Converted)"),
    ("Town Hall", MODE_OVERRIDE, "Town Hall (Override)"),
    ("", MODE_CLONE, " (Converted)"),
    ("", MODE_OVERRIDE, " (Override)"),
    ("100% %s", MODE_CLONE, "100% %s (Converted)"),
    ("Town Hall", "anything else", "Town Hall (Converted)"),
])
def test_suggested_name_marks_the_mode(source, mode, expected):
    assert suggested_conversion_name(source, mode) == expected


def test_prop_proxy_carries_the_tgi_of_the_descriptor():
    desc = SimpleNamespace(exemplar=SimpleNamespace(entry=SimpleNamespace(tgi=(0x6534284A, 2, 3))))
    assert PropProxy(desc).what == (0x6534284A, 2, 3)


def test_prop_proxy_rejects_a_descriptor_without_an_exemplar():
    with pytest.raises(AttributeError):
        PropProxy(SimpleNamespace())
