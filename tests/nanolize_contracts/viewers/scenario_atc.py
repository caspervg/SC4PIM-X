import struct

import numpy as np

from sc4pimx.ATCReader import ATC
from sc4pimx.S3DTexturesHolder import S3DTexturesHolder
from sc4pimx.SC4DatTools import SC4Entry

FSH_TGI = (0x7AB50E44, 0x33, 0x44)
AVP_TID, AVP_GID = 0x29A5D1EC, 0x55


class Dat:
    def __init__(self):
        self.entries = {}
        self.lookups = []

    def getEntry(self, t, g, i):
        self.lookups.append((t, g, i))
        return self.entries.get((t, g, i))


class Canvas:
    def __init__(self, log):
        self.log = log

    def SetCurrent(self):
        self.log.append("current")

    def Refresh(self, erase):
        self.log.append(("canvas refresh", erase))

    def request_animation(self, delay_ms=100):
        self.log.append(("animate", delay_ms))


class Holder:
    def __init__(self, log):
        self.log = log
        self.glCanvas = Canvas(log)

    def PrecacheTex(self, textureID, entry, night_entry=None):
        self.log.append(("precache", textureID, None if entry is None else entry.tgi))

    def SetCurrentTex(self, textureID, layer=0):
        self.log.append(("bind", textureID, layer))
        return "texture", "sampler"


def plain(values):
    return (np.round(np.asarray(values, dtype=float), 6) + 0.0).tolist()


class Primitives:
    def __init__(self, log):
        self.log = log

    def quad(self, points, mvp, **options):
        self.log.append(("points", plain(points)))
        self.log.append(("matrix", plain(mvp)))
        self.log.append(("uvs", plain(options["uvs"])))
        self.log.append(("texture", options["texture"], options["sampler"]))


class Renderer:
    def __init__(self, log):
        self.primitives = Primitives(log)


class Viewer:
    def __init__(self, log):
        self.log = log
        self.s3d_textures_holder = Holder(log)
        self.use_best_fit = None
        self.s3d_mesh = None

    def reinitialize(self):
        self.log.append("reinitialize")

    def refresh(self, erase):
        self.log.append(("refresh", erase))


def entry_for(path, tgi, content):
    path.write_bytes(content)
    return SC4Entry(struct.pack("IIIII", *tgi, 0, len(content)), 0, str(path))


def make_atc(tmp_path, chunks, *, num_view_point=4, num_frames=1, avp_iids=(100, 101, 102, 103, 104), count=None):
    avp = struct.pack("9I", 1, num_view_point, 1, 0, 0, 0, 0, 0, len(chunks) if count is None else count)
    for plane, x, y, width, height, hot_x, hot_y in chunks:
        avp += struct.pack("<BBHBBBB", plane, 0, y * 256 + x, width, height, hot_x, hot_y)
    dat = Dat()
    dat.entries[FSH_TGI] = entry_for(tmp_path / "tex.fsh", FSH_TGI, b"sheet")
    for iid in avp_iids:
        if iid:
            tgi = (AVP_TID, AVP_GID, iid)
            dat.entries[tgi] = entry_for(tmp_path / ("%d.avp" % iid), tgi, avp)
    content = struct.pack("12I", 7, *FSH_TGI, AVP_TID, AVP_GID, *avp_iids, num_frames)
    return ATC(entry_for(tmp_path / "prop.atc", (0x29A5D1EC, 0x11, 0x22), content), dat), dat


def sprite(atc, log, zoom, rot):
    drawable = atc.draw_le(zoom, rot)
    log.append(("draw_le", zoom, rot, drawable))
    if drawable:
        atc.DrawGL(Holder(log), Renderer(log), np.eye(4), np.eye(4))


def scenario_odd_frame_size_and_large_hot_spot(tmp_path):
    atc = make_atc(tmp_path, [(3, 255, 255, 33, 17, 200, 250)])[0]
    log = []
    atc.PreLoad(atc.virtual_dat, Holder(log))
    sprite(atc, log, 2, 0)
    return log


def scenario_smallest_and_largest_frame(tmp_path):
    atc = make_atc(tmp_path, [(0, 0, 0, 0, 0, 0, 0), (255, 0, 0, 255, 255, 255, 255)])[0]
    log = []
    atc.PreLoad(atc.virtual_dat, Holder(log))
    sprite(atc, log, 0, 0)
    sprite(atc, log, 0, 1)
    sprite(atc, log, 0, 2)
    return log


def scenario_empty_view_table(tmp_path):
    atc = make_atc(tmp_path, [])[0]
    log = []
    atc.PreLoad(atc.virtual_dat, Holder(log))
    sprite(atc, log, 0, 0)
    return log


def scenario_zero_frame_count_is_a_still_sprite(tmp_path):
    atc = make_atc(tmp_path, [(0, 0, 0, 64, 64, 32, 32)], num_frames=0)[0]
    log = []
    atc.PreLoad(atc.virtual_dat, Holder(log))
    sprite(atc, log, 4, 0)
    sprite(atc, log, -1, 0)
    return log


def scenario_no_view_tables_at_all(tmp_path):
    atc, dat = make_atc(tmp_path, [], avp_iids=(0, 0, 0, 0, 0))
    log = []
    atc.PreLoad(dat, Holder(log))
    for zoom in range(5):
        sprite(atc, log, zoom, 0)
    return log, dat.lookups


def scenario_draw_twice_then_other_zoom(tmp_path):
    atc, dat = make_atc(tmp_path, [(0, 0, 0, 64, 64, 32, 32)], avp_iids=(100, 0, 0, 0, 101))
    log = []
    viewer = Viewer(log)
    for zoom in (-1, 0, 2, 4):
        returned = atc.draw(viewer, "static.png", zoom, 0)
        log.append((zoom, returned, viewer.use_best_fit, viewer.s3d_mesh is atc))
    return log, sorted(dat.lookups)


def scenario_free_3d_of_an_empty_holder(tmp_path):
    atc = make_atc(tmp_path, [])[0]
    log = []
    holder = S3DTexturesHolder(Canvas(log))
    atc.free_3d(holder)
    atc.free_3d(holder)
    return log, len(holder.textures)


def scenario_header_fields_at_their_largest(tmp_path):
    content = struct.pack("12I", *[0xFFFFFFFF] * 12)
    atc = ATC(entry_for(tmp_path / "big.atc", (0x29A5D1EC, 1, 2), content), Dat())
    atc.read_file()
    return [atc.type, atc.fsh_tgi, atc.avp_tid, atc.avp_gid, atc.avp_iids, atc.num_frames, atc.tgi]
