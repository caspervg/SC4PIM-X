"""The parts of the submenu UI that need no window."""

from types import SimpleNamespace

import pytest

from sc4pimx.SC4SubmenuPatchDlg import (
    MODE_EXEMPLAR,
    PatchTarget,
    SubmenuAssignmentDialog,
    open_submenu_assignment_dialog,
)
from sc4pimx.SC4SubmenuWidgets import parse_menu_id


@pytest.mark.parametrize(
    "raw, expected",
    [
        ("0x1234ABCD", 0x1234ABCD),
        ("0X1234abcd", 0x1234ABCD),
        ("  0x1234ABCD  Parks > Plazas  ", 0x1234ABCD),
        ("0x1234ABCD\tSome Label", 0x1234ABCD),
        ("0x0", 0),
        ("0x1", 1),
        ("0xFFFFFFFF", 0xFFFFFFFF),
    ],
)
def test_parse_menu_id_reads_a_leading_hex_button_id(raw, expected):
    assert parse_menu_id(raw) == expected


@pytest.mark.parametrize(
    "raw",
    ["", "   ", None, "1234ABCD", "1234", "Parks", "Parks 0x1234ABCD", "0x", "0xZZ",
     "0x12G4", "0x100000000", "-0x1"],
)
def test_parse_menu_id_gives_none_for_anything_else(raw):
    assert parse_menu_id(raw) is None


def test_patch_target_tgi_is_the_exemplar_entry_tgi_as_a_tuple():
    exemplar = SimpleNamespace(entry=SimpleNamespace(tgi=[0x6534284A, 0x11111111, 0x22222222]))

    target = PatchTarget("building", exemplar, "Town Hall")

    assert target.tgi == (0x6534284A, 0x11111111, 0x22222222)
    assert (target.kind, target.name) == ("building", "Town Hall")


@pytest.mark.parametrize(
    "create",
    [
        lambda mode: SubmenuAssignmentDialog(None, None, mode=mode),
        lambda mode: open_submenu_assignment_dialog(None, None, mode=mode),
    ],
    ids=["dialog", "open_function"],
)
def test_unknown_assignment_mode_is_rejected_by_name(create):
    assert MODE_EXEMPLAR == "exemplar"

    with pytest.raises(ValueError, match="bogus"):
        create("bogus")
