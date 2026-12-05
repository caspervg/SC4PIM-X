"""Smoke-test every T21 UI path against the real Maxis game files.

Boots the real MainFrame on ONLY the Maxis install (isolated APPDATA, same setup
as capture_manual_screenshots.py), then opens T21s in the editor, flips every
toggle, renders 2D+3D, opens every T21 dialog and runs the clone helpers into a
temp folder. Modal dialogs are shown briefly and cancelled. Any exception (from
our calls or from wx event handlers) is collected; exit code = number of errors.

Usage::

    uv run python scripts/smoke_t21.py [--maxis-dir PATH] [--keep-open]
"""

from __future__ import annotations

import argparse
import logging
import os
import sys
import tempfile
import traceback
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from capture_manual_screenshots import SRC_DIR, _find_maxis_dir, _pump  # noqa: E402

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


def run(maxis_dir: Path, keep_open: bool) -> int:
    tmp = Path(tempfile.mkdtemp(prefix="sc4pimx_t21_smoke_"))
    appdata = tmp / "appdata"
    (appdata / "sc4pimx").mkdir(parents=True)
    empty_plugins = tmp / "EmptyPlugins"
    empty_plugins.mkdir()
    out_dir = tmp / "out"
    out_dir.mkdir()
    esc = lambda p: str(p).replace("\\", "\\\\")  # noqa: E731
    (appdata / "sc4pimx" / "config.toml").write_text(
        'Appearance = "light"\n[Startup]\nShowFileConfigurationAtStartup = false\n\n'
        f'[Paths]\nUserPluginsRoot = "{esc(empty_plugins)}"\n\n'
        f'[[Folders]]\nPath = "{esc(maxis_dir)}"\nRecurse = false\n',
        encoding="utf-8",
    )
    os.environ["APPDATA"] = str(appdata)
    os.environ["LOCALAPPDATA"] = str(appdata)
    os.environ["SC4PIM_SKIP_MISSING_PICS"] = "1"

    import wx

    from sc4pimx import SC4T21Data as T
    from sc4pimx import SC4T21Sim as SIM
    from sc4pimx.paths import image_db_dir
    from sc4pimx.SC4PIMApp import MainFrame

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

    # Every modal: show it, let it paint, cancel.
    def _fake_modal(self):
        self.Show()
        _pump(app, 250)
        return wx.ID_CANCEL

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
        page.OnOpenT21Editor(None)
        le = page.lotEditorWin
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

        def simulate():
            le._t21_sim_cb.SetValue(True)
            le._on_t21_rot_select(next(r for r in range(4) if (le._t21_cfg.rotations >> r) & 1))
            le._t21_flip_cb.SetValue(False)
            le._on_t21_flip_toggle(None)
            le._on_t21_sim_change(None)
            print("    sim default %s:" % le._t21_sim_layout, le._t21_sim_lbl.GetLabel())
            for layout in range(le._t21_layout_choice.GetCount()):
                le._t21_layout_choice.SetSelection(layout)
                le._on_t21_sim_change(None)
                le.on_draw()
                print("    sim %s:" % le._t21_sim_layout, le._t21_sim_lbl.GetLabel())
            le._t21_side_ctrls[1][0].SetSelection(9)
            le._t21_origin_spins[0].SetValue(1)
            le._on_t21_sim_change(None)
            le._on_t21_sim_reroll(None)
            for piece in ("0x0", "zz", ""):
                le._t21_piece_txt.SetValue(piece)
                le._on_t21_sim_change(None)
                le._on_t21_sim_turn(None)
                le.on_draw()
                _pump(app, 30)
                print("    sim piece %s:" % piece, le._t21_sim_lbl.GetLabel())

        step("simulate layouts/pieces", simulate)
        for var in (0, 1, 3):
            le._t21_var_choice.SetSelection(var)
            le._on_t21_var_change(None)
            le.on_draw()
        step("swap 2D/3D + draw", lambda: (le.OnSwap2D3D(), le.on_draw(), _pump(app, 100)))
        step("T21 properties (from editor)", le.OnLotProperties, None)
        step("tile picker (from editor)", le._on_t21_pick_tile, None)
        step("conflicts (from editor)", le._on_t21_conflicts_click, None)
        return le

    def exercise(desc):
        print(f"\n== {desc.name}  tile={T.format_tile_ids(desc.tile_ids)}  {desc.rules_summary()}", flush=True)
        frame.nb.AddNewDesc(desc, frame.virtualDAT, False)
        page = frame.nb.GetPage(frame.nb.GetSelection())
        le = step("editor + all toggles", exercise_editor, page, desc)
        step("T21 properties (from page)", page.OnEditT21Properties, None)
        step("conflict inspector (from page)", page.OnInspectT21Conflicts, None)
        # Clone helpers write to a temp .dat instead of asking.
        counter = iter(range(1000))
        page._choose_t21_output_path = lambda name, allow_append_current=False: (
            str(out_dir / f"{next(counter)}_{name}"), False)
        step("clone override", page.OnCloneT21Override, None)
        step("clone variant", page.OnCloneT21Variant, None)
        step("complementary", page.OnGenerateComplementaryT21, None)
        step("cancellation", page.OnCreateCancellationT21, None)
        step("bulk swap (read-only guard)", page.OnBulkSwapT21Props, None)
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

        # Representative picks: most siblings, avenue straight, 3x3 pattern, flip-only, rotation-masked, no props.
        by_tile = vdat.t21TileIndex
        busiest = max(by_tile.items(), key=lambda kv: len(kv[1]))[1][0]
        picks = [busiest]
        for pred in (
            lambda d: SIM.AVENUE_STRAIGHT in d.tile_ids,
            lambda d: d.pattern_size == 3,
            lambda d: d.flips == T.FLIP_FLIPPED_ONLY,
            lambda d: d.rotations != 0x0F,
            lambda d: d.prop_count == 0,
        ):
            hit = next((d for d in descs if pred(d) and d not in picks), None)
            if hit is not None:
                picks.append(hit)
        for d in picks:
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

    print(f"\n{len(ERRORS)} error(s). Clone output: {out_dir}")
    for e in ERRORS:
        print("-" * 70)
        print(e)
    return len(ERRORS)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--maxis-dir")
    ap.add_argument("--keep-open", action="store_true", help="leave the app running after the scenario")
    ap.add_argument("--skip", action="append", default=[], help="skip steps whose name contains this text")
    args = ap.parse_args()
    SKIP.extend(args.skip)
    maxis = _find_maxis_dir(args.maxis_dir)
    if maxis is None:
        raise SystemExit("SimCity 4 install not found; pass --maxis-dir")
    raise SystemExit(min(run(maxis, args.keep_open), 255))


if __name__ == "__main__":
    main()
