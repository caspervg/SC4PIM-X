import struct
import threading

from conftest import add_cohort, make_exemplar_entry, make_vdat

from sc4pimx.NetworkTileResolver import NetworkTileResolver
from sc4pimx.SC4Constants import EXEMPLAR_TYPE, NETWORK_S3D_GROUP, PROP_EXEMPLAR_TYPE, RKT1, S3D_TYPE
from sc4pimx.SC4DataFunctions import first_rkt
from sc4pimx.SC4DatTools import PARSED_EXEMPLAR_KINDS, SC4Exemplar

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
