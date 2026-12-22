from types import SimpleNamespace

from sc4pimx.SC4SubmenuPatchDlg import MODE_EXEMPLAR, PatchTarget, SubmenuAssignmentDialog
from sc4pimx.SC4SubmenuWidgets import parse_menu_id


def scenario_underscores_signs_and_newlines_in_ids():
    raws = ["0x_12", "0x1_2", "0x 12", "0x12,", "0x12\n0x34", "\n 0x00000010 \n", "0x+1",
            "x12", "0x000000001", "0x-1", "0x-0"]
    return [(raw, parse_menu_id(raw)) for raw in raws]


def scenario_patch_target_tgi_from_list_and_tuple():
    results = []
    for tgi in ([1, 2, 3], (0x6534284A, 0, 0xFFFFFFFF)):
        exemplar = SimpleNamespace(entry=SimpleNamespace(tgi=tgi))
        results.append(PatchTarget("flora", exemplar, "Oak").tgi)
    return results


def scenario_unknown_assignment_mode_message():
    SubmenuAssignmentDialog(None, None, mode=MODE_EXEMPLAR.upper())
