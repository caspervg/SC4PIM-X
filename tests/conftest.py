"""Shared builders for the tests. Import them with ``from conftest import ...``."""

import struct

from sc4pimx.SC4DataFunctions import ToUnsigned
from sc4pimx.SC4DatTools import CreateAProp, SC4Entry, SC4Exemplar
from sc4pimx.SC4VirtualDat import VirtualDat


def make_vdat(read_properties=True):
    """A VirtualDat without the wx image lists that __init__ makes."""
    vdat = VirtualDat.__new__(VirtualDat)
    vdat.allEntries = []
    vdat.shadowed = {}
    vdat.shadowed_entries = {}
    vdat.t21TileIndex = {}
    vdat.t21Descriptors = []
    vdat.t21ShadowedDescriptors = []
    vdat._t21_active = set()
    vdat._t21_shadowed = set()
    vdat._t21_desc_of_entry = {}
    vdat._networkTileResolver = None
    vdat._network_rules = None
    vdat._tile_piece_names = None
    vdat.maxis_folder = None
    vdat.cohorts = []
    vdat.TGIIndex = {}
    vdat.properties = {}
    vdat.categories = {}
    vdat.builtin_family_names = {}
    vdat.lotStages = {}
    vdat.baseTex = {}
    vdat.zoning = {}
    vdat.rootCategory = None
    if read_properties:
        vdat.ReadProperties()
    return vdat


def make_exemplar_entry(vdat, tgi, props=(), *, cohort_tgi=(0, 0, 0), file_name="test.dat", magic=b"EQZB1###"):
    """An SC4Entry with a binary exemplar (or a cohort with magic CQZB1###) that has *props*.
    *props* is a sequence of (property ID, values)."""
    body = magic + struct.pack("IIII", cohort_tgi[0], cohort_tgi[1], cohort_tgi[2], 0)
    header = struct.pack("IIIII", tgi[0], tgi[1], tgi[2], 0, len(body))
    entry = SC4Entry(header, 0, file_name)
    entry.content = body
    entry.rawContent = body
    entry.virtual_dat = vdat
    ex = SC4Exemplar(entry, vdat)
    entry.exemplar = ex
    for prop_id, vals in props:
        ex.AddTextProp(CreateAProp(vdat.properties[prop_id], vals))
    ex.Maj()
    return entry, ex


def add_cohort(vdat, tgi, props, *, file_name="cohort.dat"):
    """Make a cohort with *props* and load it into *vdat*, so exemplars can inherit from it."""
    entry, ex = make_exemplar_entry(vdat, tgi, props, file_name=file_name, magic=b"CQZB1###")
    vdat.addEntries([entry], None, False, False)
    vdat.cohorts.append(entry)
    return entry, ex


def lot_object_row(iid, x=8.0, z=8.0, *, y=0.0, kind=1, orient=0, object_id=0, half=1.0):
    """The 13 values of a LotConfigPropertyLotObject, with bounds *half* metres round the centre."""
    coords = (x, y, z, x - half, z - half, x + half, z + half)
    return [kind, 0, orient, *(ToUnsigned(int(round(c * 65536))) for c in coords), 0, object_id, iid]
