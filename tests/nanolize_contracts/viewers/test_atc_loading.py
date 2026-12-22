import struct

import pytest

from sc4pimx.ATCReader import ATC, ATC_PREVIEW_FRAME_MS
from sc4pimx.S3DTexturesHolder import S3DTexturesHolder
from sc4pimx.SC4DatTools import SC4Entry
from sc4pimx.SC4LotPreview import ATC as PreviewATC

ATC_TGI = (0x29A5D1EC, 0x11, 0x22)
FSH_TGI = (0x7AB50E44, 0x33, 0x44)
AVP_TID, AVP_GID = 0x29A5D1EC, 0x55


class Dat:
    """The entry lookup an ATC is given."""

    def __init__(self):
        self.entries = {}
        self.lookups = []

    def getEntry(self, t, g, i):
        self.lookups.append((t, g, i))
        return self.entries.get((t, g, i))


class Canvas:
    def __init__(self):
        self.current = 0
        self.refreshed = []

    def SetCurrent(self):
        self.current += 1

    def Refresh(self, erase):
        self.refreshed.append(erase)


class Viewer:
    def __init__(self):
        self.s3d_textures_holder = S3DTexturesHolder(Canvas())
        self.use_best_fit = None
        self.s3d_mesh = None
        self.calls = []

    def reinitialize(self):
        self.calls.append("reinitialize")

    def refresh(self, erase):
        self.calls.append(("refresh", erase))


def entry_for(path, tgi, content):
    path.write_bytes(content)
    return SC4Entry(struct.pack("IIIII", *tgi, 0, len(content)), 0, str(path))


def atc_bytes(avp_iids, num_frames=1):
    return struct.pack("12I", 7, *FSH_TGI, AVP_TID, AVP_GID, *avp_iids, num_frames)


def avp_bytes(num_view_point, chunk_count):
    head = struct.pack("9I", 1, num_view_point, 1, 0, 0, 0, 0, 0, chunk_count)
    return head + struct.pack("<BBHBBBB", 0, 0, 0, 64, 32, 10, 6) * chunk_count


def make_atc(tmp_path, *, avp_iids=(100, 0, 0, 0, 101), num_view_point=4, chunk_count=4, with_fsh=True,
             cls=ATC):
    dat = Dat()
    if with_fsh:
        dat.entries[FSH_TGI] = entry_for(tmp_path / "tex.fsh", FSH_TGI, b"not an fsh")
    for iid in avp_iids:
        if iid:
            tgi = (AVP_TID, AVP_GID, iid)
            dat.entries[tgi] = entry_for(tmp_path / ("%d.avp" % iid), tgi, avp_bytes(num_view_point, chunk_count))
    return cls(entry_for(tmp_path / "prop.atc", ATC_TGI, atc_bytes(avp_iids)), dat), dat


def test_preview_frame_duration_is_one_thirtieth_of_a_second_in_whole_ms():
    assert ATC_PREVIEW_FRAME_MS == 33


def test_read_file_parses_the_header_and_reads_only_once(tmp_path):
    content = atc_bytes((1, 2, 0, 4, 5), num_frames=12)
    path = tmp_path / "prop.atc"
    atc = ATC(entry_for(path, ATC_TGI, content), Dat())

    atc.read_file()
    path.unlink()
    atc.read_file()

    assert atc.tgi == ATC_TGI
    assert atc.type == 7
    assert atc.fsh_tgi == FSH_TGI
    assert (atc.avp_tid, atc.avp_gid) == (AVP_TID, AVP_GID)
    assert atc.avp_iids == (1, 2, 0, 4, 5)
    assert atc.num_frames == 12


def test_read_file_of_a_missing_backing_file_fails(tmp_path):
    path = tmp_path / "prop.atc"
    atc = ATC(entry_for(path, ATC_TGI, atc_bytes((0, 0, 0, 0, 0))), Dat())
    path.unlink()

    with pytest.raises(FileNotFoundError):
        atc.read_file()


def test_preload_looks_up_the_sheet_and_each_non_zero_view_table(tmp_path):
    atc, dat = make_atc(tmp_path)
    holder = S3DTexturesHolder(Canvas())
    assert atc.draw_le(0, 0) is False

    atc.PreLoad(dat, holder)

    assert sorted(dat.lookups) == sorted([FSH_TGI, (AVP_TID, AVP_GID, 100), (AVP_TID, AVP_GID, 101)])
    assert list(holder.textures) == [(FSH_TGI[1], FSH_TGI[2])]
    assert atc.draw_le(0, 0) is True
    assert atc.draw_le(4, 0) is True


def test_draw_le_is_false_for_a_zoom_without_a_view_table(tmp_path):
    atc, dat = make_atc(tmp_path)
    atc.PreLoad(dat, S3DTexturesHolder(Canvas()))

    assert [atc.draw_le(zoom, 0) for zoom in range(5)] == [True, False, False, False, True]


def test_draw_le_zoom_minus_one_means_the_closest_zoom(tmp_path):
    atc, dat = make_atc(tmp_path, avp_iids=(0, 0, 0, 0, 101))
    atc.PreLoad(dat, S3DTexturesHolder(Canvas()))

    assert atc.draw_le(0, 0) is False
    assert atc.draw_le(-1, 0) is True


@pytest.mark.parametrize("num_view_point, chunk_count, expected", [
    (4, 4, [True, True, True, True]),
    (4, 2, [True, True, False, False]),
    # eight view points: a rotation takes every second chunk
    (8, 8, [True, True, True, True]),
    (8, 4, [True, True, False, False]),
])
def test_draw_le_is_false_for_a_rotation_past_the_view_table(tmp_path, num_view_point, chunk_count, expected):
    atc, dat = make_atc(tmp_path, num_view_point=num_view_point, chunk_count=chunk_count)
    atc.PreLoad(dat, S3DTexturesHolder(Canvas()))

    assert [atc.draw_le(0, rot) for rot in range(4)] == expected


def test_missing_sheet_leaves_the_atc_undrawable(tmp_path):
    atc, dat = make_atc(tmp_path, with_fsh=False)

    atc.PreLoad(dat, S3DTexturesHolder(Canvas()))

    assert dat.lookups == [FSH_TGI]
    assert atc.draw_le(0, 0) is False


def test_draw_of_an_atc_without_a_sheet_does_not_touch_the_view(tmp_path):
    atc = make_atc(tmp_path, with_fsh=False)[0]
    viewer = Viewer()

    assert atc.draw(viewer, "", 2, 0) is None

    assert viewer.use_best_fit is False
    assert viewer.s3d_mesh is None
    assert viewer.calls == []


def test_draw_loads_on_first_use_and_shows_the_atc_in_the_viewer(tmp_path):
    atc, dat = make_atc(tmp_path, cls=PreviewATC)
    viewer = Viewer()

    assert atc.draw(viewer, "", -1, 0) is None

    assert viewer.use_best_fit is True
    assert viewer.s3d_mesh == atc
    assert viewer.calls == ["reinitialize", ("refresh", False)]
    assert list(viewer.s3d_textures_holder.textures) == [(FSH_TGI[1], FSH_TGI[2])]

    lookups = list(dat.lookups)
    atc.draw(viewer, "", 0, 1, state=3)

    assert viewer.use_best_fit is False
    assert dat.lookups == lookups
    assert viewer.calls == ["reinitialize", ("refresh", False)] * 2


def test_draw_of_an_undrawable_zoom_does_not_refresh(tmp_path):
    atc = make_atc(tmp_path)[0]
    viewer = Viewer()

    atc.draw(viewer, "", 2, 0)

    assert viewer.s3d_mesh is None
    assert viewer.calls == []


def test_initialize_loads_into_the_viewers_texture_holder(tmp_path):
    atc, dat = make_atc(tmp_path)
    viewer = Viewer()

    atc.initialize(dat, viewer)

    assert list(viewer.s3d_textures_holder.textures) == [(FSH_TGI[1], FSH_TGI[2])]
    assert atc.draw_le(0, 0) is True


def test_free_3d_empties_the_texture_holder_and_the_atc_can_load_again(tmp_path):
    atc, dat = make_atc(tmp_path)
    canvas = Canvas()
    holder = S3DTexturesHolder(canvas)
    atc.PreLoad(dat, holder)

    atc.free_3d(holder)

    assert holder.textures == {}
    assert canvas.current == 1

    atc.PreLoad(dat, holder)
    assert list(holder.textures) == [(FSH_TGI[1], FSH_TGI[2])]


def test_atc_without_an_entry_has_nothing_to_draw():
    atc = PreviewATC(None, None)

    assert atc.entry is None
    assert atc.draw_le(0, 0) is False
    assert atc.draw_le(-1, 3) is False
