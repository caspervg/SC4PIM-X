import dataclasses
from types import SimpleNamespace

from sc4pimx import SC4PIMApp as App
from sc4pimx.SC4PIMApp import SC4NoteBook


class FakeEditor:
    made = []

    def __init__(self, parent, _id, title, size):
        FakeEditor.made.append(self)
        self.title, self.size = title, size
        self.raised = 0
        self.closed = False
        self.is_t21 = False

    def __bool__(self):
        return not self.closed

    def Display(self, exemplar, _vdat):
        self.exemplar = exemplar
        self.is_t21 = True

    def Show(self):
        pass

    def Raise(self):
        self.raised += 1

    def IsIconized(self):
        return False

    def IsBeingDeleted(self):
        return False

    def Close(self, _force=False):
        self.closed = True


def _page(desc):
    return SimpleNamespace(descriptor=desc, exemplar=desc.exemplar, virtual_dat=None, lotEditorWin=None)


def _notebook(page):
    return SimpleNamespace(GetCurrentPage=lambda: page, AddNewDesc=lambda *a: page)


def test_a_second_open_raises_the_t21_editor_of_the_tab(monkeypatch):
    monkeypatch.setattr(App, "LotEditorWin", FakeEditor)
    FakeEditor.made = []
    desc = SimpleNamespace(name="T21", exemplar=object())
    page = _page(desc)
    nb = _notebook(page)

    first = SC4NoteBook.open_t21_editor(nb, desc, None)
    second = SC4NoteBook.open_t21_editor(nb, desc, None)

    assert second is first
    assert FakeEditor.made == [first]
    assert first.raised == 1
    assert first.size == App.T21_EDITOR_SIZE


def test_an_editor_of_another_exemplar_closes_before_a_new_one_opens(monkeypatch):
    monkeypatch.setattr(App, "LotEditorWin", FakeEditor)
    FakeEditor.made = []
    desc = SimpleNamespace(name="T21", exemplar=object())
    page = _page(desc)
    old = FakeEditor(page, -1, "", None)
    old.Display(object(), None)
    page.lotEditorWin = old

    editor = SC4NoteBook.open_t21_editor(_notebook(page), desc, None)

    assert old.closed
    assert editor is not old and page.lotEditorWin is editor


def test_a_tab_that_shows_another_item_closes_its_editor():
    editor = FakeEditor(None, -1, "", None)
    panel = SimpleNamespace(
        lotEditorWin=editor, UndoInCaseModified=lambda: None, FillTheList=lambda: None,
        listProperties=SimpleNamespace(DeleteAllItems=lambda: None),
    )
    panel._close_editor = lambda: App.NoteBookPanel._close_editor(panel)
    other = SimpleNamespace(exemplar=object())

    App.NoteBookPanel.Change(panel, other)

    assert editor.closed and panel.lotEditorWin is None
    assert panel.exemplar is other.exemplar


def _t21_editor(monkeypatch, page_exemplar):
    from sc4pimx import SC4T21Editor as LP
    from sc4pimx.SC4LotPreview import LotEditorWin

    monkeypatch.setattr(LP, "parse_t21_config", lambda ex: None)
    monkeypatch.setattr(LP, "t21_display_name", lambda ex, entry: "New name")
    titles, refreshed = {}, []
    exemplar = SimpleNamespace(entry=None)
    nb = SimpleNamespace(currentPage=0, SetPageText=titles.__setitem__,
                         parent=SimpleNamespace(listItems=SimpleNamespace(Refresh=lambda: None)))
    page = SimpleNamespace(parent=nb, descriptor=SimpleNamespace(name="Old"),
                           exemplar=exemplar if page_exemplar is None else page_exemplar)
    nb.FindPage = lambda p: 3 if p is page else -1
    nb.rename_tab = lambda p, name: SC4NoteBook.rename_tab(nb, p, name)
    ed = SimpleNamespace(exemplar=exemplar, descPage=page, is_t21=True,
                         virtualDAT=SimpleNamespace(RefreshT21Descriptor=lambda d, ex: refreshed.append(d)))
    for name in ("_load_t21_backdrop", "_update_lot_context", "UpdateSelectionInspector", "_request_draw",
                 "UpdatePIM"):
        setattr(ed, name, lambda: None)
    ed._own_page = lambda: LotEditorWin._own_page(ed)
    ed.RefreshT21State = lambda: LotEditorWin.RefreshT21State(ed)
    LotEditorWin._t21_config_changed(ed)
    return page, titles, refreshed


def test_the_t21_editor_renames_its_own_tab(monkeypatch):
    page, titles, refreshed = _t21_editor(monkeypatch, None)

    assert titles == {3: "New name"}
    assert refreshed == [page.descriptor]


def test_the_t21_editor_does_not_change_a_tab_that_shows_another_item(monkeypatch):
    page, titles, refreshed = _t21_editor(monkeypatch, object())

    assert page.descriptor.name == "Old"
    assert titles == {} and refreshed == []


def test_the_editor_does_not_save_a_tab_that_shows_another_item(monkeypatch):
    import wx

    from sc4pimx.SC4LotPreview import LotEditorWin

    saved, shown = [], []
    monkeypatch.setattr(wx, "MessageBox", lambda *a, **k: shown.append(a[0]))
    ed = SimpleNamespace(exemplar=object(),
                         descPage=SimpleNamespace(exemplar=object(), OnSaveTab=saved.append))
    ed._own_page = lambda: LotEditorWin._own_page(ed)

    LotEditorWin.OnSaveLot(ed, None)

    assert saved == []
    assert len(shown) == 1  # the user learns that nothing was saved


def _tabs(*descs, shadowed_tabs=()):
    pages = [SimpleNamespace(is_shadowed_copy=i in shadowed_tabs) for i in range(len(descs))]
    return SimpleNamespace(descriptors=list(descs), GetPage=pages.__getitem__)


def _t21(tgi, shadowed=False):
    entry = SimpleNamespace(tgi=tgi)
    return SimpleNamespace(exemplar=SimpleNamespace(entry=entry), is_shadowed=shadowed)


def test_a_shadowed_t21_does_not_take_the_tab_of_the_override():
    override = _t21((0x6534284A, 0xA8FBD372, 7))
    shadowed = _t21((0x6534284A, 0xA8FBD372, 7), shadowed=True)
    nb = _tabs(override)

    assert SC4NoteBook._find_tab(nb, shadowed) is None
    assert SC4NoteBook._find_tab(nb, override) == 0


def test_the_override_does_not_take_the_tab_of_a_shadowed_t21():
    override = _t21((0x6534284A, 0xA8FBD372, 7))
    shadowed = _t21((0x6534284A, 0xA8FBD372, 7), shadowed=True)
    nb = _tabs(shadowed, override, shadowed_tabs=(0,))

    assert SC4NoteBook._find_tab(nb, override) == 1
    assert SC4NoteBook._find_tab(nb, shadowed) == 0


def test_only_a_base_game_t21_is_read_only():
    from sc4pimx.SC4LotPreview import LotEditorWin

    def read_only(standard):
        entry = SimpleNamespace(bStandard=standard, fileName="lhd.dat")
        ed = SimpleNamespace(exemplar=SimpleNamespace(entry=entry), virtualDAT=SimpleNamespace(maxis_folder=None),
                             _own_page=lambda: SimpleNamespace(is_shadowed_copy=True))
        return LotEditorWin._t21_is_read_only(ed)

    assert read_only(True)
    assert not read_only(False)


def test_a_read_only_t21_does_not_change(monkeypatch):
    from sc4pimx import SC4T21Editor as LP
    from sc4pimx import T21ManagerDlg
    from sc4pimx.SC4LotPreview import LotEditorWin

    written, picked = [], []
    monkeypatch.setattr(LP, "apply_t21_config", lambda *a: written.append(a))
    monkeypatch.setattr(T21ManagerDlg, "pick_network_tile", lambda *a: picked.append(a) or 0x4B00)
    ed = SimpleNamespace(_t21_is_read_only=lambda: True, _t21_config_changed=lambda: None)
    ed._t21_write_config = lambda cfg: LotEditorWin._t21_write_config(ed, cfg)

    LotEditorWin._on_t21_pick_tile(ed, None)
    LotEditorWin._t21_write_config(ed, object())

    assert written == [] and picked == []


def test_the_props_of_a_neighbouring_t21_stay_out_of_the_lot_asset_list(monkeypatch):
    import sc4pimx.SC4LotPreview as preview
    from sc4pimx.SC4LotPreview import LotEditorWin

    monkeypatch.setattr(preview, "model_viewer", lambda exemplar, vdat: None)
    prop = SimpleNamespace(name="Lamp", exemplar=SimpleNamespace(entry=SimpleNamespace(tgi=(0, 0, 0x1234))))
    flora = SimpleNamespace(name="Tree", exemplar=SimpleNamespace(entry=SimpleNamespace(tgi=(0, 0, 0x5678))))
    vdat = SimpleNamespace(categories={210746660: SimpleNamespace(descriptors=[prop]),
                                       1830116951: SimpleNamespace(descriptors=[flora])})
    row = SimpleNamespace(GetPropRange=lambda lo, hi: {lo: [1] + [0] * 11 + [0x1234], lo + 1: [4] + [0] * 11 + [0x5678]})
    ed = SimpleNamespace(virtualDAT=vdat, lotFamiliesPropID=[], lotPropDescs=[], lotEffectDescs=[], lotFloraDescs=[],
                         _propViewerByModel={}, _floraViewerByModel={}, s3DTexturesHolder=None)
    ed.LoadPropModel = lambda iid, in_lot=True: LotEditorWin.LoadPropModel(ed, iid, in_lot)
    ed.LoadFloraModel = lambda iid, in_lot=True: LotEditorWin.LoadFloraModel(ed, iid, in_lot)

    desc = SimpleNamespace(name="T21", exemplar=row)
    rows = LotEditorWin._t21_desc_props(ed, desc)

    assert [r[0][12] for r in rows] == [0x1234, 0x5678]
    assert ed.lotPropDescs == [] and ed.lotFloraDescs == []
    # An edit in another editor, or an override with the same TGI, shows at the next look.
    desc.exemplar = SimpleNamespace(GetPropRange=lambda lo, hi: {lo: [1] + [0] * 11 + [0x1234]})
    assert [r[0][12] for r in LotEditorWin._t21_desc_props(ed, desc)] == [0x1234]
    LotEditorWin.LoadPropModel(ed, 0x1234)
    assert ed.lotPropDescs == [prop]


def test_a_turn_of_the_3d_view_stays_when_the_tile_rotation_changes():
    from sc4pimx.SC4LotPreview import LotEditorWin
    from sc4pimx.SC4T21Data import t21_view_rotation

    ed = SimpleNamespace(is_t21=True, rotation2D=0, rotation3D=0, _t21_user_view_rot={"2d": 0, "3d": 0},
                         _t21_tile_rot=0, _t21_tile_flip=False, glCanvas2D=SimpleNamespace(Refresh=lambda _e: None))
    LotEditorWin._t21_sync_camera(ed)

    LotEditorWin._rotate_pane(ed, "3d", 1)
    ed._t21_tile_rot = 1
    LotEditorWin._t21_sync_camera(ed)

    assert ed.rotation3D == t21_view_rotation(1, 1, False)
    assert ed.rotation2D == t21_view_rotation(0, 1, False)


def _tile_editor(monkeypatch, picked):
    from sc4pimx import SC4T21Editor as LP
    from sc4pimx import T21ManagerDlg
    from sc4pimx.SC4LotPreview import LotEditorWin
    from sc4pimx.SC4T21Data import new_t21_config

    monkeypatch.setattr(T21ManagerDlg, "pick_network_tile", lambda *a: picked)
    monkeypatch.setattr(LP, "default_layout", lambda tid: "piece" if tid == 0x5D340100 else "single")
    resolver = SimpleNamespace(resolve=lambda tid: tid, suggest_variation_for_t21=lambda asset, wealths: 3)
    written = []
    ed = SimpleNamespace(_t21_cfg=new_t21_config((0x4B00, 0x4C00), "T21"), _t21_tile_id=0x4B00,
                         _t21_sim_base="adopted", _t21_sim_piece=(1, 0), _t21_sim_anchor=None,
                         _t21_sim_layout="run", _t21_variation=0, _t21_is_read_only=lambda: False,
                         _t21_tile_choice=SimpleNamespace(GetSelection=lambda: 0),
                         virtualDAT=SimpleNamespace(GetNetworkTileResolver=lambda: resolver),
                         _t21_write_config=written.append)
    for name in ("_t21_tid", "_t21_select_tile"):
        setattr(ed, name, getattr(LotEditorWin, name).__get__(ed))
    return ed, written


def test_a_cancelled_tile_pick_or_the_same_tile_keeps_the_adopted_neighbourhood(monkeypatch):
    from sc4pimx.SC4LotPreview import LotEditorWin

    ed, written = _tile_editor(monkeypatch, None)

    LotEditorWin._on_t21_pick_tile(ed, None)
    LotEditorWin._on_t21_tile_select(ed, None)

    assert ed._t21_sim_base == "adopted" and ed._t21_sim_layout == "run" and written == []


def test_change_tile_sets_the_layout_and_the_variation_of_the_new_tile(monkeypatch):
    from sc4pimx.SC4LotPreview import LotEditorWin

    ed, written = _tile_editor(monkeypatch, 0x5D340100)

    LotEditorWin._on_t21_pick_tile(ed, None)

    assert written[0].tile_ids == (0x5D340100, 0x4C00)
    assert ed._t21_tile_id == 0x5D340100 and ed._t21_sim_layout == "piece" and ed._t21_variation == 3
    assert ed._t21_sim_base is None and ed._t21_sim_piece is None


def _piece_editor(cells_for_turn):
    from sc4pimx.SC4LotPreview import LotEditorWin

    refreshed = []
    ed = SimpleNamespace(_t21_tile_rot=0, _t21_tile_flip=False, _t21_sim=True, _t21_sim_layout="piece",
                         _t21_sim_piece=(7, 0), _t21_sim_anchor=None, _t21_sim_base=None, _t21_tid=lambda: 0x4B00,
                         _t21_piece_cells=lambda rule, turns: cells_for_turn(turns),
                         _t21_sync_camera=lambda: None, _t21_sim_refresh=lambda: refreshed.append(True),
                         _sync_t21_bar=lambda: None, quadSelected=[])
    ed._t21_piece_turn_for = LotEditorWin._t21_piece_turn_for.__get__(ed)
    ed._t21_set_tile_state = LotEditorWin._t21_set_tile_state.__get__(ed)
    ed._t21_show_tile_state = LotEditorWin._t21_show_tile_state.__get__(ed)
    return ed, refreshed


def test_r1_in_the_puzzle_piece_layout_turns_the_piece():
    from sc4pimx.SC4LotPreview import LotEditorWin
    from sc4pimx.SC4NetworkRules import PlacedCell

    # The piece has the tile at (0, 0) in rotation 0 and at (1, 0) in rotation 2. A turn adds one to each.
    def cells(turns):
        return [PlacedCell(0, 0, 0x4B00, turns, False, [], True),
                PlacedCell(1, 0, 0x4B00, (turns + 2) % 4, False, [], True)]

    ed, refreshed = _piece_editor(cells)

    LotEditorWin._on_t21_rot_select(ed, 3)

    assert (ed._t21_tile_rot, ed._t21_sim_layout) == (3, "piece")
    assert ed._t21_sim_piece == (7, 1) and ed._t21_sim_anchor == ((7, 1), (1, 0))
    assert refreshed


def test_a_flip_that_the_piece_cannot_show_changes_to_a_single_tile():
    from sc4pimx.SC4LotPreview import LotEditorWin
    from sc4pimx.SC4NetworkRules import PlacedCell

    ed, _refreshed = _piece_editor(lambda turns: [PlacedCell(0, 0, 0x4B00, turns, False, [], True)])
    ed._t21_flip_cb = SimpleNamespace(IsChecked=lambda: True)

    LotEditorWin._on_t21_flip_toggle(ed, None)

    assert ed._t21_tile_flip and ed._t21_sim_layout == "single"


def test_a_pattern_or_variation_change_loads_only_new_tile_textures(monkeypatch):
    from sc4pimx import SC4T21Editor as LP
    from sc4pimx.SC4LotPreview import LotEditorWin

    monkeypatch.setattr(LP, "zoom_images", lambda texture: [texture])
    loads = []

    def load_texture(tid, variation):
        loads.append((tid, variation))
        return SimpleNamespace(is_overlay=False)

    resolver = SimpleNamespace(resolve=lambda tid: SimpleNamespace(fsh_entries=[1]), load_texture=load_texture)
    ed = SimpleNamespace(is_t21=True, _t21_cfg=object(), _t21_tex_keys=set(), textures={}, _t21_variation=0,
                         virtualDAT=SimpleNamespace(GetNetworkTileResolver=lambda: resolver),
                         glCanvas2D=SimpleNamespace(SetCurrent=lambda: None), Img2OGL=lambda im, alpha: 1,
                         _t21_tid=lambda: 0x4B00, _t21_tile_viewer=lambda tid: None)
    for name in ("_t21_sim_rebuild", "_t21_update_odds", "_sync_t21_bar"):
        setattr(ed, name, lambda: None)
    ed._t21_fsh_key = LotEditorWin._t21_fsh_key.__get__(ed)

    LotEditorWin._load_t21_backdrop(ed)
    LotEditorWin._load_t21_backdrop(ed)
    ed._t21_variation = 1
    LotEditorWin._load_t21_backdrop(ed)
    ed._t21_variation = 0
    LotEditorWin._load_t21_backdrop(ed)

    assert loads == [(0x4B00, 0), (0x4B00, 1)]
    assert ed._t21_tex_key == ("t21_fsh", 0x4B00, 0)


def test_the_neighbour_props_follow_the_layer_toggles():
    from sc4pimx.SC4LotPreview import LAYER_FLORA, MODE_DISPLAY_FULL, MODE_PROP_ONLY, LotEditorWin

    prop, flora = [1] + [0] * 12, [4] + [0] * 12
    ed = SimpleNamespace(modeDisplay=MODE_DISPLAY_FULL, visibleLayers2D={}, visibleLayers3D={LAYER_FLORA: False},
                         props=[prop], floras=[flora], propViewers=["p"], floraViewers=["f"],
                         _default_visible_layers=dict)
    for name in ("_is_layer_visible", "_lot_objects_visible"):
        setattr(ed, name, getattr(LotEditorWin, name).__get__(ed))
    neighbour = SimpleNamespace(live=False, props=[(prop, "p"), (flora, "f")])
    live = SimpleNamespace(live=True, props=None)

    assert LotEditorWin._t21_sim_objects(ed, neighbour, "3d") == [(prop, "p")]
    assert LotEditorWin._t21_sim_objects(ed, live, "2d") == [(prop, "p"), (flora, "f")]
    ed.modeDisplay &= ~MODE_PROP_ONLY
    assert LotEditorWin._t21_sim_objects(ed, neighbour, "2d") == [(flora, "f")]


class _Widget:
    """A wx control that keeps the last value of each call."""

    def __init__(self):
        self.calls = {}

    def __getattr__(self, name):
        if name.startswith("__"):
            raise AttributeError(name)
        return lambda *args, **kwargs: self.calls.__setitem__(name, args)


def _bar_editor(cfg, sim=False):
    from sc4pimx.SC4LotPreview import LotEditorWin

    w = _Widget
    ed = SimpleNamespace(
        is_t21=True, _t21_cfg=cfg, _t21_tile_id=None, _t21_tile_rot=0, _t21_tile_flip=False, _t21_variation=0,
        _t21_tile_asset=None, _t21_show_paths=True, _t21_show_sidewalks=True, _t21_odds_label="", _t21_odds_tip="",
        _t21_sim=sim, _t21_sim_variation=sim, _t21_sim_layout="single", _t21_sim_sides=[(1, 1), (1, 1)], _t21_sim_origin=[0, 0],
        _t21_sim_piece=None, _t21_sim_text="", _t21_piece_options=lambda: [], _t21_is_read_only=lambda: False,
        _own_page=lambda: SimpleNamespace(copy_t21=None),
        _t21_tile_choice=w(), _t21_rot_btns=[w() for _ in range(4)], _t21_rot_fonts=(None, None), _t21_flip_cb=w(),
        _t21_var_choice=w(), _t21_paths_cb=w(), _t21_sidewalks_cb=w(), _t21_conflicts_btn=w(),
        _t21_complement_btn=w(), t21Bar=w(), _t21_sim_cb=w(), _t21_sim_ctrls=[], _t21_layout_choice=w(),
        _t21_side_ctrls=[], _t21_origin_spins=[], _t21_piece_choice=w(), _t21_ring_btn=w(), _t21_pick_btn=w(),
        _t21_pattern_panel=w(), _t21_sim_lbl=w(), t21Panel=w(),
    )
    ed._t21_show_sim_text = lambda: None
    for name in ("_t21_tid", "_t21_variations", "_sync_t21_read_only_bar"):
        setattr(ed, name, getattr(LotEditorWin, name).__get__(ed))
    LotEditorWin._sync_t21_bar(ed)
    return ed


def test_the_complement_button_hides_for_a_pattern_size_of_zero():
    import dataclasses

    from sc4pimx.SC4T21Data import new_t21_config

    cfg = dataclasses.replace(new_t21_config((0x4B00,), "T21"), pattern=(1, 2, 4, 8))

    assert _bar_editor(cfg)._t21_complement_btn.calls["Show"] == (True,)
    assert _bar_editor(dataclasses.replace(cfg, pattern_size=0))._t21_complement_btn.calls["Show"] == (False,)


def test_the_sidewalks_checkbox_shows_only_with_the_neighbouring_tiles():
    from sc4pimx.SC4T21Data import new_t21_config

    cfg = new_t21_config((0x4B00,), "T21")

    assert _bar_editor(cfg, sim=False)._t21_sidewalks_cb.calls["Show"] == (False,)
    assert _bar_editor(cfg, sim=True)._t21_sidewalks_cb.calls["Show"] == (True,)


def test_display_ends_the_busy_cursor_when_the_t21_setup_raises(monkeypatch):
    import pytest

    import sc4pimx.SC4LotPreview as preview

    cursor = []
    monkeypatch.setattr(preview.wx, "BeginBusyCursor", lambda: cursor.append("busy"))
    monkeypatch.setattr(preview.wx, "EndBusyCursor", lambda: cursor.append("end"))

    def fail(*_args):
        raise ValueError("bad RUL0")

    ed = SimpleNamespace(_exemplar_lot_size=lambda: (1, 1), _t21_display=fail, _release_t21_gl_textures=lambda: None)
    for name in ("_apply_preview_night_mode", "_update_temporal_controls", "PreCache", "_update_undo_buttons"):
        setattr(ed, name, lambda: None)

    with pytest.raises(ValueError):
        preview.LotEditorWin.Display(ed, SimpleNamespace(IsT21=lambda: True), None)

    assert cursor == ["busy", "end"]


def test_a_path_overlay_error_warns_once_for_each_tile(caplog):
    import logging

    from sc4pimx.SC4LotPreview import LotEditorWin

    def fail(*_args):
        raise ValueError("bad path")

    ed = SimpleNamespace(_t21_path_errors=set())
    with caplog.at_level(logging.DEBUG, logger="sc4pimx.SC4T21Editor"):
        for _ in range(3):
            LotEditorWin._t21_draw_path_overlay(ed, fail, [0] * 7 + [0x4B00, {}])

    assert [r.levelno for r in caplog.records] == [logging.WARNING, logging.DEBUG, logging.DEBUG]


def test_a_neighbour_editor_keeps_the_world_of_the_first_editor():
    from sc4pimx.SC4LotPreview import LotEditorWin
    from sc4pimx.SC4T21Editor import SimBase

    def editor():
        ed = SimpleNamespace(_t21_cfg=SimpleNamespace(tile_ids=(0x4B00,)), _t21_tile_id=0x4B00, _t21_tile_rot=1,
                             _t21_tile_flip=False, _t21_sim=False, _t21_sim_layout="run", _t21_sim_piece=None,
                             _t21_sim_anchor=None, _t21_sim_base=None, _t21_sim_sides=[(1, 1), (1, 1)],
                             _t21_sim_seed=0, _t21_sim_origin=[0, 0], quadSelected=[])
        for name in ("_t21_sync_camera", "_load_t21_backdrop", "_update_lot_context", "_request_draw"):
            setattr(ed, name, lambda: None)
        for name in ("_t21_tid", "_t21_world_base", "_t21_set_tile_state"):
            setattr(ed, name, getattr(LotEditorWin, name).__get__(ed))
        return ed

    def step(to, frm, **cell):
        LotEditorWin.t21_adopt_neighbourhood(to, LotEditorWin._t21_neighbourhood(frm, SimpleNamespace(**cell)))

    first, second, third = editor(), editor(), editor()
    step(second, first, dx=1, dz=0, tile=0x4B00, rotation=3, flipped=True)
    step(third, second, dx=0, dz=2, tile=0x4B00, rotation=1, flipped=False)

    assert third._t21_sim_base == SimBase(0x4B00, 1, False, None, (1, 2))
    assert (second._t21_tile_rot, second._t21_tile_flip) == (3, True)
    assert second._t21_sim_origin == [1, 0] and third._t21_sim_origin == [1, 2]


def test_editor_switches_to_a_neighbour_in_place(monkeypatch):
    import wx

    from sc4pimx.SC4LotPreview import LotEditorWin

    def t21(iid, modified=False):
        entry = SimpleNamespace(tgi=(0x6534284A, 0x89AC5643, iid), fileName="C:/Plugins/b.dat")
        ex = SimpleNamespace(entry=entry, modified=modified)
        return SimpleNamespace(exemplar=ex, entry=entry, name="T21 %X" % iid, is_shadowed=False)

    a, b = t21(1, modified=True), t21(2)
    calls = []
    nb = SimpleNamespace(descriptors=[a], currentPage=None, FindPage=lambda p: 0, GetPage=lambda i: page,
                         _find_tab=lambda d: 0 if d is nb.descriptors[0] else None, ChangeSelection=calls.append,
                         ReplaceCurrentPage=lambda d, v: nb.descriptors.__setitem__(0, d), RestorePage=calls.append)
    page = SimpleNamespace(parent=nb, descriptor=a, OnSaveTab=calls.append, bSave=SimpleNamespace(Enable=calls.append))
    editor = SimpleNamespace(exemplar=a.exemplar, virtualDAT=SimpleNamespace(maxis_folder="C:/Maxis"),
                             _own_page=lambda: page, _t21_neighbourhood=lambda c: ("hood", c.dx),
                             SetTitle=calls.append, Display=lambda ex, vdat: calls.append(ex),
                             t21_adopt_neighbourhood=calls.append)
    editor._t21_show_desc = LotEditorWin._t21_show_desc.__get__(editor)
    cell = SimpleNamespace(live=False, pick=b, dx=1, dz=0, tile=0x5D540000, rotation=1, flipped=False)

    monkeypatch.setattr(wx, "MessageBox", lambda *a, **k: wx.CANCEL)
    LotEditorWin._t21_switch_to(editor, SimpleNamespace(**{**vars(cell), "pick": a}))
    assert calls == [("hood", 1)]  # the same T21: only the view moves
    calls.clear()
    LotEditorWin._t21_switch_to(editor, cell)
    assert calls == [] and nb.descriptors == [a]  # Cancel keeps the unsaved T21

    monkeypatch.setattr(wx, "MessageBox", lambda *a, **k: wx.NO)  # discard the edits
    LotEditorWin._t21_switch_to(editor, cell)
    assert nb.descriptors == [b] and b.exemplar in calls
    assert calls[-1] == ("hood", 1)  # the same world, seen from the neighbour
    assert page.lotEditorWin is editor  # the tab keeps this editor


def _read_only_editor(read_only, shadowed=False):
    from sc4pimx.SC4LotPreview import LotEditorWin
    from sc4pimx.SC4T21Data import new_t21_config

    page = SimpleNamespace(is_shadowed_copy=shadowed, copy_t21=lambda *a, **k: None)
    ed = SimpleNamespace(is_t21=True, _t21_cfg=new_t21_config((0x4B00,), "T21"), _own_page=lambda: page,
                         _t21_is_read_only=lambda: read_only, t21ReadOnlyBar=_ShownWidget(),
                         _t21_read_only_lbl=_Widget(), _t21_copy_btn=_Widget())
    ed._t21_edit_blocked = LotEditorWin._t21_edit_blocked.__get__(ed)
    ed._t21_read_only_reason = LotEditorWin._t21_read_only_reason.__get__(ed)
    return ed


class _ShownWidget(_Widget):
    """A widget that keeps its shown state, as the read-only line asks for it."""

    def __init__(self):
        super().__init__()
        self.shown = False
        self.parent = _Widget()

    def IsShown(self):
        return self.shown

    def Show(self, show=True):
        self.shown = show

    def GetParent(self):
        return self.parent


def test_a_read_only_t21_blocks_lot_object_edits(monkeypatch):
    import wx

    from sc4pimx.SC4LotPreview import LotEditorWin

    monkeypatch.setattr(wx, "Bell", lambda: None)
    undo = []
    for read_only in (False, True):
        ed = _read_only_editor(read_only)
        ed._push_undo = lambda: undo.append(read_only)
        assert LotEditorWin._begin_edit(ed) is (not read_only)
    assert undo == [False]  # the read-only T21 records no undo step and does not change


def test_a_drag_on_a_read_only_t21_asks_once(monkeypatch):
    import wx

    from sc4pimx.SC4LotPreview import LotEditorWin

    bells = []
    monkeypatch.setattr(wx, "Bell", lambda: bells.append(1))
    ed = _read_only_editor(True)
    ed._push_undo, ed._drag_undo_pending, ed._drag_blocked = (lambda: None), False, False
    ed._begin_edit = LotEditorWin._begin_edit.__get__(ed)
    moves = [LotEditorWin._start_drag_edit(ed) for _ in range(5)]
    assert moves == [False] * 5 and bells == [1]


def test_the_read_only_line_shows_why_and_offers_a_copy_for_a_base_game_t21():
    from sc4pimx.SC4LotPreview import LotEditorWin
    from sc4pimx.translation import LEXT21ReadOnlyBaseBar, LEXT21ShadowedBar, LEXT21ShadowedReadOnlyBar

    ed = _read_only_editor(True)
    LotEditorWin._sync_t21_read_only_bar(ed)
    assert ed.t21ReadOnlyBar.shown
    assert ed._t21_read_only_lbl.calls["SetLabel"] == (LEXT21ReadOnlyBaseBar,)
    assert ed._t21_copy_btn.calls["Show"] == (True,)

    ed = _read_only_editor(True, shadowed=True)
    LotEditorWin._sync_t21_read_only_bar(ed)
    assert ed._t21_read_only_lbl.calls["SetLabel"] == (LEXT21ShadowedReadOnlyBar,)
    assert ed._t21_copy_btn.calls["Show"] == (False,)  # a copy of a shadowed T21 is not what the game uses

    ed = _read_only_editor(False, shadowed=True)
    LotEditorWin._sync_t21_read_only_bar(ed)
    assert ed.t21ReadOnlyBar.shown  # editable, with a warning
    assert ed._t21_read_only_lbl.calls["SetLabel"] == (LEXT21ShadowedBar,)
    assert ed._t21_copy_btn.calls["Show"] == (False,)

    ed = _read_only_editor(False)
    LotEditorWin._sync_t21_read_only_bar(ed)
    assert not ed.t21ReadOnlyBar.shown


def test_the_variation_choice_is_off_while_the_neighbourhood_selects_the_variation():
    from sc4pimx.SC4T21Data import new_t21_config

    cfg = new_t21_config((0x4B00,), "T21")

    assert _bar_editor(cfg, sim=False)._t21_var_choice.calls["Enable"] == (True,)
    assert _bar_editor(cfg, sim=True)._t21_var_choice.calls["Enable"] == (False,)


def test_undo_takes_back_a_pattern_edit_of_the_t21_editor():
    from conftest import make_exemplar_entry, make_vdat

    from sc4pimx.SC4LotPreview import LotEditorWin
    from sc4pimx.SC4T21Data import (
        EXEMPLAR_TYPE_ID,
        PROP_EXEMPLAR_TYPE,
        PROP_NETWORK_TILE_ID,
        PROP_PATTERN,
        parse_t21_config,
    )

    vdat = make_vdat()
    _entry, ex = make_exemplar_entry(vdat, (EXEMPLAR_TYPE_ID, 0x89AC5643, 0x100), [
        (PROP_EXEMPLAR_TYPE, [0x21]), (PROP_NETWORK_TILE_ID, [0x4B00]), (PROP_PATTERN, [1, 2, 4, 8])])
    changed = []
    ed = SimpleNamespace(is_t21=True, exemplar=ex, virtualDAT=vdat, _undo_stack=[], _redo_stack=[], _undo_limit=50,
                         _t21_is_read_only=lambda: False, _t21_config_changed=lambda: changed.append(True))
    for name in ("_capture_lot_snapshot", "_push_undo", "_update_undo_buttons", "_apply_lot_snapshot", "OnUndo",
                 "OnRedo"):
        setattr(ed, name, getattr(LotEditorWin, name).__get__(ed))
    for name in ("_rebuild_scene", "RebuildVars", "UpdateSelectionInspector", "on_draw"):
        setattr(ed, name, lambda: None)
    cfg = parse_t21_config(ex)

    LotEditorWin._t21_write_config(ed, dataclasses.replace(cfg, pattern=(15, 15, 15, 15)))
    assert parse_t21_config(ex).pattern == (15, 15, 15, 15)
    ed.OnUndo()
    assert parse_t21_config(ex).pattern == (1, 2, 4, 8) and changed
    ed.OnRedo()
    assert parse_t21_config(ex).pattern == (15, 15, 15, 15)


def test_the_editor_header_shows_the_status_and_the_file_of_the_t21():
    from sc4pimx.SC4LotPreview import LotEditorWin
    from sc4pimx.SC4T21Data import T21Desc

    desc = T21Desc.__new__(T21Desc)
    entry = SimpleNamespace(fileName="C:/SimCity 4/SimCity_1.dat", tgi=(0x6534284A, 0x89AC5643, 1))
    exemplar = SimpleNamespace(entry=entry, GetProp=lambda pid: ["Lamps"] if pid == 0x20 else None)
    ed = SimpleNamespace(exemplar=exemplar, _own_page=lambda: SimpleNamespace(descriptor=desc))
    import sc4pimx.SC4T21Editor as editor_module

    original = editor_module.status_label
    editor_module.status_label = lambda d: "Base"
    try:
        text = LotEditorWin._t21_context_text(ed)
    finally:
        editor_module.status_label = original
    assert text == "T21: Lamps   Base   SimCity_1.dat"


def test_a_click_in_the_list_keeps_the_tab_with_an_open_editor(monkeypatch):
    def click(editor):
        replaced, added = [], []
        page = SimpleNamespace(exemplar=SimpleNamespace(modified=False), lotEditorWin=editor)
        viewer = SimpleNamespace(s3d_mesh=None)
        nb = SimpleNamespace(
            descriptors=[object()], currentPage=0, parent=SimpleNamespace(viewer=viewer),
            GetCurrentPage=lambda: page, ReplaceCurrentPage=lambda d, v: replaced.append(d),
            SetPageImage=lambda *a: None, _find_tab=lambda d: None, Freeze=lambda: None, Thaw=lambda: None,
            AddPage=lambda *a: added.append(a[0]), ChangeSelection=lambda i: None, GetPageCount=lambda: 2)
        monkeypatch.setattr(App, "NoteBookPanel", lambda _nb, d, _v: d)
        desc = SimpleNamespace(name="T21", cats=[1])
        SC4NoteBook.AddNewDesc(nb, desc, SimpleNamespace(categories={1: SimpleNamespace(imgIdx=0)}), True)
        return replaced == [desc], added == [desc]

    assert click(None) == (True, False)
    assert click(object()) == (False, True)


def test_a_double_click_in_the_list_opens_only_a_t21_in_the_editor():
    selected, opened = [], []
    t21 = App.T21Desc.__new__(App.T21Desc)
    frame = SimpleNamespace(listItems=SimpleNamespace(list_datas=[t21, SimpleNamespace(name="Lot")]), virtualDAT=None,
                            OnItemListSelected=selected.append,
                            nb=SimpleNamespace(open_t21_editor=lambda desc, vdat: opened.append(desc)))

    for index in (0, 1, -1):
        App.MainFrame.OnItemListActivated(frame, SimpleNamespace(GetIndex=lambda i=index: i))

    assert len(selected) == 3
    assert len(opened) == 1 and opened[0] is t21
