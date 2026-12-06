"""Unit tests for LE-X rendering optimizations: caching, invalidation, math, and UBO instancing."""
from types import SimpleNamespace

import numpy
import pytest

import sc4pimx.SC4LotPreview as preview
import sc4pimx.SC4Matrix as SC4Matrix
import sc4pimx.S3DReader as S3DReader
import sc4pimx.S3DShaders as S3DShaders
from sc4pimx.SC4DataFunctions import ToCoord, ToTile
from sc4pimx.SC4Renderer import TransformStack


def test_sc4matrix_identity_returns_independent_writable_copies():
    m1 = SC4Matrix.identity()
    m2 = SC4Matrix.identity()
    assert m1 is not m2
    assert numpy.array_equal(m1, numpy.identity(4, dtype=numpy.float64))
    m1[0, 3] = 42.0
    assert m2[0, 3] == 0.0
    assert SC4Matrix.identity()[0, 3] == 0.0


def test_transform_stack_inplace_ops_match_matrix_multiplication():
    proj = SC4Matrix.ortho(-100, 100, -100, 100, 1000, -1000)
    stack = TransformStack(proj)
    ref = SC4Matrix.identity()

    stack.scale(2.0, 3.0, -4.0)
    ref = ref @ SC4Matrix.scale(2.0, 3.0, -4.0)
    assert numpy.allclose(stack.model, ref)

    stack.translate(5.5, -2.0, 7.25)
    ref = ref @ SC4Matrix.translate(5.5, -2.0, 7.25)
    assert numpy.allclose(stack.model, ref)

    stack.rotate(90.0, 0, 1, 0)
    ref = ref @ SC4Matrix.rotate(90.0, 0, 1, 0)
    assert numpy.allclose(stack.model, ref)

    # Zero-op fast paths
    before = stack.model.copy()
    stack.translate(0.0, 0.0, 0.0)
    stack.scale(1.0, 1.0, 1.0)
    stack.rotate(0.0, 0, 1, 0)
    assert numpy.array_equal(stack.model, before)

    # Pushed restores on normal exit and exception
    with stack.pushed():
        stack.translate(10.0, 20.0, 30.0)
        assert not numpy.array_equal(stack.model, before)
    assert numpy.array_equal(stack.model, before)

    with pytest.raises(RuntimeError):
        with stack.pushed():
            stack.translate(1.0, 2.0, 3.0)
            raise RuntimeError("boom")
    assert numpy.array_equal(stack.model, before)


def test_to_tile_and_to_coord_preserve_32bit_signed_wraparound():
    assert ToTile(0) == 0.0
    assert ToCoord(0) == 0.0
    assert ToTile(1048576) == 1.0
    assert ToCoord(1048576) == 16.0
    assert ToTile(0xFFFFFFFF) == pytest.approx(-1.0 / 1048576.0)
    assert ToCoord(0xFFFFFFFF) == pytest.approx(-16.0 / 1048576.0)
    assert ToTile(0x80000000) == pytest.approx(-2048.0)
    assert ToCoord(0x80000000) == pytest.approx(-32768.0)


def test_rotate_shadow_dir_y_matches_matrix_rotation():
    direction = (0.5, -1.0, 0.25)
    for yaw in (0.0, 90.0, -90.0, 180.0, -180.0, 270.0, -270.0, 37.5):
        expected = SC4Matrix.rotate_y(-yaw)[0:3, 0:3] @ numpy.asarray(direction, dtype=numpy.float64)
        expected_rounded = tuple(round(float(v), 6) for v in expected)
        actual = preview._rotate_shadow_dir_y(direction[0], direction[1], direction[2], yaw)
        assert actual == expected_rounded


def test_s3d_cached_shadow_decals_reuses_components_and_decals(monkeypatch):
    positions = numpy.asarray(
        ((-2, 0, -1), (2, 0, -1), (2, 4, 1), (-2, 4, 1)),
        dtype=numpy.float32,
    )
    uvs = numpy.asarray(((0, 0), (1, 0), (1, 1), (0, 1)), dtype=numpy.float32)
    indices = numpy.asarray((0, 1, 2, 0, 2, 3), dtype=numpy.uint16)
    index_buffer = (indices.tobytes(), len(indices))
    prim_block = [(0, 0, 6)]
    vb = {"positions": positions, "uvs": uvs}

    mesh = S3DReader.S3D(None)
    calls = {"components": 0, "decal": 0}
    real_comp = S3DReader._connected_primitive_components
    real_decal = S3DReader.project_shadow_decal

    def counted_comp(*args, **kwargs):
        calls["components"] += 1
        return real_comp(*args, **kwargs)

    def counted_decal(*args, **kwargs):
        calls["decal"] += 1
        return real_decal(*args, **kwargs)

    monkeypatch.setattr(S3DReader, "_connected_primitive_components", counted_comp)
    monkeypatch.setattr(S3DReader, "project_shadow_decal", counted_decal)

    d1 = (0.5, -1.0, 0.25)
    key1 = (0.5, -1.0, 0.25, 0.0)
    res1 = mesh._cached_shadow_decals(0, 0, 0, vb, index_buffer, prim_block, d1, 0.0, key1)
    res2 = mesh._cached_shadow_decals(0, 0, 0, vb, index_buffer, prim_block, d1, 0.0, key1)
    assert res1 is res2
    assert calls == {"components": 1, "decal": 1}

    # Changing direction reuses cached connected components, recomputes decal once
    d2 = (-0.5, -1.0, 0.25)
    key2 = (-0.5, -1.0, 0.25, 0.0)
    res3 = mesh._cached_shadow_decals(0, 0, 0, vb, index_buffer, prim_block, d2, 0.0, key2)
    assert res3 is not res1
    assert calls == {"components": 1, "decal": 2}


def test_shader_programs_accept_up_to_max_instances_and_skip_redundant_material(monkeypatch):
    calls = []

    for name in (
        "glUseProgram", "glUniform1i", "glUniform1f", "glUniform3f", "glUniform4f",
        "glUniformMatrix4fv", "glBindBufferBase", "glBufferSubData",
    ):
        monkeypatch.setattr(S3DShaders, name, lambda *a, _n=name: calls.append(_n))

    lighting = S3DShaders.SC4LightingProgram.__new__(S3DShaders.SC4LightingProgram)
    lighting.program = 1
    lighting._uniforms = {
        k: i for i, k in enumerate([
            "texture", "night_texture", "night", "global_color", "ambient_color", "sun_dir", "sun_color",
            "sky_dir", "sky_color", "terrain_normal", "terrain_shadow_amount",
            "use_environment_map", "environment_color", "prelit", "emissive",
            "mvp", "instanced", "alpha_func", "alpha_threshold", "textured",
        ])
    }
    lighting._instance_ubo = 99
    lighting._current_lighting = None
    lighting._bound = False
    lighting._instanced_mode = None
    lighting._material_state = None

    uploaded = []
    monkeypatch.setattr(S3DShaders, "glBufferSubData", lambda _t, _o, _s, data: uploaded.append(data.copy()))

    # Use a non-symmetric matrix so row-major vs column-major transpose is verified.
    sample = SC4Matrix.translate(12.0, 34.0, 56.0).astype(numpy.float32)
    batch = numpy.broadcast_to(sample, (S3DShaders.MAX_S3D_INSTANCES, 4, 4)).copy()
    lighting.bind_instanced(S3DShaders.DAY_PRESET, batch)
    assert "glBindBufferBase" in calls
    assert len(uploaded) == 1
    assert numpy.array_equal(uploaded[0][0], sample.T)

    calls.clear()
    lighting.set_material(alpha_func=4, alpha_threshold=0.5, textured=True, emissive=False)
    first_count = len(calls)
    assert first_count == 5
    lighting.set_material(alpha_func=4, alpha_threshold=0.5, textured=True, emissive=False)
    assert len(calls) == first_count  # redundant call skipped

    with pytest.raises(ValueError):
        lighting.bind_instanced(S3DShaders.DAY_PRESET, [])
    with pytest.raises(ValueError):
        lighting.bind_instanced(
            S3DShaders.DAY_PRESET,
            numpy.zeros((S3DShaders.MAX_S3D_INSTANCES + 1, 4, 4), dtype=numpy.float32),
        )


def test_tile_batch_cache_reuses_vbos_and_invalidates_on_edit(monkeypatch):
    monkeypatch.setattr(preview, "glEnable", lambda *_a: None)
    monkeypatch.setattr(preview, "glDisable", lambda *_a: None)
    monkeypatch.setattr(preview, "glBlendFunc", lambda *_a: None)

    created = []
    released = []
    drawn = []

    class FakePrimitives:
        def create_static_quad_batch(self, quads, uv_quads=None):
            handle = (len(created) + 1, len(created) + 101, len(quads) * 6)
            created.append((handle, len(quads)))
            return handle

        def release_static_batch(self, batch):
            released.append(batch)

        def draw_static_batches(self, mode, batches, mvp, *, tint=(1, 1, 1, 1), sampler=0, texture_mode=1):
            drawn.append((len(batches), tint))

    class FakeSamplers:
        def get(self, *_a, **_kw):
            return 7

    class FakeRenderer:
        def __init__(self):
            self.primitives = FakePrimitives()
            self.samplers = FakeSamplers()
            self.registered = []

        def register(self, res):
            self.registered.append(res)

    editor = preview.LotEditorWin.__new__(preview.LotEditorWin)
    editor.glCanvas2D = SimpleNamespace(renderer=FakeRenderer())
    editor.zoom2D = 4
    editor.zoom3D = 4
    editor.lotSizeXOffset = 16.0
    editor.lotSizeYOffset = 16.0
    editor.textures = {1: ([10, 11, 12, 13, 14],), 2: ([20, 21, 22, 23, 24],)}
    editor.texBases = [[0, 0, 0, 1, 1], [1, 0, 0, 1, 2]]
    editor.texOverlays = []
    editor._render_context = TransformStack()

    # Frame 1: builds 1 static batch for texture 1
    editor._draw_tile_batches(editor.texBases, False, (1.0, 1.0, 1.0, 1.0), three_d=True)
    assert len(created) == 1
    assert len(released) == 0

    # Frame 2 with different tint (e.g. night mode): reuses static batch, no rebuild!
    editor._draw_tile_batches(editor.texBases, False, (0.5, 0.5, 0.6, 1.0), three_d=True)
    assert len(created) == 1
    assert len(released) == 0
    assert drawn[-1][1] == (0.5, 0.5, 0.6, 1.0)

    # Mutate a tile (rotate flag): releases old batch and rebuilds
    editor.texBases[0][2] = 1
    editor._draw_tile_batches(editor.texBases, False, (1.0, 1.0, 1.0, 1.0), three_d=True)
    assert len(created) == 2
    assert len(released) == 1

    # Explicit teardown releases remaining batch
    editor._release_tile_batch_cache()
    assert len(released) == 2


def test_vectorized_sc4model_mvp_matches_transform_stack():
    proj = SC4Matrix.ortho(-80, 80, -60, 60, 40000, -40000)
    scene_model = (
        SC4Matrix.scale(2.0, 2.0, -2.0)
        @ SC4Matrix.translate(-5.0, -3.0, -7.0)
        @ SC4Matrix.rotate_x(45.0)
        @ SC4Matrix.rotate_y(90.0 - 22.5)
    )
    scene_mvp = proj @ scene_model
    scene_mvp_f32 = numpy.ascontiguousarray(scene_mvp, dtype=numpy.float32)

    rot2D = 90.0
    view_yaw = -rot2D
    main_base_mvp = numpy.ascontiguousarray(scene_mvp @ SC4Matrix.rotate_y(view_yaw), dtype=numpy.float32)

    coords = [(12.5, 0.0, -8.25), (-40.0, 3.5, 22.0), (0.0, 0.0, 0.0)]
    arr = numpy.asarray(coords, dtype=numpy.float32)
    vec_mvps = numpy.broadcast_to(main_base_mvp, (len(coords), 4, 4)).copy()
    vec_mvps[:, :, 3] = arr @ scene_mvp_f32[:, 0:3].T + scene_mvp_f32[:, 3]

    for i, (tx, ty, tz) in enumerate(coords):
        stack = TransformStack(proj, scene_model.copy())
        stack.translate(tx, ty, tz)
        stack.rotate(view_yaw, 0, 1, 0)
        ref_mvp = numpy.ascontiguousarray(stack.mvp, dtype=numpy.float32)
        assert numpy.allclose(vec_mvps[i], ref_mvp, atol=1e-5)


def test_marker_batch_cache_reuses_vbos_and_preserves_missing_lines(monkeypatch):
    monkeypatch.setattr(preview, "glEnable", lambda *_a: None)
    monkeypatch.setattr(preview, "glDisable", lambda *_a: None)
    monkeypatch.setattr(preview, "glBlendFunc", lambda *_a: None)

    created_quads = []
    created_lines = []
    released = []
    drawn = []

    class FakePrimitives:
        def create_static_quad_batch(self, quads, uv_quads=None):
            h = ("q", len(created_quads) + 1, len(quads) * 6)
            created_quads.append(h)
            return h

        def create_static_line_batch(self, positions):
            h = ("l", len(created_lines) + 1, len(positions))
            created_lines.append(h)
            return h

        def release_static_batch(self, batch):
            if batch is not None:
                released.append(batch)

        def draw_static_batches(self, mode, batches, mvp, *, tint=(1, 1, 1, 1), sampler=0, texture_mode=1):
            drawn.append((mode, tint, texture_mode))

    class FakeRenderer:
        def __init__(self):
            self.primitives = FakePrimitives()
            self.samplers = SimpleNamespace(get=lambda *_a, **_kw: 9)

        def register(self, _res):
            pass

    editor = preview.LotEditorWin.__new__(preview.LotEditorWin)
    editor.glCanvas2D = SimpleNamespace(renderer=FakeRenderer())
    editor.lotSizeXOffset = 16.0
    editor.lotSizeYOffset = 16.0
    editor.textures = {1802442183: ([55],)}
    editor._render_context = TransformStack()
    editor.missingLines = []

    markers = [(0, 0.0, 0.0, 8.0, 8.0, True), (1, 10.0, 10.0, 18.0, 18.0, False)]

    # Frame 1: creates static quad + outline batches and populates missingLines
    editor.DrawQuadColorBatch(markers, (0.0, 0.5, 1.0, 0.7), cache_slot="props")
    assert len(created_quads) == 1
    assert len(created_lines) == 1
    assert len(editor.missingLines) == 4

    # Frame 2 with different opacity/color: reuses static batches, still emits missingLines
    editor.missingLines = []
    editor.DrawQuadColorBatch(markers, (0.0, 0.5, 1.0, 0.35), cache_slot="props")
    assert len(created_quads) == 1
    assert len(created_lines) == 1
    assert len(editor.missingLines) == 4
    assert len(released) == 0

    # Moving a marker invalidates and releases old static VBOs
    moved = [(0, 2.0, 0.0, 10.0, 8.0, True), (1, 10.0, 10.0, 18.0, 18.0, False)]
    editor.missingLines = []
    editor.DrawQuadColorBatch(moved, (0.0, 0.5, 1.0, 0.7), cache_slot="props")
    assert len(created_quads) == 2
    assert len(created_lines) == 2
    assert len(released) == 2

    # Teardown releases remaining batches
    editor._release_tile_batch_cache()
    assert len(released) == 4
