"""Capture real wxPython screenshots of SC4PIM-X dialogs for the Docusaurus manual.

Runs against lightweight synthetic fixtures (no SimCity 4 installation or Plugins
folder required) and writes crisp PNGs to ``website/static/img/manual/``.

Usage::

    uv run python scripts/capture_manual_screenshots.py
"""

from __future__ import annotations

import ctypes
import os
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace

# Ensure src/ is importable when invoked directly.
REPO_ROOT = Path(__file__).resolve().parents[1]
SRC_DIR = REPO_ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

OUT_DIR = REPO_ROOT / "website" / "static" / "img" / "manual"


def _pump(app: "wx.App", ms: int = 120) -> None:
    import time

    end = time.perf_counter() + ms / 1000.0
    while time.perf_counter() < end:
        app.Yield(True)
        time.sleep(0.01)


def _capture_window(win: "wx.TopLevelWindow", dest: Path, app: "wx.App") -> None:
    """Capture *win* (including native titlebar & icon on Windows) to *dest*."""
    import wx
    from PIL import Image

    win.SetPosition((80, 80))
    win.Show()
    win.Raise()
    win.Refresh()
    win.Update()
    _pump(app, 300)

    for attempt in range(3):
        rect = win.GetScreenRect()
        w, h = max(1, rect.width), max(1, rect.height)
        bmp = wx.Bitmap(w, h)
        mem_dc = wx.MemoryDC(bmp)
        captured = False
        if sys.platform == "win32":
            hwnd = win.GetHandle()
            hdc = mem_dc.GetHandle()
            flags_order = (0x00000002, 0x00000000) if attempt == 0 else (0x00000000, 0x00000002)
            for flags in flags_order:
                try:
                    if ctypes.windll.user32.PrintWindow(hwnd, hdc, flags):
                        captured = True
                        break
                except Exception:
                    pass
        if not captured:
            screen_dc = wx.ScreenDC()
            mem_dc.Blit(0, 0, w, h, screen_dc, rect.x, rect.y)
        mem_dc.SelectObject(wx.NullBitmap)

        wx_img = bmp.ConvertToImage()
        rgb = bytes(wx_img.GetData())
        pil_img = Image.frombytes("RGB", (wx_img.GetWidth(), wx_img.GetHeight()), rgb)
        if pil_img.convert("L").getextrema()[1] > 16:
            break
        _pump(app, 300)
    # Trim the 7px Windows 10/11 DWM invisible frame border on left/right/bottom.
    if sys.platform == "win32" and pil_img.width > 30 and pil_img.height > 30:
        pil_img = pil_img.crop((7, 0, pil_img.width - 7, pil_img.height - 7))
    dest.parent.mkdir(parents=True, exist_ok=True)
    pil_img.save(dest, "PNG", optimize=True)
    print(f"Captured {dest.relative_to(REPO_ROOT)} ({pil_img.width}x{pil_img.height})")


def _make_fake_exemplar(tgi, props, file_name="Example_Pack.SC4Desc"):
    prop_map = dict(props)

    class FakeExemplar:
        def __init__(self):
            self.entry = SimpleNamespace(tgi=tgi, fileName=file_name)

        def GetProp(self, prop_id):
            return prop_map.get(prop_id)

        def GetAllProps(self):
            return list(prop_map.items())

    return FakeExemplar()


def _build_fake_submenu_vdat(tmp_dir: Path):
    from sc4pimx.SC4MenuScanner import (
        BUILDING_EXEMPLAR_TYPE,
        CATEGORY_BUILDING,
        CATEGORY_FLORA,
        COHORT_TYPE,
        EXEMPLAR_PATCH_GROUP,
        PROP_BUILDING_SUBMENUS,
        PROP_EXEMPLAR_NAME,
        PROP_EXEMPLAR_PATCH_TARGETS,
        PROP_EXEMPLAR_TYPE,
        PROP_ITEM_BUTTON_ID,
        PROP_ITEM_ORDER,
        PROP_ITEM_SUBMENU_PARENT_ID,
        SUBMENU_BUTTON_GROUP,
        SUBMENU_BUTTON_KIND,
    )

    sample_file = str(tmp_dir / "European_Plazas.SC4Desc")
    Path(sample_file).write_bytes(b"DBPF")
    patch_file = str(tmp_dir / "SubmenuPatch_0xA1B2C301.SC4Desc")
    Path(patch_file).write_bytes(b"DBPF")

    custom_menu_id = 0xA1B2C301
    parks_root_id = 0x9F1A0001

    submenu_entries = [
        SimpleNamespace(
            tgi=(BUILDING_EXEMPLAR_TYPE, SUBMENU_BUTTON_GROUP, 0x00001001),
            fileName=sample_file,
            exemplar=_make_fake_exemplar(
                (BUILDING_EXEMPLAR_TYPE, SUBMENU_BUTTON_GROUP, 0x00001001),
                {
                    PROP_EXEMPLAR_TYPE: [SUBMENU_BUTTON_KIND],
                    PROP_EXEMPLAR_NAME: ["Parks & Plazas"],
                    PROP_ITEM_BUTTON_ID: [parks_root_id],
                    PROP_ITEM_SUBMENU_PARENT_ID: [0x142A03F7],
                    PROP_ITEM_ORDER: [10],
                },
                sample_file,
            ),
        ),
        SimpleNamespace(
            tgi=(BUILDING_EXEMPLAR_TYPE, SUBMENU_BUTTON_GROUP, 0x00001002),
            fileName=sample_file,
            exemplar=_make_fake_exemplar(
                (BUILDING_EXEMPLAR_TYPE, SUBMENU_BUTTON_GROUP, 0x00001002),
                {
                    PROP_EXEMPLAR_TYPE: [SUBMENU_BUTTON_KIND],
                    PROP_EXEMPLAR_NAME: ["European Plazas"],
                    PROP_ITEM_BUTTON_ID: [custom_menu_id],
                    PROP_ITEM_SUBMENU_PARENT_ID: [parks_root_id],
                    PROP_ITEM_ORDER: [20],
                },
                sample_file,
            ),
        ),
    ]

    b1 = _make_fake_exemplar(
        (BUILDING_EXEMPLAR_TYPE, 0x11110001, 0x22220001),
        {
            PROP_EXEMPLAR_NAME: ["Grand Market Square 3x3"],
            PROP_BUILDING_SUBMENUS: [custom_menu_id],
        },
        sample_file,
    )
    b2 = _make_fake_exemplar(
        (BUILDING_EXEMPLAR_TYPE, 0x11110001, 0x22220002),
        {
            PROP_EXEMPLAR_NAME: ["Corner Fountain Plaza 1x1"],
            PROP_BUILDING_SUBMENUS: [custom_menu_id],
        },
        sample_file,
    )
    b3 = _make_fake_exemplar(
        (BUILDING_EXEMPLAR_TYPE, 0x11110001, 0x22220003),
        {PROP_EXEMPLAR_NAME: ["Old Town Clocktower 2x2"]},
        sample_file,
    )
    b4 = _make_fake_exemplar(
        (BUILDING_EXEMPLAR_TYPE, 0x11110001, 0x22220004),
        {PROP_EXEMPLAR_NAME: ["Cobblestone Pedestrian Mall 1x2"]},
        sample_file,
    )

    patch_cohort = SimpleNamespace(
        tgi=(COHORT_TYPE, EXEMPLAR_PATCH_GROUP, 0x55550001),
        fileName=patch_file,
        exemplar=_make_fake_exemplar(
            (COHORT_TYPE, EXEMPLAR_PATCH_GROUP, 0x55550001),
            {
                PROP_EXEMPLAR_PATCH_TARGETS: [0x11110001, 0x22220003],
                PROP_BUILDING_SUBMENUS: [custom_menu_id],
            },
            patch_file,
        ),
    )

    b_descs = [
        SimpleNamespace(name="Grand Market Square 3x3", exemplar=b1),
        SimpleNamespace(name="Corner Fountain Plaza 1x1", exemplar=b2),
        SimpleNamespace(name="Old Town Clocktower 2x2", exemplar=b3),
        SimpleNamespace(name="Cobblestone Pedestrian Mall 1x2", exemplar=b4),
    ]

    vdat = SimpleNamespace(
        properties={},
        allEntries=submenu_entries,
        cohorts=[patch_cohort],
        getEntry=lambda *_args: None,
        categories={
            CATEGORY_BUILDING: SimpleNamespace(descriptors=b_descs),
            CATEGORY_FLORA: SimpleNamespace(descriptors=[]),
        },
    )
    return vdat, custom_menu_id


def capture_all() -> None:
    import wx

    from sc4pimx.LotPropertiesDlg import LotPropertiesDialog
    from sc4pimx.SC4IconMakerDlg import TemplateIconDialog
    from sc4pimx.SC4NewSubmenuDlg import NewSubmenuDialog
    from sc4pimx.SC4PIMApp import ConfigureDialog, RecomputePreviewDialog
    from sc4pimx.SC4SubmenuPatchDlg import MODE_EXEMPLAR, SubmenuAssignmentDialog
    from sc4pimx.SC4SubmenuTreeDlg import SubmenuTreeActions, SubmenuTreeDialog

    app = wx.App(False)
    host = wx.Frame(None, title="SC4PIM-X Manual Capture", size=(100, 100))

    with tempfile.TemporaryDirectory(prefix="sc4pimx_manual_") as tmp:
        tmp_path = Path(tmp)
        plugins = tmp_path / "Plugins"
        for sub in (
            "000-Core-DLLs",
            "100-BSC-Essentials",
            "200-Residential-Packs",
            "300-Commercial-Packs",
            "500-Parks-and-Plazas",
            "700-Network-Addon-Mod",
            "900-My-Custom-Lots",
        ):
            (plugins / sub).mkdir(parents=True, exist_ok=True)
        game = tmp_path / "SimCity 4 Deluxe"
        (game / "Plugins").mkdir(parents=True, exist_ok=True)

        # 1. Startup Configuration Dialog
        host.GID = 0x5A3E91C4
        host.maxisFolder = str(game)
        host.rootFolder = str(plugins)
        host.gameFolders = [str(game)]
        cfg_dlg = ConfigureDialog(host)
        # Replace temp paths with clean generic example paths for the public manual.
        sample_folders = [
            r"C:\Program Files (x86)\Maxis\SimCity 4 Deluxe",
            r"C:\Program Files (x86)\Maxis\SimCity 4 Deluxe\Plugins",
            r"C:\Users\Player\Documents\SimCity 4\Plugins",
            r"C:\Users\Player\Documents\SimCity 4\Plugins\000-Core-DLLs",
            r"C:\Users\Player\Documents\SimCity 4\Plugins\100-BSC-Essentials",
            r"C:\Users\Player\Documents\SimCity 4\Plugins\200-Residential-Packs",
            r"C:\Users\Player\Documents\SimCity 4\Plugins\300-Commercial-Packs",
            r"C:\Users\Player\Documents\SimCity 4\Plugins\500-Parks-and-Plazas",
            r"C:\Users\Player\Documents\SimCity 4\Plugins\700-Network-Addon-Mod",
            r"C:\Users\Player\Documents\SimCity 4\Plugins\900-My-Custom-Lots",
        ]
        cfg_dlg.rootFolderCtrl.SetValue(r"C:\Users\Player\Documents\SimCity 4\Plugins")
        cfg_dlg.rootFolderCtrl.SetInsertionPointEnd()
        cfg_dlg.listFolder = sample_folders
        cfg_dlg._checked_paths = {
            cfg_dlg._normalise_path(sample_folders[1]),
            cfg_dlg._normalise_path(sample_folders[2]),
            cfg_dlg._normalise_path(sample_folders[4]),
            cfg_dlg._normalise_path(sample_folders[7]),
        }
        cfg_dlg._apply_folder_filter()
        _capture_window(cfg_dlg, OUT_DIR / "startup-configuration.png", app)
        cfg_dlg.Destroy()

        # 2. Submenu Tree Dialog
        vdat, custom_menu_id = _build_fake_submenu_vdat(tmp_path)
        actions = SubmenuTreeActions(
            new_submenu=lambda _pid: None,
            edit_exemplars=lambda _pid: None,
            create_patch=lambda _pid: None,
            open_descriptor=lambda _d: None,
            open_menu=lambda _tgi: None,
            change_icon=lambda _m: False,
            remove_member=lambda _mid, _m: False,
        )
        tree_dlg = SubmenuTreeDialog(host, vdat, actions=actions)
        tree_dlg.tree.ExpandAll()
        _capture_window(tree_dlg, OUT_DIR / "submenu-tree.png", app)
        tree_dlg.Destroy()

        # 3. Submenu Assignment Dialog (Edit Building Exemplars)
        assign_dlg = SubmenuAssignmentDialog(
            host, vdat, parent_id=custom_menu_id, mode=MODE_EXEMPLAR
        )
        _capture_window(assign_dlg, OUT_DIR / "submenu-assignment.png", app)
        assign_dlg.Destroy()

        # 4. New Submenu Dialog
        new_sub_dlg = NewSubmenuDialog(
            host,
            vdat,
            suggested_button_id=0xA1B2C399,
            iid_provider=lambda: 0xA1B2C399,
            parent_id=custom_menu_id,
        )
        new_sub_dlg.nameCtrl.SetValue("Historic Courtyards")
        new_sub_dlg.descriptionCtrl.SetValue("Modular European courtyards and fountains")
        _capture_window(new_sub_dlg, OUT_DIR / "new-submenu.png", app)
        new_sub_dlg.Destroy()

        # 5. Template Icon Maker Dialog
        icon_dlg = TemplateIconDialog(host, initial_colour=(46, 118, 178))
        _capture_window(icon_dlg, OUT_DIR / "icon-maker.png", app)
        icon_dlg.Destroy()

        # 6. Lot Properties Dialog
        lot_ex = _make_fake_exemplar(
            (0x6534284A, 0xA8FBD372, 0x10000001),
            {
                0x88EDC790: (3, 2),
                0x4A4A88F0: (0x01,),
                0x88EDC792: (15.0,),
                0x88EDC793: (20.0,),
                0x88EDC794: (0.0,),
                0x27812837: (5,),
            },
        )
        lot_vdat = SimpleNamespace(properties={}, allEntries=[], categories={})
        lot_dlg = LotPropertiesDialog(host, lot_ex, lot_vdat)
        _capture_window(lot_dlg, OUT_DIR / "lot-properties.png", app)
        lot_dlg.Destroy()

        # 7. Recompute Properties Preview Dialog
        import sc4pimx.SC4PIMApp as pim_app

        class FakePage(wx.Panel):
            def __init__(self, parent):
                super().__init__(parent)
                self.fillingDegree = 0.65
                self.virtual_dat = vdat
                self.exemplar = lot_ex
                self.parent = SimpleNamespace(parent=SimpleNamespace(GID=0x5A3E91C4))

        orig_builder = pim_app.build_recompute_preview_rows
        pim_app.build_recompute_preview_rows = lambda *_args, **_kwargs: [
            {
                "name": "Capacity Satisfied",
                "status": pim_app.recomputePreviewStatusUpdate,
                "delta": 1,
                "current": "CS$$: 48",
                "recomputed": "CS$$: 64",
                "selected": True,
            },
            {
                "name": "Pollution at center",
                "status": pim_app.recomputePreviewStatusUpdate,
                "delta": -1,
                "current": "Air: 4, Water: 4, Garbage: 6",
                "recomputed": "Air: 2, Water: 2, Garbage: 4",
                "selected": True,
            },
            {
                "name": "Power Consumed",
                "status": pim_app.recomputePreviewStatusAdd,
                "delta": 1,
                "current": "—",
                "recomputed": "12",
                "selected": True,
            },
            {
                "name": "Flammability",
                "status": pim_app.recomputePreviewStatusSame,
                "delta": 0,
                "current": "35",
                "recomputed": "35",
                "selected": False,
            },
        ]
        try:
            fake_page = FakePage(host)
            fake_cat = SimpleNamespace(Name="CS$$ - Commercial Services")
            recomp_dlg = RecomputePreviewDialog(fake_page, fake_cat, 0.65)
            _capture_window(recomp_dlg, OUT_DIR / "recompute-preview.png", app)
            recomp_dlg.Destroy()
        finally:
            pim_app.build_recompute_preview_rows = orig_builder

    host.Destroy()
    app.Destroy()


if __name__ == "__main__":
    capture_all()
