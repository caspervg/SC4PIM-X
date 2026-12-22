import struct
import threading

from sc4pimx.NetworkTileResolver import (
    FSH_TYPE,
    NETWORK_FSH_GROUP,
    NETWORK_S3D_GROUP,
    NETWORK_TILE_EXEMPLAR_GROUP,
    S3D_TYPE,
    NetworkTileResolver,
    load_sc4path_info,
)
from sc4pimx.SC4Constants import EXEMPLAR_TYPE, PROP_EXEMPLAR_TYPE
from sc4pimx.SC4DataFunctions import first_rkt
from sc4pimx.SC4DatTools import PARSED_EXEMPLAR_KINDS, SC4Entry, SC4Exemplar
from sc4pimx.SC4PathReader import SC4PATH_GIDS, SC4PATH_TYPE

COHORT_TYPE = 0x05342861
ROAD_TILE_GROUP = 0x2821ED93
ROAD_KIND = 0x06
COHORT_TGI = (COHORT_TYPE, 0x1234, 0x5678)
TILE = 0x5D540000
RKT1 = 0x27812821
RKT3 = 0x27812823
MODEL = (S3D_TYPE, NETWORK_S3D_GROUP, 0x5A000000)

SAMPLE_V11 = """SC4PATHS
1.1
2
3
0
-- Car_3_1
1
0
3
1
2
2.5,-8.0,0.0
2.5,8.0,0.0
-- Sim_3_1
2
0
3
1
2
2.5,-8.0,0.0
2.5,8.0,0.0
-- stopUK_car_1_255
2
1
0
1
255
2.54713,7.26555,0.0
-- stop_car_1_255
1
1
0
1
255
-2.51329,7.24569,0.0
-- stop_sim_a_0_255
1
2
1
0
255
-5.00628,6.41454,0.0
"""


class Plugins:
    """The loaded entries, as far as the tile resolver asks for them."""

    def __init__(self):
        self.allEntries = []
        self.by_tgi = {}
        self.t21TileIndex = {}

    def add(self, *entries):
        for entry in entries:
            entry.virtual_dat = self
            self.allEntries.append(entry)
            self.by_tgi[entry.tgi] = entry

    def getEntry(self, t, g, i):
        return self.by_tgi.get((t, g, i))


def binary_entry(tgi, props=(), *, cohort_tgi=(0, 0, 0), file_name="test.dat", magic=b"EQZB1###"):
    """An entry with a binary exemplar or cohort; *props* is a list of (property ID, Uint32 values)."""
    body = magic + struct.pack("IIII", *cohort_tgi, len(props))
    for prop_id, values in props:
        body += struct.pack("<IHHBHH", prop_id, 0x300, 0x80, 0, len(values), 0)
        body += struct.pack("<%dI" % len(values), *values)
    entry = SC4Entry(struct.pack("IIIII", *tgi, 0, len(body)), 0, file_name)
    entry.content = entry.rawContent = body
    return entry


def loaded_cohort(vdat, props):
    entry = binary_entry(COHORT_TGI, props, file_name="cohort.dat", magic=b"CQZB1###")
    vdat.add(entry)
    return entry


def fsh_tile_entries(vdat, tile_id, file_name="tiles.dat"):
    entries = [SC4Entry(struct.pack("IIIII", FSH_TYPE, NETWORK_FSH_GROUP, tile_id + z, 0, 0), 0, file_name)
               for z in range(5)]
    vdat.add(*entries)
    return entries


def test_model_tile_with_a_road_cohort_has_its_model():
    vdat = Plugins()
    cohort = loaded_cohort(vdat, [(PROP_EXEMPLAR_TYPE, [ROAD_KIND])])
    cohort.exemplar = SC4Exemplar(cohort, vdat)
    entry = binary_entry((EXEMPLAR_TYPE, ROAD_TILE_GROUP, TILE), [(RKT1, list(MODEL))], cohort_tgi=COHORT_TGI)
    entry.exemplar = SC4Exemplar(entry, vdat)
    vdat.add(entry)
    # The startup load does not parse the properties of a Road exemplar.
    assert ROAD_KIND not in PARSED_EXEMPLAR_KINDS
    assert first_rkt(entry.exemplar) is None

    asset = NetworkTileResolver(vdat).resolve(TILE)

    assert asset.kind == "s3d"
    assert asset.s3d_rkt == (RKT1, MODEL)


def test_a_worker_resolve_does_not_load_a_shared_cohort():
    vdat = Plugins()
    cohort = loaded_cohort(vdat, [])
    entry = binary_entry((EXEMPLAR_TYPE, ROAD_TILE_GROUP, TILE), [(RKT1, list(MODEL))], cohort_tgi=COHORT_TGI)
    vdat.add(entry)
    resolver = NetworkTileResolver(vdat)
    result = {}

    worker = threading.Thread(target=lambda: result.update(asset=resolver.resolve(TILE)))
    worker.start()
    worker.join()

    assert result["asset"].kind == "s3d"
    assert not hasattr(cohort, "exemplar")
    assert not hasattr(entry, "exemplar")


def test_the_tile_list_and_resolve_agree_on_the_kind():
    vdat = Plugins()
    fsh_tile_entries(vdat, TILE)
    # FSH and an RKT: the game draws the model
    modelled = binary_entry((EXEMPLAR_TYPE, ROAD_TILE_GROUP, TILE), [(RKT1, list(MODEL))])
    fsh_tile_entries(vdat, 0x5D550000)
    plain = binary_entry((EXEMPLAR_TYPE, ROAD_TILE_GROUP, 0x5D550000), [(PROP_EXEMPLAR_TYPE, [1])])
    empty = binary_entry((EXEMPLAR_TYPE, ROAD_TILE_GROUP, 0x5D560000), [(PROP_EXEMPLAR_TYPE, [1])])
    for entry in (modelled, plain, empty):
        entry.exemplar = SC4Exemplar(entry, vdat)
    vdat.add(modelled, plain, empty)
    resolver = NetworkTileResolver(vdat)

    kinds = {t.tile_id: t.kind for t in resolver.list_browseable_tiles()}

    assert kinds == {TILE: "s3d", 0x5D550000: "fsh", 0x5D560000: "missing"}
    assert kinds == {tid: resolver.resolve(tid).kind for tid in kinds}


def test_model_tile_has_no_wealth_variations():
    # Wide_Tram_in_Road.dat: 0x5C572D10 and 0x5C572D20 are two tiles with models, 0x10 apart.
    vdat = Plugins()
    entries = [SC4Entry(struct.pack("IIIII", FSH_TYPE, NETWORK_FSH_GROUP, base + zoom, 0, 0), 0, "tram.dat")
               for base in (0x5C572D10, 0x5C572D20) for zoom in range(5)]
    tile = binary_entry((EXEMPLAR_TYPE, NETWORK_TILE_EXEMPLAR_GROUP, 0x5C572D10),
                   [(RKT3, [S3D_TYPE, NETWORK_S3D_GROUP, 0x5C572D10])], file_name="tram.dat")
    tile.exemplar = SC4Exemplar(tile, vdat)
    vdat.add(*entries, tile)
    resolver = NetworkTileResolver(vdat)

    asset = resolver.resolve(0x5C572D10)
    assert asset.kind == "s3d"
    assert asset.available_variations == (0,)
    assert asset.best_fsh_entry(variation=1, preferred_zoom=4).tgi[2] == 0x5C572D14


def test_one_sc4path_lookup_serves_the_network_tiles():
    text = SAMPLE_V11.encode("ascii")
    entry = SC4Entry(struct.pack("IIIII", SC4PATH_TYPE, SC4PATH_GIDS[0], 0x5000, 0, len(text)), 0, "paths.dat")
    entry.content = entry.rawContent = text
    vdat = Plugins()
    vdat.add(entry)

    info = load_sc4path_info(vdat, 0x5000)

    assert info["entry"] is entry and info["error"] == "" and info["path_file"] is not None
    # The lookup does not drop the loaded content of the entry.
    assert entry.content is text
    assert load_sc4path_info(vdat, 0x5001)["error"] == "missing"
