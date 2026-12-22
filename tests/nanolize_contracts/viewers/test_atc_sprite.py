import struct
import time

import numpy as np
import pytest

from sc4pimx.ATCReader import ATC
from sc4pimx.SC4DatTools import SC4Entry

ATC_TGI = (0x29A5D1EC, 0x11, 0x22)
FSH_TGI = (0x7AB50E44, 0x33, 0x44)
AVP_TID, AVP_GID = 0x29A5D1EC, 0x55


class Dat:
    def __init__(self):
        self.entries = {}

    def getEntry(self, t, g, i):
        return self.entries.get((t, g, i))


class Canvas:
    def __init__(self):
        self.animation_requests = []

    def request_animation(self, delay_ms=100):
        self.animation_requests.append(delay_ms)


class Holder:
    """The texture holder DrawGL is given: records what is asked to be bound."""

    def __init__(self, binding=("texture", "sampler")):
        self.binding = binding
        self.bound = []
        self.glCanvas = Canvas()

    def PrecacheTex(self, textureID, entry, night_entry=None):
        pass

    def SetCurrentTex(self, textureID, layer=0):
        self.bound.append((textureID, layer))
        return self.binding


class Primitives:
    def __init__(self):
        self.quads = []

    def quad(self, points, mvp, **options):
        self.quads.append((points, mvp, options))


class Renderer:
    def __init__(self):
        self.primitives = Primitives()


def entry_for(path, tgi, content):
    path.write_bytes(content)
    return SC4Entry(struct.pack("IIIII", *tgi, 0, len(content)), 0, str(path))


def make_atc(tmp_path, chunks, *, num_frames=1, num_view_point=4):
    """chunks: (plane, x, y, width, height, hot_x, hot_y) as stored in the view table."""
    avp = struct.pack("9I", 1, num_view_point, 1, 0, 0, 0, 0, 0, len(chunks))
    for plane, x, y, width, height, hot_x, hot_y in chunks:
        avp += struct.pack("<BBHBBBB", plane, 0, y * 256 + x, width, height, hot_x, hot_y)
    dat = Dat()
    dat.entries[FSH_TGI] = entry_for(tmp_path / "tex.fsh", FSH_TGI, b"sheet")
    dat.entries[(AVP_TID, AVP_GID, 100)] = entry_for(tmp_path / "view.avp", (AVP_TID, AVP_GID, 100), avp)
    content = struct.pack("12I", 7, *FSH_TGI, AVP_TID, AVP_GID, 100, 0, 0, 0, 0, num_frames)
    atc = ATC(entry_for(tmp_path / "prop.atc", ATC_TGI, content), dat)
    atc.PreLoad(dat, Holder())
    return atc


def draw(atc, projection=None, model=None, holder=None):
    holder = holder or Holder()
    renderer = Renderer()
    atc.DrawGL(holder, renderer,
               np.eye(4) if projection is None else projection,
               np.eye(4) if model is None else model)
    return holder, renderer.primitives.quads


def test_sprite_quad_has_the_frame_size_texture_window_and_hot_spot(tmp_path):
    atc = make_atc(tmp_path, [(2, 32, 64, 128, 64, 60, 40)])
    assert atc.draw_le(0, 0) is True

    holder, quads = draw(atc)

    assert holder.bound == [((FSH_TGI[1], FSH_TGI[2]), 2)]
    [(points, mvp, options)] = quads
    assert np.asarray(points).tolist() == [[-64, -32, 1], [-64, 32, 1], [64, 32, 1], [64, -32, 1]]
    # hot spot: half the size minus the stored point, (4, -8); y is flipped when drawn
    np.testing.assert_allclose(mvp, [[1, 0, 0, 4], [0, 1, 0, 8], [0, 0, 1, 0], [0, 0, 0, 1]])
    np.testing.assert_allclose(options["uvs"], [(0.125, 0.5), (0.125, 0.25), (0.625, 0.25), (0.625, 0.5)])
    assert options["texture"] == "texture"
    assert options["sampler"] == "sampler"
    assert holder.glCanvas.animation_requests == []


def test_sprite_matrix_is_projection_times_model_times_hot_spot(tmp_path):
    atc = make_atc(tmp_path, [(0, 0, 0, 10, 20, 0, 0)])
    atc.draw_le(0, 0)
    projection = np.diag((2.0, 3.0, 1.0, 1.0))
    model = np.array([[0.0, -1, 0, 100], [1, 0, 0, 200], [0, 0, 1, 0], [0, 0, 0, 1]])

    quads = draw(atc, projection, model)[1]

    np.testing.assert_allclose(quads[0][1], [[0, -2, 0, 220], [3, 0, 0, 615], [0, 0, 1, 0], [0, 0, 0, 1]])


@pytest.mark.parametrize("num_view_point, rot, column", [(4, 0, 0), (4, 3, 3), (8, 1, 2), (8, 3, 6)])
def test_rotation_selects_the_view_table_chunk(tmp_path, num_view_point, rot, column):
    chunks = [(0, 32 * n, 0, 32, 32, 16, 16) for n in range(8)]
    atc = make_atc(tmp_path, chunks, num_view_point=num_view_point)
    assert atc.draw_le(0, rot) is True

    quads = draw(atc)[1]

    np.testing.assert_allclose(quads[0][2]["uvs"][1], (column * 0.125, 0.0))


def test_nothing_is_drawn_when_no_texture_can_be_bound(tmp_path):
    atc = make_atc(tmp_path, [(0, 0, 0, 64, 64, 0, 0)], num_frames=5)
    atc.draw_le(0, 0)

    holder, quads = draw(atc, holder=Holder(binding=False))

    assert quads == []
    assert holder.glCanvas.animation_requests == []
    assert len(holder.bound) == 1


def test_animated_sprite_starts_on_frame_zero_and_asks_for_the_next_frame(tmp_path):
    atc = make_atc(tmp_path, [(0, 0, 0, 64, 64, 32, 32)], num_frames=5)
    atc.draw_le(0, 0)

    holder, quads = draw(atc)

    np.testing.assert_allclose(quads[0][2]["uvs"], [(0.0, 0.25), (0.0, 0.0), (0.25, 0.0), (0.25, 0.25)])
    assert holder.glCanvas.animation_requests == [33]


def test_single_frame_sprite_does_not_advance_with_time(tmp_path):
    atc = make_atc(tmp_path, [(1, 0, 0, 200, 200, 0, 0)], num_frames=1)
    atc.draw_le(0, 0)
    time.sleep(0.08)
    atc.draw_le(0, 0)

    holder, quads = draw(atc)

    assert holder.bound[0][1] == 1
    np.testing.assert_allclose(quads[0][2]["uvs"][1], (0.0, 0.0))


def test_animation_moves_on_to_later_sheet_layers_as_time_passes(tmp_path):
    # one 200x200 frame fills a 256x256 layer, so frame n is on layer plane + n
    atc = make_atc(tmp_path, [(1, 0, 0, 200, 200, 100, 100)], num_frames=1000)
    atc.draw_le(0, 0)
    time.sleep(0.11)
    atc.draw_le(0, 0)

    holder, quads = draw(atc)

    assert holder.bound[0][1] >= 1 + 3
    np.testing.assert_allclose(quads[0][2]["uvs"], [(0, 0.78125), (0, 0), (0.78125, 0), (0.78125, 0.78125)])


def test_animation_walks_the_rows_and_columns_of_a_layer(tmp_path):
    # four 128x128 frames to a layer
    atc = make_atc(tmp_path, [(0, 0, 0, 128, 128, 64, 64)], num_frames=1000)
    every_window = {(0.0, 0.0), (0.5, 0.0), (0.0, 0.5), (0.5, 0.5)}
    windows, frames = set(), []
    deadline = time.monotonic() + 10
    # sample until the sprite has been in every place of a layer and has left the first layer
    while (windows != every_window or frames[-1] < 4) and time.monotonic() < deadline:
        atc.draw_le(0, 0)
        holder, quads = draw(atc)
        layer = holder.bound[0][1]
        uvs = np.asarray(quads[0][2]["uvs"], dtype=float)
        u, v = uvs[1].tolist()
        np.testing.assert_allclose(uvs[3], (u + 0.5, v + 0.5))
        windows.add((u, v))
        # frames run along a row, then down the rows, then on to the next layer
        frames.append(4 * layer + 2 * int(v / 0.5) + int(u / 0.5))
        time.sleep(0.005)

    assert windows == every_window
    assert frames[0] == 0
    assert frames[-1] >= 4
    assert frames == sorted(frames)


def test_animation_wraps_after_the_last_frame(tmp_path):
    atc = make_atc(tmp_path, [(0, 0, 0, 200, 200, 0, 0)], num_frames=2)
    atc.draw_le(0, 0)
    time.sleep(0.11)
    atc.draw_le(0, 0)

    holder = draw(atc)[0]

    # at least three frame times have passed, yet only frames 0 and 1 exist
    assert holder.bound[0][1] in (0, 1)
