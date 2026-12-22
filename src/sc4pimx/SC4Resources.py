"""What the loaded exemplars are: list descriptors, categorising, model sets, property text and conversion."""
import codecs
import logging
import struct
from collections import namedtuple

from . import translation as tr
from .S3DReader import S3D
from .SC4Constants import RKT0, RKT1, RKT2, RKT3, RKT4, RKT5, S3D_TYPE
from .SC4DataFunctions import (LOT_CONFIG_PROPERTY_FIRST, LOT_CONFIG_PROPERTY_LAST, ToTile, first_rkt, rkt4_records)
from .SC4DatTools import COHORT_TYPE, XML_TYPE, SC4Entry, SC4Exemplar, format_float_value, hex2str
from .textutil import encode_sc4_text, parse_sc4_xml

logger = logging.getLogger(__name__)

ConvertibleCategory = namedtuple('ConvertibleCategory', ('category', 'breadcrumb', 'target_kind'))
_CONVERT_BUILDING_ROOT = 0x0C8FBB55
_CONVERT_GROWABLE_ROOTS = frozenset((0xAC8FBB73, 0x2CAA4E2A))
_CONVERT_PLOPPABLE_ROOT = 0xCC8FBC2D
_CONVERT_EXCLUDED_CATEGORIES = frozenset((0xD30E71DF, 0xCC8ABC2D))

FULL_GEOMETRY_PROP = 0xE83A081D
ZOOM_MASK_PROP = 0x0ABFC024
ATC_TYPE = 0x29A5D1EC
_VIEW_SLOTS = (0, 3, 2, 1)  # our view order -> the game's RKT1 slot (IID + slot * 0x10)
RKT5_MAX_STATES = 16


def _has_generation_rules(category):
    return any(len(getattr(category, name)) for name in (
        'setProperties', 'factorProperties', 'pairedFactorProperties', 'programProperties', 'evalProperties', 'code'))


def conversion_target_kind(category):
    """"growable", "ploppable" or None for a Building category."""
    while category is not None:
        category_id = getattr(category, 'ID', None)
        if category_id in _CONVERT_GROWABLE_ROOTS:
            return 'growable'
        if category_id == _CONVERT_PLOPPABLE_ROOT:
            return 'ploppable'
        category = getattr(category, 'parent', None)
    return None


def list_convertible_categories(building_root):
    """Building leaves with generation rules, sorted by breadcrumb."""
    if building_root is None or getattr(building_root, 'ID', None) != _CONVERT_BUILDING_ROOT:
        return []
    result = []

    def visit(category, breadcrumb):
        if getattr(category, 'ID', None) in _CONVERT_EXCLUDED_CATEGORIES:
            return
        path = breadcrumb + (str(category.Name),)
        if category.childs:
            for child in list(category.childs):
                visit(child, path)
            return
        kind = conversion_target_kind(category)
        if kind is not None and _has_generation_rules(category):
            result.append(ConvertibleCategory(category, path[1:], kind))

    visit(building_root, ())
    result.sort(key=lambda item: tuple(part.casefold() for part in item.breadcrumb))
    return result


class Family:

    def __init__(self, familyID, virtualDAT, tree):
        self.familyID = familyID
        self.name = '0x%08X' % familyID
        self.bNamed = False
        for cohort in virtualDAT.getEntries(COHORT_TYPE, 0, familyID + 0x10000000, gMask=0):
            if getattr(getattr(cohort, 'exemplar', None), 'entry', None) is None:
                cohort.read_file(None, True, True)
                cohort.exemplar = SC4Exemplar(cohort, virtualDAT)
                cohort.rawContent = cohort.content = None
            name = cohort.exemplar.GetProp(32)
            if name is not None:
                self.name = name[0] + ' [%s]' % self.name
                self.bNamed = True
            break
        self.members = []
        self.item = None
        self.tree = tree

    def addMember(self, propDesc):
        self.members.append(propDesc)
        item = self.tree.AppendItem(self.item, propDesc.exemplar.GetProp(32)[0])
        self.tree.SetPyData(item, propDesc)


class ExemplarDesc:
    """A list row for one exemplar; T21Desc has the same entry and tgi."""

    def __init__(self, entry):
        self.exemplar = entry.exemplar
        try:
            self.name = entry.exemplar.GetProp(32)[0]
        except Exception:
            self.name = 'Unnamed 0x%08X-0x%08X-0x%08X' % entry.tgi
        self.fileName = entry.fileName

    @property
    def entry(self):
        return self.exemplar.entry

    @property
    def tgi(self):
        return tuple(self.exemplar.entry.tgi)


class FloraDesc(ExemplarDesc):
    pass


class FoundationDesc(ExemplarDesc):
    pass


class BuildingDesc(ExemplarDesc):
    pass


class LotDesc(ExemplarDesc):
    pass


class PropDesc(ExemplarDesc):
    pass


class ATCProxy:

    def __init__(self, entry, atc):
        if entry is None:
            self.fileName, self.name = tr.invisibleATC, tr.unknonwMsg
        else:
            self.fileName, self.name = entry.fileName, '0x%08X-0x%08X' % entry.tgi[1:]
        self.sc4Model = atc


class StandardModel:

    def __init__(self, entry, sc4Model):
        self.name = sc4Model.descName
        self.fileName = tr.invisibleModel if entry is None else entry.fileName
        self.sc4Model = sc4Model
        self.entry = entry


def GetCategories(root, desc):
    """(matches, [(name, ID)] of the matching leaves); adds *desc* to every matching category."""
    if not CheckAgainstFilter(root, desc.exemplar):
        return False, []
    if root.childs:
        matched, names = False, []
        for child in root.childs:
            found, below = GetCategories(child, desc)
            if found:
                matched = True
                names += below
        leaves = names
    else:
        matched = _has_generation_rules(root)
        leaves = [(root.Name, root.ID)] if matched else []
    if matched and desc not in root.descriptors:
        root.descriptors.append(desc)
    return matched, leaves


def Categorize(root, desc):
    """Put *desc* in the first matching leaf."""
    if not CheckAgainstFilter(root, desc.exemplar):
        return False
    if root.childs:
        return any(Categorize(child, desc) for child in root.childs)
    root.descriptors.append(desc)
    try:
        desc.cats.append(root.ID)
    except Exception:
        desc.cats = [root.ID]
    return True


def CheckAgainstFilter(cat, exemplar):
    """A needed filter without value needs the property; a not-allowed one without value forbids it."""
    for key, value in cat.filters.needed:
        found = exemplar.GetProp(key)
        if found is None or (value is not None and value not in found):
            return False
    for key, value in cat.filters.notallowed:
        found = exemplar.GetProp(key)
        if found is not None and (value is None or value in found):
            return False
    return True


def Clamp(prop, v):
    if prop.minVal and v < prop.minVal:
        v = prop.minVal
    if prop.maxVal and v > prop.maxVal:
        v = prop.maxVal
    return v


def IsAChild(cat, id):
    return cat is not None and (cat.ID == id or IsAChild(cat.parent, id))


def IsFromCategoryDesc(cat, desc):
    return desc in cat.descriptors


def IsFromCategory(cat, exemplar):
    return cat is None or (CheckAgainstFilter(cat, exemplar) and IsFromCategory(cat.parent, exemplar))


def PrintCat(cat, spaces=0):
    logger.debug('%s%s', ' ' * spaces, cat.Name)
    for child in cat.childs:
        PrintCat(child, spaces + 1)


def ConvertAPropToReadable(prop, propFormat):
    if LOT_CONFIG_PROPERTY_FIRST <= prop.id <= LOT_CONFIG_PROPERTY_LAST:
        return _readable_lot_object(prop.values)
    text = ''
    for i, v in enumerate(prop.values):
        word = ''
        if 'COL:%d' % i in propFormat.Options:
            word = codecs.encode(propFormat.Options['COL:%d' % i], 'unicode_escape').decode('ascii') + ':'
        if v in propFormat.Options:
            word += codecs.encode(propFormat.Options[v], 'unicode_escape').decode('ascii')
        elif prop.typeValue == 2816:
            word += 'False' if v == 0 else 'True'
        elif prop.typeValue == 3072:
            word += v.decode('unicode_escape') if isinstance(v, bytes) else codecs.decode(v, 'unicode_escape')
        elif prop.typeValue == 2304:
            word += format_float_value(v)
        elif propFormat.ShowAsHex and prop.typeValue in (2048, 1792):
            word += hex2str(v, 64 if prop.typeValue == 2048 else 32)
        else:
            word += ('0x%08X' if propFormat.ShowAsHex else '%d') % v
        text += ' ' + word if text else word
    return text


def _readable_lot_object(values):
    labels = ['Type', 'LOD', 'Orientation', 'X Pos', 'Z Pos', 'Y Pos', 'xmin', 'ymin', 'xmax', 'ymax', 'Usage',
              'ObjectID', 'RefID', 'RUL', 'RUL Flags', 'SC4Path']
    kinds = ['Building', 'Prop', 'Texture', 'Fence', 'Flora', 'Water', 'Land', 'Network']
    try:
        facing = ['South', 'West', 'North', 'East'][values[2]]
    except Exception:
        facing = hex2str(values[2])
    text = 'Type: %s - LOD: %s - Orientation: %s' % (kinds[values[0]], ['all', 'med only', 'high only']
                                                     [values[1] // 16], facing)
    for i, v in enumerate(values[3:], 3):
        if i < 6:
            tile = ToTile(v)
            shown = '%d / %.3f' % (int(tile), (tile - int(tile)) * 16)
        elif i < 10:
            shown = '%.3f' % (ToTile(v) * 16)
        else:
            shown = hex2str(v)
        text += ' - %s: %s' % (labels[i] if i < len(labels) else 'unknown', shown)
    return text


def _normalize_bool_text_value(value):
    token = str(value).strip()
    if token.lower() in ('true', 'false'):
        return token.lower().title()
    try:
        return 'True' if int(token, 0) != 0 else 'False'
    except ValueError:
        return token


def CreateAPropFromString(prop, value):
    """Text-exemplar line for property definition *prop* from the comma-separated *value*."""
    value = value.decode('utf-8', errors='replace') if isinstance(value, bytes) else str(value)
    count = prop.Count
    if prop.Type == 'String':
        count, value = 1, '"%s"' % value
    else:
        parts = [p for p in value.split(',') if p.strip() != '']
        count = 0 if count == 1 and len(parts) <= 1 else len(parts)
        if prop.Type == 'Bool':
            parts = [_normalize_bool_text_value(p) for p in parts]
        value = ','.join(parts)
    return '0x%08x:{"%s"}=%s:%d:(%s)' % (prop.ID, prop.Name, prop.Type, count, value)


def make_ltext_entry(t, g, i, utxt, file_name):
    """A new LTEXT SC4Entry, ready for addEntries."""
    text = encode_sc4_text(utxt)
    entry = SC4Entry(struct.pack('<IIIII', t, g, i, 0, 4 + len(text)), 0, file_name)
    entry.content = struct.pack('<HH', len(utxt), 4096) + text
    entry.Maj()
    return entry


def model_viewer(exemplar, virtualDAT, mainFrame=None, tgi=None):
    """ResourceViewer of an exemplar's model, or None."""
    rkt = first_rkt(exemplar)
    if rkt is None:
        return None
    viewer = ResourceViewer(rkt[0], rkt[1], virtualDAT, mainFrame, tgi)
    viewer.full_geometry = exemplar.GetProp(FULL_GEOMETRY_PROP) is not None
    mask = exemplar.GetProp(ZOOM_MASK_PROP)
    if mask:
        viewer.zoom_mask = int(mask[0])
    return viewer


def _rkt_model(prop, data, virtualDAT):
    """Cached model of an RKT0..3 value (T, G, I...), or None without a mesh."""
    data = tuple(data)
    if len(data) < 3:
        return None
    if prop == RKT0 and data[0] == ATC_TYPE:
        return virtualDAT.atcsDict.get(data)
    if prop == RKT1:
        cache, key = virtualDAT.standardModelsDict, data[:3]
    elif prop == RKT2:
        cache, key = virtualDAT.standardModelsDict, (RKT2,) + data
    elif prop in (RKT0, RKT3):
        cache, key = virtualDAT.otherModelsDict, data if prop == RKT0 else data[:3]
    else:
        return None
    if key in cache:
        return cache[key]
    if prop == RKT0:
        model = SC4ModelMesh(data[1], data[2], virtualDAT)
    elif prop == RKT1:
        model = SC4Model(data[1], data[2], virtualDAT)
    elif prop == RKT2:
        ids = data[2:] + (0,) * 20
        model = SC4Model(data[1], data[2], virtualDAT, [[ids[z * 4 + slot] for slot in _VIEW_SLOTS] for z in range(5)])
    else:
        model = SC4Model1MeshPerZoom(data[1], data[2:7], virtualDAT)
    if not model.is_valid:
        return None
    models = virtualDAT.otherModels if prop in (RKT0, RKT3) else virtualDAT.standardModels
    models.append(StandardModel(model.mainMesh.entry, model))
    cache[key] = model
    return model


class ResourceKey:

    def __init__(self, TID, GID, IID, virtualDAT):
        self.name = '0x%08X-0x%08X-0x%08X' % (TID, GID, IID)
        self.GID = GID
        self.IID = IID
        self.virtualDAT = virtualDAT


class ResourceViewer:

    def __init__(self, rkType, rktData, virtualDAT, mainFrame, tgi=None, name=None):
        rktData = tuple(rktData)
        self.Name = name
        self.tgi = tgi
        self.mainFrame = mainFrame
        self.rkType = rkType
        self.rktData = rktData
        self.viewingData = []
        # RKT4 only: occupant state -> [(model, raw XYZ offset, Y vertical)]; a state can have several models.
        self.stateModels = None
        self.full_geometry = False  # the model turns in the world instead of facing the camera
        self.zoom_mask = 0x1F  # bit n: shown at zoom n + 1
        if rkType == RKT4:
            self.stateModels = {}
            for state, offset, inner, data in rkt4_records(rktData):
                model = _rkt_model(inner, data, virtualDAT)
                if model is not None:
                    self.viewingData.append(model)
                    self.stateModels.setdefault(state, []).append((model, offset))
        elif rkType == RKT5 and len(rktData) >= 3:
            # RKT1 whose IID moves 0x10000 per occupant state
            for state in range(RKT5_MAX_STATES):
                data = rktData[:2] + ((rktData[2] + state * 0x10000) & 0xFFFFFFFF,)
                model = _rkt_model(RKT1, data, virtualDAT)
                if model is None:
                    break
                self.viewingData.append(model)
        else:
            model = _rkt_model(rkType, rktData, virtualDAT)
            if model is not None:
                self.viewingData.append(model)

    @property
    def stateCount(self):
        if self.stateModels is not None:
            return max(self.stateModels) + 1 if self.stateModels else 0
        return len(self.viewingData)

    def PreLoad(self, virtualDAT, s3DTexturesHolder):
        # All states, else alternate and extra state models stay invisible.
        for model in self.viewingData:
            model.PreLoad(virtualDAT, s3DTexturesHolder)

    def draw(self, viewer, fileNameStatic, zoom, rot, state):
        try:
            model = self.viewingData[0 if state is None else state]
        except IndexError:
            if viewer.s3d_mesh is not None:
                viewer.s3d_mesh.free_3d(viewer.s3d_textures_holder)
                viewer.s3d_mesh = None
            viewer.refresh(False)
            return
        except Exception:
            logger.exception('Model render failed (state=%r)', state)
            raise
        viewer = type(model).viewer  # each model class has its own canvas, set by the UI
        self.mainFrame.viewer = viewer
        viewer.init_gl()
        viewer.refresh(False)
        model.draw(viewer, fileNameStatic, zoom, rot)
        if type(model) is SC4Model:
            entry = model.mainMesh.entry
            fileNameStatic.SetLabel(tr.invisibleModel if entry is None else entry.fileName)
            fileNameStatic.Refresh(False)


def _show_mesh(mesh, virtualDAT, viewer, nZoom):
    viewer.use_best_fit = nZoom == -1
    if nZoom != -1:
        viewer.zoom = nZoom
    mesh.initialize(virtualDAT, viewer)


def _read_description(model, GID, IID, virtualDAT):
    """Set name and descName from the model's SC4PLUGINDESC XML."""
    model.name = model.descName = '0x%08X-0x%08X' % (GID, IID)
    xml_entry = virtualDAT.getEntry(XML_TYPE, GID, IID)
    if not xml_entry:
        model.name += tr.xmlNotFound
        model.descName = model.name
        return
    xml_entry.read_file(None, True, True)
    try:
        for node in parse_sc4_xml(xml_entry.content).childNodes:
            if node.nodeType == node.ELEMENT_NODE and node.tagName == 'SC4PLUGINDESC':
                model.name = model.name + ' [' + node.getAttribute('Name') + ']'
                model.descName = node.getAttribute('Name')
    except Exception:
        logger.exception('Error reading XML for model 0x%08X-0x%08X in %s', GID, IID, xml_entry.fileName)
        model.descName = model.name
    xml_entry.content = xml_entry.rawContent = None


class SC4Model1MeshPerZoom:

    def __init__(self, GID, IIDs, virtualDAT):
        self.name = self.descName = '0x%08X-0x%08X' % (GID, IIDs[0])
        self.GID = GID
        self.IID = IIDs[0]
        self.virtualDAT = virtualDAT
        IIDs = (tuple(IIDs[:5]) + (0,) * 5)[:5]
        self.s3dMeshes = [S3D(virtualDAT.getEntry(S3D_TYPE, GID, x) if x else None) for x in IIDs]
        self.mainMesh = next((m for m in self.s3dMeshes if m.entry is not None), self.s3dMeshes[0])
        self.is_valid = self.bValid = self.mainMesh.entry is not None

    def PreLoad(self, virtualDAT, s3DTexturesHolder):
        for mesh in self.s3dMeshes:
            mesh.LEInit(virtualDAT, s3DTexturesHolder)

    def draw(self, viewer, fileNameStatic, nZoom=-1, nRot=0, state=0):
        viewer.angle_mul = 1
        _show_mesh(self.s3dMeshes[4 if nZoom == -1 else nZoom], self.virtualDAT, viewer, nZoom)


class SC4ModelMesh:

    def __init__(self, GID, IID, virtualDAT):
        self.GID = GID
        self.IID = IID
        self.virtualDAT = virtualDAT
        self.mainMesh = S3D(virtualDAT.getEntry(S3D_TYPE, GID, IID))
        self.is_valid = self.mainMesh.entry is not None
        _read_description(self, GID, IID, virtualDAT)

    def PreLoad(self, virtualDAT, s3DTexturesHolder):
        self.mainMesh.LEInit(virtualDAT, s3DTexturesHolder)

    def draw(self, viewer, fileNameStatic, nZoom=-1, nRot=0, state=0):
        viewer.pre_angle = nRot % 4 * 90
        viewer.angle_mul = 1
        _show_mesh(self.mainMesh, self.virtualDAT, viewer, nZoom)


class SC4Model:

    def __init__(self, GID, IID, virtualDAT, iids=None, complete_only=False):
        """*iids*: 5 zooms x 4 views (RKT2), default the RKT1 layout from IID. With *complete_only* an incomplete
        model reads no XML and makes no meshes; only its complete flag is usable."""
        self.name = self.descName = '0x%08X-0x%08X' % (GID, IID)
        self.GID = GID
        self.IID = IID
        self.virtualDAT = virtualDAT
        if iids is None:
            iids = [[(IID + zoom * 0x100 + slot * 0x10) & 0xFFFFFFFF for slot in _VIEW_SLOTS] for zoom in range(5)]
        entries = [[virtualDAT.getEntry(S3D_TYPE, GID, i) if i else None for i in row] for row in iids]
        # every zoom and view exists: how the catalog tells RKT1 from single meshes
        self.complete = all(e is not None for row in entries for e in row)
        self.is_valid = any(e is not None for row in entries for e in row)
        if not self.is_valid or (complete_only and not self.complete):
            return
        _read_description(self, GID, IID, virtualDAT)
        self.s3dMeshes = [[S3D(entry) for entry in row] for row in entries]
        self.mainMesh = next(m for row in self.s3dMeshes for m in row if m.entry is not None)

    def draw(self, viewer, fileNameStatic, nZoom=-1, nRot=0, state=0):
        viewer.pre_angle = 0
        viewer.angle_mul = 1
        _show_mesh(self.s3dMeshes[4 if nZoom == -1 else nZoom][nRot], self.virtualDAT, viewer, nZoom)

    def PreLoad(self, virtualDAT, s3DTexturesHolder):
        for row in self.s3dMeshes:
            for mesh in row:
                mesh.LEInit(virtualDAT, s3DTexturesHolder)
