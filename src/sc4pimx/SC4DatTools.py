"""DBPF packages: entries, exemplars and properties, reading and writing."""
import datetime
import logging
import os
import random
import struct
import sys
import tempfile
import time

from . import QFS
from . import translation as tr
from .SC4Constants import EXEMPLAR_TYPE, T21_EXEMPLAR_KIND

logger = logging.getLogger(__name__)

# ExemplarType values (property 16) whose properties are parsed; the loader stubs all others out for speed.
PARSED_EXEMPLAR_KINDS = (30, 2, 17, 15, 16, T21_EXEMPLAR_KIND, 0x28)
COHORT_TYPE = 0x05342861
XML_TYPE = 0x88777601
_EAGER_TYPES = frozenset((EXEMPLAR_TYPE, COHORT_TYPE, XML_TYPE))
_DIR_TGI = (0xE86B1EEF, 0xE86B1EEF, 0x286B1F03)
_QFS_MAGIC = b'\x10\xfb'
INDEX_RECORD = struct.Struct('<IIIII')  # T, G, I, location, size
_HEADER = struct.Struct('<ii12xIIiIIIiii')

_STRING = 3072
_TYPE_NAMES = {768: 'Uint32', _STRING: 'String', 2304: 'Float32', 2816: 'Bool', 256: 'Uint8', 2048: 'Sint64',
               1792: 'Sint32'}
_TYPE_CODES = {name: code for code, name in _TYPE_NAMES.items()} | {'Sint8': 2816}
_INT_RANGES = {768: (0, 0xFFFFFFFF), 1792: (-0x80000000, 0x7FFFFFFF), 2816: (-128, 127), 256: (0, 255)}
_PROP_HEAD = struct.Struct('<IHH')
_PRINTABLE = bytes([35] * 32 + list(range(32, 128)) + [35] * 128)
_KIND_UNSET = object()


def format_float_value(v):
    """Eight decimals without trailing zeros, keeping one after the dot."""
    s = ('%.8f' % v).rstrip('0')
    return s + '0' if s.endswith('.') else s


def hex2str(v, size=32, upper=False):
    """*upper* capitalises the digits only; negative values wrap to *size* bits."""
    digits = {8: 2, 32: 8}.get(size, 16)
    value = int(v) if v >= 0 else int(v) & ((1 << digits * 4) - 1)
    return ('0x%0*X' if upper else '0x%0*x') % (digits, value)


def CreateAProp(prop, values):
    """Text-exemplar line for property definition *prop* with *values*."""
    count = 0 if prop.Count == 1 and len(values) <= 1 else len(values)
    if prop.Type == 'String':
        texts = ['"%s"' % v for v in values]
    elif prop.Type == 'Float32':
        texts = ['%.8f' % v for v in values]
    elif prop.Type == 'Bool':
        texts = ['True' if v else 'False' for v in values]
    else:
        size = {'Sint64': 64, 'Uint8': 8}.get(prop.Type, 32)
        texts = [hex2str(v, size) for v in values]
    return '0x%08x:{"%s"}=%s:%d:(%s)' % (prop.ID, prop.Name, prop.Type, count, ','.join(texts))


def snapshot_entry_content(entry, fh=None, keep_qfs=False):
    """The decompressed body of *entry*, or None, without changing the entry, so it is safe in worker threads.
    *fh* is an open handle of its file. With *keep_qfs* a compressed body stays a QFS stream."""
    if entry is None:
        return None
    try:
        if entry.rawContent is not None and entry.content is not None:
            return bytes(entry.content)
        if fh is None:
            with open(entry.fileName, 'rb') as own:
                return snapshot_entry_content(entry, own, keep_qfs)
        fh.seek(entry.initialFileLocation)
        raw = fh.read(entry.filesize)
        if len(raw) >= 8 and raw[4:6] == _QFS_MAGIC:
            return raw[4:] if keep_qfs else QFS.decode(raw[4:])
        return raw
    except Exception:
        return None


def _text_int(text, type_code):
    sign = 1
    if text[0] == '-':
        sign, text = -1, text[1:]
    is_hex = len(text) > 2 and text[1] in 'xX'
    try:
        value = int(text, 16 if is_hex else 10)
    except ValueError:
        is_hex, value = True, int(text, 16)
    value *= sign
    bounds = _INT_RANGES.get(type_code)
    if bounds is None:
        return value
    low, high = bounds
    if is_hex and low < 0:
        value = ((value - low) & (high - low)) + low  # two's complement of the hex digits
    return min(max(value, low), high)


def _read_prop(prop, buf, pos, head=_PROP_HEAD.unpack_from, unpack=struct.unpack_from, size=struct.calcsize):
    """Fill *prop* from the binary record at buf[pos:]. Returns the end position, or -1 for an unknown type."""
    prop.id, kind, counted = head(buf, pos)
    prop.typeValue, prop.sizeOfCounter = kind, counted
    pos += 8
    if kind == _STRING:
        prop.count = buf[pos]
        end = pos + 5 + unpack('<I', buf, pos + 1)[0]
        prop.rawdata = raw = bytes(buf[pos + 5:end])
        prop.values = [raw.translate(_PRINTABLE).decode('latin-1')]
        return end
    if counted > 0:
        number = prop.count = unpack('<H', buf, pos + 1)[0]
        pos += 5
    else:
        prop.count = buf[pos]
        number = prop.count or 1
        pos += 1
    code = Prop.validFormat.get(kind)
    if code is None:
        entry = prop.exemplar.entry
        logger.error('Unknown prop type in exemplar 0x%X-0x%X-0x%X located in %s', *entry.tgi, entry.fileName)
        prop.values = []
        return -1
    fmt = code * number  # native = little-endian here; one repeated code has no padding
    prop.values = list(unpack(fmt, buf, pos))
    return pos + size(fmt)


class Prop:
    __slots__ = ('exemplar', 'id', 'values', 'typeValue', 'sizeOfCounter', 'count', 'rawdata', 'sized', 'named')

    validFormat = {1792: 'i', 2304: 'f', 768: 'I', 2816: 'b', 256: 'B', 2048: 'q', 512: 'h'}
    format2String = _TYPE_NAMES

    def __init__(self, line, binary, exemplar, initPos=0, kind=_KIND_UNSET):
        """*line* is a binary stream or a text line. *kind* is the exemplar's ExemplarType if the caller knows it;
        an unparsed kind leaves only id 0."""
        self.exemplar = exemplar
        if kind is _KIND_UNSET:
            kind = exemplar.GetProp(16)
        if kind is not None and kind[0] not in PARSED_EXEMPLAR_KINDS:
            self.id = 0
            return
        if binary:
            start = line.tell()
            end = _read_prop(self, line.read(), 0)
            if end < 0:
                raise KeyError(self.typeValue)
            self.sized = end
            line.seek(start + end)
            return
        try:
            self._parse_text(line)
        except Exception:
            entry = exemplar.entry
            logger.exception('Error parsing exemplar 0x%X-0x%X-0x%X located in %s\n  line: %s',
                             *entry.tgi, entry.fileName, line)
            raise

    def _parse_text(self, line):
        self.values = []
        parts = line.split('"')
        parts[1] = parts[1].replace(':', '_')
        # A limited split: labelled values ("Width: 0") and strings may hold ':'.
        fields = '"'.join(parts).removesuffix(' ').split(':', 3)
        self.id = int(fields[0], 16)
        self.count = int(fields[2])
        self.sizeOfCounter = 128 if self.count else 0
        head = fields[1].split('=')
        self.named = head[0].split('"')[1]
        if self.named.startswith('SFX_'):
            self.named = 'SFX:' + self.named[4:]
        kind = head[1]
        self.typeValue = _TYPE_CODES[kind]
        body = fields[3]
        if kind == 'String':
            self.rawdata = body[2:-2]
            self.values = [self.rawdata.encode('latin-1', errors='replace').translate(_PRINTABLE).decode('latin-1')]
            return
        # sc4pac-style "Name: value" labels are dropped.
        tokens = [token.rsplit(':', 1)[-1].strip() for token in body[1:-1].split(',')]
        if kind == 'Bool':
            self.values = [token == 'True' for token in tokens]
        elif body[1:-1]:
            if kind == 'Float32':
                self.values = [float(token) for token in tokens]
            else:
                self.values = [_text_int(token, self.typeValue) for token in tokens]

    def __str__(self):
        return '%s %s %s %s' % (hex(self.id), hex(self.typeValue), self.count, self.values)

    def _value_text(self, v, float_text):
        kind = self.typeValue
        if kind == _STRING:
            return v
        if kind == 2304:
            return float_text(v)
        if kind == 2816:
            return 'False' if v == 0 else 'True'
        if kind in (256, 2048, 1792, 768):
            return hex2str(v, {256: 8, 2048: 64}.get(kind, 32))
        raise KeyError(kind)

    def ToStr(self):
        return ','.join([self._value_text(v, '%.08f'.__mod__) for v in self.values])

    def RepValue(self, v):
        try:
            return self._value_text(v, format_float_value)
        except Exception:
            if self.typeValue == 768:
                logger.exception('Error in prop %s value %r type %s', hex2str(self.id), v, type(v))
            raise

    def TextRep(self):
        try:
            name = self.named
        except AttributeError:
            name = self.exemplar.entry.virtual_dat.properties[self.id].Name
        kind = _TYPE_NAMES[self.typeValue]
        self.count = len(self.values)
        if self.count == 1 and self.sizeOfCounter == 0:
            self.count = 0
        body = ','.join([self.RepValue(v) for v in self.values])
        if self.typeValue == _STRING:
            body = '"%s"' % body
        return '0x%08x:{"%s"}=%s:%d:{%s}' % (self.id, name, kind, self.count, body)

    def BinaryRep(self):
        entry = self.exemplar.entry
        try:
            declared = entry.virtual_dat.properties[self.id].Count
            number = len(self.values)
            self.sizeOfCounter = 0 if declared == 1 and number == 1 else 128
            if declared == 1 and number > 1:
                logger.warning('Property 0x%08X is declared scalar but has %d values; writing array encoding',
                               self.id, number)
            if self.typeValue == _STRING:
                self.sizeOfCounter = 128
            self.count = 0 if number == 1 and not self.sizeOfCounter else number
            head = struct.pack('<IHH', self.id, self.typeValue, self.sizeOfCounter)
            if self.typeValue == _STRING:
                text = self.values[0].encode('latin-1', errors='replace')
                return head + struct.pack('<BI', 0, len(text)) + text
            head += struct.pack('<BHH', 0, self.count, 0) if self.sizeOfCounter else struct.pack('<B', self.count)
            code = '<' + self.validFormat[self.typeValue]
            return head + b''.join([struct.pack(code, v) for v in self.values])
        except Exception:
            logger.exception('Error in exemplar 0x%X-0x%X-0x%X prop 0x%X located in %s',
                             *entry.tgi, self.id, entry.fileName)
            raise


class SC4Exemplar:
    __slots__ = ('modified', 'entry', 'virtualDAT', 'buffer', 'props', 'parentCohort', 'sig', 'nbrProp', 'link')

    def __init__(self, entry, virtualDAT, detached=False):
        """With *detached* every property is parsed whatever the exemplar type and only an already loaded parent
        cohort is linked, so a worker thread can parse a private copy without changing shared entries."""
        self.modified = False
        self.entry = entry
        self.virtualDAT = virtualDAT
        self.link = None
        self.sig = ''
        self.nbrProp = 0
        self.props = []
        self.parentCohort = (0, 0, 0)  # (T, G, I)
        if entry:
            entry.virtual_dat = virtualDAT
            self.buffer = entry.content
            self.DecodeBuffer(False, detached)
        self.buffer = None

    def IsT21(self):
        kind = self.GetProp(16)
        return bool(kind and kind[0] == T21_EXEMPLAR_KIND)

    def ReindexLotConfig(self, renum=False):
        """Pack the local lot objects into consecutive IDs; *renum* also renumbers their object IDs."""
        # Only local props: GetProp would also read the cohort, whose objects became local copies.
        local = sorted((p for p in self.props if 0x88EDC900 <= p.id < 0x88EDCE00), key=lambda p: p.id)
        rows = [(p.id, p.values[:]) for p in local]
        for key, _ in rows:
            self.RemoveProp(key)
        for number, (_, values) in enumerate(rows):
            if renum:
                values[11] = number
            self.AddTextProp(CreateAProp(self.virtualDAT.properties[0x88EDC900 + number], values))

    def free(self):
        self.virtualDAT = None
        for prop in self.props:
            prop.exemplar = None
        self.entry = None

    def AddBinaryProp(self, buffer):
        self.props.append(Prop(buffer, True, self))

    def AddTextProp(self, line):
        """Add or replace the property that the text *line* defines."""
        self.modified = True
        prop = Prop(line, False, self)
        self.RemoveProp(prop.id)
        self.props.append(prop)
        self.props.sort(key=lambda p: p.id)
        return True

    def BinaryRep(self):
        self.nbrProp = len(self.props)
        self.props.sort(key=lambda p: p.id)
        head = (b'EQZB1###' if self.sig[0] == 'E' else b'CQZB1###') + struct.pack('<III', *self.parentCohort)
        return head + struct.pack('<I', self.nbrProp) + b''.join([p.BinaryRep() for p in self.props])

    def DecodeBinary(self, bLazy=True, detached=False):
        buf = self.buffer
        self.sig = bytes(buf[:8]).decode('latin-1')
        self.parentCohort = struct.unpack_from('<III', buf, 8)
        self.LinkToParent(detached)
        self.nbrProp = number = struct.unpack_from('<I', buf, 20)[0]
        # self.props is still empty, so this reads the type from the parent cohort.
        kind = None if detached else self.GetProp(16)
        new = Prop.__new__
        if kind is not None and kind[0] not in PARSED_EXEMPLAR_KINDS:
            self.props = [new(Prop) for _ in range(number)]
            for prop in self.props:
                prop.exemplar, prop.id = self, 0
            return
        props = []
        pos = 24
        try:
            for _ in range(number):
                prop = new(Prop)
                prop.exemplar = self
                pos = _read_prop(prop, buf, pos)
                props.append(prop)
                if pos < 0:
                    break
        except (struct.error, IndexError):
            logger.warning('Truncated exemplar 0x%X-0x%X-0x%X in %s; keeping partial properties',
                           *self.entry.tgi, self.entry.fileName)
        self.props = props

    def DecodeBuffer(self, bLazy=True, detached=False):
        self.props = []
        magic = self.buffer[:4]
        key = magic.encode('latin-1', errors='replace') if isinstance(magic, str) else magic
        if key in (b'CQZB', b'EQZB'):
            return self.DecodeBinary(bLazy, detached)
        if key in (b'EQZT', b'CQZT'):
            return self.DecodeText(bLazy, detached)
        self.LogUndecodable(magic)

    def LogUndecodable(self, magic):
        entry = self.entry
        tgi = getattr(entry, 'tgi', None)
        size = len(self.buffer) if self.buffer is not None else -1
        logger.warning('Undecodable exemplar/cohort body %s in %s: %d bytes, magic %r',
                       ('0x%08X 0x%08X 0x%08X' % tuple(tgi)) if tgi else '<unknown TGI>',
                       getattr(entry, 'fileName', '<unknown>'), size, magic)
        record = getattr(self.virtualDAT, 'record_problem', None)
        if record is not None:
            record(entry, 'unrecognized body (%d bytes, magic %r)' % (size, magic))

    def DecodeText(self, bLazy=True, detached=False):
        text = self.buffer
        if isinstance(text, (bytes, bytearray)):
            text = text.decode('latin-1', errors='replace')
        lines = text.split('\r\n')
        self.sig = lines[0]
        key = tuple(int(x, 16) for x in lines[1][lines[1].find('{') + 1:-1].split(','))
        # Keys are (G, I, T). Older SC4PIM-X builds wrote (T, G, I); read that as is so a save repairs it.
        self.parentCohort = key if key[0] == COHORT_TYPE and key[2] != COHORT_TYPE else (key[2], key[0], key[1])
        self.LinkToParent(detached)
        self.nbrProp = int(lines[2].split('=')[1], 16)
        self.props = []
        kind = None if detached else _KIND_UNSET
        for line in lines[3:]:
            if line:
                try:
                    self.props.append(Prop(line, False, self, kind=kind))
                except Exception:
                    pass  # already logged

    def FlattenProps(self):
        raise NotImplementedError

    def GetPropObject(self, key):
        for p in self.props:
            if p.id == key:
                return p
        return self.link.exemplar.GetPropObject(key) if self.link is not None else None

    def GetProp(self, key):
        """Values of property *key*, inherited from the parent cohorts, or None."""
        for p in self.props:
            if p.id == key:
                return p.values
        return self.link.exemplar.GetProp(key) if self.link is not None else None

    def GetPropRange(self, lo, hi):
        """{id: values} of the ids in [lo, hi), inherited like GetProp, in one pass."""
        result = {}
        exemplar, seen = self, set()
        while exemplar is not None:
            for p in exemplar.props:
                if lo <= p.id < hi and p.id not in result:
                    result[p.id] = p.values
            link = exemplar.link
            if link is None or id(link) in seen:
                break
            seen.add(id(link))
            exemplar = getattr(link, 'exemplar', None)
        return result

    def LinkToParent(self, detached=False):
        self.link = None
        if self.parentCohort == (0, 0, 0):
            return
        link = self.link = self.virtualDAT.getEntry(*self.parentCohort)
        if link is None or 'exemplar' in link.__dict__:
            return
        if detached:
            self.link = None
            return
        logger.debug('Loading required cohort 0x%08X 0x%08X 0x%08X', *self.parentCohort)
        link.read_file(None, True, True)
        link.exemplar = SC4Exemplar(link, self.virtualDAT)
        link.rawContent = link.content = None

    def Maj(self):
        """Write the properties back into the entry."""
        self.modified = False
        self.buffer = self.Rep()
        self.entry.content = self.buffer
        self.entry.Maj()

    def RemoveProp(self, k):
        for p in self.props:
            if p.id == k:
                self.props.remove(p)
                self.modified = True
                break

    def Rep(self):
        return self.TextRep() if self.sig[3] == 'T' else self.BinaryRep()

    def Reread(self):
        self.modified = False
        self.props = []
        self.parentCohort = (0, 0, 0)
        if self.entry:
            self.entry.read_file(None, True, True)
            self.buffer = self.entry.content
            self.DecodeBuffer(False)
        self.buffer = None

    def SetProp(self, key, values):
        raise NotImplementedError

    def TextRep(self):
        t, g, i = self.parentCohort
        self.props.sort(key=lambda p: p.id)
        lines = ['EQZT1###' if self.sig[0] == 'E' else 'CQZT1###',
                 'ParentCohort=Key:{0x%08X,0x%08X,0x%08X}' % (g, i, t),
                 'PropCount=0x%08X' % len(self.props)]
        lines += [p.TextRep() for p in self.props]
        return ('\r\n'.join(lines) + '\r\n').encode('latin-1', errors='replace')


def BuildSortedFilesList(folder, bRecurse=True):
    for root, dirs, files in os.walk(folder):
        names = sorted((os.path.join(root, name) for name in files), key=str.lower)
        if bRecurse:
            for sub in sorted((os.path.join(root, name) for name in dirs), key=str.lower):
                names += BuildSortedFilesList(sub)
        return names
    return []


class SC4Entry:

    def __init__(self, buffer, idx, fileName):
        try:
            fields = INDEX_RECORD.unpack(buffer)
        except Exception as exc:
            logger.debug('Unreadable entry %s in %s: %s', idx, fileName, exc)
            raise
        self._fill(fields, buffer, idx, fileName, int(time.time()))

    def _fill(self, fields, buffer, idx, file_name, date):
        """Set the state of an unmodified entry from its index record (T, G, I, location, size)."""
        t, g, i, location, size = fields
        self.tgi = (t, g, i)
        self.fileLocation = self.initialFileLocation = location
        self.filesize = self.lenContent = size
        self.compressed = self.dirty = False
        self.compressOnSave = None  # True/False forces (un)compressed on Maj, None keeps the state
        self.rawContent = None
        self.fileName = file_name
        self.buffer = buffer
        self.order = idx
        self.dateCreated = self.dateUpdated = date

    @property
    def TGI(self):
        t, g, i = self.tgi
        return {'t': t, 'g': g, 'i': i}

    @TGI.setter
    def TGI(self, value):
        if isinstance(value, dict):
            self.tgi = (value['t'], value['g'], value['i'])

    def read_file(self, sc4, readWhole=True, decompress=False):
        """Load rawContent and content; False when loaded already. *sc4* is an open handle or None."""
        if self.rawContent is not None:
            return False
        if self.tgi[0] in _EAGER_TYPES:
            readWhole = True
        if not readWhole:
            return True
        self.compressed = False
        handle = open(self.fileName, 'rb') if sc4 is None else sc4
        try:
            handle.seek(self.initialFileLocation)
            self.rawContent = handle.read(self.filesize)
        finally:
            if sc4 is None:
                handle.close()
        content = self.rawContent
        if len(content) >= 8 and content[4:6] == _QFS_MAGIC:
            self.compressed = True
            self.lenContent = -1
            content = QFS.decode(content[4:])
            if content is None:
                raise IOError
        self.content = content
        self.lenContent = len(content)
        return True

    def Maj(self):
        """Make the edited content the entry's body, compressed as before unless compressOnSave says otherwise."""
        compress = self.compressOnSave if self.compressOnSave is not None else self.compressed
        self.dirty = True
        content = self.content
        if isinstance(content, str):
            content = content.encode('latin-1', errors='replace')
        self.rawContent = content
        self.lenContent = self.filesize = len(content)
        self.buffer = INDEX_RECORD.pack(*self.tgi, 0, self.filesize)
        self.compressed = False
        if compress:
            RecompressEntry(self, minSize=0)

    def IsItThisTGI(self, tgi):
        return (tgi[0], tgi[1], tgi[2]) == self.tgi


class DatFile:

    def __init__(self, fileName, dlg, lowerRam, bOnlyCohort=False):
        self.fileName = fileName
        self.entries = []
        self.cohorts = []
        self.sc4 = None
        try:
            with open(fileName, 'rb') as self.sc4:
                self.ReadHeader(dlg)
                self.ReadEntries(bOnlyCohort, dlg, lowerRam)
        except IOError:
            if dlg:
                dlg.LogError('error in file: %s' % fileName)
        except Exception:
            if dlg:
                dlg.LogError('Unknown error while reading SC4 file : %s' % fileName)
            raise

    def ReadHeader(self, dlg):
        header = self.sc4.read(96)
        if header[:4] != b'DBPF':
            if dlg:
                dlg.LogError('Not a valid SC4 file : %s' % self.fileName)
            raise IOError
        self.header = header[:48] + bytes(12) + header[60:96]
        try:
            (self.fileVersionMajor, self.fileVersionMinor, self.dateCreated, self.dateUpdated,
             self.indexRecordType, self.indexRecordEntryCount, self.indexRecordPosition, self.indexRecordLength,
             self.holeRecordEntryCount, self.holeRecordPosition, self.holeRecordLength
             ) = _HEADER.unpack_from(self.header, 4)
            self.dateLastAccess = os.stat(self.fileName)[-2]  # mtime
        except struct.error:
            if dlg:
                dlg.LogError('Undecodable file : %s' % self.fileName)
            raise IOError

    def ReadEntries(self, bOnlyCohort, dlg, lowerRam):
        """Index the entries (the first of a TGI wins) and read the exemplar, cohort and XML bodies."""
        self.sc4.seek(self.indexRecordPosition)
        index = self.sc4.read(self.indexRecordLength)
        size = self.indexRecordEntryCount * 20
        if len(index) < size:
            raise struct.error('Truncated DBPF index table')
        index = index[:size]
        found = {}
        eager = []
        directory = None
        new, name, date = SC4Entry.__new__, self.fileName, self.dateLastAccess
        for idx, fields in enumerate(INDEX_RECORD.iter_unpack(index)):
            if dlg:
                dlg.Increment()
            tgi = fields[:3]
            is_directory = tgi == _DIR_TGI
            if tgi in found and not is_directory:
                continue
            entry = new(SC4Entry)
            entry._fill(fields, index[idx * 20:idx * 20 + 20], idx, name, date)
            if is_directory:
                directory = entry
            if tgi not in found:
                self.entries.append(entry)
                found[tgi] = entry
                if tgi[0] in _EAGER_TYPES:
                    eager.append(entry)
        if directory is not None:
            directory.read_file(self.sc4, True, True)
            body = directory.rawContent[:directory.filesize // 16 * 16]
            for t, g, i, length in struct.iter_unpack('<IIII', body):
                target = found.get((t, g, i))
                if target is not None:
                    target.lenContent = length
                    target.compressed = True
        for entry in eager:
            entry.read_file(self.sc4, True, True)
        self.sc4.close()


def RecompressEntry(entry, minSize=600):
    """QFS-compress entry.rawContent (decompressed bytes) if it is over *minSize* and that shrinks it."""
    raw = entry.rawContent
    if raw is None or len(raw) <= minSize:
        return False
    packed = QFS.encode(raw)
    if not packed or len(packed) >= len(raw):
        return False
    entry.rawContent = packed = struct.pack('<i', len(packed)) + packed
    entry.filesize = len(packed)
    entry.buffer = entry.buffer[:16] + struct.pack('<I', entry.filesize) + entry.buffer[20:]
    entry.compressed = True
    return True


def GenerateDirectory(allEntries, fileName):
    """The DIR entry that lists the compressed entries, or None."""
    body = b''.join([e.buffer[:12] + struct.pack('<I', e.lenContent) for e in allEntries if e.compressed])
    if not body:
        return None
    directory = SC4Entry(INDEX_RECORD.pack(*_DIR_TGI, 0, len(body)), 0, fileName)
    directory.rawContent = body
    return directory


def WriteADat(fileName, allEntries, dlg, bRecompress):
    """Write a DBPF file. *dlg* is a progress dialog or None. The entries end up pointing into the new file."""
    wx = sys.modules.get('wx') if dlg else None  # only a UI caller, which has loaded wx, passes a dialog

    def stage(label, entries):
        if dlg:
            dlg.labelg2.SetLabel(label)
            dlg.g2.SetRange(len(entries))
        for i, entry in enumerate(entries):
            if dlg:
                dlg.g2.SetValue(i)
            if wx:
                wx.Yield()
            yield i, entry

    if dlg:
        dlg.SetTitle(tr.compactingMegaPackMsg)
    entries = []
    for _, entry in stage(tr.genDirectoryMsg % fileName, allEntries):
        if entry.tgi == _DIR_TGI:
            continue
        # Read every body now: the offsets change below and the output may be the file that is read.
        if entry.rawContent is None:
            with open(entry.fileName, 'rb') as source:
                entry.read_file(source)
        if bRecompress and getattr(entry, 'dirty', False) and not entry.compressed:
            RecompressEntry(entry)
        entries.append(entry)
    directory = GenerateDirectory(entries, fileName)
    if directory is not None:
        entries.append(directory)
    pos = 96
    for i, entry in stage('computing entries index of ' + fileName, entries):
        entry.filesize = len(entry.rawContent)
        entry.fileLocation = entry.initialFileLocation = pos
        entry.buffer = entry.buffer[:12] + struct.pack('<II', pos, entry.filesize) + entry.buffer[20:]
        pos += entry.filesize
        if not entry.filesize:
            logger.warning('Entry %s-%s-%s (%s) has a 0 size len in file %s', *map(hex2str, entry.tgi),
                           'compressed' if entry.compressed else 'uncompressed', entry.fileName)
        if dlg:
            dlg.LOG('write;%d;0x%08X;0x%08X;0x%08X;%s;%s' % (i, *entry.tgi, entry.fileName, fileName))
    now = int(time.time())
    header = struct.pack('<4sii12xIIiIII48x', b'DBPF', 1, 0, now, now, 7, len(entries), pos, len(entries) * 20)
    with open(fileName, 'wb') as out:
        out.write(header)
        for _, entry in stage('writing all entries to ' + fileName, entries):
            raw = entry.rawContent
            out.write(raw.encode('latin-1', errors='replace') if isinstance(raw, str) else raw)
        for entry in entries:
            out.write(entry.buffer)
            entry.content = entry.rawContent = None


def write_entries_atomic(file_name, entries, bRecompress=True):
    """Write *entries* beside *file_name* and then replace it, so a failed write leaves it unchanged."""
    fd, temporary = tempfile.mkstemp(prefix='.sc4pimx-write-', suffix='.tmp',
                                     dir=os.path.dirname(file_name) or os.curdir)
    os.close(fd)
    try:
        for entry in entries:
            entry.fileName = file_name
        WriteADat(temporary, entries, None, bRecompress)
        os.replace(temporary, file_name)
    except Exception:
        try:
            os.unlink(temporary)
        except OSError:
            pass
        raise


class NoFreeIIDError(RuntimeError):
    """No unused Instance ID was found."""


def candidate_iid():
    """A random top digit, then the seconds since 2005-05-05."""
    elapsed = datetime.datetime.today() - datetime.datetime(2005, 5, 5, 21, 24, 15)
    seconds = elapsed.days * 86400 + elapsed.seconds
    return random.randrange(1, 16) * 0x10000000 + (seconds & 0x0FFFFFFF)


def allocate_free_iid(virtual_dat, tgi_prefixes, candidate_factory=None, forbidden_ids=None):
    """An Instance ID that no loaded entry uses with any (type, group) of *tgi_prefixes*, else NoFreeIIDError."""
    forbidden = {int(value) & 0xFFFFFFFF for value in forbidden_ids or ()}
    for attempt in range(256):
        if candidate_factory is not None:
            candidate = int(candidate_factory()) & 0xFFFFFFFF
        else:
            candidate = (candidate_iid() + attempt * 0x00100001) & 0xFFFFFFFF
        if candidate and candidate not in forbidden and (
                virtual_dat is None or all(virtual_dat.getEntry(t, g, candidate) is None for t, g in tgi_prefixes)):
            return candidate
    raise NoFreeIIDError('No free Instance ID for %s' % ', '.join('0x%08X-0x%08X' % (t, g) for t, g in tgi_prefixes))
