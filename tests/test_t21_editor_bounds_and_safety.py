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
from sc4pimx.SC4DataFunctions import ToCoord, ToUnsigned
from sc4pimx.SC4DatTools import SC4Entry
from sc4pimx.SC4LotPreview import LotObjectExceedsBounds
from sc4pimx.SC4T21Data import (
    EXEMPLAR_TYPE_ID,
    is_protected_archive,
    write_t21_entries_to_dat,
)


def test_lot_object_exceeds_bounds_relaxed_for_t21():
    # Prop centered at x = -2.0m, z = 18.5m (overhanging a 1x1 tile)
    overhang_prop = lot_object_row(0x12345678, -2.0, 18.5, y=-3.5, object_id=1)
    assert LotObjectExceedsBounds(overhang_prop, 1, 1, is_t21=False) is True
    assert LotObjectExceedsBounds(overhang_prop, 1, 1, is_t21=True) is False


def test_negative_y_fixed_point_packs_cleanly():
    # Verify negative Y (sunken highway / embankment) round-trips without struct.error
    raw_y = ToUnsigned(int(round(-4.25 * 65536)))
    packed = struct.pack("<I", raw_y)
    unpacked = struct.unpack("<I", packed)[0]
    assert abs(ToCoord(unpacked) - (-4.25)) < 1e-4

    # Verify elevated viaduct Y (> 16m, e.g. 30.5m)
    high_y = ToUnsigned(int(round(30.5 * 65536)))
    assert abs(ToCoord(struct.unpack("<I", struct.pack("<I", high_y))[0]) - 30.5) < 1e-4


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

    frame = SimpleNamespace(maxisFolder=str(maxis_dir))
    page = SimpleNamespace(parent=SimpleNamespace(parent=frame))

    def read_only(path):
        entry = SimpleNamespace(fileName=str(path), bStandard=False)
        editor = SimpleNamespace(exemplar=SimpleNamespace(entry=entry), virtualDAT=vdat, descPage=page)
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
    from sc4pimx.SC4Data import RKT3

    vdat = make_vdat(read_properties=False)
    entries = [SC4Entry(struct.pack("IIIII", FSH_TYPE, NETWORK_FSH_GROUP, base + zoom, 0, 0), 0, "tram.dat")
               for base in (0x5C572D10, 0x5C572D20) for zoom in range(5)]
    vdat.addEntries(entries, None, False, False)
    resolver = NetworkTileResolver(vdat)
    resolver._resolve_tile_exemplar_s3d = lambda tid: (None, (RKT3, (0x5AD0E817, 0xBADB57F1, tid)))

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
            entry.content = entry.rawContent = b"SHPI" + struct.pack("<I", 40) + b"\x01\x00\x00\x00G264" + \
                b"bmp " + struct.pack("<I", 24) + b"\x60\x00\x00\x00" + struct.pack("<HH", w, w)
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
    resolver = NetworkTileResolver(vdat)
    resolver._ensure_index()
    assert resolver._tile_exemplars[0x57631310] is entry


def test_rkt4_warning_looks_for_the_rkt4xm_model():
    from types import SimpleNamespace

    from sc4pimx import translation as t
    from sc4pimx.SC4Constants import RKT4, RKT4XM, RKT5
    from sc4pimx.SC4LotPreview import LotEditorWin
    from sc4pimx.SC4T21Data import new_t21_config

    def summary(prop_ids):
        prop = SimpleNamespace(name="Lamp", exemplar=SimpleNamespace(GetProp=lambda pid: [1] if pid in prop_ids else None))
        editor = SimpleNamespace(exemplar=None, is_t21=True, _t21_cfg=new_t21_config((0x4B00,), "T21"),
                                 props=[lot_object_row(0x1234)], floras=[],
                                 virtualDAT=SimpleNamespace(FindPropFromID=lambda iid: prop))
        return LotEditorWin._lot_summary_text(editor)

    # 0x27812825 is RKT5, not RKT4xm: a prop with RKT4 and RKT5 still lacks the flipped model.
    assert t.LEXT21Rkt4FlipWarning in summary({RKT4, RKT5})
    assert t.LEXT21Rkt4FlipWarning not in summary({RKT4, RKT4XM})


def test_fsh_widths_decodes_only_the_head_of_a_compressed_entry(tmp_path):
    from sc4pimx import QFS
    from sc4pimx.NetworkTileResolver import _fsh_widths

    body = b"SHPI" + struct.pack("<I", 40) + b"\x01\x00\x00\x00G264" + b"bmp " + struct.pack("<I", 24) + \
        b"\x60\x00\x00\x00" + struct.pack("<HH", 64, 64) + bytes(4096)
    stream = QFS.encode(body)
    raw = struct.pack("<I", len(stream) + 4) + stream
    path = tmp_path / "tiles.dat"
    path.write_bytes(b"pad!" + raw)
    entry = SC4Entry(struct.pack("IIIII", FSH_TYPE, NETWORK_FSH_GROUP, 0x5000, 4, len(raw)), 0, str(path))

    assert _fsh_widths([entry]) == {0x5000: 64}
