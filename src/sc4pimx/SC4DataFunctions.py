"""Reading new_properties.xml definitions and interpreting exemplar values."""
import logging

from .SC4Constants import RKT0, RKT1, RKT2, RKT3, RKT4, RKT5
from .translation import categoryLocalized
from .util import DictWrapper

logger = logging.getLogger(__name__)

NIGHTTIME_STATE_CHANGE_PROP = 0x49C9C93C  # non-zero: the model state shown at night
MODEL_IS_PRELIT_PROP = 0x6A845768
# IDs of the repeated LotConfigPropertyLotObject.
LOT_CONFIG_PROPERTY_FIRST = 0x88EDC900
LOT_CONFIG_PROPERTY_LAST = 0x88EDCDFF
TEXTURE_FLAG_MIRROR = 0x80000000
# values after the RKT type in an RKT4 record, as the game reads them
RKT4_PAYLOAD = {RKT0: 3, RKT1: 3, RKT2: 30, RKT3: 5}
_TYPE_LIMITS = {'Uint32': 4294967295, 'Uint8': 255, 'Sint32': 2147483647, 'Sint64': 9223372036854775807,
                'Float32': 100000000.0}


def _flag_value(exemplar, prop_id, unreadable):
    if exemplar is None:
        return 0
    try:
        value = exemplar.GetProp(prop_id)
    except Exception:
        return 0
    if not value:
        return 0
    try:
        return int(value[0])
    except (TypeError, ValueError, IndexError):
        return unreadable


def night_state_for(exemplar):
    return _flag_value(exemplar, NIGHTTIME_STATE_CHANGE_PROP, 0)


def model_is_prelit(exemplar):
    """True when the game does not light the model."""
    return bool(_flag_value(exemplar, MODEL_IS_PRELIT_PROP, 1))


def elements(node):
    return [child for child in node.childNodes if child.nodeType == child.ELEMENT_NODE]


def ReadStageVsDensity(node):
    ratio = [float(x) for x in node.getAttribute('ratio').split(',')]
    return (ratio, node.getAttribute('purpose'), int(node.getAttribute('wealth')),
            int(node.getAttribute('baseTex'), 16))


def ReadZoning(node):
    stages = [int(x) for x in node.getAttribute('stages').split(',')]
    return (node.getAttribute('purpose'), int(node.getAttribute('value')), stages, int(node.getAttribute('height')))


def _id_value(text):
    """A 0x ID as an int, other IDs as upper-case strings."""
    text = text.upper()
    return int(text, 16) if text[:2] == '0X' else text


def _number(text):
    text = text.upper()
    return int(text, 16) if text[:2] == '0X' else int(text)


def getText(nodelist):
    return ''.join(node.data for node in nodelist if node.nodeType == node.TEXT_NODE)


def readPropertyDef(node):
    prop = DictWrapper({})
    prop.Name = node.getAttribute('Name')
    prop.ID = _id_value(node.getAttribute('ID'))
    prop.Type = node.getAttribute('Type')
    prop.Count = int(node.getAttribute('Count') or '1')
    prop.ShowAsHex = node.getAttribute('ShowAsHex').upper() == 'Y'
    prop.ShowAsMap = False
    low, high = node.getAttribute('MinValue'), node.getAttribute('MaxValue')
    if low:  # minVal/maxVal exist only for properties with a MinValue
        low = int(low, 16) if low[1:2] == 'x' else int(low)
        if not high:
            high = _TYPE_LIMITS.get(prop.Type, high)
        else:
            high = int(high, 16) if high[1:2] == 'x' else int(high)
        prop.maxVal, prop.minVal = high, low
    options, groups, group = {}, {}, ''
    for child in elements(node):
        if child.tagName == 'FORMAT':
            prop.ShowAsMap = True
        elif child.tagName == 'HELP':
            text = getText(child.childNodes).strip()
            if text.startswith('SubMenuROOT'):
                group = text
        elif child.tagName == 'OPTION':
            value = child.getAttribute('Value').upper()
            if value[:3] != 'COL':
                value = int(value[2:], 16) if len(value) > 2 and value[1] == 'X' else int(value)
            options[value] = child.getAttribute('Name')
            if group:
                groups[value] = group
    prop.Options = options
    prop.OptionGroups = groups
    return prop


def ToUnsigned(val):
    return int(val) & 0xFFFFFFFF


def _signed(val, scale, what):
    try:
        masked = int(val) & 0xFFFFFFFF
        return (masked - 0x100000000 if masked >= 0x80000000 else masked) * scale
    except Exception:
        logger.exception('Failed to convert value to %s: %r (%s)', what, val, type(val).__name__)
        raise


def ToTile(val):
    return _signed(val, 1.0 / 1048576.0, 'tile coordinate')


def ToCoord(val):
    return _signed(val, 16.0 / 1048576.0, 'coordinate')


def texture_coords_for_flag(flag):
    """UVs of the four quad corners for a texture or tile flag (low nibble rotation, high bit mirror)."""
    coords = [(0, 1), (0, 0), (1, 0), (1, 1)]
    turns = {0: 2, 1: 1, 3: 3}.get(flag & 15, 0)
    coords = coords[turns:] + coords[:turns]
    if flag & TEXTURE_FLAG_MIRROR:
        coords = [(1 - u, v) for u, v in coords]
    return coords


def first_rkt(exemplar):
    """(property, values) of the model property the game uses: the first of RKT0..RKT5 present."""
    for prop in (RKT0, RKT1, RKT2, RKT3, RKT4, RKT5):
        data = exemplar.GetProp(prop)
        if data:
            return prop, tuple(data)
    return None


def rkt4_records(values):
    """Yield (state, (x, y, z), inner RKT, inner values) per record of an RKT4 value.
    Stops at an unknown inner RKT or a short record, as the game does."""
    i = 0
    while i + 5 <= len(values):
        state, x, y, z, inner = values[i:i + 5]
        end = i + 5 + RKT4_PAYLOAD.get(inner, len(values))
        if end > len(values):
            return
        yield state, (x, y, z), inner, tuple(values[i + 5:end])
        i = end


def _category_shell(cat_id, name, parent):
    """The fields that a category and a preset share."""
    cat = DictWrapper({})
    cat.ID, cat.Name, cat.parent = cat_id, name, parent
    cat.childs, cat.descriptors, cat.code = [], [], []
    cat.filters = DictWrapper({'needed': [], 'notallowed': []})
    for kind in ('set', 'factor', 'pairedFactor', 'program', 'eval', 'remove'):
        cat[kind + 'Properties'] = DictWrapper({})
    return cat


def _read_properties_block(node, target):
    for child in elements(node):
        if child.tagName == 'eval':
            target.code.append((child.getAttribute('name'), child.getAttribute('value')))
        if child.tagName != 'PROPERTY':
            continue
        key = _number(child.getAttribute('ID'))
        attr = child.getAttribute
        if attr('Remove'):
            target.removeProperties[key] = attr('Remove')
        if attr('Value'):
            target.setProperties[key] = attr('Value')
        if attr('Factor'):
            target.factorProperties[key] = [float(f) for f in attr('Factor').split(',')]
        if attr('PairedFactor'):
            paired = attr('PairedFactor').split(',')
            target.pairedFactorProperties[key] = [(a, float(b)) for a, b in zip(paired[::2], paired[1::2])]
        if attr('Set'):
            target.programProperties[key] = attr('Set')
        if attr('Eval'):
            target.evalProperties[key] = attr('Eval')


def readCategoryDef(node):
    cat_id = _id_value(node.getAttribute('ID'))
    cat = _category_shell(cat_id, node.getAttribute('Name'), None)
    cat.imgName = node.getAttribute('img')
    cat.imgIdx = None
    cat.parentID = _id_value(node.getAttribute('ParentID'))
    if cat_id in categoryLocalized:
        cat.Name = categoryLocalized[cat_id]
    cat.presets = []  # category-shaped children that inherit from this category
    for child in elements(node):
        if child.tagName == 'PROPERTIES':
            _read_properties_block(child, cat)
        elif child.tagName == 'PRESET':
            name = child.getAttribute('Name') or 'Default'
            preset = _category_shell('%s::%s' % (cat_id, name), name, cat)
            preset.Type = child.getAttribute('Type').strip()
            for block in elements(child):
                if block.tagName == 'PROPERTIES':
                    _read_properties_block(block, preset)
            cat.presets.append(preset)
        elif child.tagName == 'FILTERS':
            for rule in elements(child):
                target = {'NEEDED': cat.filters.needed, 'NOT': cat.filters.notallowed}.get(rule.tagName)
                if target is not None:
                    value = rule.getAttribute('Value')
                    target.append((_number(rule.getAttribute('ID')), _number(value) if value else None))
    return cat


def DuplicateProp(dup, new_instance_id):
    prop = DictWrapper({name: getattr(dup, name) for name in
                        ('Name', 'Type', 'Count', 'ShowAsHex', 'ShowAsMap', 'Options')})
    prop.ID = new_instance_id
    prop.maxVal = getattr(dup, 'maxVal', None)
    prop.minVal = getattr(dup, 'minVal', None)
    prop.OptionGroups = getattr(dup, 'OptionGroups', {})
    return prop


def FinalizeCategory(root):
    """Give each category the descriptors of its subtree, unique and sorted by file name."""
    found = set(root.descriptors)
    for child in root.childs:
        FinalizeCategory(child)
        found.update(child.descriptors)
    root.descriptors = sorted(found, key=lambda desc: desc.fileName)


def AddDescRecurs(virtualDAT, catID, desc):
    category = virtualDAT.categories[catID]
    if desc not in category.descriptors:
        category.descriptors.append(desc)
        if category.parentID != 0:
            AddDescRecurs(virtualDAT, category.parentID, desc)
