"""Unit tests for T21 editor bounds, negative-Y encoding, archive safety, and NetworkTileResolver."""

import struct

import pytest
from conftest import lot_object_row, make_vdat

from sc4pimx.NetworkTileResolver import (
    FSH_TYPE,
    NETWORK_FSH_GROUP,
    NETWORK_TILE_EXEMPLAR_GROUP,
    NetworkTileResolver,
)
from sc4pimx.SC4DataFunctions import ToCoord
from sc4pimx.SC4DatTools import SC4Entry
from sc4pimx.SC4LotPreview import LotEditorWin, LotObjectExceedsBounds
from sc4pimx.SC4T21Data import (
    EXEMPLAR_TYPE_ID,
    is_protected_archive,
    write_t21_entries_to_dat,
)


def fsh_head(width):
    """The start of an FSH file with one square bitmap of *width* pixels."""
    shpi = b"SHPI" + struct.pack("<II", 40, 1) + b"G264"  # file size, one entry, directory ID
    directory = b"bmp " + struct.pack("<I", 24)  # entry name, offset of its bitmap header
    bitmap = struct.pack("<I", 0x60) + struct.pack("<HH", width, width)  # code 0x60 (DXT1), width, height
    return shpi + directory + bitmap


def test_lot_object_exceeds_bounds_relaxed_for_t21():
    # Prop centered at x = -2.0m, z = 18.5m (overhanging a 1x1 tile)
    overhang_prop = lot_object_row(0x12345678, -2.0, 18.5, y=-3.5, object_id=1)
    assert LotObjectExceedsBounds(overhang_prop, 1, 1, is_t21=False) is True
    assert LotObjectExceedsBounds(overhang_prop, 1, 1, is_t21=True) is False


def test_the_editor_writes_a_negative_or_high_y_that_packs_cleanly():
    # A T21 prop can sit below the tile (sunken highway, embankment) or high above it (viaduct).
    ed = _FlippedT21Editor(lot_object_row(0x1234, 4.0, 6.0, object_id=1))
    ed._t21_tile_flip = False

    ed.MoveByAmount(0.0, 0.0, -42.5)  # the height keys move 0.1 m a step
    low = ed.row()[4]
    LotEditorWin.ApplyInspectorEdit(ed, 4.0, 6.0, 30.5)
    high = ed.row()[4]

    for raw, y in ((low, -4.25), (high, 30.5)):
        assert ToCoord(struct.unpack("<I", struct.pack("<I", raw))[0]) == pytest.approx(y, abs=1e-4)


def test_protected_archive_guard(tmp_path):
    maxis_dir = tmp_path / "MaxisInstall"
    maxis_dir.mkdir()
    for name in (
        "SimCity_1.dat",
        "simcity_5.dat",
        "EP1.dat",
        "sound.dat",
        "SOUNDS.DAT",
        "intro.dat",
        "loteditor.dat",
        "SimCityLocale.dat",
    ):
        # Without the install folder, the name alone decides.
        assert is_protected_archive(str(tmp_path / name)) is True
        assert is_protected_archive(str(maxis_dir / name), str(maxis_dir)) is True

    # The locale archive is in a language folder of the install.
    assert is_protected_archive(str(maxis_dir / "English" / "SimCityLocale.dat"), str(maxis_dir)) is True

    # The app scans <install>/Plugins, so the user must be able to save plugins there.
    plugins = maxis_dir / "Plugins"
    assert is_protected_archive(str(plugins / "zzz_my_t21.dat"), str(maxis_dir)) is False
    assert is_protected_archive(str(plugins / "SimCity_1.dat"), str(maxis_dir)) is False
    assert is_protected_archive(str(maxis_dir / "English" / "CustomLocale.dat"), str(maxis_dir)) is False

    # Normal plugin .dat is editable
    plugin_dat = tmp_path / "Plugins" / "zzz_my_t21.dat"
    assert is_protected_archive(str(plugin_dat), str(maxis_dir)) is False

    # write_t21_entries_to_dat refuses protected targets
    with pytest.raises(PermissionError):
        write_t21_entries_to_dat(str(maxis_dir / "SimCity_1.dat"), [], maxis_folder=str(maxis_dir))


def test_one_base_game_list_serves_the_scan_the_guard_and_the_dependencies():
    from sc4pimx.DependenciesDlg import is_builtin_game_file
    from sc4pimx.SC4BaseGame import BASE_GAME_ARCHIVES, MAXIS_LOAD_ARCHIVES, MAXIS_LOCALE_ARCHIVE

    assert set(MAXIS_LOAD_ARCHIVES) | {MAXIS_LOCALE_ARCHIVE} <= BASE_GAME_ARCHIVES
    for name in BASE_GAME_ARCHIVES:
        assert is_protected_archive(name)
        assert is_builtin_game_file(name)
    assert is_builtin_game_file("cohorts.dat") and not is_protected_archive("cohorts.dat")


def test_t21_read_only_state_uses_the_install_folder(tmp_path):
    from types import SimpleNamespace

    from sc4pimx.SC4LotPreview import LotEditorWin

    maxis_dir = tmp_path / "SimCity 4"
    vdat = SimpleNamespace(maxis_folder=str(maxis_dir))

    def read_only(path):
        entry = SimpleNamespace(fileName=str(path), bStandard=False)
        editor = SimpleNamespace(exemplar=SimpleNamespace(entry=entry), virtualDAT=vdat)
        editor._own_page = lambda: None
        return LotEditorWin._t21_is_read_only(editor)

    assert read_only(maxis_dir / "SimCity_1.dat")
    assert not read_only(maxis_dir / "Plugins" / "my_t21.dat")


def test_network_tile_resolver_fsh_variations_and_browseable_collapse():
    vdat = make_vdat(read_properties=False)
    entries = []
    # Add zooms 0..4 for tile 0x00004B00 var 0 and var 1 (+0x10)
    for var in (0, 1):
        for zoom in range(5):
            iid = 0x00004B00 + var * 0x10 + zoom
            hdr = struct.pack("IIIII", FSH_TYPE, NETWORK_FSH_GROUP, iid, 0, 0)
            entries.append(SC4Entry(hdr, 0, "SimCity_1.dat"))
    # Add an AutoTileBase exemplar for 0x5D340100
    ex_hdr = struct.pack("IIIII", EXEMPLAR_TYPE_ID, NETWORK_TILE_EXEMPLAR_GROUP, 0x5D340100, 0, 0)
    entries.append(SC4Entry(ex_hdr, 0, "NAM_TiR.dat"))
    vdat.addEntries(entries, None, False, False)

    resolver = NetworkTileResolver(vdat)
    asset = resolver.resolve(0x00004B00)
    assert asset.kind == "fsh"
    assert asset.available_variations == (0, 1)
    assert asset.best_fsh_entry(variation=1, preferred_zoom=4).tgi[2] == 0x00004B14
    # The editor's Variation choice shows the texture that is drawn, also for a zone variation the tile lacks.
    assert asset.drawn_variation(1) == 1 and asset.drawn_variation(6) == 0
    assert resolver.suggest_variation_for_t21(asset, (1,)) == 1
    assert resolver.suggest_variation_for_t21(asset, (3,)) == 0

    missing = resolver.resolve(0xDEADBEEF)
    assert missing.kind == "missing"
    thumb = resolver.get_tile_thumbnail_pil(0xDEADBEEF, size=64)
    assert thumb.size == (64, 64)

    # Browseable list collapses 10 FSH entries (2 vars x 5 zooms) into 1 canonical base tile
    browse = resolver.list_browseable_tiles()
    tids = [b.tile_id for b in browse]
    assert 0x00004B00 in tids
    assert 0x00004B10 not in tids  # collapsed into var 0 base
    assert 0x5D340100 in tids


def test_network_tile_resolver_s3d_zoom_offsets_and_thread_safety():
    from concurrent.futures import ThreadPoolExecutor

    from sc4pimx.NetworkTileResolver import NETWORK_S3D_GROUP, S3D_TYPE

    vdat = make_vdat(read_properties=False)

    # Add 5 zooms x 4 rotations of an S3D model in 0xBADB57F1
    entries = []
    for z in range(5):
        for r in (0x00, 0x10, 0x20, 0x30):
            iid = 0x5A000000 + z * 0x100 + r
            hdr = struct.pack("IIIII", S3D_TYPE, NETWORK_S3D_GROUP, iid, 0, 0)
            entries.append(SC4Entry(hdr, 0, "NAM_Viaduct.dat"))
    # Unread AutoTileBase exemplar (no .content attribute yet)
    ex_hdr = struct.pack("IIIII", EXEMPLAR_TYPE_ID, NETWORK_TILE_EXEMPLAR_GROUP, 0x5D340200, 0, 0)
    entries.append(SC4Entry(ex_hdr, 0, "nonexistent.dat"))
    vdat.addEntries(entries, None, False, False)

    resolver = NetworkTileResolver(vdat)
    # Like the game, models in the shared S3D group do not make a tile without an AutoTileBase RKT
    assert resolver.resolve(0x5A000000).kind == "missing"
    assert 0x5A000000 not in [b.tile_id for b in resolver.list_browseable_tiles()]

    # Concurrent resolve on unread AutoTileBase entry must not raise AttributeError
    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(lambda _: resolver.resolve(0x5D340200), range(8)))
    assert all(r.tile_id == 0x5D340200 for r in results)


def test_model_tile_has_no_wealth_variations():
    # Wide_Tram_in_Road.dat: 0x5C572D10 and 0x5C572D20 are two tiles with models, 0x10 apart.
    from conftest import make_exemplar_entry

    from sc4pimx.NetworkTileResolver import NETWORK_S3D_GROUP, S3D_TYPE
    from sc4pimx.SC4Data import RKT3

    vdat = make_vdat()
    entries = [SC4Entry(struct.pack("IIIII", FSH_TYPE, NETWORK_FSH_GROUP, base + zoom, 0, 0), 0, "tram.dat")
               for base in (0x5C572D10, 0x5C572D20) for zoom in range(5)]
    tile, _ex = make_exemplar_entry(vdat, (EXEMPLAR_TYPE_ID, NETWORK_TILE_EXEMPLAR_GROUP, 0x5C572D10),
                                    [(RKT3, [S3D_TYPE, NETWORK_S3D_GROUP, 0x5C572D10])], file_name="tram.dat")
    vdat.addEntries(entries + [tile], None, False, False)
    resolver = NetworkTileResolver(vdat)

    asset = resolver.resolve(0x5C572D10)
    assert asset.kind == "s3d"
    assert asset.available_variations == (0,)
    assert asset.best_fsh_entry(variation=1, preferred_zoom=4).tgi[2] == 0x5C572D14


def test_tile_picker_lists_only_tiles():
    vdat = make_vdat(read_properties=False)
    iids = [0x02000100, 0x02000101]  # BAT textures: no zoom set
    iids += [0x5D540000 + z for z in range(10)]  # NAM tiles at +0 and +5
    iids += [0x5D54001A + z for z in range(5)]  # a tile that ends in A
    iids += [base + z for base in (0x5C572D10, 0x5C572D20) for z in range(5)]  # two model tiles, 0x10 apart
    width = {0x0AC60410 + z: 256 for z in range(5)}  # a prerendered BAT texture: 256 px at every zoom
    width.update({0x5D54108F: 256, **{0x5D541090 + z: 8 << z for z in range(5)}})  # a texture before a tile
    iids += list(width)
    entries = [SC4Entry(struct.pack("IIIII", FSH_TYPE, NETWORK_FSH_GROUP, i, 0, 0), 0, "a.dat") for i in iids]
    for entry in entries:
        if entry.tgi[2] in width:
            w = width[entry.tgi[2]]
            entry.content = entry.rawContent = fsh_head(w)
    entries += [SC4Entry(struct.pack("IIIII", EXEMPLAR_TYPE_ID, NETWORK_TILE_EXEMPLAR_GROUP, i, 0, 0), 0, "a.dat")
                for i in (0x5C572D10, 0x5C572D20)]
    vdat.addEntries(entries, None, False, False)

    tiles = {t.tile_id: t for t in NetworkTileResolver(vdat).list_browseable_tiles()}
    assert sorted(tiles) == [0x5C572D10, 0x5C572D20, 0x5D540000, 0x5D540005, 0x5D54001A, 0x5D541090]
    assert tiles[0x5C572D10].variations == (0,)


def test_read_only_message_names_the_copy_command():
    from sc4pimx import translation as t

    # The message once named a command that no longer exists.
    assert t.LEXT21CopyMenuItem in t.LEXT21ReadOnlyBaseMsg
    assert t.LEXT21CopyOverride in t.LEXT21ReadOnlyBaseMsg


def test_freed_editor_ignores_a_second_close_and_mouse_motion():
    from types import SimpleNamespace

    from sc4pimx.SC4LotPreview import LotEditorWin

    # After a close frees the 2D canvas, mouse motion and a second close crashed.
    editor = SimpleNamespace(glCanvas2D=None)
    LotEditorWin.Free(editor)
    LotEditorWin.OnMouseMotion(editor, SimpleNamespace())


def test_rhw_tile_exemplar_in_dirt_road_group_is_found():
    # NAM El-RHW tile 0x57631310 has its AutoTileBase exemplar in the Dirtroad group, not the Highway group.
    vdat = make_vdat(read_properties=False)
    entry = SC4Entry(struct.pack("IIIII", EXEMPLAR_TYPE_ID, 0x6BE08658, 0x57631310, 0, 0), 0, "nam.dat")
    vdat.addEntries([entry], None, False, False)
    assert NetworkTileResolver(vdat).resolve(0x57631310).tile_exemplar_entry is entry


def test_rkt4_warning_looks_for_the_rkt4xm_model():
    from types import SimpleNamespace

    from sc4pimx import translation as t
    from sc4pimx.SC4Constants import RKT4, RKT4XM, RKT5
    from sc4pimx.SC4LotPreview import LotEditorWin
    from sc4pimx.SC4T21Data import new_t21_config

    def summary(prop_ids):
        prop = SimpleNamespace(name="Lamp", exemplar=SimpleNamespace(GetProp=lambda pid: [1] if pid in prop_ids else None))
        editor = SimpleNamespace(exemplar=None, is_t21=True, _t21_cfg=new_t21_config((0x4B00,), "T21"),
                                 props=[lot_object_row(0x1234)], floras=[], _summary_prop_descs={},
                                 virtualDAT=SimpleNamespace(FindPropFromID=lambda iid: prop))
        return LotEditorWin._lot_summary_text(editor)

    # 0x27812825 is RKT5, not RKT4xm: a prop with RKT4 and RKT5 still lacks the flipped model.
    assert t.LEXT21Rkt4FlipWarning in summary({RKT4, RKT5})
    assert t.LEXT21Rkt4FlipWarning not in summary({RKT4, RKT4XM})


def test_the_t21_summary_shows_each_warning_and_looks_up_each_model_once():
    from types import SimpleNamespace

    from sc4pimx import translation as t
    from sc4pimx.SC4Constants import RKT0, RKT4
    from sc4pimx.SC4LotPreview import LotEditorWin
    from sc4pimx.SC4T21Data import new_t21_config

    models = {0x1: ("Lamp", RKT0), 0x2: ("Bench", RKT4), 0x3: ("Tree", RKT0)}
    looked_up = []

    def find(iid):
        looked_up.append(iid)
        name, rkt = models[iid]
        return SimpleNamespace(name=name, exemplar=SimpleNamespace(GetProp=lambda pid: [1] if pid == rkt else None))

    rows = [lot_object_row(iid, object_id=n) for n, iid in enumerate((0x1, 0x2, 0x1, 0x3))]
    editor = SimpleNamespace(exemplar=None, is_t21=True, _t21_cfg=new_t21_config((0x4B00,), "T21"), props=rows,
                             floras=[], _summary_prop_descs={}, virtualDAT=SimpleNamespace(FindPropFromID=find))

    text = LotEditorWin._lot_summary_text(editor)
    LotEditorWin._lot_summary_text(editor)

    assert t.LEXT21SummaryWarning % (t.LEXT21Rkt0Warning, "Lamp") in text
    assert t.LEXT21SummaryWarning % (t.LEXT21Rkt0Warning, "Tree") in text
    assert t.LEXT21SummaryWarning % (t.LEXT21Rkt4FlipWarning, "Bench") in text
    assert sorted(looked_up) == [0x1, 0x2, 0x3]


def test_fsh_widths_decodes_only_the_head_of_a_compressed_entry(tmp_path):
    from sc4pimx import QFS
    from sc4pimx.NetworkTileResolver import _fsh_widths

    body = fsh_head(64) + bytes(4096)
    stream = QFS.encode(body)
    raw = struct.pack("<I", len(stream) + 4) + stream
    path = tmp_path / "tiles.dat"
    path.write_bytes(b"pad!" + raw)
    entry = SC4Entry(struct.pack("IIIII", FSH_TYPE, NETWORK_FSH_GROUP, 0x5000, 4, len(raw)), 0, str(path))

    assert _fsh_widths([entry]) == {0x5000: 64}


class _FlippedT21Editor:
    """The edit methods of the Lot Editor on a flipped T21 tile, with one prop."""

    from sc4pimx.SC4LotPreview import LotEditorWin as _LE

    _shown_row = _LE._shown_row
    _store_shown_row = _LE._store_shown_row
    OnMouseUp = _LE.OnMouseUp
    MoveByAmount = _LE.MoveByAmount
    Rotate = _LE.Rotate
    PlaceAsset = _LE.PlaceAsset
    _begin_edit = _LE._begin_edit
    _start_drag_edit = _LE._start_drag_edit
    _t21_edit_blocked = _LE._t21_edit_blocked
    _drag_undo_pending = _drag_blocked = False

    def __init__(self, row):
        from types import SimpleNamespace

        from sc4pimx.SC4DataFunctions import LOT_CONFIG_PROPERTY_FIRST
        from sc4pimx.SC4LotPreview import MODE_EDIT_PROP

        self.is_t21, self._t21_tile_flip = True, True
        self.rows = {LOT_CONFIG_PROPERTY_FIRST: row}
        self.props, self.floras = [row[:] + ["name"]], []
        self.exemplar = SimpleNamespace(GetProp=self.rows.get,
                                        AddTextProp=lambda prop: self.rows.__setitem__(prop[0], prop[1]))
        self.virtualDAT = SimpleNamespace(properties=_AnyKey())
        self.glCanvas2D = SimpleNamespace(on_mouse_up=lambda evt: None)
        self.modeEdit, self.snapSize, self.dragSelect = MODE_EDIT_PROP, 0, False
        self.selected = [row[11]]
        # Draw2D puts the box on screen into quadHighs, and a click copies it to quadSelected.
        shown = self._shown_row(row)
        self.quadSelected = [[ToCoord(v) for v in shown[6:10]]]
        for name in ("_invalidate_pane_cache", "on_draw", "UpdateSelectionInspector", "UpdatePIM", "RebuildVars",
                     "_push_undo"):
            setattr(self, name, lambda: None)
        self.PreCacheObject = lambda values: None
        self._t21_cfg, self._t21_is_read_only = object(), lambda: False

    def _exemplar_lot_size(self):
        return 1, 1

    def row(self):
        from sc4pimx.SC4DataFunctions import LOT_CONFIG_PROPERTY_FIRST

        return self.rows[LOT_CONFIG_PROPERTY_FIRST]

    def x_and_box(self):
        row = self.row()
        return ToCoord(row[3]), [ToCoord(v) for v in row[6:10]]


class _AnyKey(dict):
    def __missing__(self, key):
        return key


def test_a_click_on_a_flipped_tile_keeps_the_prop_in_place():
    from types import SimpleNamespace

    row = lot_object_row(0x1234, 4.0, 6.0, orient=1, object_id=1)
    ed = _FlippedT21Editor(row[:])

    ed.OnMouseUp(SimpleNamespace(ControlDown=lambda: False))

    assert ed.row() == row


def test_a_move_on_a_flipped_tile_follows_the_mouse():
    from types import SimpleNamespace

    ed = _FlippedT21Editor(lot_object_row(0x1234, 4.0, 6.0, object_id=1))

    ed.MoveByAmount(2.0, 0.0, 0)
    ed.OnMouseUp(SimpleNamespace(ControlDown=lambda: False))

    # The prop shows at 16 - 4 = 12 m. It moves 2 m to the right on screen, to 14 m, which is 2 m in the T21.
    assert ed.quadSelected == [[13.0, 5.0, 15.0, 7.0]]
    assert ed.x_and_box() == (2.0, [1.0, 5.0, 3.0, 7.0])
    assert ed.props[0][:13] == ed.row()


def test_a_turn_right_on_a_flipped_tile_turns_the_prop_right_on_screen():
    from sc4pimx.SC4LotPreview import RotCW

    ed = _FlippedT21Editor(lot_object_row(0x1234, 4.0, 6.0, orient=1, object_id=1))

    ed.Rotate([3, 0, 1, 2], RotCW)

    # Orientation 1 shows as 3 on the flipped tile. A turn right gives 2 on screen, which is 2 in the T21.
    assert ed.row()[2] == 2


def test_a_prop_placed_on_a_flipped_tile_lands_where_it_was_dropped(monkeypatch):
    from types import SimpleNamespace

    import sc4pimx.SC4LotPreview as preview

    exemplar = SimpleNamespace(GetProp=lambda pid: {0x27812810: [16.0, 0, 16.0], 16: [30]}.get(pid))
    monkeypatch.setattr(preview.VirtualDat, "this", SimpleNamespace(getEntry=lambda *tgi: SimpleNamespace(
        exemplar=exemplar)), raising=False)
    monkeypatch.setattr(preview, "CreateAProp", lambda prop_def, values: (prop_def, values))
    ed = _FlippedT21Editor(lot_object_row(0x1234, 4.0, 6.0, object_id=1))
    ed.rows.clear()

    proxy = preview.PropProxy(SimpleNamespace(exemplar=SimpleNamespace(entry=SimpleNamespace(tgi=(0, 0, 0x5678)))))
    ed.PlaceAsset(proxy, 0.25, 0.5, orientation=1)
    ed.PlaceAsset(proxy, -1.5, 0.5)

    (row,) = ed.rows.values()
    # Dropped at 4 m on screen with orientation 1: 12 m and orientation 3 in the T21.
    assert ToCoord(row[3]) == 12.0 and row[2] == 3


def test_a_flipped_tile_mirrors_the_paths_and_the_stops_once():
    from types import SimpleNamespace

    from sc4pimx.SC4LotPreview import LotEditorWin
    from sc4pimx.SC4PathReader import SC4PathFile, SC4PathPoint, SC4PathSegment, SC4StopPoint

    point = SC4PathPoint(3.0, 1.0, 0.0)
    path_file = SC4PathFile("1.1", 1, 1, 0, paths=(SC4PathSegment("", (), 1, 1, 0, 2, 0, (point,)),),
                            stops=(SC4StopPoint("", (), 0, 2, 1, 0, 2, point),))
    path_info = {"iid": 1, "path_file": path_file}
    editor = SimpleNamespace(_t21_show_paths=True, _t21_cfg=object(), _t21_tile_flip=True, _t21_path_memo=None,
                             _t21_tile_asset=SimpleNamespace(sc4path_info=path_info), _t21_tid=lambda: 0x4B00)

    row = LotEditorWin._t21_path_tex_data(editor)

    mirrored = row[-1]["path_file"]
    assert mirrored.paths[0].points[0].x_east == -3.0
    assert mirrored.stops[0].point.x_east == -3.0
    assert path_file.stops[0].point.x_east == 3.0
    assert LotEditorWin._t21_path_tex_data(editor) is row
    editor._t21_tile_flip = False
    assert LotEditorWin._t21_path_tex_data(editor)[-1] is path_info


@pytest.mark.parametrize("tile_rot", range(4))
@pytest.mark.parametrize("flipped", (False, True))
@pytest.mark.parametrize("user_rot", range(4))
def test_the_t21_cardinal_labels_point_at_the_city_directions(tile_rot, flipped, user_rot):
    import numpy

    from sc4pimx.SC4LotPreview import SC4Matrix, cardinal_label_points
    from sc4pimx.SC4T21Data import t21_view_rotation

    def on_screen(points, rotation2d):
        # As Draw2D: scale(s, -s, s) @ rotate_z(-90 * rotation2D)
        model = SC4Matrix.scale(1, -1, 1) @ SC4Matrix.rotate_z(-90.0 * rotation2d)
        return {label: tuple(numpy.round((model @ (x, y, 0, 1))[:2], 6)) for label, x, y in points}

    rotation2d = t21_view_rotation(user_rot, tile_rot, flipped)
    t21 = on_screen(cardinal_label_points(8, 8, 6.0, rotation2d - user_rot), rotation2d)
    # A normal lot shows the city frame in the view rotation of the user.
    assert t21 == on_screen(cardinal_label_points(8, 8, 6.0), user_rot)


def test_a_double_click_after_close_or_while_placing_opens_nothing():
    from types import SimpleNamespace

    from sc4pimx.SC4LotPreview import LotEditorWin

    evt = SimpleNamespace(Skip=lambda: None, GetPosition=lambda: (1, 1))
    closed = SimpleNamespace(glCanvas2D=None, is_t21=True, _t21_sim=True, _plop_asset=None)
    LotEditorWin._on_t21_dclick(closed, evt)

    placing = SimpleNamespace(glCanvas2D=object(), is_t21=True, _t21_sim=True, _plop_asset=object())
    LotEditorWin._on_t21_dclick(placing, evt)


def test_a_t21_prop_moves_at_most_one_tile_off_its_tile():
    from sc4pimx.SC4LotPreview import T21_PROP_REACH

    ed = _FlippedT21Editor(lot_object_row(0x1234, 4.0, 6.0, object_id=1))
    ed._t21_tile_flip = False

    ed.MoveByAmount(-4.0 - 16.0 * T21_PROP_REACH + 1.0, 0.0, 0)
    assert ed.x_and_box()[0] == 1.0 - 16.0 * T21_PROP_REACH
    ed.MoveByAmount(-2.0, 0.0, 0)
    assert ed.x_and_box()[0] == 1.0 - 16.0 * T21_PROP_REACH


def test_a_click_after_the_flip_changes_keeps_the_selected_prop_in_place():
    from types import SimpleNamespace

    row = lot_object_row(0x1234, 4.0, 6.0, orient=1, object_id=1)
    ed = _FlippedT21Editor(row[:])

    LotEditorWin._t21_set_tile_state(ed, 0, False)
    ed.OnMouseUp(SimpleNamespace(ControlDown=lambda: False))

    assert ed.quadSelected == [[3.0, 5.0, 5.0, 7.0]]
    assert ed.row() == row
