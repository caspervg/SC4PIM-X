"""Smoke-test every T21 UI path against the real Maxis game files.

Boots the real MainFrame on ONLY the Maxis install (isolated APPDATA, same setup
as capture_manual_screenshots.py), then opens T21s in the editor, flips every
toggle, renders 2D+3D, opens every T21 dialog and runs the clone helpers into a
temp folder. Modal dialogs are shown briefly and cancelled, except the copy dialogs and one
T21 Properties dialog, which are accepted. Any exception (from our calls or from wx event
handlers), logged error and failed check is collected; exit code = number of errors. The
temp folder is deleted at the end.

Usage::

    uv run python scripts/smoke_t21.py [--maxis-dir PATH] [--keep-open]
        [--plugins PATH ...] [--pick TEXT] [--shots DIR]

--plugins copies the given files and folders into a temp plugin folder, so a few plugins
load without the whole Plugins folder. They are copies and not links, because some saves
rewrite a file in place. --pick exercises
the T21s whose file name contains TEXT instead of the base-game picks. --shots saves the
editor window for every simulate layout and piece turn.
"""

from __future__ import annotations

import argparse
import logging
import os
import shutil
import sys
import tempfile
import traceback
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent))
from capture_manual_screenshots import (  # noqa: E402
    SRC_DIR,
    _find_maxis_dir,
    _grab_window_pil,
    _pump,
)

if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

ERRORS: list[str] = []
SKIP: list[str] = []


class _ErrorLog(logging.Handler):
    def emit(self, record):
        if record.levelno >= logging.ERROR:
            ERRORS.append(f"[log] {record.getMessage()}\n{record.exc_text or ''}")


def step(name, fn, *args, **kwargs):
    if any(s in name for s in SKIP):
        print(f"  - {name} (skipped)", flush=True)
        return None
    print(f"  - {name}", flush=True)
    try:
        return fn(*args, **kwargs)
    except Exception:
        ERRORS.append(f"[{name}]\n{traceback.format_exc()}")
        print(f"    FAILED:\n{traceback.format_exc()}", flush=True)
        return None


def check(ok, message):
    if not ok:
        raise RuntimeError(message)


@contextmanager
def _patched(cls, name, fn):
    """*cls*.*name* is *fn* inside the block."""
    setattr(cls, name, fn)
    try:
        yield
    finally:
        delattr(cls, name)


def _stage_plugins(paths, dest: Path) -> None:
    for p in map(Path, paths):
        if p.is_dir():
            shutil.copytree(p, dest / p.name)
        else:
            shutil.copy2(p, dest / p.name)


def run(maxis_dir: Path, keep_open: bool, plugins=(), pick=None, shots=None, limit=None) -> int:
    tmp = Path(tempfile.mkdtemp(prefix="sc4pimx_t21_smoke_"))
    try:
        return _run(tmp, maxis_dir, keep_open, plugins, pick, shots, limit)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def _run(tmp: Path, maxis_dir: Path, keep_open: bool, plugins, pick, shots, limit) -> int:
    appdata = tmp / "appdata"
    (appdata / "sc4pimx").mkdir(parents=True)
    empty_plugins = tmp / "Plugins"
    empty_plugins.mkdir()
    _stage_plugins(plugins, empty_plugins)
    # Copy T21 refuses a file that the app does not load, so the copies go in the Plugins folder.
    out_dir = empty_plugins / "out"
    out_dir.mkdir()
    if shots:
        shots = Path(shots)
        shots.mkdir(parents=True, exist_ok=True)
    esc = lambda p: str(p).replace("\\", "\\\\")  # noqa: E731
    folders = f'[[Folders]]\nPath = "{esc(maxis_dir)}"\nRecurse = false\n'
    # The app never recurses the plugins root, so each subfolder gets its own entry.
    for sub in [empty_plugins] + sorted((p for p in empty_plugins.iterdir() if p.is_dir()), key=lambda p: p.name.lower()):
        folders += f'\n[[Folders]]\nPath = "{esc(sub)}"\nRecurse = true\n'
    (appdata / "sc4pimx" / "config.toml").write_text(
        'Appearance = "light"\n[Startup]\nShowFileConfigurationAtStartup = false\n\n'
        f'[Paths]\nUserPluginsRoot = "{esc(empty_plugins)}"\n\n' + folders,
        encoding="utf-8",
    )
    os.environ["APPDATA"] = str(appdata)
    os.environ["LOCALAPPDATA"] = str(appdata)
    os.environ["SC4PIM_SKIP_MISSING_PICS"] = "1"

    import wx

    from sc4pimx import SC4T21Data as T
    from sc4pimx import SC4T21Labels as LBL
    from sc4pimx import SC4T21Sim as SIM
    from sc4pimx import T21ManagerDlg as MGR
    from sc4pimx.paths import image_db_dir
    from sc4pimx.SC4Constants import PROP_EXEMPLAR_ID, PROP_EXEMPLAR_NAME, PROP_EXEMPLAR_TYPE
    from sc4pimx.SC4DatTools import DatFile, SC4Exemplar
    from sc4pimx.SC4PIMApp import MainFrame
    from sc4pimx.T21PropertiesDlg import T21PropertiesDialog

    app = wx.App(False)
    from PIL import Image

    for large, sz in ((False, 64), (True, 128)):
        d = image_db_dir(large=large)
        d.mkdir(parents=True, exist_ok=True)
        Image.new("RGB", (sz, sz), 8355711).save(d / "0xbadb57f1-0x00000000.jpg")
        Image.new("RGB", (sz, sz), 8355711).save(d / "0x00000000-0x00000000.jpg")

    logging.getLogger().addHandler(_ErrorLog())

    def _hook(et, ev, tb):
        ERRORS.append("[excepthook]\n" + "".join(traceback.format_exception(et, ev, tb)))
        traceback.print_exception(et, ev, tb)

    sys.excepthook = _hook

    seen_dialogs = set()

    # Every modal: show it, let it paint, cancel. With --shots, save each dialog class once.
    def _fake_modal(self):
        self.Show()
        _pump(app, 250)
        name = type(self).__name__
        if shots and name not in seen_dialogs:
            seen_dialogs.add(name)
            # On top, so the copy of its screen area shows the dialog and not another window.
            self.SetWindowStyle(self.GetWindowStyle() | wx.STAY_ON_TOP)
            self.Raise()
            _pump(app, 400)
            _grab_window_pil(self, app).save(shots / f"dialog_{name}.png")
        return wx.ID_CANCEL

    def accept_copy(path, mode=None, shot=None):
        """CopyT21Dlg accepts *mode* with the file *path* instead of asking."""
        def accept(dlg):
            dlg.Show()
            _pump(app, 150)
            if shots and shot:
                _grab_window_pil(dlg, app).save(shots / shot)
            if mode is not None:
                dlg._set_mode(mode)
            dlg.file_picker.SetPath(str(path))
            dlg._on_ok(SimpleNamespace(Skip=lambda: None))
            return wx.ID_OK if dlg.path else wx.ID_CANCEL

        return _patched(MGR.CopyT21Dlg, "ShowModal", accept)

    wx.Dialog.ShowModal = _fake_modal
    wx.MessageBox = lambda *a, **k: wx.CANCEL

    frame = MainFrame()
    frame.SetSize((1360, 820))
    frame.maxisFolder = str(maxis_dir)
    frame.rootFolder = str(empty_plugins)
    frame.gameFolders = [str(maxis_dir)]
    frame.Show()
    state = {"started": False}

    def exercise_editor(page, desc):
        le = frame.nb.open_t21_editor(desc, frame.virtualDAT)
        _pump(app, 300)
        assert le.is_t21, "editor did not enter T21 mode"
        for sim in (False, True):
            le._t21_sim_cb.SetValue(sim)
            le._on_t21_sim_change(None)
            for rot in range(4):
                le._on_t21_rot_select(rot)
                for flip in (False, True):
                    le._t21_flip_cb.SetValue(flip)
                    le._on_t21_flip_toggle(None)
                    le.on_draw()
                    _pump(app, 30)

        def shot(tag):
            if shots:
                _pump(app, 60)
                _grab_window_pil(le, app).save(shots / ("%08X_%s.png" % (desc.tgi[2], tag)))

        def check_sim(where):
            # The simulation has a label, and each neighbour shows a T21 of its own tile.
            check(le._t21_sim_lbl.GetLabel(), "%s: the simulate label is empty" % where)
            for c in le._t21_sim_cells:
                if c.pick is not None:
                    check(c.tile in c.pick.tile_ids, "%s: tile 0x%08X shows a T21 of another tile" % (where, c.tile))

        def simulate():
            le._t21_sim_cb.SetValue(False)
            le._t21_layout_choice.SetSelection(0)
            le._t21_sim_piece = None
            le._on_t21_sim_change(None)
            le._on_t21_rot_select(T.allowed_rotations(le._t21_cfg.rotations)[0])
            le._t21_flip_cb.SetValue(False)
            le._on_t21_flip_toggle(None)
            le._t21_sim_cb.SetValue(True)
            le._on_t21_sim_change(None)
            le.SetZoom(5)
            print("    sim default %s:" % le._t21_sim_layout, le._t21_sim_lbl.GetLabel(),
                  le._t21_piece_choice.GetStringSelection())
            check_sim("default")
            if le._t21_sim_layout == "piece":
                start = le._t21_sim_piece
                for turn in range(4):
                    shot("piece_t%d" % turn)
                    print("    sim piece turn %d:" % turn, le._t21_sim_piece, le._t21_sim_lbl.GetLabel())
                    check_sim("piece turn %d" % turn)
                    le._on_t21_sim_turn(None)
                check(le._t21_sim_piece == start, "4 piece turns gave %r, not %r" % (le._t21_sim_piece, start))
                for _ in range(3):
                    le._on_t21_sim_ring(None)
                    print("    sim ring:", le._t21_piece_choice.GetStringSelection(), le._t21_sim_lbl.GetLabel())
                    check_sim("ring")
                shot("ring")
            for layout in range(le._t21_layout_choice.GetCount()):
                le._t21_layout_choice.SetSelection(layout)
                le._on_t21_sim_change(None)
                le.on_draw()
                shot(le._t21_sim_layout)
                print("    sim %s:" % le._t21_sim_layout, le._t21_sim_lbl.GetLabel())
                check_sim(le._t21_sim_layout)
            le._t21_flip_cb.SetValue(True)
            le._on_t21_flip_toggle(None)
            le.on_draw()
            shot("flipped")
            le._t21_side_ctrls[1][0].SetSelection(9)
            le._t21_origin_spins[0].SetValue(1)
            le._on_t21_sim_change(None)
            le._on_t21_sim_reroll(None)
            for idx in range(min(3, le._t21_piece_choice.GetCount())):
                le._t21_piece_choice.SetSelection(idx)
                le._on_t21_piece_select(None)
                le._on_t21_sim_turn(None)
                le.on_draw()
                _pump(app, 30)
                print("    sim piece %s:" % le._t21_piece_choice.GetStringSelection(), le._t21_sim_lbl.GetLabel())
                check_sim("piece %d" % idx)

        step("simulate layouts/pieces", simulate)

        def open_neighbour():
            # Same as a double-click on a neighbouring tile that shows another T21.
            le._t21_layout_choice.SetSelection(2)
            le._on_t21_sim_change(None)
            cell = next((c for c in le._t21_sim_cells if c.pick is not None and not c.live), None)
            if cell is None:
                print("    no neighbour with another T21")
                return
            le._t21_open_neighbour(cell)
            other = le.descPage.parent.GetPage(le.descPage.parent.GetSelection()).lotEditorWin
            _pump(app, 200)
            if not (other._t21_sim and other._t21_tid() == cell.tile and other._t21_tile_rot == cell.rotation):
                raise RuntimeError("neighbour editor did not keep the neighbourhood")
            print("    opened neighbour:", other._t21_cfg.name, other._t21_sim_text)
            other.Close()
            _pump(app, 100)
            frame.nb.CloseCurrentTab()

        step("open neighbour T21", open_neighbour)

        def switch_in_place():
            # Same as a double-click without Ctrl: this editor and its tab show the neighbour T21.
            page, nb = le.descPage, le.descPage.parent
            # The steps before change the flip, origin and zones. Start again from the defaults of the T21,
            # so that it lands on its own tile and the switch back can find it there.
            le.Display(le.exemplar, le.virtualDAT)
            pieces = le._t21_piece_choice.GetCount()
            le._t21_layout_choice.SetSelection(SIM.LAYOUTS.index("piece" if pieces else "block"))
            le._on_t21_sim_change(None)
            if pieces:
                le._t21_piece_choice.SetSelection(0)
                le._on_t21_piece_select(None)
            print("    layout:", le._t21_sim_layout, le._t21_piece_choice.GetStringSelection(), le._t21_sim_text)
            cell = next((c for c in le._t21_sim_cells if c.pick is not None and not c.live and c.pick.tgi != desc.tgi),
                        None)
            if cell is None:
                print("    no neighbour with another T21")
                return
            le._t21_switch_to(cell)
            _pump(app, 200)
            if not (page.descriptor is cell.pick and le.exemplar is cell.pick.exemplar and le._t21_sim
                    and le._t21_tid() == cell.tile and not le._undo_stack
                    and nb.GetPageText(nb.FindPage(page)) == cell.pick.name):
                raise RuntimeError("editor did not switch to the neighbour in place")
            print("    switched to:", cell.pick.name, "at", (cell.dx, cell.dz), le._t21_sim_text)
            shot("switched")
            back = next((c for c in le._t21_sim_cells if (c.dx, c.dz) == (-cell.dx, -cell.dz)), None)
            if back is None or back.pick is None or back.pick.tgi != desc.tgi:
                print("    the game picks another T21 on the first cell:", back and back.pick and back.pick.name)
                return
            le._t21_switch_to(back)
            _pump(app, 200)
            if page.descriptor.tgi != desc.tgi or le._t21_sim_base.offset != (0, 0):
                raise RuntimeError("editor did not switch back to the first T21")
            print("    switched back:", page.descriptor.name)

        step("switch to neighbour in place", switch_in_place)
        # Without the simulation, the variation choice decides the drawn texture.
        le._t21_sim_cb.SetValue(False)
        le._on_t21_sim_change(None)
        for var in range(le._t21_var_choice.GetCount()):
            le._t21_var_choice.SetSelection(var)
            le._on_t21_var_change(None)
            le.on_draw()
            check(le._t21_variation == le._t21_variations()[var], "variation %d is not drawn" % var)
        for idx in range(le._t21_tile_choice.GetCount()):
            le._t21_tile_choice.SetSelection(idx)
            le._on_t21_tile_select(None)
            le.on_draw()
        step("swap 2D/3D + draw", lambda: (le.OnSwap2D3D(), le.on_draw(), _pump(app, 100)))
        step("T21 properties (from editor)", le.OnLotProperties, None)
        step("tile picker (from editor)", le._on_t21_pick_tile, None)
        step("conflicts (from editor)", le._on_t21_conflicts_click, None)
        if le._t21_complement_btn.IsShown():
            step("complement (from editor)", le._on_t21_complement, None)
        return le

    counter = iter(range(1000))

    def copy_as(page, desc, mode):
        # Padded, so that the files load in the order of the copies.
        path = out_dir / f"{next(counter):03d}_{mode}.dat"
        with accept_copy(path, mode):
            new_desc = page.copy_t21(desc, modes=(mode,))
        check(new_desc is not None, "copy %s did not publish a T21" % mode)
        if mode == MGR.COPY_REMOVE:
            check_removed(desc, new_desc, path)
        return new_desc

    def check_removed(desc, new_desc, path):
        # The file has only the cancellation entry, and the loaded T21s of that TGI are shadowed by it.
        vdat = frame.virtualDAT
        entries = DatFile(str(path), None, True).entries
        check([tuple(e.tgi) for e in entries] == [desc.tgi], "remove file has %r" % [e.tgi for e in entries])
        props = sorted(p.id for p in SC4Exemplar(entries[0], vdat).props)
        check(props == sorted((PROP_EXEMPLAR_TYPE, PROP_EXEMPLAR_NAME, PROP_EXEMPLAR_ID)),
              "remove entry has properties %s" % ["0x%08X" % p for p in props])
        check(os.path.samefile(vdat.getEntry(*desc.tgi).fileName, path), "the remove file does not win the TGI")
        active = [d for d in vdat.t21Descriptors if d.tgi == desc.tgi]
        check(active == [new_desc] and not new_desc.is_shadowed, "active T21s of the TGI: %r" % active)
        check(desc in vdat.t21ShadowedDescriptors, "the source T21 is not shadowed")
        check(not any(d.tgi == desc.tgi for ds in vdat.t21TileIndex.values() for d in ds),
              "a T21 without a tile ID is in the tile index")

    def properties_ok(new_desc):
        # T21 Properties with OK writes to the exemplar and refreshes the T21 index.
        le = frame.nb.open_t21_editor(new_desc, frame.virtualDAT)
        _pump(app, 200)
        name = new_desc.name + " smoke"

        def ok(dlg):
            dlg.Show()
            _pump(app, 150)
            dlg.name_ctrl.SetValue(name)
            return wx.ID_OK

        with _patched(T21PropertiesDialog, "ShowModal", ok):
            le.descPage.OnEditT21Properties(None)
        check(le.exemplar.GetProp(PROP_EXEMPLAR_NAME) == [name], "T21 Properties did not write the name")
        check(new_desc.name == name, "the T21 list still shows %r" % new_desc.name)
        tid = new_desc.primary_tile_id
        check(new_desc in frame.virtualDAT.FindT21sByTileId(tid), "the T21 is not indexed on 0x%08X" % tid)
        le.Close()
        _pump(app, 100)
        frame.nb.CloseCurrentTab()

    def edit_pattern(new_desc):
        # The side panel pattern grid writes straight into a writable T21.
        le = frame.nb.open_t21_editor(new_desc, frame.virtualDAT)
        _pump(app, 200)
        le._on_t21_pattern_change((0x01, 0, 0, 0), 2)
        got = tuple(le.exemplar.GetProp(T.PROP_PATTERN))[:1], le.exemplar.GetProp(T.PROP_PATTERN_SIZE)
        if got[0] != (0x01,) or list(got[1] or ()) != [2] or not le._t21_complement_btn.IsShown():
            raise RuntimeError("pattern edit not written: %r" % (got,))
        le.Close()
        _pump(app, 100)
        frame.nb.CloseCurrentTab()

    def exercise(desc):
        print(f"\n== {desc.name}  tile={T.format_tile_ids(desc.tile_ids)}  {LBL.rules_summary(desc)}", flush=True)
        frame.nb.AddNewDesc(desc, frame.virtualDAT, False)
        page = frame.nb.GetPage(frame.nb.GetSelection())
        le = step("editor + all toggles", exercise_editor, page, desc)
        step("T21 properties (from page)", page.OnEditT21Properties, None)
        step("copy dialog (cancelled)", page.OnCopyT21, None)
        modes = [MGR.COPY_OVERRIDE, MGR.COPY_VARIANT, MGR.COPY_REMOVE]
        if any(T.invert_pattern(desc.pattern, desc.pattern_size)):
            modes.append(MGR.COPY_COMPLEMENT)
        for mode in modes:
            new_desc = step("copy: " + mode, copy_as, page, desc, mode)
            if mode == MGR.COPY_VARIANT and new_desc is not None:
                step("edit pattern of the copy", edit_pattern, new_desc)
                step("T21 properties OK on the copy", properties_ok, new_desc)
        if le is not None and le:
            step("close editor", le.Close)
        _pump(app, 100)
        step("close tab", frame.nb.CloseCurrentTab)
        _pump(app, 100)

    def scenario():
        vdat = frame.virtualDAT
        descs = list(vdat.t21Descriptors)
        print(f"Loaded {len(descs)} T21 descriptors", flush=True)
        if not descs:
            ERRORS.append("no T21 descriptors indexed")
            return
        cat = vdat.categories.get(T.T21_CATEGORY_ID)
        step("fill T21 list", frame.FillItemsList, cat)
        for i in range(frame.t21ScopeChoice.GetCount()):
            frame.t21ScopeChoice.SetSelection(i)
            step(f"scope filter {i}", frame.OnT21ScopeChange, True)
        frame.t21ScopeChoice.SetSelection(0)
        frame.OnT21ScopeChange(True)
        step("global conflict inspector", frame.OnOpenT21ConflictInspector, None)

        def new_t21():
            from sc4pimx.SC4NetworkRules import tile_piece_names

            names = tile_piece_names(vdat)
            named = {t: n for t, n in names.items() if n}
            print("    tiles in RUL0: %d, with piece names: %d, e.g. %s" % (len(names), len(named), list(named.items())[:3]))
            tile = next(iter(named), 0x00004B00)

            with accept_copy(out_dir / "new_t21.dat", shot="dialog_NewT21.png"):
                le = frame.new_t21(tile)
            _pump(app, 200)
            if le is None or not le.is_t21 or le._t21_cfg.zones != tuple(range(16)) or le._t21_tid() != tile:
                raise RuntimeError("new T21 did not open in the editor")
            print("    new T21:", le._t21_cfg.name, hex(tile), le.exemplar.entry.fileName)
            le.Close()
            _pump(app, 100)
            frame.nb.CloseCurrentTab()

        step("new T21", new_t21)

        if pick:
            hits = sorted((d for d in descs if pick.lower() in os.path.basename(d.fileName).lower()
                           or pick.lower() == "0x%08x" % d.tgi[2]), key=lambda d: -d.prop_count)
            print(f"{len(hits)} T21s match --pick", flush=True)
            resolver = vdat.GetNetworkTileResolver()
            models = [d for d in hits if resolver.resolve(d.primary_tile_id).kind == "s3d"]
            for d in (models[:2] + [d for d in hits if d not in models][:2])[:limit]:
                exercise(d)
            return

        # Representative picks: most siblings, avenue straight, 3x3 pattern, flip-only, rotation-masked, no props.
        by_tile = vdat.t21TileIndex
        busiest = max(by_tile.items(), key=lambda kv: len(kv[1]))[1][0]
        picks = [busiest]
        for pred in (
            lambda d: SIM.AVENUE_STRAIGHT in d.tile_ids,
            lambda d: d.pattern_size == 3,
            lambda d: d.flips == T.FLIP_FLIPPED_ONLY,
            lambda d: d.rotations != T.ALL_ROTATIONS,
            lambda d: d.prop_count == 0,
        ):
            hit = next((d for d in descs if pred(d) and d not in picks), None)
            if hit is not None:
                picks.append(hit)
        for d in picks[:limit]:
            exercise(d)

    def start():
        if state["started"]:
            return
        state["started"] = True
        try:
            step("scenario", scenario)
        finally:
            if not keep_open:
                frame.Destroy()
                app.ExitMainLoop()

    orig_finish = frame._finish_startup

    def _finish():
        orig_finish()
        wx.CallLater(400, start)

    frame._finish_startup = _finish
    wx.CallAfter(frame.LoadDatas)
    wx.CallLater(120000, lambda: (ERRORS.append("timeout waiting for load"), start()) if not state["started"] else None)
    app.MainLoop()

    print(f"\n{len(ERRORS)} error(s).")
    for e in ERRORS:
        print("-" * 70)
        print(e)
    return len(ERRORS)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--maxis-dir")
    ap.add_argument("--keep-open", action="store_true", help="leave the app running after the scenario")
    ap.add_argument("--skip", action="append", default=[], help="skip steps whose name contains this text")
    ap.add_argument("--plugins", action="append", default=[], help="plugin file or folder to load (repeatable)")
    ap.add_argument("--pick", help="exercise the T21s whose file name contains this text, or with this instance ID")
    ap.add_argument("--limit", type=int, help="exercise only the first N T21s")
    ap.add_argument("--shots", help="folder for editor screenshots of each simulate layout")
    args = ap.parse_args()
    SKIP.extend(args.skip)
    maxis = _find_maxis_dir(args.maxis_dir)
    if maxis is None:
        raise SystemExit("SimCity 4 install not found; pass --maxis-dir")
    raise SystemExit(min(run(maxis, args.keep_open, args.plugins, args.pick, args.shots, args.limit), 255))


if __name__ == "__main__":
    main()
