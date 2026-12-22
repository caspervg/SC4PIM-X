"""RUL0 puzzle pieces and RUL1 intersection solutions.

RUL0 is read as the game loads it: sections sorted by lower-cased name, the first of a name wins, keys apply in file
order, and CellLayout is applied at the end of its section.
"""
from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field, replace
from typing import Dict, List, Optional, Tuple

from .SC4Constants import LTEXT_TYPE
from .textutil import read_ltext

logger = logging.getLogger(__name__)

RUL_TYPE = 0x0A5BCF4B
RUL_GROUP = 0xAA5BCF57
RUL0_IID = 0x10000000
RUL1_IID = 0x10000001
PIECE_NAME_GROUP = 0x2A592FD1

NETWORKS = ('road', 'rail', 'highway', 'street', 'pipe', 'powerline', 'avenue', 'subway', 'lightrail', 'monorail',
            'onewayroad', 'dirtroad', 'groundhighway')
NET_INDEX = {name: i for i, name in enumerate(NETWORKS)}
AVENUE = NET_INDEX['avenue']
# Plain straight tile of the single-tile base networks.
BASE_STRAIGHT = {0: 0x00004B00, 1: 0x5D540000, 3: 0x05004B00, 8: 0x08031500, 9: 0x0D031500, 10: 0x09004B00,
                 11: 0x57000000}
FLEX_AUTO_TILE_BASE = 0x55387000
FLIP = 0x80


def _num(text: str) -> int:
    """As the game reads numbers: 0x hex, else the leading decimal digits, else 0."""
    text = text.strip()
    if text[:2].lower() == '0x':
        found = re.match(r'[0-9a-fA-F]+', text[2:])
        return int(found.group(), 16) if found else 0
    found = re.match(r'-?\d+', text)
    return int(found.group()) if found else 0


def _hex(text: str) -> int:
    found = re.match(r'(?:0[xX])?([0-9a-fA-F]+)', text.strip())
    return int(found.group(1)[:8], 16) if found else 0


def turn(rotflip: int, quarter_turns: int) -> int:
    """Flipped tiles count the other way."""
    step = -1 if rotflip & FLIP else 1
    return ((rotflip + step * quarter_turns) & 3) | (rotflip & FLIP)


def transpose_rotflip(rotflip: int) -> int:
    return (rotflip - 1) & 3 if rotflip & FLIP else ((rotflip + 1) & 3) | FLIP


def rotate_edges(edges: int, quarter_turns: int) -> int:
    """Edge bytes are W, N, E, S from the low byte; a clockwise turn moves W to N."""
    n = (quarter_turns & 3) * 8
    return ((edges << n) | (edges >> (32 - n))) & 0xFFFFFFFF if n else edges


def transpose_edges(edges: int) -> int:
    return ((edges >> 8) & 0x00FF00FF) | ((edges << 8) & 0xFF00FF00)


@dataclass
class CheckNet:
    net: int
    edges: int
    mask: int = 0xFFFFFFFF


@dataclass
class CheckType:
    nets: List[CheckNet]
    check: bool = False
    optional: bool = False

    @property
    def occupied(self) -> bool:
        return not (self.check or self.optional)


def parse_check_type(value: str) -> Tuple[str, CheckType]:
    rest = value.split('-', 1)[1] if '-' in value else ''
    tokens = rest.replace(',', ' , ').replace(':', ' : ').split()
    parsed = CheckType([])
    i = 0
    while i < len(tokens):
        word = tokens[i].lower()
        if word in ('check', 'optional'):
            setattr(parsed, word, True)
        elif i + 2 < len(tokens) and tokens[i + 1] == ':':
            net = CheckNet(NET_INDEX.get(word, -1), _hex(tokens[i + 2]))
            i += 2
            if i + 2 < len(tokens) and tokens[i + 1] == ',':
                net.mask = _hex(tokens[i + 2])
                i += 2
            parsed.nets.append(net)
        i += 1
    return value[:1], parsed


@dataclass
class Rule:
    id: int
    cells: Dict[Tuple[int, int], Tuple[int, int]] = field(default_factory=dict)  # (x, z) -> (tile offset, rotflip)
    symbols: Dict[Tuple[int, int], str] = field(default_factory=dict)  # every lettered cell, incl. stubs
    check_types: Dict[str, CheckType] = field(default_factory=dict)
    auto_tile_base: Optional[int] = None
    place_query_id: Optional[int] = None
    piece_model: Optional[int] = None
    preview_effect: Optional[str] = None

    def clone(self, rid: Optional[int] = None) -> Rule:
        check_types = {key: CheckType([CheckNet(n.net, n.edges, n.mask) for n in ct.nets], ct.check, ct.optional)
                       for key, ct in self.check_types.items()}
        return replace(self, id=self.id if rid is None else rid, cells=dict(self.cells), symbols=dict(self.symbols),
                       check_types=check_types)

    def _move(self, cell, tile, edges) -> None:
        """Apply a cell position, tile (offset, rotflip) and edge mapping to the whole piece."""
        self.cells = {cell(*at): tile(*value) for at, value in self.cells.items()}
        self.symbols = {cell(*at): symbol for at, symbol in self.symbols.items()}
        for check_type in self.check_types.values():
            for net in check_type.nets:
                net.edges, net.mask = edges(net.edges), edges(net.mask)

    def rotate(self, quarter_turns: int) -> None:
        for _ in range(quarter_turns & 3):
            self._move(lambda x, z: (-z, x), lambda off, rf: (off, turn(rf, 1)), lambda e: rotate_edges(e, 1))

    def transpose(self) -> None:
        self._move(lambda x, z: (z, x), lambda off, rf: (off, transpose_rotflip(rf)), transpose_edges)

    def translate(self, dx: int, dz: int) -> None:
        self._move(lambda x, z: (x + dx, z + dz), lambda off, rf: (off, rf), lambda e: e)

    def set_layout(self, lines: List[str]) -> None:
        occupied, symbols, cx, cz = [], {}, 0, 0
        for z, line in enumerate(lines):
            for x, ch in enumerate(line):
                if ch == '<':
                    cz = z
                elif ch == '^':
                    cx = x
                elif ch == '+':
                    occupied.append((x, z))
                elif ch.isalnum() and ch in self.check_types:
                    symbols[x, z] = ch
                    if self.check_types[ch].occupied:
                        occupied.append((x, z))
        left = min((x for x, _ in occupied), default=0)
        top = min((z for _, z in occupied), default=0)
        self.cells = {(x - cx, z - cz): (0x100 * (x - left) + 0x10 * (z - top), 0) for x, z in occupied}
        self.symbols = {(x - cx, z - cz): s for (x, z), s in symbols.items()}

    def nets_at(self, cell: Tuple[int, int]) -> List[int]:
        check_type = self.check_types.get(self.symbols.get(cell, ''))
        return [n.net for n in check_type.nets] if check_type else []


@dataclass
class Rul0:
    rules: Dict[int, Rule]
    rings: List[List[int]]  # RotationRing cycles (Home/End in game)
    add_types: List[List[int]]  # AddTypes cycles (Tab in game)


def _ini_sections(text: str) -> Dict[str, List[Tuple[str, str]]]:
    """Lower-case section name -> [(lower-case key, value)]; the first section of a name wins."""
    sections: Dict[str, list] = {}
    current = None
    for line in text.splitlines():
        line = line.lstrip()
        if line.startswith('['):
            close = line.find(']', 1)
            current = None
            if close >= 2:
                name = line[1:close].lower()
                if name not in sections:
                    current = sections[name] = []
        elif current is not None and '=' in line and line[0] != ';':
            key, value = line.split('=', 1)
            key, value = key.strip().lower(), value.strip()
            if key and value:
                current.append((key, value))
    return sections


def _id_list(value: str) -> List[int]:
    tokens = (token.strip() for token in value.split(';', 1)[0].split(','))
    tokens = (token[2:] if token[:2].lower() == '0x' else token for token in tokens)
    return [int(token, 16) for token in tokens if re.fullmatch(r'[0-9a-fA-F]{1,8}', token)]


def parse_rul0(text: str) -> Rul0:
    sections = _ini_sections(text)
    rules: Dict[int, Rule] = {}
    prefix = 'highwayintersectioninfo_'
    for name in sorted(sections):
        if not name.startswith(prefix):
            continue
        rid = _num('0x' + name[len(prefix):].removeprefix('0x'))
        rule = Rule(rid)
        layout, checks = [], []
        for key, value in sections[name]:
            parts = value.split(',')
            if key == 'copyfrom':
                source = rules.get(_num(value))
                if source is not None:
                    rule = source.clone(rid)
            elif key == 'rotate':
                rule.rotate(_num(value))
            elif key == 'transpose' and _num(value):
                rule.transpose()
            elif key == 'translate' and len(parts) >= 2:
                rule.translate(_num(parts[0]), _num(parts[1]))
            elif key == 'celllayout':
                layout.append(value)
            elif key == 'checktype':
                checks.append(value)
            elif key == 'autotilebase':
                rule.auto_tile_base = _num(value)
            elif key == 'placequeryid':
                rule.place_query_id = _num(value)
            elif key == 'piece' and len(parts) >= 5:
                rule.piece_model = _num(parts[4])
            elif key == 'previeweffect':
                rule.preview_effect = value
        if checks:
            parsed = dict(parse_check_type(c) for c in checks)
            if layout:
                rule.check_types = parsed
            else:
                rule.check_types.update(parsed)
        if layout:
            rule.set_layout(layout)
        rules[rid] = rule
    ordering = sections.get('ordering', ())
    return Rul0(rules, [_id_list(v) for k, v in ordering if k == 'rotationring'],
                [_id_list(v) for k, v in ordering if k == 'addtypes'])


Rul1 = Dict[str, List[Tuple[int, int, int, int, bool]]]  # "roadrail" -> [(edges1, edges2, tile, rot, flip)]


def parse_rul1(text: str) -> Rul1:
    solutions: Rul1 = {}
    suffix = 'intersectionsolutions'
    for name, items in _ini_sections(text).items():
        if not name.endswith(suffix):
            continue
        rules = solutions.setdefault(name[:-len(suffix)], [])
        for _key, value in items:
            parts = value.split(',')
            if len(parts) >= 5:
                first, second, tile, rot, flip = map(_num, parts[:5])
                rules.append((first, second, tile, rot & 3, flip != 0))
    return solutions


def solve_crossing(rul1: Rul1, a: CheckNet, b: CheckNet) -> Optional[Tuple[int, int, bool]]:
    """(tile, rotation, flip) that RUL1 lays where *a* and *b* cross with these edges."""
    for first, second in ((a, b), (b, a)):
        if not (0 <= first.net < len(NETWORKS) and 0 <= second.net < len(NETWORKS)):
            return None
        for edges1, edges2, tile, rot, flip in rul1.get(NETWORKS[first.net] + NETWORKS[second.net], ()):
            if edges1 == first.edges and edges2 == second.edges:
                return tile, rot, flip
    return None


def solve_single(net: CheckNet) -> Optional[Tuple[int, int, bool]]:
    """Straight tile of a base network whose edges run straight through."""
    tile = BASE_STRAIGHT.get(net.net)
    if tile is None:
        return None
    rotation = {0x02000200: 0, 0x00020002: 1}.get(net.edges & 0xFFFFFFFF)
    return None if rotation is None else (tile, rotation, False)


@dataclass
class PlacedCell:
    x: int
    z: int
    tile_id: Optional[int]  # None: a stub RUL0 cannot name a tile for
    rotation: int
    flipped: bool
    nets: List[int]
    from_piece: bool  # occupied by the piece itself, not a check or optional stub


def place_rule(rule: Rule, ox: int, oz: int, rul1: Optional[Rul1] = None) -> List[PlacedCell]:
    """World cells of *rule* with its cursor cell at (ox, oz)."""
    placed: List[PlacedCell] = []
    cells = dict(rule.cells)
    if rule.auto_tile_base == FLEX_AUTO_TILE_BASE:
        static = [c for c in cells if rule.symbols.get(c) is None or rule.check_types[rule.symbols[c]].occupied]
        if len(static) == 1 and len(rule.symbols) > 1:
            cells.pop(static[0])
    for (x, z), (offset, rotflip) in cells.items():
        tile = rule.auto_tile_base + offset if rule.auto_tile_base is not None else None
        placed.append(PlacedCell(ox + x, oz + z, tile, rotflip & 3, bool(rotflip & FLIP), rule.nets_at((x, z)), True))
    for (x, z), symbol in rule.symbols.items():
        if (x, z) in cells:
            continue
        nets = rule.check_types[symbol].nets
        solved = None
        if len(nets) == 2 and rul1 is not None:
            solved = solve_crossing(rul1, *nets)
        elif len(nets) == 1:
            solved = solve_single(nets[0])
        tile, rot, flip = solved or (None, 0, False)
        placed.append(PlacedCell(ox + x, oz + z, tile, rot, flip, [n.net for n in nets], False))
    return placed


def rotated(rule: Rule, quarter_turns: int) -> Rule:
    copy = rule.clone()
    copy.rotate(quarter_turns)
    return copy


def piece_name(virtual_dat, rule: Rule) -> str:
    """First line of the LTEXT of the PlaceQueryID, or ""."""
    if rule.place_query_id is None:
        return ''
    text = (read_ltext(virtual_dat.getEntry(LTEXT_TYPE, PIECE_NAME_GROUP, rule.place_query_id)) or '').strip()
    return text.splitlines()[0].strip() if text else ''


def next_in_ring(rul0: Rul0, rule_id: int) -> Optional[int]:
    ring = next((r for r in rul0.rings if rule_id in r), None)
    return None if ring is None else ring[(ring.index(rule_id) + 1) % len(ring)]


def load_rul_text(virtual_dat, instance: int) -> Optional[str]:
    """Text of a RUL file, or None when missing or unreadable."""
    entry = virtual_dat.getEntry(RUL_TYPE, RUL_GROUP, instance)
    if entry is None:
        return None
    try:
        entry.read_file(None, True, True)
    except Exception:
        logger.warning('Cannot read RUL 0x%08X in %s', instance, getattr(entry, 'fileName', '?'), exc_info=True)
        return None
    content = entry.content
    return content.decode('latin-1') if isinstance(content, (bytes, bytearray)) else content


def load_network_rules(virtual_dat):
    """(RUL0, RUL1, tile ID -> IDs of the RUL0 pieces that lay it), parsed on each call."""
    text0 = load_rul_text(virtual_dat, RUL0_IID)
    text1 = load_rul_text(virtual_dat, RUL1_IID)
    rul0 = parse_rul0(text0) if text0 else None
    index: Dict[int, List[int]] = {}
    for rid, rule in (rul0.rules.items() if rul0 else ()):
        if rule.auto_tile_base is not None:
            for offset, _rotflip in rule.cells.values():
                index.setdefault(rule.auto_tile_base + offset, []).append(rid)
    return rul0, parse_rul1(text1) if text1 else {}, index


def load_tile_piece_names(virtual_dat) -> Dict[int, List[str]]:
    """Tile ID -> in-game names of the RUL0 pieces that lay it."""
    rul0, _rul1, index = network_rules(virtual_dat)
    by_rule: Dict[int, str] = {}
    names: Dict[int, List[str]] = {}
    for tile, rids in index.items():
        for rid in rids:
            if rid not in by_rule:
                by_rule[rid] = piece_name(virtual_dat, rul0.rules[rid])
        names[tile] = list(dict.fromkeys(by_rule[rid] for rid in rids if by_rule[rid]))
    return names


def network_rules(virtual_dat):
    """load_network_rules, cached by the VirtualDat."""
    return virtual_dat.GetNetworkRules()


def tile_piece_names(virtual_dat) -> Dict[int, List[str]]:
    """load_tile_piece_names, cached by the VirtualDat."""
    return virtual_dat.GetTilePieceNames()
