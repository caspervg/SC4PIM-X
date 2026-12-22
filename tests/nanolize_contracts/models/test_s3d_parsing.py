"""S3D chunk readers, ReadFile on real DBPF entries, and freeing a mesh."""
import logging
import struct
import sys

import numpy
import pytest

from sc4pimx.S3DReader import S3D
from sc4pimx.S3DTexturesHolder import S3DTexturesHolder
from sc4pimx.SC4DatTools import SC4Entry

TGI = (0x5AD0E817, 0xBADB57F1, 0x10632000)


def chunk(tag, payload):
    return tag + struct.pack("<I", len(payload) + 8) + payload


def head_chunk(minor=5):
    return chunk(b"HEAD", struct.pack("<HH", 1, minor))


def vert_chunk(*blocks):
    return chunk(b"VERT", struct.pack("<I", len(blocks)) + b"".join(blocks))


def vert_block(vertices, fmt=2):
    data = b"".join(struct.pack("<5f", *v) for v in vertices)
    return struct.pack("<HHI", 0, len(vertices), fmt) + data


def indx_chunk(*blocks):
    body = b"".join(struct.pack("<HHH%dH" % len(b), 0, 2, len(b), *b) for b in blocks)
    return chunk(b"INDX", struct.pack("<I", len(blocks)) + body)


def prim_chunk(*blocks):
    body = b""
    for block in blocks:
        body += struct.pack("<H", len(block)) + b"".join(struct.pack("<III", *p) for p in block)
    return chunk(b"PRIM", struct.pack("<I", len(blocks)) + body)


def material(flags, textures=(), minor=5):
    data = struct.pack("<IBBBBHIBB", flags, 4, 3, 8, 1, 0xFFFF, 0, 0, len(textures))
    for texture_id in textures:
        data += struct.pack("<IBB", texture_id, 1, 0)
        if minor == 5:
            data += struct.pack("<BB", 2, 3)
        data += struct.pack("<HHB", 0, 0, 4) + b"tex\x00"
    return data


def mats_chunk(*materials):
    return chunk(b"MATS", struct.pack("<I", len(materials)) + b"".join(materials))


def anim_chunk(frame_count=1, rate=0, mode=1, meshes=1):
    body = struct.pack("<HHHIfH", frame_count, rate, mode, 0, 0.0, meshes)
    for _ in range(meshes):
        body += struct.pack("<BB", 5, 0) + b"mesh\x00"
        body += struct.pack("<HHHH", 0, 0, 0, 0) * frame_count
    return chunk(b"ANIM", body)


TRIANGLE = ((-1.0, 0.0, -2.0, 0.0, 0.0), (3.0, 0.5, 0.0, 1.0, 0.0), (0.0, 4.0, 5.0, 0.0, 1.0))


def model(vert=None, mats=None, trailer=b"", anim=None):
    body = (head_chunk() + (vert or vert_chunk(vert_block(TRIANGLE)))
            + indx_chunk((0, 1, 2)) + prim_chunk([(0, 0, 3)])
            + (mats or mats_chunk(material(0x13, (0x09C6CC22,)))) + trailer
            + (anim_chunk() if anim is None else anim))
    return b"3DMD" + struct.pack("<I", len(body) + 8) + body


def entry_for(path, content):
    path.write_bytes(content)
    header = struct.pack("<5I", TGI[0], TGI[1], TGI[2], 0, len(content))
    return SC4Entry(header, 0, str(path))


def read_model(tmp_path, content):
    mesh = S3D(entry_for(tmp_path / "model.dat", content))
    mesh.ReadFile()
    return mesh


class Canvas:
    def __init__(self):
        self.made_current = 0

    def SetCurrent(self):
        self.made_current += 1


def test_read_file_decodes_every_chunk_and_releases_the_entry_bytes(tmp_path):
    entry = entry_for(tmp_path / "model.dat", model())
    mesh = S3D(entry)

    assert mesh.entry == entry
    assert mesh.tgi == TGI
    assert mesh.ReadFile() is None

    assert (mesh.majorRevision, mesh.minorRevision) == (1, 5)
    assert len(mesh.vertexBuffers) == 1
    buffer = mesh.vertexBuffers[0]
    numpy.testing.assert_array_equal(buffer["positions"], [[-1, 0, -2], [3, 0.5, 0], [0, 4, 5]])
    numpy.testing.assert_array_equal(buffer["uvs"], [[0, 0], [1, 0], [0, 1]])
    assert buffer["positions"].dtype == numpy.float32
    assert buffer["uvs"].dtype == numpy.float32
    assert buffer["colors"] is None
    assert mesh.IndexBlocks == [(numpy.array([0, 1, 2], dtype=numpy.uint16).tobytes(), 3)]
    assert mesh.primBlocks == [[(0, 0, 3)]]
    assert mesh.matBlocks == [{
        "flags": 0x13, "alphaFunc": 4, "depthFunc": 3, "srcBlend": 8, "dstBlend": 1,
        "alphaThreshold": 1.0,
        "textures": [{"magFilter": 2, "minFilter": 3, "textureID": 0x09C6CC22, "wrapS": 1, "wrapT": 0}],
    }]
    assert mesh.anims == {
        "frameCount": 1, "frameRate": 0, "animMode": 1,
        "animatedMeshes": [{
            "name": b"mesh",
            "frames": [{"vertBlock": 0, "indexBlock": 0, "primBlock": 0, "matsBlock": 0}],
        }],
    }
    assert (mesh.minx, mesh.miny, mesh.minz) == (-1.0, 0.0, -2.0)
    assert (mesh.maxx, mesh.maxy, mesh.maxz) == (3.0, 4.0, 5.0)
    assert (mesh.bboxX, mesh.bboxY, mesh.bboxZ) == (4.0, 4.0, 7.0)
    assert mesh.currentFrame == 0
    assert getattr(mesh, "_lastFrameTime") is None
    assert entry.content is None
    assert entry.rawContent is None


def test_bounds_cover_all_vertex_blocks_and_skip_empty_ones(tmp_path):
    far = ((10.0, -3.0, 1.0, 0.0, 0.0),)
    mesh = read_model(tmp_path, model(vert=vert_chunk(vert_block(()), vert_block(TRIANGLE), vert_block(far))))

    assert [len(b["positions"]) for b in mesh.vertexBuffers] == [0, 3, 1]
    assert (mesh.minx, mesh.miny, mesh.minz) == (-1.0, -3.0, -2.0)
    assert (mesh.maxx, mesh.maxy, mesh.maxz) == (10.0, 4.0, 5.0)
    assert (mesh.bboxX, mesh.bboxY, mesh.bboxZ) == (11.0, 7.0, 7.0)


@pytest.mark.parametrize("vert", [vert_chunk(), vert_chunk(vert_block(()))])
def test_a_model_without_vertices_has_zero_bounds(tmp_path, vert):
    mesh = read_model(tmp_path, model(vert=vert))

    assert (mesh.minx, mesh.maxx, mesh.miny, mesh.maxy, mesh.minz, mesh.maxz) == (0.0,) * 6
    assert (mesh.bboxX, mesh.bboxY, mesh.bboxZ) == (0.0, 0.0, 0.0)


def test_second_read_does_nothing_and_a_freed_mesh_reads_again(tmp_path):
    path = tmp_path / "model.dat"
    content = model()
    mesh = S3D(entry_for(path, content))
    mesh.ReadFile()
    first = mesh.vertexBuffers
    path.unlink()

    mesh.ReadFile()
    numpy.testing.assert_array_equal(mesh.vertexBuffers[0]["positions"], first[0]["positions"])

    canvas = Canvas()
    mesh.FreeMeshOnly(S3DTexturesHolder(canvas))
    for name in ("vertexBuffers", "matBlocks", "primBlocks", "IndexBlocks", "anims"):
        assert not hasattr(mesh, name)
    mesh.FreeMeshOnly(S3DTexturesHolder(canvas))

    path.write_bytes(content)
    mesh.ReadFile()
    assert len(mesh.vertexBuffers) == 1
    assert len(mesh.anims["animatedMeshes"]) == 1


def test_free_all_frees_the_textures_and_the_arrays(tmp_path):
    mesh = read_model(tmp_path, model())
    canvas = Canvas()
    holder = S3DTexturesHolder(canvas)

    mesh.FreeAll(holder)

    assert canvas.made_current >= 1
    for name in ("vertexBuffers", "matBlocks", "primBlocks", "IndexBlocks", "anims"):
        assert not hasattr(mesh, name)
    mesh.ReadFile()
    assert len(mesh.vertexBuffers) == 1


def test_free_3d_keeps_the_parsed_mesh(tmp_path):
    mesh = read_model(tmp_path, model())
    canvas = Canvas()

    mesh.free_3d(S3DTexturesHolder(canvas))

    assert canvas.made_current >= 1
    assert len(mesh.vertexBuffers) == 1
    assert len(mesh.anims["animatedMeshes"]) == 1


def test_a_mesh_without_an_entry_reads_nothing():
    mesh = S3D(None)

    assert mesh.entry is None
    assert mesh.ReadFile() is None
    assert not hasattr(mesh, "vertexBuffers")


@pytest.mark.parametrize("content", [
    b"",
    b"NOPE" + b"\x00" * 64,
    model()[:40],  # cut inside the vertex data
])
def test_an_unreadable_model_becomes_an_empty_mesh_and_is_logged(tmp_path, caplog, content):
    entry = entry_for(tmp_path / "broken.dat", content)
    mesh = S3D(entry)

    with caplog.at_level(logging.ERROR):
        mesh.ReadFile()

    expected = "Unreadable S3D 0x5AD0E817-0xBADB57F1-0x10632000 in %s: " % entry.fileName
    assert any(message.startswith(expected) for message in caplog.messages)
    assert mesh.vertexBuffers == []
    assert mesh.IndexBlocks == []
    assert mesh.primBlocks == []
    assert mesh.matBlocks == []
    assert mesh.anims == {"frameCount": 1, "frameRate": 0, "animMode": 1, "animatedMeshes": []}
    assert (mesh.minx, mesh.maxx, mesh.miny, mesh.maxy, mesh.minz, mesh.maxz) == (0.0,) * 6
    assert (mesh.bboxX, mesh.bboxY, mesh.bboxZ) == (0.0, 0.0, 0.0)
    assert mesh.currentFrame == 0
    assert getattr(mesh, "_lastFrameTime") is None
    assert entry.content is None
    assert entry.rawContent is None


def test_junk_left_inside_mats_is_skipped(tmp_path):
    mesh = read_model(tmp_path, model(trailer=b"hts\x00\x00\x00\x06\x00"))

    assert len(mesh.matBlocks) == 1
    assert [m["name"] for m in mesh.anims["animatedMeshes"]] == [b"mesh"]


def test_a_material_count_past_the_end_keeps_what_was_decoded(tmp_path):
    mats = chunk(b"MATS", struct.pack("<I", 99) + material(0x13))
    mesh = read_model(tmp_path, model(mats=mats))

    assert len(mesh.vertexBuffers) == 1
    assert mesh.matBlocks[0]["flags"] == 0x13
    assert [m["name"] for m in mesh.anims["animatedMeshes"]] == [b"mesh"]


def test_a_truncated_animation_chunk_still_leaves_the_geometry(tmp_path):
    mesh = read_model(tmp_path, model(anim=b"ANIM\x00\x00"))

    assert mesh.primBlocks == [[(0, 0, 3)]]
    assert mesh.anims["frameCount"] == 1
    assert mesh.anims["animatedMeshes"] == []
    assert mesh.bboxX == 4.0


def test_read_head_returns_the_rest_of_the_buffer():
    mesh = S3D(None)

    rest = mesh.ReadHead(head_chunk(minor=4) + b"tail")

    assert rest == b"tail"
    assert (mesh.majorRevision, mesh.minorRevision) == (1, 4)


def test_a_chunk_is_found_after_at_most_4096_junk_bytes():
    mesh = S3D(None)

    assert mesh.ReadHead(b"\x00" * 4096 + head_chunk() + b"tail") == b"tail"

    with pytest.raises(OSError) as error:
        mesh.ReadHead(b"\x00" * 4097 + head_chunk())
    assert str(error.value) == "S3D <unknown>: expected HEAD chunk, got b'\\x00\\x00\\x00\\x00'"


@pytest.mark.parametrize("reader, tag", [
    ("ReadHead", "HEAD"), ("ReadVert", "VERT"), ("ReadIndx", "INDX"),
    ("ReadPrim", "PRIM"), ("ReadMats", "MATS"), ("ReadAnim", "ANIM"),
])
def test_each_reader_rejects_a_buffer_without_its_chunk(reader, tag):
    with pytest.raises(OSError) as error:
        getattr(S3D(None), reader)(b"abcdefgh")
    assert str(error.value) == "S3D <unknown>: expected %s chunk, got b'abcd'" % tag


# (minor revision, vertex block header, floats before the colour, colour bytes, uv sets)
FORMATS = [
    (5, struct.pack("<HHI", 0, 2, 1), 4, 0),
    (5, struct.pack("<HHI", 0, 2, 2), 0, 1),
    (5, struct.pack("<HHI", 0, 2, 3), 0, 2),
    (5, struct.pack("<HHI", 0, 2, 10), 4, 1),
    (4, struct.pack("<HHI", 0, 2, 11), 4, 2),
    (4, struct.pack("<HHI", 0, 2, 0x80004001), 0, 1),
    (4, struct.pack("<HHI", 0, 2, 0x80004101), 4, 1),
    (3, struct.pack("<HHHH", 0, 2, 1, 16), 4, 0),
    (3, struct.pack("<HHHH", 0, 2, 2, 20), 0, 1),
    (3, struct.pack("<HHHH", 0, 2, 3, 28), 0, 2),
    (3, struct.pack("<HHHH", 0, 2, 10, 24), 4, 1),
    (3, struct.pack("<HHHH", 0, 2, 11, 32), 4, 2),
]


@pytest.mark.parametrize("minor, header, colour_bytes, uv_sets", FORMATS)
def test_read_vert_understands_each_vertex_format(minor, header, colour_bytes, uv_sets):
    data = b""
    for n in (0, 1):
        data += struct.pack("<3f", n, n + 1, n + 2)
        data += bytes(range(10 * n, 10 * n + colour_bytes))
        for uv_set in range(uv_sets):
            data += struct.pack("<2f", 0.25 * n + uv_set, 0.5 * n + uv_set)
    mesh = S3D(None)
    mesh.ReadHead(head_chunk(minor=minor))

    rest = mesh.ReadVert(chunk(b"VERT", struct.pack("<I", 1) + header + data) + b"tail")

    assert rest == b"tail"
    block = mesh.vertexBuffers[0]
    numpy.testing.assert_array_equal(block["positions"], [[0, 1, 2], [1, 2, 3]])
    if colour_bytes:
        numpy.testing.assert_array_equal(block["colors"], [[0, 1, 2, 3], [10, 11, 12, 13]])
        assert block["colors"].dtype == numpy.uint8
    else:
        assert block["colors"] is None
    # Only the first UV set is kept; a format without one gives zeros.
    expected_uvs = [[0, 0], [0.25, 0.5]] if uv_sets else [[0, 0], [0, 0]]
    numpy.testing.assert_array_equal(block["uvs"], expected_uvs)


def test_read_indx_and_read_prim_return_each_block():
    mesh = S3D(None)

    assert mesh.ReadIndx(indx_chunk((0, 1, 65535), ()) + b"tail") == b"tail"
    assert mesh.IndexBlocks == [(numpy.array([0, 1, 65535], dtype=numpy.uint16).tobytes(), 3), (b"", 0)]
    assert mesh.ReadPrim(prim_chunk([(0, 0, 3), (2, 3, 4)], []) + b"tail") == b"tail"
    assert mesh.primBlocks == [[(0, 0, 3), (2, 3, 4)], []]


def test_texture_filters_are_stored_only_by_revision_5():
    mesh = S3D(None)
    mesh.ReadHead(head_chunk(minor=4))

    rest = mesh.ReadMats(mats_chunk(material(1, (7, 8), minor=4), material(0, minor=4)) + b"tail")

    assert rest == b"tail"
    assert mesh.matBlocks[0]["textures"] == [
        {"magFilter": 0, "minFilter": 0, "textureID": 7, "wrapS": 1, "wrapT": 0},
        {"magFilter": 0, "minFilter": 0, "textureID": 8, "wrapS": 1, "wrapT": 0},
    ]
    assert mesh.matBlocks[1]["textures"] == []


def test_read_anim_keeps_every_frame_of_every_mesh():
    body = struct.pack("<HHHIfH", 2, 15, 3, 0, 0.0, 2)
    body += struct.pack("<BB", 2, 0) + b"a\x00" + struct.pack("<8H", 0, 1, 2, 3, 4, 5, 6, 7)
    body += struct.pack("<BB", 0, 0) + struct.pack("<8H", *range(8, 16))
    mesh = S3D(None)

    assert mesh.ReadAnim(chunk(b"ANIM", body) + b"tail") == b"tail"

    def frame(start):
        return dict(zip(("vertBlock", "indexBlock", "primBlock", "matsBlock"), range(start, start + 4)))

    assert (mesh.anims["frameCount"], mesh.anims["frameRate"], mesh.anims["animMode"]) == (2, 15, 3)
    first, second = mesh.anims["animatedMeshes"]
    assert first == {"name": b"a", "frames": [frame(0), frame(4)]}
    assert second["frames"] == [frame(8), frame(12)]


def test_reading_models_does_not_import_wx():
    assert S3D(None).ReadFile() is None

    # wx may be loaded already, so import afresh with wx made unimportable.
    def ours(name):
        return name.split(".")[0] in ("wx", "sc4pimx")

    saved = {name: module for name, module in sys.modules.items() if ours(name)}
    for name in saved:
        del sys.modules[name]
    sys.modules["wx"] = None  # "import wx" now raises ImportError
    try:
        from sc4pimx.S3DReader import S3D as FreshS3D

        mesh = FreshS3D(None)
        assert mesh.ReadFile() is None
        assert mesh.ReadHead(head_chunk() + b"tail") == b"tail"
    finally:
        for name in [name for name in sys.modules if ours(name)]:
            del sys.modules[name]
        sys.modules.update(saved)
