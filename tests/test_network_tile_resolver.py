import logging
import struct
import threading

import pytest
from conftest import add_cohort, make_exemplar_entry, make_vdat

from sc4pimx import QFS
from sc4pimx.NetworkTileResolver import NetworkTileResolver
from sc4pimx.SC4Constants import (
    EXEMPLAR_TYPE,
    FSH_TYPE,
    NETWORK_FSH_GROUP,
    NETWORK_S3D_GROUP,
    PROP_EXEMPLAR_TYPE,
    RKT1,
    S3D_TYPE,
)
from sc4pimx.SC4DataFunctions import first_rkt
from sc4pimx.SC4DatTools import PARSED_EXEMPLAR_KINDS, SC4Entry, SC4Exemplar

COHORT_TYPE = 0x05342861
ROAD_TILE_GROUP = 0x2821ED93
ROAD_KIND = 0x06
COHORT_TGI = (COHORT_TYPE, 0x1234, 0x5678)
TILE = 0x5D540000
MODEL = (S3D_TYPE, NETWORK_S3D_GROUP, 0x5A000000)


def _tile_exemplar(vdat, tile_id=TILE, cohort_tgi=COHORT_TGI):
    """A tile exemplar with an RKT1 and *cohort_tgi* as its parent, loaded the way the startup load does."""
    entry, _ex = make_exemplar_entry(vdat, (EXEMPLAR_TYPE, ROAD_TILE_GROUP, tile_id), [(RKT1, list(MODEL))])
    body = bytearray(entry.content)
    body[8:20] = struct.pack("III", *cohort_tgi)
    entry.content = entry.rawContent = bytes(body)
    entry.exemplar = SC4Exemplar(entry, vdat)
    vdat.addEntries([entry], None, False, False)
    return entry


def test_model_tile_with_a_road_cohort_has_its_model():
    vdat = make_vdat()
    add_cohort(vdat, COHORT_TGI, [(PROP_EXEMPLAR_TYPE, [ROAD_KIND])])
    entry = _tile_exemplar(vdat)
    # The startup load does not parse the properties of a Road exemplar.
    assert ROAD_KIND not in PARSED_EXEMPLAR_KINDS
    assert first_rkt(entry.exemplar) is None

    asset = NetworkTileResolver(vdat).resolve(TILE)

    assert asset.kind == "s3d"
    assert asset.s3d_rkt == (RKT1, MODEL)


def test_a_worker_resolve_does_not_load_a_shared_cohort():
    vdat = make_vdat()
    cohort, _ex = add_cohort(vdat, COHORT_TGI, [])
    entry = _tile_exemplar(vdat)
    del cohort.exemplar, entry.exemplar
    resolver = NetworkTileResolver(vdat)
    result = {}

    worker = threading.Thread(target=lambda: result.update(asset=resolver.resolve(TILE)))
    worker.start()
    worker.join()

    assert result["asset"].kind == "s3d"
    assert "exemplar" not in cohort.__dict__
    assert "exemplar" not in entry.__dict__


def _fsh_tile(vdat, tile_id, file_name="tiles.dat"):
    entries = [SC4Entry(struct.pack("IIIII", FSH_TYPE, NETWORK_FSH_GROUP, tile_id + z, 0, 0), 0, file_name)
               for z in range(5)]
    vdat.addEntries(entries, None, False, False)
    return entries


def test_a_resolve_during_invalidate_does_not_cache_a_missing_tile():
    vdat = make_vdat(read_properties=False)
    _fsh_tile(vdat, TILE)
    resolver = NetworkTileResolver(vdat)
    real = resolver._resolve_tile_exemplar_s3d

    def invalidate_on_the_gui_thread(tile_id):
        resolver._resolve_tile_exemplar_s3d = real
        resolver.invalidate()
        return None, None

    resolver._resolve_tile_exemplar_s3d = invalidate_on_the_gui_thread
    resolver.get_tile_thumbnail_pil(TILE)

    assert resolver.resolve(TILE).kind == "fsh"


def _fsh_body(width, directory_entries=1):
    """An FSH whose first bitmap is *width* px wide, after a directory of *directory_entries* entries."""
    first = 16 + 8 * directory_entries
    directory = b"".join(b"G%03d" % n + struct.pack("<I", first) for n in range(directory_entries))
    header = b"SHPI" + struct.pack("<I", first + 16 + 4096) + struct.pack("<I", directory_entries) + b"G264"
    return header + directory + b"\x60\x00\x00\x00" + struct.pack("<HHII", width, width, 0, 0) + bytes(4096)


@pytest.mark.parametrize("directory_entries", [1, 8])
def test_fsh_widths_reads_the_width_of_a_compressed_entry(tmp_path, directory_entries):
    from sc4pimx.NetworkTileResolver import _fsh_widths

    stream = QFS._encode(_fsh_body(64, directory_entries))
    raw = struct.pack("<I", len(stream) + 4) + stream
    path = tmp_path / "tiles.dat"
    path.write_bytes(b"pad!" + raw)
    entry = SC4Entry(struct.pack("IIIII", FSH_TYPE, NETWORK_FSH_GROUP, TILE, 4, len(raw)), 0, str(path))

    assert _fsh_widths([entry]) == {TILE: 64}


def test_the_tile_list_reads_its_files_without_the_resolver_lock(monkeypatch):
    import sc4pimx.NetworkTileResolver as ntr

    vdat = make_vdat(read_properties=False)
    _fsh_tile(vdat, TILE)
    resolver = NetworkTileResolver(vdat)
    resolved = []
    real_widths = ntr._fsh_widths

    def widths_while_a_worker_resolves(entries):
        worker = threading.Thread(target=lambda: resolved.append(resolver.resolve(TILE).kind))
        worker.start()
        worker.join(timeout=5)
        return real_widths(entries)

    monkeypatch.setattr(ntr, "_fsh_widths", widths_while_a_worker_resolves)
    tiles = resolver.list_browseable_tiles()

    assert resolved == ["fsh"]
    assert [t.tile_id for t in tiles] == [TILE]


def test_the_tile_list_and_resolve_agree_on_the_kind():
    vdat = make_vdat()
    _fsh_tile(vdat, TILE)
    _tile_exemplar(vdat, TILE, cohort_tgi=(0, 0, 0))  # FSH and an RKT: the game draws the model
    _fsh_tile(vdat, 0x5D550000)
    plain, _ex = make_exemplar_entry(vdat, (EXEMPLAR_TYPE, ROAD_TILE_GROUP, 0x5D550000), [(PROP_EXEMPLAR_TYPE, [1])])
    empty, _ex = make_exemplar_entry(vdat, (EXEMPLAR_TYPE, ROAD_TILE_GROUP, 0x5D560000), [(PROP_EXEMPLAR_TYPE, [1])])
    vdat.addEntries([plain, empty], None, False, False)
    resolver = NetworkTileResolver(vdat)

    kinds = {t.tile_id: t.kind for t in resolver.list_browseable_tiles()}

    assert kinds == {TILE: "s3d", 0x5D550000: "fsh", 0x5D560000: "missing"}
    assert kinds == {tid: resolver.resolve(tid).kind for tid in kinds}


def test_the_t21_counts_of_the_tile_list_follow_every_t21_change():
    from sc4pimx.SC4DatTools import CreateAProp
    from sc4pimx.SC4T21Data import EXEMPLAR_TYPE_T21, PROP_NETWORK_TILE_ID, T21_GROUP_ID

    other = 0x5D550000
    vdat = make_vdat()
    _fsh_tile(vdat, TILE)
    _fsh_tile(vdat, other)
    resolver = vdat.GetNetworkTileResolver()

    def counts():
        return {t.tile_id: t.t21_count for t in resolver.list_browseable_tiles()}

    assert counts() == {TILE: 0, other: 0}
    entry, ex = make_exemplar_entry(vdat, (EXEMPLAR_TYPE, T21_GROUP_ID, 0x1001),
                                    [(PROP_EXEMPLAR_TYPE, [EXEMPLAR_TYPE_T21]), (PROP_NETWORK_TILE_ID, [TILE])])
    vdat.addEntries([entry], None, False, False)
    desc = vdat.AddT21Entry(entry, release_exemplar=False)
    assert counts() == {TILE: 1, other: 0}

    ex.AddTextProp(CreateAProp(vdat.properties[PROP_NETWORK_TILE_ID], [other]))
    vdat.RefreshT21Descriptor(desc, ex)
    assert counts() == {TILE: 0, other: 1}

    vdat.UnregisterT21Descriptor(desc)
    assert counts() == {TILE: 0, other: 0}


def test_a_bad_tile_texture_logs_one_warning(caplog):
    vdat = make_vdat(read_properties=False)
    for entry in _fsh_tile(vdat, TILE):
        entry.content = entry.rawContent = b"SHPI broken"
    resolver = NetworkTileResolver(vdat)

    with caplog.at_level(logging.WARNING, logger="sc4pimx.NetworkTileResolver"):
        assert resolver.load_texture(TILE) is None
        assert resolver.load_texture(TILE) is None
        resolver.get_tile_thumbnail_pil(TILE, size=64)
        resolver.get_tile_thumbnail_pil(TILE, size=32)

    warnings = [r.getMessage() for r in caplog.records if r.levelno == logging.WARNING]
    assert len(warnings) == 2
    assert all("0x5D54000" in w and "tiles.dat" in w for w in warnings)
