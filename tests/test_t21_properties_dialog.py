"""T21 Properties, Copy T21, T21s per Tile and the network tile picker."""

import dataclasses
from types import SimpleNamespace

from sc4pimx import translation
from sc4pimx.SC4T21Data import FLIP_FLIPPED_ONLY, PROBLEM_NO_WEALTHS, PROBLEM_NO_ZONES, ZONE_GROUPS, ZONES, t21_problems
from sc4pimx.T21PropertiesDlg import T21PropertiesDialog


def _properties_dialog(tmp_path, zones=(), wealths=()):
    """T21 Properties of a T21 for tile 0x4B00, with only *zones* and *wealths* checked."""
    import wx

    global _APP
    _APP = wx.App.Get() or wx.App(False)
    vdat, source, _nb, _opened = _t21_vdat(tmp_path)
    dlg = T21PropertiesDialog(None, source.entry.exemplar, vdat)
    for z, cb in dlg.zone_checks.items():
        cb.SetValue(z in zones)
    for w, cb in dlg.wealth_checks.items():
        cb.SetValue(w in wealths)
    return dlg


def test_cleared_zones_and_wealths_stay_empty(tmp_path):
    dlg = _properties_dialog(tmp_path)
    try:
        cfg = dlg.get_config()
    finally:
        dlg.Destroy()
    assert cfg.zones == () and cfg.wealths == ()
    assert PROBLEM_NO_ZONES in t21_problems(cfg)
    assert PROBLEM_NO_WEALTHS in t21_problems(cfg)


def test_checked_rules_are_written(tmp_path):
    import wx

    dlg = _properties_dialog(tmp_path, zones=(0, 1), wealths=(2,))
    try:
        for idx, cb in enumerate(dlg.rot_checks):
            cb.SetValue(idx in (0, 2))
        dlg.flip_radios[FLIP_FLIPPED_ONLY].SetValue(True)
        dlg.pattern_panel.size_choice.SetSelection(1)
        dlg.pattern_panel.size_choice.ProcessEvent(
            wx.CommandEvent(wx.wxEVT_CHOICE, dlg.pattern_panel.size_choice.GetId()))
        cfg = dlg.get_config()
    finally:
        dlg.Destroy()
    assert cfg.zones == (0, 1) and cfg.wealths == (2,)
    assert cfg.rotations == 0b0101 and cfg.flips == FLIP_FLIPPED_ONLY
    assert cfg.pattern_size == 2 and cfg.has_pattern_size_prop
    assert cfg.tile_ids == (0x4B00,)
    assert cfg.slope_kind == "none"
    assert t21_problems(cfg) == []


def test_zone_rows_cover_every_zone_value_once():
    # 0x00 unzoned to 0x0F plopped, as in the SC4 Evermore T21 tutorial.
    flat = [z for group in ZONE_GROUPS for z in group]
    assert sorted(flat) == list(range(16))
    assert len(translation.LEXT21ZoneGroups) == len(ZONE_GROUPS)
    assert len(translation.LEXT21ZoneLabels) == len(translation.LEXT21ZoneCodes) == len(ZONES) == 16
    assert [z.code for z in ZONES] == list(range(16))
    # Zone 0x07 is agriculture and 0x0F is plopped buildings, as in cISC4ZoneManager::ZoneType.
    assert translation.LEXT21ZoneCodes[7] == "Ag" and translation.LEXT21ZoneCodes[15] == "Plopped"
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
            self.wins = True

        def ShowModal(self):
            return wx.ID_OK

        def Destroy(self):
            seen["destroyed"] = True

    monkeypatch.setattr(T21ManagerDlg, "CopyT21Dlg", FakeCopy)
    vdat = SimpleNamespace(maxis_folder=None, TGIIndex={(0x6534284A, 0x10, 5): None}, allEntries=[], cohorts=[])
    monkeypatch.setattr(SC4PIMApp, "allocate_unique_t21_iid", lambda v, gid: 6)
    choice = SC4PIMApp._ask_t21_copy(None, vdat, "P", name="T21 0x00004B00", src_path="", gid=0x10, modes=("new",))
    assert choice == ("new", "p.dat", 7, "T21 0x00004B00", True)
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


def test_the_instance_id_of_a_copy_with_the_same_id_is_the_id_of_the_source():
    from sc4pimx.T21ManagerDlg import COPY_OVERRIDE, COPY_REMOVE, COPY_VARIANT

    dlg = _copy_dialog((COPY_OVERRIDE, COPY_VARIANT, COPY_REMOVE), src_iid=0x6ABECEDA)
    try:
        assert dlg.iid_ctrl.GetValue() == "0x6ABECEDA" and not dlg.iid_ctrl.IsEnabled()
        dlg._set_mode(COPY_VARIANT)
        assert dlg.iid_ctrl.GetValue() == "0x00000007" and dlg.iid_ctrl.IsEnabled()
        dlg.iid_ctrl.SetValue("0x00000123")
        dlg._set_mode(COPY_REMOVE)
        assert dlg.iid_ctrl.GetValue() == "0x6ABECEDA"
        dlg._set_mode(COPY_VARIANT)
        assert dlg.iid_ctrl.GetValue() == "0x00000123"  # the typed ID stays
    finally:
        dlg.Destroy()


def test_a_copy_goes_only_in_a_file_that_the_game_loads():
    from sc4pimx.T21ManagerDlg import COPY_NEW, copy_path_problem

    never = lambda path: False  # noqa: E731
    assert copy_path_problem(COPY_NEW, "P/Lamps", "", never) == translation.LEXT21CopyNotGameFile
    assert copy_path_problem(COPY_NEW, "P/Lamps.txt", "", never) == translation.LEXT21CopyNotGameFile
    assert copy_path_problem(COPY_NEW, "P/Lamps.DAT", "", never) is None
    assert copy_path_problem(COPY_NEW, "P/Lamps.SC4Lot", "", never) is None


def test_load_order_follows_the_scan_of_the_folders(tmp_path):
    import os

    from sc4pimx.SC4PIMApp import load_order_key

    plugins, nam = str(tmp_path / "Plugins"), str(tmp_path / "Plugins" / "NAM")
    jobs = [("file", str(tmp_path / "SimCity_1.dat"), False), ("folder", plugins, False), ("folder", nam, True)]
    order = [
        str(tmp_path / "SimCity_1.dat"),
        os.path.join(plugins, "zzz_Override.dat"),
        os.path.join(nam, "b.dat"),
        os.path.join(nam, "Z", "a.dat"),
        os.path.join(nam, "Z", "z", "a.dat"),
    ]
    keys = [load_order_key(path, jobs) for path in order]
    assert None not in keys and keys == sorted(keys)
    # The Plugins folder is scanned without its subfolders.
    assert load_order_key(os.path.join(plugins, "Other", "a.dat"), jobs) is None
    assert load_order_key(str(tmp_path / "elsewhere.dat"), jobs) is None


def test_a_copy_with_the_same_id_that_loads_first_is_flagged(monkeypatch, tmp_path):
    import os

    import wx

    from sc4pimx import T21ManagerDlg
    from sc4pimx.T21ManagerDlg import COPY_OVERRIDE, COPY_VARIANT

    shown = []
    monkeypatch.setattr(T21ManagerDlg.wx, "MessageBox", lambda *a: shown.append(a[0]))
    order = {"a.dat": 1, "rhw.dat": 2, "zzzz.dat": 3}
    dlg = _copy_dialog((COPY_OVERRIDE, COPY_VARIANT), name="Lamps", src_path=str(tmp_path / "rhw.dat"),
                       load_key=lambda path: order.get(os.path.basename(path)), winner_path="rhw.dat")
    try:
        def ok(path):
            picker = dlg.file_picker
            picker.SetPath(str(tmp_path / path))
            picker.ProcessEvent(wx.FileDirPickerEvent(wx.wxEVT_FILEPICKER_CHANGED, picker, picker.GetId(),
                                                      picker.GetPath()))
            dlg.ProcessEvent(wx.CommandEvent(wx.wxEVT_BUTTON, wx.ID_OK))
            return dlg.path, dlg.wins, dlg.file_note.GetLabel()

        assert ok("a.dat") == (str(tmp_path / "a.dat"), False, translation.LEXT21CopyLoadsFirst)
        assert ok("zzzz.dat")[1:] == (True, translation.LEXT21CopyFileNew)
        dlg.path = ""
        assert ok("unscanned.dat")[0] == ""
        assert shown == [translation.LEXT21CopyNotLoaded]
    finally:
        dlg.Destroy()


def _t21_vdat(tmp_path):
    """A VirtualDat with one T21 for tile 0x4B00 in rhw.dat, and a notebook fake that records the open tabs."""
    from conftest import make_exemplar_entry, make_vdat

    from sc4pimx.SC4T21Data import (
        EXEMPLAR_TYPE_ID,
        EXEMPLAR_TYPE_T21,
        PROP_EXEMPLAR_NAME,
        PROP_EXEMPLAR_TYPE,
        PROP_NETWORK_TILE_ID,
        T21_GROUP_ID,
    )

    vdat = make_vdat()
    entry, _ex = make_exemplar_entry(
        vdat, (EXEMPLAR_TYPE_ID, T21_GROUP_ID, 0x1001),
        [(PROP_EXEMPLAR_TYPE, [EXEMPLAR_TYPE_T21]), (PROP_EXEMPLAR_NAME, ["Lamps"]), (PROP_NETWORK_TILE_ID, [0x4B00])],
        file_name=str(tmp_path / "rhw.dat"))
    vdat.addEntries([entry], None, False, False)
    source = vdat.AddT21Entry(entry, release_exemplar=False)
    opened = []
    frame = SimpleNamespace(listItemsCat=None, tree=SimpleNamespace(RefreshCounts=lambda: None))
    nb = SimpleNamespace(parent=frame, AddNewDesc=lambda d, *a: opened.append(d),
                         RefreshOpenDescriptor=lambda d, v: None)
    return vdat, source, nb, opened


def test_remove_copy_replaces_the_t21_and_leaves_its_tile(tmp_path):
    from sc4pimx.SC4PIMApp import publish_new_t21_entry
    from sc4pimx.SC4T21Data import COPY_REMOVE, T21_CATEGORY_ID, build_t21_copy

    vdat, source, nb, opened = _t21_vdat(tmp_path)
    entry, _ex = build_t21_copy(COPY_REMOVE, source.entry, vdat, str(tmp_path / "zzz_Remove.dat"))

    removal = publish_new_t21_entry(nb, vdat, entry, is_override=True)

    assert vdat.getEntry(*source.tgi) is entry
    assert source.is_shadowed and vdat.t21ShadowedDescriptors == [source]
    assert vdat.t21Descriptors == [removal] and vdat.t21TileIndex == {}
    assert {id(d) for d in vdat.categories[T21_CATEGORY_ID].descriptors} == {id(source), id(removal)}
    assert opened == [removal]


def test_a_same_id_copy_that_loads_first_is_listed_as_shadowed(tmp_path):
    from sc4pimx.SC4PIMApp import publish_new_t21_entry
    from sc4pimx.SC4T21Data import COPY_OVERRIDE, build_t21_copy

    vdat, source, nb, opened = _t21_vdat(tmp_path)
    entry, _ex = build_t21_copy(COPY_OVERRIDE, source.entry, vdat, str(tmp_path / "a_Override.dat"))

    copy = publish_new_t21_entry(nb, vdat, entry, is_override=True, shadowed=True)

    assert vdat.getEntry(*source.tgi) is source.entry
    assert not source.is_shadowed and copy.is_shadowed
    assert vdat.t21TileIndex == {0x4B00: [source]} and vdat.t21ShadowedDescriptors == [copy]
    assert entry in vdat.LoadedEntriesOfFile(entry.fileName)
    assert opened == [copy]


def test_copy_t21_writes_the_copy_of_the_chosen_kind(monkeypatch):
    from sc4pimx import SC4PIMApp as App
    from sc4pimx.SC4T21Data import COPY_COMPLEMENT, COPY_OVERRIDE, COPY_REMOVE, COPY_VARIANT

    built, published = [], []
    source = SimpleNamespace(name="Lamps", fileName="rhw.dat", tgi=(1, 2, 3), entry="source entry")
    page = SimpleNamespace(virtual_dat=None, parent=SimpleNamespace(parent=SimpleNamespace(rootFolder="P")),
                           _maxis_folder=lambda: None,
                           _publish_new_t21_entry=lambda e, **kw: published.append(kw) or "desc")
    monkeypatch.setattr(App, "build_t21_copy",
                        lambda mode, src, vdat, path, new_iid=None, **kw: built.append((mode, src, new_iid)) or
                        ("entry", None))
    for mode, wins in ((COPY_OVERRIDE, True), (COPY_REMOVE, False), (COPY_VARIANT, True), (COPY_COMPLEMENT, True)):
        monkeypatch.setattr(App, "_ask_t21_copy", lambda *a, m=mode, w=wins, **kw: (m, "out.dat", 9, "Lamps", w))
        assert App.NoteBookPanel.copy_t21(page, source) == "desc"

    assert [m for m, _src, _iid in built] == [COPY_OVERRIDE, COPY_REMOVE, COPY_VARIANT, COPY_COMPLEMENT]
    assert all(src == "source entry" and iid == 9 for _m, src, iid in built)
    assert published == [
        {"is_override": True, "shadowed": False, "open_tab": True},
        {"is_override": True, "shadowed": True, "open_tab": True},
        {"is_override": False, "shadowed": False, "open_tab": True},
        {"is_override": False, "shadowed": False, "open_tab": True},
    ]


def test_the_tile_picker_forgets_a_tile_that_a_filter_hides():
    import wx

    from sc4pimx.T21ManagerDlg import NetworkTilePickerDlg

    global _APP
    _APP = wx.App.Get() or wx.App(False)
    tiles = [SimpleNamespace(tile_id=tid, kind=kind, has_sc4path=False, t21_count=0, source_file="a.dat")
             for tid, kind in ((0x4B00, "fsh"), (0x5000, "s3d"))]
    resolver = SimpleNamespace(list_browseable_tiles=lambda: tiles,
                               get_tile_thumbnail_pil=lambda *a, **kw: None)
    dlg = NetworkTilePickerDlg(None, SimpleNamespace(GetNetworkTileResolver=lambda: resolver), 0x4B00)
    try:
        def show_kind(index):
            dlg.kind_choice.SetSelection(index)
            dlg.kind_choice.ProcessEvent(wx.CommandEvent(wx.wxEVT_CHOICE, dlg.kind_choice.GetId()))

        show_kind(1)  # flat tiles: 0x4B00 stays
        assert dlg.selected_tile_id == 0x4B00 and dlg.FindWindow(wx.ID_OK).IsEnabled()
        show_kind(2)  # models: 0x4B00 is hidden
        assert dlg.selected_tile_id is None and not dlg.FindWindow(wx.ID_OK).IsEnabled()
    finally:
        dlg.Destroy()


def test_a_broken_t21_with_more_tile_ids_counts_once():
    from sc4pimx.SC4T21Data import T21Config, T21Desc
    from sc4pimx.T21ManagerDlg import build_tile_rows, t21s_with_errors

    broken = T21Desc.__new__(T21Desc)
    for field in dataclasses.fields(T21Config):
        setattr(broken, field.name, field.default)
    broken.name, broken.tile_ids, broken.zones, broken.is_shadowed = "Broken", (1, 2, 3, 4), (), False
    broken.entry = SimpleNamespace(fileName="a.dat")
    vdat = SimpleNamespace(t21TileIndex={tid: [broken] for tid in broken.tile_ids}, t21ShadowedDescriptors=())
    rows = build_tile_rows(vdat)

    assert len(rows) == 4 and all(row.errors == 1 for row in rows)
    assert t21s_with_errors(rows) == 1


def test_a_filter_keystroke_does_not_analyse_the_tile_again(monkeypatch, tmp_path):
    import wx

    from sc4pimx import T21ManagerDlg

    global _APP
    _APP = wx.App.Get() or wx.App(False)
    vdat, source, _nb, _opened = _t21_vdat(tmp_path)
    vdat.RegisterT21Descriptor(source)
    calls = []
    for name in ("analyze_tile_conflicts", "pattern_claims"):
        real = getattr(T21ManagerDlg, name)
        monkeypatch.setattr(T21ManagerDlg, name, lambda *a, _n=name, _f=real, **kw: calls.append(_n) or _f(*a, **kw))
    dlg = T21ManagerDlg.ConflictInspectorDlg(None, vdat)
    try:
        assert dlg.t21_list.GetItemCount() == 1
        calls.clear()
        dlg.search.SetValue("4b00")
        assert dlg.t21_list.GetItemCount() == 1
        assert calls.count("analyze_tile_conflicts") == 0 and calls.count("pattern_claims") <= 1
    finally:
        dlg.Destroy()


def test_t21s_per_tile_sorts_both_lists_by_a_column_click(tmp_path):
    import wx

    from sc4pimx import T21ManagerDlg
    from sc4pimx.SC4T21Data import STATUS_BASE, STATUS_PLUGIN

    global _APP
    _APP = wx.App.Get() or wx.App(False)
    vdat, source, _nb, _opened = _t21_vdat(tmp_path)
    vdat.RegisterT21Descriptor(source)
    dlg = T21ManagerDlg.ConflictInspectorDlg(None, vdat)
    try:
        def click(ctrl, col):
            evt = wx.ListEvent(wx.wxEVT_LIST_COL_CLICK, ctrl.GetId())
            evt.SetEventObject(ctrl)
            evt.SetColumn(col)
            ctrl.GetEventHandler().ProcessEvent(evt)

        row = dlg.tile_list.rows[0]
        more = [dataclasses.replace(row, tile_id=0x10), dataclasses.replace(row, tile_id=0x30)]
        dlg._rows = [row, *more]
        dlg._apply_filter(0x10)
        click(dlg.tile_list, 0)
        assert [r.tile_id for r in dlg.tile_list.rows] == sorted(r.tile_id for r in dlg._rows)
        click(dlg.tile_list, 0)
        assert [r.tile_id for r in dlg.tile_list.rows] == sorted((r.tile_id for r in dlg._rows), reverse=True)
        assert dlg._selected_tile_id() == 0x10  # the selected tile stays selected

        class _T21(SimpleNamespace):
            __hash__ = object.__hash__
            __eq__ = object.__eq__

        def t21(name, status):
            return _T21(name=name, status=status, fileName="/p/%s.dat" % name)

        often, never, rare = t21("b", STATUS_PLUGIN), t21("a", STATUS_BASE), t21("c", STATUS_BASE)
        dlg._descs, dlg._odds, dlg._problems = [often, never, rare], {often: 2, rare: 5}, {}
        dlg._fill_t21_list(rare)
        click(dlg.t21_list, 0)  # Name
        assert dlg._descs == [never, often, rare] and dlg._selected_t21() is rare
        assert [dlg.t21_list.GetItemText(i) for i in range(3)] == ["a", "b", "c"]
        click(dlg.t21_list, 1)  # Picked: Never comes last
        assert dlg._descs == [often, rare, never]
    finally:
        dlg.Destroy()


def test_open_in_t21_editor_closes_t21s_per_tile_before_it_opens_the_t21(monkeypatch, tmp_path):
    import wx

    from sc4pimx import T21ManagerDlg

    global _APP
    _APP = wx.App.Get() or wx.App(False)
    vdat, source, _nb, _opened = _t21_vdat(tmp_path)
    vdat.RegisterT21Descriptor(source)
    events = []
    dlg = T21ManagerDlg.ConflictInspectorDlg(None, vdat, on_open_t21=lambda d: events.append(("open", d)))

    def modal(_self):
        dlg._on_open(None)  # the user clicks Open in T21 Editor
        return events.append("closed") or wx.ID_OPEN

    monkeypatch.setattr(wx.Dialog, "ShowModal", modal)
    monkeypatch.setattr(dlg, "EndModal", lambda code: events.append(("end", code)))
    try:
        assert dlg.ShowModal() == wx.ID_OPEN
        assert events == [("end", wx.ID_OPEN), "closed", ("open", source)]
    finally:
        dlg.Destroy()


def test_a_tile_id_edit_in_the_property_table_moves_the_t21_to_the_new_tile(tmp_path):
    from sc4pimx.SC4DatTools import CreateAProp
    from sc4pimx.SC4PIMApp import NoteBookPanel
    from sc4pimx.SC4T21Data import PROP_NETWORK_TILE_ID

    vdat, source, _nb, _opened = _t21_vdat(tmp_path)
    vdat.RegisterT21Descriptor(source)
    refreshed = []
    page = SimpleNamespace(descriptor=source, exemplar=source.entry.exemplar, virtual_dat=vdat,
                           lotEditorWin=SimpleNamespace(RefreshT21State=lambda: refreshed.append(True)))
    page.exemplar.AddTextProp(CreateAProp(vdat.properties[PROP_NETWORK_TILE_ID], [0x5000]))

    NoteBookPanel._refresh_t21_rules(page)

    assert source.tile_ids == (0x5000,) and vdat.t21TileIndex == {0x5000: [source]}
    assert refreshed == [True]


def test_a_tile_thumbnail_that_fails_is_logged_and_not_asked_again(caplog):
    import logging

    import wx

    from sc4pimx.T21ManagerDlg import _LazyTileGrid

    global _APP
    _APP = wx.App.Get() or wx.App(False)
    calls = []

    def broken(tile_id, **_kw):
        calls.append(tile_id)
        raise ValueError("bad FSH")

    frame = wx.Frame(None)
    grid = _LazyTileGrid(frame, SimpleNamespace(get_tile_thumbnail_pil=broken), None, None)
    try:
        with caplog.at_level(logging.WARNING):
            grid._request_thumb(0x4B00)
            grid._executor.shutdown(wait=True)
            wx.GetApp().ProcessPendingEvents()
            grid._request_thumb(0x4B00)
        assert calls == [0x4B00]
        assert any("0x00004B00" in r.getMessage() for r in caplog.records)
    finally:
        frame.Destroy()


def test_ok_without_a_change_leaves_the_t21_as_it_is(tmp_path):
    import wx

    global _APP
    _APP = wx.App.Get() or wx.App(False)
    vdat, source, _nb, _opened = _t21_vdat(tmp_path)
    exemplar = source.entry.exemplar
    before = [(p.id, p.ToStr()) for p in exemplar.props]
    dlg = T21PropertiesDialog(None, exemplar, vdat)
    try:
        assert not dlg.apply_to_exemplar()
        assert [(p.id, p.ToStr()) for p in exemplar.props] == before

        dlg.wealth_checks[3].SetValue(not dlg.wealth_checks[3].IsChecked())
        assert dlg.apply_to_exemplar()
        assert [(p.id, p.ToStr()) for p in exemplar.props] != before
    finally:
        dlg.Destroy()


def test_a_read_only_t21_has_no_enabled_control(tmp_path):
    import wx

    global _APP
    _APP = wx.App.Get() or wx.App(False)
    vdat, source, _nb, _opened = _t21_vdat(tmp_path)
    dlg = T21PropertiesDialog(None, source.entry.exemplar, vdat, read_only=True)
    try:
        def controls(window):
            for child in window.GetChildren():
                yield child
                yield from controls(child)

        editable = (wx.CheckBox, wx.RadioButton, wx.TextCtrl, wx.Choice, wx.AnyButton)
        enabled = [c for c in controls(dlg) if isinstance(c, editable) and c.IsEnabled()]
        # The variation choice only changes the preview.
        assert enabled == [dlg.var_choice, dlg.FindWindow(wx.ID_CANCEL)]
    finally:
        dlg.Destroy()


def test_a_read_only_t21_tells_why_and_can_ask_for_a_copy(tmp_path):
    import wx

    from sc4pimx.translation import LEXT21ReadOnlyBaseBar

    global _APP
    _APP = wx.App.Get() or wx.App(False)
    vdat, source, _nb, _opened = _t21_vdat(tmp_path)
    dlg = T21PropertiesDialog(None, source.entry.exemplar, vdat, read_only=True,
                              read_only_reason=LEXT21ReadOnlyBaseBar, can_copy=True)
    try:
        assert dlg.read_only_lbl.GetLabel().replace("\n", " ") == LEXT21ReadOnlyBaseBar
        assert dlg.FindWindow(wx.ID_OK) is None and dlg.FindWindow(wx.ID_CANCEL) is not None
        assert dlg.copy_btn.IsEnabled() and not dlg.copy_requested
        ended = []
        dlg.EndModal = ended.append
        dlg._on_copy(None)
        assert dlg.copy_requested and ended == [wx.ID_CANCEL]
    finally:
        dlg.Destroy()

    dlg = T21PropertiesDialog(None, source.entry.exemplar, vdat, read_only=True)
    try:
        assert not hasattr(dlg, "copy_btn") and not hasattr(dlg, "read_only_lbl")
    finally:
        dlg.Destroy()


def test_ok_removes_tile_id_0_without_other_changes(tmp_path):
    import wx

    from sc4pimx.SC4DatTools import CreateAProp
    from sc4pimx.SC4T21Data import PROP_NETWORK_TILE_ID

    global _APP
    _APP = wx.App.Get() or wx.App(False)
    vdat, source, _nb, _opened = _t21_vdat(tmp_path)
    exemplar = source.entry.exemplar
    exemplar.AddTextProp(CreateAProp(vdat.properties[PROP_NETWORK_TILE_ID], [0x4B00, 0]))
    dlg = T21PropertiesDialog(None, exemplar, vdat)
    try:
        assert dlg.apply_to_exemplar()
    finally:
        dlg.Destroy()
    assert list(exemplar.GetProp(PROP_NETWORK_TILE_ID)) == [0x4B00]
