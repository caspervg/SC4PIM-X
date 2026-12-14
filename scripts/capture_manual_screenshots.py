"""Capture real wxPython + OpenGL screenshots of SC4PIM-X for the Docusaurus manual.

Loads ONLY the Maxis default SimCity 4 game folder (never personal Plugins) in
an isolated temporary APPDATA directory so user config is never modified.
Writes crisp PNGs to ``guide/static/img/manual/``.

Usage::

    uv run python scripts/capture_manual_screenshots.py [--maxis-dir PATH]
"""

from __future__ import annotations

import argparse
import ctypes
import os
import struct
import sys
import tempfile
import time
from pathlib import Path
from types import SimpleNamespace

REPO_ROOT = Path(__file__).resolve().parents[1]
SRC_DIR = REPO_ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

OUT_DIR = REPO_ROOT / "guide" / "static" / "img" / "manual"

DEFAULT_MAXIS_CANDIDATES = (
    r"C:\Program Files (x86)\GOG Galaxy\Games\SimCity 4 Deluxe Edition",
    r"C:\Program Files (x86)\Steam\steamapps\common\SimCity 4 Deluxe",
    r"C:\Program Files (x86)\Maxis\SimCity 4 Deluxe",
    r"C:\Program Files\Maxis\SimCity 4 Deluxe",
)


def _find_maxis_dir(explicit: str | None) -> Path | None:
    if explicit and Path(explicit).is_dir():
        return Path(explicit)
    for cand in DEFAULT_MAXIS_CANDIDATES:
        if Path(cand).is_dir():
            return Path(cand)
    return None


def _pump(app: "wx.App", ms: int = 180) -> None:
    end = time.perf_counter() + ms / 1000.0
    while time.perf_counter() < end:
        app.Yield(True)
        time.sleep(0.01)


def _iter_gl_canvases(win: "wx.Window"):
    """Yield visible wx.glcanvas.GLCanvas descendants of *win*."""
    import wx.glcanvas

    if not win.IsShownOnScreen():
        return
    if isinstance(win, wx.glcanvas.GLCanvas):
        yield win
        return
    for child in win.GetChildren():
        yield from _iter_gl_canvases(child)


def _composite_gl_canvases(win: "wx.TopLevelWindow", pil_img: "Image.Image") -> None:
    """Composite any visible OpenGL canvas framebuffers onto *pil_img* via glReadPixels."""
    from OpenGL.GL import GL_RGB, GL_UNSIGNED_BYTE, glReadPixels
    from PIL import Image, ImageOps

    win_rect = win.GetScreenRect()
    for canvas in _iter_gl_canvases(win):
        ctx = getattr(canvas, "context", None) or getattr(canvas, "_context", None)
        if ctx is None:
            continue
        crect = canvas.GetScreenRect()
        cw, ch = crect.width, crect.height
        if cw <= 1 or ch <= 1:
            continue
        try:
            canvas.SetCurrent(ctx)
            # Trigger a fresh draw if the canvas has an on_draw/OnDraw method
            for draw_fn in ("on_draw", "OnDraw"):
                fn = getattr(canvas, draw_fn, None)
                if callable(fn):
                    fn()
                    break
            raw = glReadPixels(0, 0, cw, ch, GL_RGB, GL_UNSIGNED_BYTE)
            gl_img = ImageOps.flip(Image.frombytes("RGB", (cw, ch), raw))
            ox = crect.x - win_rect.x
            oy = crect.y - win_rect.y
            pil_img.paste(gl_img, (ox, oy))
        except Exception:
            pass


def _physical_screen_box(win) -> tuple:
    """Box of *win* in the physical pixels of the virtual screen, as ImageGrab.grab(all_screens=True) wants it.

    Window rects are logical pixels. Each monitor can have its own scale, so the box uses the monitor of *win*.
    """
    from ctypes import wintypes

    class MONITORINFOEXW(ctypes.Structure):
        _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", wintypes.RECT), ("rcWork", wintypes.RECT),
                    ("dwFlags", wintypes.DWORD), ("szDevice", wintypes.WCHAR * 32)]

    rect = win.GetScreenRect()
    user32 = ctypes.windll.user32
    info = MONITORINFOEXW(cbSize=ctypes.sizeof(MONITORINFOEXW))
    user32.GetMonitorInfoW(user32.MonitorFromWindow(win.GetHandle(), 2), ctypes.byref(info))  # nearest monitor
    # DEVMODEW: dmSize at 68, dmPosition at 76, dmPelsWidth at 172, 220 bytes in all.
    mode = ctypes.create_string_buffer(220)
    struct.pack_into("<H", mode, 68, 220)
    if not user32.EnumDisplaySettingsW(info.szDevice, -1, mode):  # ENUM_CURRENT_SETTINGS
        return rect.x, rect.y, rect.x + rect.width, rect.y + rect.height
    left, top = struct.unpack_from("<ii", mode, 76)
    k = struct.unpack_from("<I", mode, 172)[0] / max(1, info.rcMonitor.right - info.rcMonitor.left)
    x, y = rect.x - info.rcMonitor.left, rect.y - info.rcMonitor.top
    return tuple(round(v) for v in (left + x * k, top + y * k, left + (x + rect.width) * k, top + (y + rect.height) * k))


def _is_black(img) -> bool:
    return img.convert("L").getextrema()[1] <= 16


def _grab_window_pil(win: "wx.TopLevelWindow", app: "wx.App") -> "Image.Image":
    """Capture *win* cleanly via PrintWindow + OpenGL glReadPixels compositing."""
    import wx
    from PIL import Image

    win.Show()
    win.Raise()
    win.Refresh()
    win.Update()
    _pump(app, 350)

    pil_img = None
    for attempt in range(3):
        rect = win.GetScreenRect()
        w, h = max(1, rect.width), max(1, rect.height)
        bmp = wx.Bitmap(w, h)
        mem_dc = wx.MemoryDC(bmp)
        if sys.platform == "win32":
            hwnd = win.GetHandle()
            hdc = mem_dc.GetHandle()
            flags_order = (0x00000002, 0x00000000) if attempt == 0 else (0x00000000, 0x00000002)
            for flags in flags_order:
                try:
                    if ctypes.windll.user32.PrintWindow(hwnd, hdc, flags):
                        break
                except Exception:
                    pass
            # When PrintWindow fails, the screen grab below takes over. A wx.ScreenDC blit gives an enlarged copy
            # on a scaled Windows display.
        else:
            mem_dc.Blit(0, 0, w, h, wx.ScreenDC(), rect.x, rect.y)
        mem_dc.SelectObject(wx.NullBitmap)
        wx_img = bmp.ConvertToImage()
        pil_img = Image.frombytes("RGB", (wx_img.GetWidth(), wx_img.GetHeight()), bytes(wx_img.GetData()))

        if pil_img is not None and not _is_black(pil_img):
            break
        _pump(app, 300)

    if sys.platform == "win32" and pil_img is not None and _is_black(pil_img):
        # PrintWindow gave a black frame (some sized dialogs): fall back to a screen grab.
        from PIL import ImageGrab, ImageStat

        # Raise() cannot pull a window in front of another program's window. Without this, the grab copies that window.
        flags = 0x0001 | 0x0002 | 0x0010 | 0x0040  # SWP_NOSIZE | SWP_NOMOVE | SWP_NOACTIVATE | SWP_SHOWWINDOW
        ctypes.windll.user32.SetWindowPos(win.GetHandle(), -1, 0, 0, 0, 0, flags)  # HWND_TOPMOST
        try:
            for _ in range(6):
                win.Raise()
                _pump(app, 400)
                rect = win.GetScreenRect()
                try:
                    grabbed = ImageGrab.grab(bbox=_physical_screen_box(win), all_screens=True)
                    grabbed = grabbed.resize((rect.width, rect.height), Image.LANCZOS)
                except OSError:
                    continue
                # The app runs light, so a dark title bar means the grab copied another window.
                title = grabbed.convert("L").crop((0, 0, grabbed.width, min(24, grabbed.height)))
                if not _is_black(grabbed) and ImageStat.Stat(title).mean[0] > 120:
                    pil_img = grabbed
                    break
        finally:
            ctypes.windll.user32.SetWindowPos(win.GetHandle(), -2, 0, 0, 0, 0, flags)  # HWND_NOTOPMOST

    _composite_gl_canvases(win, pil_img)
    return pil_img


def _capture_widget(widget: "wx.Window", dest: Path, app: "wx.App") -> None:
    """Capture a specific child panel/toolbar *widget* by cropping its top-level window."""
    import wx

    top = wx.GetTopLevelParent(widget)
    if top is None:
        return
    pil_img = None
    for _ in range(4):
        widget.Refresh()
        widget.Update()
        _pump(app, 180)
        trect = top.GetScreenRect()
        wrect = widget.GetScreenRect()
        if wrect.width <= 1 or wrect.height <= 1:
            return
        full_img = _grab_window_pil(top, app)
        x0 = max(0, wrect.x - trect.x)
        y0 = max(0, wrect.y - trect.y)
        x1 = min(full_img.width, x0 + wrect.width)
        y1 = min(full_img.height, y0 + wrect.height)
        if x1 <= x0 or y1 <= y0:
            return
        pil_img = full_img.crop((x0, y0, x1, y1))
        if not _is_black(pil_img):
            break
        _pump(app, 250)
    if pil_img is None:
        return
    dest.parent.mkdir(parents=True, exist_ok=True)
    pil_img.save(dest, "PNG", optimize=True)
    try:
        shown = dest.relative_to(REPO_ROOT)
    except ValueError:
        shown = dest
    print(f"Captured {shown} ({pil_img.width}x{pil_img.height})", flush=True)


def _capture_window(win: "wx.TopLevelWindow", dest: Path, app: "wx.App") -> None:
    """Capture *win* (including native titlebar & OpenGL canvases) to *dest*."""
    pil_img = _grab_window_pil(win, app)
    for _ in range(4):
        if not _is_black(pil_img):
            break
        # Still black: force a repaint, wait, and grab again.
        win.Show()
        win.Raise()
        win.Refresh()
        win.Update()
        _pump(app, 700)
        pil_img = _grab_window_pil(win, app)
    if _is_black(pil_img):
        print(f"WARNING: {dest.name} is black. The old file stays.", flush=True)
        return
    if sys.platform == "win32" and pil_img.width > 30 and pil_img.height > 30:
        pil_img = pil_img.crop((7, 0, pil_img.width - 7, pil_img.height - 7))
    dest.parent.mkdir(parents=True, exist_ok=True)
    pil_img.save(dest, "PNG", optimize=True)
    print(f"Captured {dest.relative_to(REPO_ROOT)} ({pil_img.width}x{pil_img.height})", flush=True)


def _pick_sample_lot_and_building(vdat):
    """Pick a recognizable Maxis lot (2x2..4x4 with props) and its building."""
    lots_cat = vdat.categories.get(210091300)
    best_lot = None
    best_score = -1
    if lots_cat is not None:
        for desc in lots_cat.descriptors:
            ex = desc.exemplar
            size = ex.GetProp(0x88EDC790)
            if not size or len(size) < 2:
                continue
            w, d = int(size[0]), int(size[1])
            if not (2 <= w <= 4 and 2 <= d <= 4):
                continue
            bldg = vdat.FindBuildingFromLot(ex)
            if bldg is None:
                continue
            # Count lot objects so we pick a visually interesting lot
            obj_count = 0
            for lcp in range(0x88EDC900, 0x88EDC940):
                if ex.GetProp(lcp) is None:
                    break
                obj_count += 1
            if 10 <= obj_count <= 55:
                name = str(desc.name or "")
                score = obj_count + (30 if any(k in name.lower() for k in ("park", "plaza", "civic", "school", "library", "station")) else 0)
                if score > best_score:
                    best_score = score
                    best_lot = (desc, bldg)
    if best_lot is not None:
        return best_lot
    # Fallback: first lot with a building
    if lots_cat is not None:
        for desc in lots_cat.descriptors:
            bldg = vdat.FindBuildingFromLot(desc.exemplar)
            if bldg is not None:
                return desc, bldg
    return None, None


def _t21(vdat, iid: int):
    return next(d for d in vdat.t21Descriptors if d.tgi[2] == iid)


def _open_t21_editor(frame, vdat, desc, app):
    le = frame.nb.open_t21_editor(desc, vdat)
    page = le.descPage
    le.SetSize((1480, 860))
    le.SetPosition((20, 20))
    _pump(app, 600)
    return page, le


def _t21_neighbourhood(le, app, layout: int, sides=((6, 3), (6, 3)), origin=(0, 0), zoom2d=None) -> None:
    le._t21_sim_cb.SetValue(True)
    le._t21_layout_choice.SetSelection(layout)
    for (zc, wc), (zone, wealth) in zip(le._t21_side_ctrls, sides):
        zc.SetSelection(zone)
        wc.SetSelection(wealth)
    for sp, val in zip(le._t21_origin_spins, origin):
        sp.SetValue(val)
    le._on_t21_sim_change(None)
    le._sync_t21_bar()
    le.OnFitView(None)
    if zoom2d is not None:
        le.SetZoom(zoom2d, "2d")
    le.on_draw()
    _pump(app, 800)


def _capture_t21(frame, vdat, app) -> None:
    """T21 screenshots: Maxis road T21s on tile 0x00004B00 and a stoplight intersection."""
    from sc4pimx.SC4T21Data import T21_CATEGORY_ID, is_protected_archive
    from sc4pimx.T21ManagerDlg import COPY_NEW, ConflictInspectorDlg, CopyT21Dlg, NetworkTilePickerDlg
    from sc4pimx.T21PropertiesDlg import T21PropertiesDialog

    road = 0x00004B00
    flora = _t21(vdat, 0x6ABECEDA)  # Prop_RoadEvenAll$MH-Niceflora2: C-Med/C-High, $$/$$$

    # Main window with the T21 list.
    frame.tree.FindCategory(vdat.categories[T21_CATEGORY_ID].Name)
    _pump(app, 400)
    rows = frame.listItems.list_datas
    if flora in rows:
        i = rows.index(flora)
        frame.listItems.Select(i)
        frame.listItems.Focus(i)
        frame.listItems.EnsureVisible(i)
    frame.FillPropList(flora, False)
    _pump(app, 600)
    _capture_window(frame, OUT_DIR / "t21-main-list.png", app)

    # Column filter popup of the Zones column.
    zones_col = frame.listItems.columns.index("zones")
    frame.listItems.OnListHeaderRightClick(SimpleNamespace(GetColumn=lambda: zones_col))
    popup = getattr(frame.listItems, "filter_popup", None)
    if popup:
        _pump(app, 400)
        img = _grab_window_pil(popup, app)
        img.save(OUT_DIR / "t21-column-filter.png", "PNG", optimize=True)
        print("Captured t21-column-filter.png", flush=True)
        popup.Dismiss()

    # T21 Editor: commercial $$$ on both sides of a straight road.
    page, le = _open_t21_editor(frame, vdat, flora, app)
    _t21_neighbourhood(le, app, layout=1, sides=((6, 3), (6, 3)), zoom2d=4)
    _capture_window(le, OUT_DIR / "t21-editor.png", app)
    _capture_widget(le.t21Bar, OUT_DIR / "t21-editor-toolbar.png", app)
    _capture_widget(le.t21Panel, OUT_DIR / "t21-editor-panel.png", app)
    le.selected = []
    le.UpdateSelectionInspector()
    _pump(app, 300)
    _capture_widget(le.inspector, OUT_DIR / "t21-inspector-summary.png", app)

    # Same T21 with residential next to the road: the zone rule keeps it off.
    _t21_neighbourhood(le, app, layout=1, sides=((1, 1), (1, 1)), zoom2d=4)
    _capture_window(le, OUT_DIR / "t21-editor-not-placed.png", app)

    # Block of road tiles: the diagonal pattern.
    _t21_neighbourhood(le, app, layout=3, sides=((6, 3), (6, 3)), zoom2d=4)
    _capture_window(le, OUT_DIR / "t21-editor-block.png", app)

    dlg = T21PropertiesDialog(frame, flora.exemplar, vdat, read_only=False)
    dlg.SetPosition((80, 60))
    _capture_window(dlg, OUT_DIR / "t21-properties.png", app)
    dlg.Destroy()
    le.Close()
    _pump(app, 200)


    dlg = ConflictInspectorDlg(frame, vdat, initial_tile_id=road,
                               on_open_t21=lambda d: None, on_copy=lambda d: None)
    dlg.SetPosition((60, 40))
    dlg.Show()
    for i, d in enumerate(dlg._descs):
        if d is flora:
            dlg.t21_list.Select(i)
            dlg.t21_list.EnsureVisible(i)
            dlg._refresh_pattern()
    _pump(app, 400)
    _capture_window(dlg, OUT_DIR / "t21s-per-tile.png", app)
    dlg.Destroy()

    dlg = NetworkTilePickerDlg(frame, vdat, initial_tile_id=road)
    dlg.SetPosition((60, 40))
    dlg.Show()
    _pump(app, 3000)
    _capture_window(dlg, OUT_DIR / "t21-tile-picker.png", app)
    dlg.Destroy()

    plugins = r"C:\Users\Player\Documents\SimCity 4\Plugins"
    common = dict(src_protected=True, plugins_dir=plugins, suggested_iid=0x5A3C0001,
                  iid_in_use=lambda iid: False, is_protected=lambda p: is_protected_archive(p, frame.maxisFolder))
    dlg = CopyT21Dlg(frame, name=flora.name, src_path=flora.fileName, stem="Prop_RoadEvenAll_Niceflora2", **common)
    dlg.SetPosition((80, 60))
    _capture_window(dlg, OUT_DIR / "t21-copy.png", app)
    dlg.Destroy()
    dlg = CopyT21Dlg(frame, name="T21 0x%08X" % road, src_path="", stem="T21_0x%08X" % road,
                     modes=(COPY_NEW,), **{**common, "src_protected": False})
    dlg.SetPosition((80, 60))
    _capture_window(dlg, OUT_DIR / "t21-new.png", app)
    dlg.Destroy()


def capture_all(maxis_dir: Path | None, t21_only: bool = False) -> None:
    with tempfile.TemporaryDirectory(prefix="sc4pimx_manual_env_") as tmp:
        tmp_path = Path(tmp)
        appdata = tmp_path / "appdata"
        cfg_dir = appdata / "sc4pimx"
        cfg_dir.mkdir(parents=True, exist_ok=True)
        empty_plugins = tmp_path / "EmptyPlugins"
        empty_plugins.mkdir(parents=True, exist_ok=True)

        # Isolate config.toml to load ONLY Maxis default game files.
        folders_toml = ""
        if maxis_dir is not None:
            escaped = str(maxis_dir).replace("\\", "\\\\")
            folders_toml = (
                f'[[Folders]]\nPath = "{escaped}"\nRecurse = false\n\n'
            )
            maxis_plugins = maxis_dir / "Plugins"
            if maxis_plugins.is_dir():
                esc_p = str(maxis_plugins).replace("\\", "\\\\")
                folders_toml += f'[[Folders]]\nPath = "{esc_p}"\nRecurse = true\n\n'

        esc_root = str(empty_plugins).replace("\\", "\\\\")
        (cfg_dir / "config.toml").write_text(
            f'Appearance = "light"\n'
            f'[Startup]\nShowFileConfigurationAtStartup = false\n\n'
            f'[Paths]\nUserPluginsRoot = "{esc_root}"\n\n'
            f'{folders_toml}',
            encoding="utf-8",
        )
        os.environ["APPDATA"] = str(appdata)
        os.environ["LOCALAPPDATA"] = str(appdata)
        os.environ["SC4PIM_SKIP_MISSING_PICS"] = "1"

        import wx

        from sc4pimx.DependenciesDlg import DependenciesDlg
        from sc4pimx.LotPropertiesDlg import LotPropertiesDialog
        from sc4pimx.SC4BuildingSubmenuPicker import BuildingSubmenuPickerDialog
        from sc4pimx.SC4IconMakerDlg import IconLayer, TemplateIconDialog, TemplateIconSettings
        from sc4pimx.SC4LotPreview import LotEditorWin
        from sc4pimx.SC4NewSubmenuDlg import NewSubmenuDialog
        from sc4pimx.SC4OccupantGroupPicker import OccupantGroupPickerDialog
        from sc4pimx.SC4PIMApp import (
            ConfigureDialog,
            MainFrame,
            RecomputePreviewDialog,
        )
        from sc4pimx.SC4SubmenuPatchDlg import MODE_EXEMPLAR, SubmenuAssignmentDialog
        from sc4pimx.SC4SubmenuTreeDlg import SubmenuTreeActions, SubmenuTreeDialog

        app = wx.App(False)
        # The real App sets this in OnInit. Without it, a dark Windows theme gives dark screenshots.
        app.SetAppearance(wx.App.Appearance.Light)

        # Prepare image db directories (normally created in main()).
        from PIL import Image
        from sc4pimx.paths import image_db_dir

        for large, sz in ((False, 64), (True, 128)):
            d = image_db_dir(large=large)
            d.mkdir(parents=True, exist_ok=True)
            blank = Image.new("RGB", (sz, sz), 8355711)
            blank.save(d / "0xbadb57f1-0x00000000.jpg")
            blank.save(d / "0x00000000-0x00000000.jpg")

        # Launch real MainFrame with ONLY Maxis game files loaded, driven by MainLoop().
        frame = MainFrame()
        frame.SetSize((1360, 820))
        frame.SetPosition((40, 20))
        frame.maxisFolder = str(maxis_dir)
        frame.maxisPluginsFolder = str(maxis_dir / "Plugins")
        frame.rootFolder = str(empty_plugins)
        frame.gameFolders = [str(maxis_dir)]
        frame.Show()
        frame.Raise()

        capture_started = {"done": False}

        def _start_captures():
            if capture_started["done"]:
                return
            capture_started["done"] = True
            try:
                _run_captures()
            except Exception:
                import traceback

                traceback.print_exc()
            finally:
                frame.Destroy()
                app.ExitMainLoop()

        orig_finish_startup = frame._finish_startup

        def _on_finish_startup():
            orig_finish_startup()
            wx.CallLater(400, _start_captures)

        frame._finish_startup = _on_finish_startup

        print("Loading Maxis default game assets...", flush=True)
        wx.CallAfter(frame.LoadDatas)

        def _safety_timeout():
            if not capture_started["done"]:
                print("ERROR: Timed out waiting for LoadDatas() to finish.", flush=True)
                frame.Destroy()
                app.ExitMainLoop()

        wx.CallLater(90000, _safety_timeout)

        def _run_captures():
            _pump(app, 600)
            vdat = frame.virtualDAT
            print(f"Loaded {len(vdat.allEntries)} Maxis entries.", flush=True)
            if t21_only:
                _capture_t21(frame, vdat, app)
                return
            lot_desc, bldg_desc = _pick_sample_lot_and_building(vdat)
            if lot_desc is None or bldg_desc is None:
                raise RuntimeError("Could not find a Maxis lot + building pair in loaded assets.")
            print(f"Selected sample lot: {lot_desc.name} | building: {bldg_desc.name}", flush=True)

            # 1. Main Window + subdivided left/right detail shots
            bldg_cat = vdat.categories.get(210746197)
            if bldg_cat is not None:
                frame.FillItemsList(bldg_cat)
                if frame.listItems.GetItemCount() > 0:
                    frame.listItems.Select(0)
                    frame.listItems.Focus(0)
            frame.FillPropList(bldg_desc, False)
            frame.FillPropList(lot_desc, False)
            frame.nb.SetSelection(0)
            _pump(app, 600)
            _capture_window(frame, OUT_DIR / "main-window.png", app)
            _capture_widget(frame.leftPanel, OUT_DIR / "main-tree-and-preview.png", app)
            _capture_widget(frame.splitterHoriz, OUT_DIR / "main-property-page.png", app)

            # 2. Startup Configuration Dialog (with clean generic example paths)
            cfg_dlg = ConfigureDialog(frame)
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
            cfg_dlg.SetPosition((80, 80))
            _capture_window(cfg_dlg, OUT_DIR / "startup-configuration.png", app)
            cfg_dlg.Destroy()

            # 3. OccupantGroups structured picker on real Maxis building
            current_ogs = list(bldg_desc.exemplar.GetProp(0xAA1DD396) or ())
            og_dlg = OccupantGroupPickerDialog(frame, vdat, current_ogs)
            og_dlg.SetPosition((80, 80))
            _capture_window(og_dlg, OUT_DIR / "occupant-groups.png", app)
            og_dlg.Destroy()

            # 4. Building Submenus structured picker
            sub_dlg = BuildingSubmenuPickerDialog(frame, vdat, current_submenus=[0x1FDDE184, 0x217B6C35])
            sub_dlg.SetPosition((80, 80))
            _capture_window(sub_dlg, OUT_DIR / "building-submenus-picker.png", app)
            sub_dlg.Destroy()

            # 5. Recompute Preview Dialog on a real Maxis building
            page = frame.nb.GetPage(0)
            target_cat = vdat.categories.get(3431971885) or vdat.categories.get(210746197)
            for cat in vdat.categories.values():
                if len(getattr(cat, "evalProperties", ())) + len(getattr(cat, "factorProperties", ())) > 2:
                    target_cat = cat
                    break
            if page is not None and target_cat is not None:
                recomp_dlg = RecomputePreviewDialog(page, target_cat, 0.5)
                recomp_dlg.SetPosition((80, 80))
                _capture_window(recomp_dlg, OUT_DIR / "recompute-preview.png", app)
                recomp_dlg.Destroy()

            # 6. Dependencies Dialog on a real Maxis lot
            dep_dlg = DependenciesDlg(frame, lot_desc.exemplar)
            dep_dlg.SetSize((1160, 620))
            dep_dlg.SetPosition((60, 60))
            _capture_window(dep_dlg, OUT_DIR / "dependencies.png", app)
            dep_dlg.Destroy()

            # 7. Submenu Tree Dialog (bundled Submenus DLL hierarchy)
            tree_actions = SubmenuTreeActions(
                new_submenu=lambda _pid: None,
                edit_exemplars=lambda _pid: None,
                create_patch=lambda _pid: None,
                open_descriptor=lambda _d: None,
                open_menu=lambda _tgi: None,
                change_icon=lambda _m: False,
                remove_member=lambda _mid, _m: False,
            )
            tree_dlg = SubmenuTreeDialog(frame, vdat, actions=tree_actions)
            tree_dlg.SetPosition((80, 60))
            root_id = tree_dlg.tree.GetRootItem()
            if root_id.IsOk():
                child, _cookie = tree_dlg.tree.GetFirstChild(root_id)
                if child.IsOk():
                    tree_dlg.tree.Expand(child)
            _capture_window(tree_dlg, OUT_DIR / "submenu-tree.png", app)
            tree_dlg.Destroy()

            # 8. Submenu Assignment Dialog (Edit Building Exemplars)
            assign_dlg = SubmenuAssignmentDialog(frame, vdat, parent_id=0x142A03F7, mode=MODE_EXEMPLAR)
            assign_dlg.searchCtrl.SetValue("Park")
            assign_dlg._on_search(SimpleNamespace(Skip=lambda: None))
            assign_dlg.SetPosition((80, 80))
            _capture_window(assign_dlg, OUT_DIR / "submenu-assignment.png", app)
            assign_dlg.Destroy()

            # 9. New Submenu Dialog
            new_sub_dlg = NewSubmenuDialog(
                frame,
                vdat,
                suggested_button_id=0xA1B2C399,
                iid_provider=lambda: 0xA1B2C399,
                parent_id=0x142A03F7,
            )
            new_sub_dlg.nameCtrl.SetValue("Historic Courtyards")
            new_sub_dlg.descriptionCtrl.SetValue("Modular European courtyards and fountains")
            new_sub_dlg.SetPosition((80, 80))
            _capture_window(new_sub_dlg, OUT_DIR / "new-submenu.png", app)
            new_sub_dlg.Destroy()

            # 10. Template Icon Maker Dialog (with an actual composed layer!)
            preset_settings = TemplateIconSettings(
                colour=(46, 118, 178),
                layers=(
                    IconLayer(kind="glyph", value="trees", colour=(255, 255, 255), x=0.5, y=0.54, scale=1.0),
                ),
            )
            icon_dlg = TemplateIconDialog(frame, initial_colour=(46, 118, 178), settings=preset_settings)
            icon_dlg.SetPosition((80, 60))
            _capture_window(icon_dlg, OUT_DIR / "icon-maker.png", app)
            icon_dlg.Destroy()

            # 11. Lot Properties Dialog on real Maxis lot
            lot_props_dlg = LotPropertiesDialog(frame, lot_desc.exemplar, vdat)
            lot_props_dlg.SetPosition((80, 60))
            _capture_window(lot_props_dlg, OUT_DIR / "lot-properties.png", app)
            lot_props_dlg.Destroy()

            # 12–17. Real Lot Editor (LE-X) + focused sub-panel detail shots!
            lot_page = frame.nb.GetPage(1)
            le = LotEditorWin(lot_page, -1, "Lot Editor", (1480, 860))
            le.Maximize(False)
            le.SetSize((1480, 860))
            le.SetPosition((20, 20))
            le.Show()
            le.Raise()
            _pump(app, 300)
            le.Display(lot_desc.exemplar, vdat, False)
            le.lotContextLabel.GetParent().Layout()
            le.Layout()
            _pump(app, 1000)
            le.OnFitView(None)
            le.on_draw()
            _pump(app, 600)
            _capture_window(le, OUT_DIR / "lot-editor-workbench.png", app)
            _capture_widget(le.lotContextLabel.GetParent(), OUT_DIR / "le-toolbar.png", app)
            _capture_widget(le.temporalBar, OUT_DIR / "le-temporal-bar.png", app)
            _capture_widget(le.paneActionBar, OUT_DIR / "le-pane-bar.png", app)

            # Select a lot prop so the Inspector shows real position and rotation fields
            first_values = le.exemplar.GetProp(2297284864 + 5)
            if first_values is not None:
                le.selected = [first_values[11]]
                le.UpdateSelectionInspector()
                _pump(app, 400)
            _capture_widget(le.inspector, OUT_DIR / "le-inspector.png", app)

            # Asset Catalog in Library -> Base textures (instant real Maxis thumbnails!)
            le.assetBrowser.SetScope("library")
            le.assetBrowser.SetKindFilter("base_textures")
            _pump(app, 600)
            _capture_widget(le.assetBrowser, OUT_DIR / "le-catalog-props.png", app)

            # Asset Catalog in Favorites -> Named Groups (populated with real Maxis textures)
            tex_items = [
                it for it in getattr(le.assetBrowser, "all_items", ())
                if getattr(it, "kind", "") in ("base texture", "overlay texture")
            ]
            sample_keys = [it.fav_key for it in tex_items[:12] if getattr(it, "fav_key", None)]
            le.assetBrowser.favorites.update(sample_keys)
            le.assetBrowser.groups["Plazas & Paving"] = set(sample_keys[:6])
            le.assetBrowser.groups["Grass & Parks"] = set(sample_keys[4:12])
            le.assetBrowser.active_group = "Plazas & Paving"
            le.assetBrowser.SetKindFilter("all")
            le.assetBrowser._sync_group_choices()
            le.assetBrowser.SetScope("favorites")
            _pump(app, 600)
            _capture_widget(le.assetBrowser, OUT_DIR / "le-catalog-groups.png", app)

            # City context in the 3D view. Zoom out so the generated neighbourhood is
            # inside the frame, and show only the 3D pane.
            from PIL import Image

            le.assetBrowser.SetScope("current_lot")
            le.panel = 1
            le.SetZoomPane("3d", 2)
            if not le._is_layer_visible("3d", "city_context"):
                le.OnToggleCityContext(None)
            le.previewTimeSlider.SetValue(12 * 60)
            le.OnTemporalChange(None)
            _pump(app, 1500)
            le.on_draw()
            _pump(app, 800)
            target = OUT_DIR / "lot-editor-context.png"
            _capture_widget(le.glCanvas2D, target, app)

            # Control frame with the context layer off, to prove the scene is in the shot.
            control = tmp_path / "city-context-control.png"
            le.visibleLayers3D["city_context"] = False
            le.on_draw()
            _pump(app, 600)
            _capture_widget(le.glCanvas2D, control, app)
            with Image.open(target) as first, Image.open(control) as second:
                if first.size == second.size:
                    g1, g2 = first.convert("L"), second.convert("L")
                    mean_diff = sum(abs(x - y) for x, y in zip(g1.getdata(), g2.getdata())) / (g1.width * g1.height)
                    print(f"city context visible check: mean difference {mean_diff:.1f}", flush=True)
            le.visibleLayers3D["city_context"] = True

            # Lot icon preview: the four states built from this lot render
            from sc4pimx import SC4CurveEditor
            from sc4pimx import SC4IconMakerDlg
            from sc4pimx import SC4TransitPresets as transit_presets
            from sc4pimx import SC4TransitSwitchTools as tsw
            from sc4pimx.ConvertLotBuildingDlg import ConvertLotBuildingDialog
            from sc4pimx.SC4Data import list_convertible_categories
            from sc4pimx.SC4LotPreview import LotIconPreviewDlg
            from sc4pimx.SC4PathPicker import SC4PathPickerDialog
            from sc4pimx.translation import LEXTransitSwitchEditorTitle, propEditEntryTitle

            icon_preview = LotIconPreviewDlg(
                le, SC4IconMakerDlg.compose_lot_icon(le.Save()), le.CanUpdateIcon())
            icon_preview.Show()
            _pump(app, 400)
            _capture_window(icon_preview, OUT_DIR / "lot-icon-preview.png", app)
            icon_preview.Destroy()

            le.Close()
            _pump(app, 200)

            # 18. Transit Switch editor + preset wizard on a real transit building
            transit_ex = None
            for cat in vdat.categories.values():
                for desc in getattr(cat, "descriptors", ()):
                    ex = desc.exemplar
                    if ex.GetProp(tsw.PROP_TRANSIT_SWITCH_POINT):
                        transit_ex = ex
                        break
                if transit_ex is not None:
                    break

            if transit_ex is not None:
                tsec_dlg = wx.Dialog(frame, -1, LEXTransitSwitchEditorTitle,
                                     style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER)
                panel = tsw.TSECTablePanel(tsec_dlg)
                sizer = wx.BoxSizer(wx.VERTICAL)
                sizer.Add(panel, 1, wx.EXPAND)
                tsec_dlg.SetSizerAndFit(sizer)
                cost_prop = transit_ex.GetProp(tsw.PROP_TRANSIT_SWITCH_ENTRY_COST)
                cap_prop = transit_ex.GetProp(tsw.PROP_TRANSIT_SWITCH_TRAFFIC_CAPACITY)
                panel.set_state(
                    transit_ex.GetProp(tsw.PROP_TRANSIT_SWITCH_POINT) or [],
                    cost_prop[0] if cost_prop else None,
                    cap_prop[0] if cap_prop else None,
                )
                tsec_dlg.Show()
                _pump(app, 400)
                _capture_window(tsec_dlg, OUT_DIR / "transit-switch-editor.png", app)
                tsec_dlg.Destroy()

                preset_wiz = transit_presets.PresetWizardDialog(frame, vdat, transit_ex, frame.GID)
                preset_wiz.Show()
                _pump(app, 400)
                _capture_window(preset_wiz, OUT_DIR / "transit-preset-wizard.png", app)
                preset_wiz.Destroy()

            # 19. SC4Path picker with the real loaded paths
            path_dlg = SC4PathPickerDialog(frame, vdat)
            path_dlg.Show()
            _pump(app, 1500)
            _capture_window(path_dlg, OUT_DIR / "sc4path-picker.png", app)
            path_dlg.Destroy()

            # 20. Convert lot and building wizard on the same sample pair
            categories = list_convertible_categories(vdat.categories.get(0x0C8FBB55))
            if categories:
                conv_dlg = ConvertLotBuildingDialog(
                    frame,
                    categories,
                    lot_desc.name,
                    lot_desc.exemplar.entry.tgi,
                    bldg_desc.name,
                    bldg_desc.exemplar.entry.tgi,
                    bldg_desc.name,
                )
                conv_dlg.Show()
                _pump(app, 400)
                _capture_window(conv_dlg, OUT_DIR / "convert-lot-building-wizard.png", app)
                conv_dlg.Destroy()

            # 21. Curve editor on a real Float32 x/y property
            curve = None
            for cat in vdat.categories.values():
                for desc in getattr(cat, "descriptors", ()):
                    ex = desc.exemplar
                    for prop in getattr(ex, "props", ()):
                        pdef = vdat.properties.get(prop.id)
                        if pdef is not None and SC4CurveEditor.is_curve_property(prop, pdef):
                            curve = (desc, prop, pdef)
                            break
                    if curve is not None:
                        break
                if curve is not None:
                    break
            if curve is not None:
                curve_desc, curve_prop, curve_def = curve
                curve_dlg = SC4CurveEditor.CurveEditorDialog(
                    frame, propEditEntryTitle, curve_def.Name, list(curve_prop.values))
                curve_dlg.Show()
                _pump(app, 600)
                _capture_window(curve_dlg, OUT_DIR / "curve-editor.png", app)
                curve_dlg.Destroy()

            _capture_t21(frame, vdat, app)

        app.MainLoop()
        app.Destroy()


def main() -> None:
    parser = argparse.ArgumentParser(description="Capture SC4PIM-X manual screenshots using Maxis assets.")
    parser.add_argument("--maxis-dir", default=None, help="Path to SimCity 4 Deluxe installation directory.")
    parser.add_argument("--t21-only", action="store_true", help="Capture only the T21 screenshots.")
    args = parser.parse_args()
    maxis_dir = _find_maxis_dir(args.maxis_dir)
    if maxis_dir is None:
        raise SystemExit("Could not locate SimCity 4 installation folder. Pass --maxis-dir PATH.")
    print(f"Using Maxis game directory: {maxis_dir}")
    capture_all(maxis_dir, t21_only=args.t21_only)


if __name__ == "__main__":
    main()
