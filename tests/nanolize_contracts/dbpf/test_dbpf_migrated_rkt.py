from types import SimpleNamespace

from sc4pimx.SC4Constants import RKT0, RKT1, RKT2, RKT3, RKT4, RKT5, S3D_TYPE
from sc4pimx.SC4Data import ResourceViewer, first_rkt, model_viewer

G = 0x1234


def fake_vdat(*iids):
    have = {(S3D_TYPE, G, i) for i in iids}
    return SimpleNamespace(
        getEntry=lambda t, g, i: SimpleNamespace(tgi=(t, g, i), fileName="m.dat") if (t, g, i) in have else None,
        standardModelsDict={}, otherModelsDict={}, atcsDict={}, standardModels=[], otherModels=[],
    )


def fake_exemplar(props):
    return SimpleNamespace(GetProp=props.get)


def test_first_rkt_uses_the_game_order():
    ex = fake_exemplar({RKT4: [0, 0, 0, 0, RKT0, S3D_TYPE, G, 1], RKT3: [S3D_TYPE, G, 1, 2, 3, 4, 5]})
    assert first_rkt(ex)[0] == RKT3
    assert first_rkt(fake_exemplar({})) is None


def test_rkt2_maps_its_twenty_ids_by_zoom_and_view():
    ids = [0x200000 + n for n in range(20)]
    viewer = ResourceViewer(RKT2, [S3D_TYPE, G] + ids, fake_vdat(*ids), None)
    meshes = viewer.viewingData[0].s3dMeshes
    # our view order is game slots 0, 3, 2, 1
    assert [m.entry.tgi[2] - 0x200000 for m in meshes[1]] == [4, 7, 6, 5]


def test_rkt4_reads_records_of_each_inner_length_and_keeps_state_gaps():
    rkt3 = [S3D_TYPE, G, 0x300000, 0x300100, 0x300200]
    data = (
        [0, 1, 2, 3, RKT3] + rkt3
        + [2, 0x10000, 0, 0, RKT1, S3D_TYPE, G, 0x400000]
        + [0, 4, 5, 6, RKT0, S3D_TYPE, G, 0x500000]
    )
    viewer = ResourceViewer(RKT4, data, fake_vdat(0x300000, 0x400000, 0x500000), None)
    assert len(viewer.viewingData) == 3
    assert {state: len(group) for state, group in viewer.stateModels.items()} == {0: 2, 2: 1}
    assert viewer.stateModels[0][1][1] == (4, 5, 6)
    assert viewer.stateModels[2][0][1] == (0x10000, 0, 0)
    assert viewer.stateCount == 3


def test_rkt4_with_a_very_high_state_is_fast():
    import time

    start = time.perf_counter()
    viewer = ResourceViewer(RKT4, [0xFFFFFFFF, 0, 0, 0, RKT0, S3D_TYPE, G, 0x500000], fake_vdat(0x500000), None)
    assert time.perf_counter() - start < 1
    assert list(viewer.stateModels) == [0xFFFFFFFF]


def test_rkt5_adds_one_model_per_state():
    viewer = ResourceViewer(RKT5, [S3D_TYPE, G, 0x600000], fake_vdat(0x600000, 0x610000), None)
    assert [m.IID for m in viewer.viewingData] == [0x600000, 0x610000]


def test_short_rkt5_has_no_model():
    assert ResourceViewer(RKT5, [S3D_TYPE, G], fake_vdat(0x600000), None).viewingData == []


def test_model_viewer_reads_zoom_mask_and_full_geometry():
    vdat = fake_vdat(0x700000)
    viewer = model_viewer(fake_exemplar({RKT0: [S3D_TYPE, G, 0x700000], 0x0ABFC024: [0x1C], 0xE83A081D: [1]}), vdat)
    assert viewer.zoom_mask == 0x1C and viewer.full_geometry
    plain = model_viewer(fake_exemplar({RKT0: [S3D_TYPE, G, 0x700000]}), vdat)
    assert plain.zoom_mask == 0x1F and not plain.full_geometry
