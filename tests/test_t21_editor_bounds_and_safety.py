"""Unit tests for T21 editor bounds, negative-Y encoding, archive safety, and NetworkTileResolver."""

import struct

import pytest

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
from sc4pimx.SC4VirtualDat import VirtualDat


def test_lot_object_exceeds_bounds_relaxed_for_t21():
    # Prop centered at x = -2.0m, z = 18.5m (overhanging a 1x1 tile)
    overhang_prop = [
        1, 0, 0,
        ToUnsigned(int(-2.0 * 65536)),
        ToUnsigned(int(-3.5 * 65536)),
        ToUnsigned(int(18.5 * 65536)),
        ToUnsigned(int(-3.0 * 65536)),
        ToUnsigned(int(17.5 * 65536)),
        ToUnsigned(int(-1.0 * 65536)),
        ToUnsigned(int(19.5 * 65536)),
        0, 1, 0x12345678,
    ]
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
        assert is_protected_archive(str(tmp_path / name)) is True

    # Any custom path inside maxis_dir is also protected
    nested = maxis_dir / "English" / "CustomLocale.dat"
    assert is_protected_archive(str(nested), str(maxis_dir)) is True

    # Normal plugin .dat is editable
    plugin_dat = tmp_path / "Plugins" / "zzz_my_t21.dat"
    assert is_protected_archive(str(plugin_dat), str(maxis_dir)) is False

    # write_t21_entries_to_dat refuses protected targets
    with pytest.raises(PermissionError):
        write_t21_entries_to_dat(str(maxis_dir / "SimCity_1.dat"), [], maxis_folder=str(maxis_dir))


def test_network_tile_resolver_fsh_variations_and_browseable_collapse():
    vdat = VirtualDat.__new__(VirtualDat)
    vdat.allEntries = []
    vdat.shadowed = {}
    vdat.shadowed_entries = {}
    vdat.t21TileIndex = {}
    vdat.t21Descriptors = []
    vdat.t21ShadowedDescriptors = []
    vdat._networkTileResolver = None
    vdat.cohorts = []
    vdat.TGIIndex = {}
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

    vdat = VirtualDat.__new__(VirtualDat)
    vdat.allEntries = []
    vdat.shadowed = {}
    vdat.shadowed_entries = {}
    vdat.t21TileIndex = {}
    vdat.t21Descriptors = []
    vdat.t21ShadowedDescriptors = []
    vdat._networkTileResolver = None
    vdat.cohorts = []
    vdat.TGIIndex = {}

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

    vdat = VirtualDat.__new__(VirtualDat)
    for name, value in (("allEntries", []), ("shadowed", {}), ("shadowed_entries", {}), ("t21TileIndex", {}),
                        ("t21Descriptors", []), ("t21ShadowedDescriptors", []), ("_networkTileResolver", None),
                        ("cohorts", []), ("TGIIndex", {})):
        setattr(vdat, name, value)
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
    from sc4pimx.SC4Data import RKT3

    vdat = VirtualDat.__new__(VirtualDat)
    for name, value in (("allEntries", []), ("shadowed", {}), ("shadowed_entries", {}), ("t21TileIndex", {}),
                        ("t21Descriptors", []), ("t21ShadowedDescriptors", []), ("_networkTileResolver", None),
                        ("cohorts", []), ("TGIIndex", {})):
        setattr(vdat, name, value)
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
    # The kind is the one resolve() gives: a tile exemplar without an RKT still draws its FSH.
    assert tiles[0x5C572D10].kind == "fsh"
    resolver = NetworkTileResolver(vdat)
    resolver._resolve_tile_exemplar_s3d = lambda tid: (None, (RKT3, (0x5AD0E817, 0xBADB57F1, tid)))
    assert {t.tile_id: t.kind for t in resolver.list_browseable_tiles()}[0x5C572D10] == "s3d"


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
    vdat = VirtualDat.__new__(VirtualDat)
    for name, value in (("allEntries", []), ("shadowed", {}), ("shadowed_entries", {}), ("t21TileIndex", {}),
                        ("t21Descriptors", []), ("t21ShadowedDescriptors", []), ("_networkTileResolver", None),
                        ("cohorts", []), ("TGIIndex", {})):
        setattr(vdat, name, value)
    entry = SC4Entry(struct.pack("IIIII", EXEMPLAR_TYPE_ID, 0x6BE08658, 0x57631310, 0, 0), 0, "nam.dat")
    vdat.addEntries([entry], None, False, False)
    resolver = NetworkTileResolver(vdat)
    resolver._ensure_index()
    assert resolver._tile_exemplars[0x57631310] is entry
