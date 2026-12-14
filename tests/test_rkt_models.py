from types import SimpleNamespace

import pytest

from sc4pimx.SC4Data import (
    RKT0, RKT1, RKT2, RKT3, RKT4, RKT5, S3D_TYPE, ResourceViewer, SC4Model, first_rkt, model_viewer,
)

G = 0x1234


def _vdat(*iids):
    have = {(S3D_TYPE, G, i) for i in iids}
    return SimpleNamespace(
        getEntry=lambda t, g, i: SimpleNamespace(tgi=(t, g, i), fileName="m.dat") if (t, g, i) in have else None,
        standardModelsDict={}, otherModelsDict={}, atcsDict={}, standardModels=[], otherModels=[],
    )


def _exemplar(props):
    return SimpleNamespace(GetProp=props.get)


def _rkt1_iids(base):
    return [base + z * 0x100 + s * 0x10 for z in range(5) for s in range(4)]


def test_first_rkt_uses_the_game_order():
    ex = _exemplar({RKT4: [0, 0, 0, 0, RKT0, S3D_TYPE, G, 1], RKT3: [S3D_TYPE, G, 1, 2, 3, 4, 5]})
    assert first_rkt(ex)[0] == RKT3
    assert first_rkt(_exemplar({})) is None


def test_rkt1_with_missing_views_is_valid_but_not_complete():
    model = SC4Model(G, 0x100000, _vdat(0x100000, 0x100400))
    assert model.is_valid and not model.complete
    assert model.s3dMeshes[0][0].entry is not None and model.s3dMeshes[0][1].entry is None
    assert model.s3dMeshes[4][0].entry.tgi[2] == 0x100400
    assert SC4Model(G, 0x100000, _vdat(*_rkt1_iids(0x100000))).complete
    assert not SC4Model(G, 0x100000, _vdat()).is_valid


def test_rkt2_maps_its_twenty_ids_by_zoom_and_view():
    ids = [0x200000 + n for n in range(20)]
    viewer = ResourceViewer(RKT2, [S3D_TYPE, G] + ids, _vdat(*ids), None)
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
    viewer = ResourceViewer(RKT4, data, _vdat(0x300000, 0x400000, 0x500000), None)
    assert len(viewer.viewingData) == 3
    assert {state: len(group) for state, group in viewer.stateModels.items()} == {0: 2, 2: 1}
    assert viewer.stateModels[0][1][1] == (4, 5, 6)
    assert viewer.stateModels[2][0][1] == (0x10000, 0, 0)
    assert viewer.stateCount == 3


def test_rkt4_with_a_very_high_state_is_fast():
    import time

    start = time.perf_counter()
    viewer = ResourceViewer(RKT4, [0xFFFFFFFF, 0, 0, 0, RKT0, S3D_TYPE, G, 0x500000], _vdat(0x500000), None)
    assert time.perf_counter() - start < 1
    assert list(viewer.stateModels) == [0xFFFFFFFF]


def test_rkt5_adds_one_model_per_state():
    viewer = ResourceViewer(RKT5, [S3D_TYPE, G, 0x600000], _vdat(0x600000, 0x610000), None)
    assert [m.IID for m in viewer.viewingData] == [0x600000, 0x610000]


def test_short_rkt5_has_no_model():
    assert ResourceViewer(RKT5, [S3D_TYPE, G], _vdat(0x600000), None).viewingData == []


def test_model_viewer_reads_zoom_mask_and_full_geometry():
    vdat = _vdat(0x700000)
    viewer = model_viewer(_exemplar({RKT0: [S3D_TYPE, G, 0x700000], 0x0ABFC024: [0x1C], 0xE83A081D: [1]}), vdat)
    assert viewer.zoom_mask == 0x1C and viewer.full_geometry
    plain = model_viewer(_exemplar({RKT0: [S3D_TYPE, G, 0x700000]}), vdat)
    assert plain.zoom_mask == 0x1F and not plain.full_geometry


def _submitted(mesh_class, offset, rot_flag, full_geometry, shadow=False):
    """The meshes that _draw_state_member submits, each with its model matrix."""
    import sc4pimx.SC4LotPreview as preview

    model = object.__new__(mesh_class)
    model.mainMesh = object()
    model.s3dMeshes = [model.mainMesh]
    submitted = []

    class Dummy:
        _render_context = preview.TransformStack()
        SHADOW_PROJECTOR_YAW = preview.LotEditorWin.SHADOW_PROJECTOR_YAW

        def _submit_s3d_model(self, chosen, *_args, **_kwargs):
            submitted.append((chosen, self._render_context.model.copy()))

    preview.LotEditorWin._draw_state_member(
        Dummy(), model, offset, 0.0, 0, rot_flag, 0, None, None, None, shadow=shadow,
        shadow_direction=(0.5, -1.0, 0.25), full_geometry=full_geometry,
    )
    return submitted


@pytest.mark.parametrize("zoom, drawn", [(0, False), (1, False), (2, True), (4, True)])
def test_draw_model_skips_zooms_outside_the_mask(zoom, drawn):
    import sc4pimx.SC4LotPreview as preview

    mesh = object.__new__(preview.SC4ModelMesh)
    mesh.mainMesh = object()
    viewer = SimpleNamespace(viewingData=[mesh], zoom_mask=0x1C, full_geometry=True)
    submitted = []

    class Dummy:
        nightMode = False
        _render_context = preview.TransformStack()
        _draw_state_member = preview.LotEditorWin._draw_state_member

        def _ensure_s3d_shader_program(self):
            return None

        def _lot_lighting_state(self, *_args):
            return None

        def _submit_s3d_model(self, chosen, *_args, **_kwargs):
            submitted.append(chosen)

    preview.LotEditorWin.DrawModel(Dummy(), (0, 0, 0), viewer, 0.0, 0, 0, zoom)
    assert submitted == ([mesh.mainMesh] if drawn else [])


def test_full_geometry_mesh_keeps_its_offset():
    import sc4pimx.SC4LotPreview as preview

    for rot_flag in range(4):
        (_mesh, model), = _submitted(preview.SC4ModelMesh, (1.0, 2.0, 3.0), rot_flag, True)
        assert model[0:3, 3] == pytest.approx((-1.0, 2.0, -3.0))


@pytest.mark.parametrize("rot_flag", range(4))
def test_full_geometry_mesh_turns_like_the_offset_of_an_rkt0_model(rot_flag):
    import sc4pimx.SC4LotPreview as preview

    def rkt0_offset(flag):
        (_mesh, model), = _submitted(preview.SC4ModelMesh, (1.0, 0.0, 0.0), flag, False)
        return model[0:3, 3]

    (_mesh, model), = _submitted(preview.SC4ModelMesh, (0.0, 0.0, 0.0), rot_flag, True)

    # The turn from orientation 0 moves an RKT0 offset; a full-geometry model turns the same way.
    assert model[0:3, 0:3] @ rkt0_offset(0) == pytest.approx(rkt0_offset(rot_flag))


@pytest.mark.parametrize("rot_flag", range(4))
def test_full_geometry_shadow_has_the_projector_quarter_turn(rot_flag):
    import sc4pimx.SC4LotPreview as preview

    (_mesh, visible), = _submitted(preview.SC4ModelMesh, (0.0, 0.0, 0.0), rot_flag, True)
    (_mesh, shadow), = _submitted(preview.SC4ModelMesh, (0.0, 0.0, 0.0), rot_flag, True, shadow=True)

    assert shadow == pytest.approx(visible @ preview.SC4Matrix.rotate_y(preview.LotEditorWin.SHADOW_PROJECTOR_YAW))


@pytest.mark.parametrize("mirrored", (False, True))
def test_draw_model_passes_the_mirror_to_each_mesh(mirrored):
    import sc4pimx.SC4LotPreview as preview

    mesh = object.__new__(preview.SC4ModelMesh)
    mesh.mainMesh = object()
    viewer = SimpleNamespace(viewingData=[mesh], full_geometry=True)
    flags = []

    class Dummy:
        nightMode = False
        _render_context = preview.TransformStack()
        _draw_state_member = preview.LotEditorWin._draw_state_member

        def _ensure_s3d_shader_program(self):
            return None

        def _lot_lighting_state(self, *_args):
            return None

        def _submit_s3d_model(self, _chosen, *_args, **kwargs):
            flags.append(kwargs["mirrored"])

    preview.LotEditorWin.DrawModel(Dummy(), (0, 0, 0), viewer, 0.0, 0, 0, 4, anchor=(1, 0, 1), mirrored=mirrored)
    assert flags == [mirrored]
