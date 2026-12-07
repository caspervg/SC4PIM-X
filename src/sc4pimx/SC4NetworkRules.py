"""SimCity 4 network rules: RUL0 puzzle pieces and RUL1 intersection solutions.

RUL0 is read the way the game loads it (see nam-dll-combined Rul0Parser.h): sections are
sorted by lower-cased name and the first of a name wins; a rule's keys apply in file order;
CellLayout is read at the end of its section, after Rotate/Transpose/Translate.
Ported in part from sc4-plop-and-paint (Turn, PieceLayout, SolveCrossing, base tiles).
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

from .SC4Constants import LTEXT_TYPE
from .textutil import read_ltext

logger = logging.getLogger(__name__)

RUL_TYPE = 0x0A5BCF4B
RUL_GROUP = 0xAA5BCF57
RUL0_IID = 0x10000000
RUL1_IID = 0x10000001
PIECE_NAME_GROUP = 0x2A592FD1

NETWORKS = (
    "road", "rail", "highway", "street", "pipe", "powerline", "avenue",
    "subway", "lightrail", "monorail", "onewayroad", "dirtroad", "groundhighway",
)
NET_INDEX = {name: i for i, name in enumerate(NETWORKS)}
AVENUE = NET_INDEX["avenue"]

# Plain straight / diagonal tile of the single-tile base networks.
BASE_STRAIGHT = {0: 0x00004B00, 1: 0x5D540000, 3: 0x05004B00, 8: 0x08031500,
                 9: 0x0D031500, 10: 0x09004B00, 11: 0x57000000}
BASE_DIAGONAL = {0: 0x00000A00, 1: 0x5D540100, 3: 0x5F500200, 8: 0x08001A00,
                 9: 0x0D001A00, 10: 0x09000A00, 11: 0x57000200}

FLEX_AUTO_TILE_BASE = 0x55387000
FLIP = 0x80


def _num(text: str) -> int:
    """Game number parsing: 0x-prefixed hex, otherwise the leading decimal digits."""
    t = text.strip()
    if t[:2].lower() == "0x":
        m = re.match(r"[0-9a-fA-F]+", t[2:])
        return int(m.group(), 16) if m else 0
    m = re.match(r"-?\d+", t)
    return int(m.group()) if m else 0


def _hex(text: str) -> int:
    m = re.match(r"(?:0[xX])?([0-9a-fA-F]+)", text.strip())
    return int(m.group(1)[:8], 16) if m else 0


def turn(rotflip: int, quarter_turns: int) -> int:
    """Tile orientation after turning the piece; flipped tiles count the other way."""
    step = -1 if rotflip & FLIP else 1
    return ((rotflip + step * quarter_turns) & 3) | (rotflip & FLIP)


def transpose_rotflip(rotflip: int) -> int:
    if rotflip & FLIP:
        return (rotflip - 1) & 3
    return ((rotflip + 1) & 3) | FLIP


def rotate_edges(edges: int, quarter_turns: int) -> int:
    """Edge bytes are W, N, E, S from the low byte; a clockwise turn moves W to N."""
    n = (quarter_turns & 3) * 8
    return ((edges << n) | (edges >> (32 - n))) & 0xFFFFFFFF if n else edges


def transpose_edges(edges: int) -> int:
    b = [(edges >> (8 * i)) & 0xFF for i in range(4)]
    return b[1] | (b[0] << 8) | (b[3] << 16) | (b[2] << 24)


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
    symbol = value[:1]
    rest = value.split("-", 1)[1] if "-" in value else ""
    tokens = rest.replace(",", " , ").replace(":", " : ").split()
    ct = CheckType(nets=[])
    i = 0
    while i < len(tokens):
        tok = tokens[i].lower()
        if tok == "check":
            ct.check = True
        elif tok == "optional":
            ct.optional = True
        elif i + 2 < len(tokens) and tokens[i + 1] == ":":
            net = CheckNet(NET_INDEX.get(tok, -1), _hex(tokens[i + 2]))
            i += 2
            if i + 2 < len(tokens) and tokens[i + 1] == ",":
                net.mask = _hex(tokens[i + 2])
                i += 2
            ct.nets.append(net)
        i += 1
    return symbol, ct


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

    def clone(self, rid: Optional[int] = None) -> "Rule":
        return Rule(
            self.id if rid is None else rid, dict(self.cells), dict(self.symbols),
            {k: CheckType([CheckNet(n.net, n.edges, n.mask) for n in ct.nets], ct.check, ct.optional)
             for k, ct in self.check_types.items()},
            self.auto_tile_base, self.place_query_id, self.piece_model, self.preview_effect,
        )

    def rotate(self, quarter_turns: int) -> None:
        for _ in range(quarter_turns & 3):
            self.cells = {(-z, x): (off, turn(rf, 1)) for (x, z), (off, rf) in self.cells.items()}
            self.symbols = {(-z, x): s for (x, z), s in self.symbols.items()}
        for ct in self.check_types.values():
            for n in ct.nets:
                n.edges = rotate_edges(n.edges, quarter_turns)
                n.mask = rotate_edges(n.mask, quarter_turns)

    def transpose(self) -> None:
        self.cells = {(z, x): (off, transpose_rotflip(rf)) for (x, z), (off, rf) in self.cells.items()}
        self.symbols = {(z, x): s for (x, z), s in self.symbols.items()}
        for ct in self.check_types.values():
            for n in ct.nets:
                n.edges = transpose_edges(n.edges)
                n.mask = transpose_edges(n.mask)

    def translate(self, dx: int, dz: int) -> None:
        self.cells = {(x + dx, z + dz): v for (x, z), v in self.cells.items()}
        self.symbols = {(x + dx, z + dz): s for (x, z), s in self.symbols.items()}

    def set_layout(self, lines: List[str]) -> None:
        occupied, symbols, cx, cz = [], {}, 0, 0
        for z, line in enumerate(lines):
            for x, ch in enumerate(line):
                if ch == "<":
                    cz = z
                elif ch == "^":
                    cx = x
                elif ch == "+":
                    occupied.append((x, z))
                elif ch.isalnum() and ch in self.check_types:
                    symbols[(x, z)] = ch
                    if self.check_types[ch].occupied:
                        occupied.append((x, z))
        min_x = min((x for x, _ in occupied), default=0)
        min_z = min((z for _, z in occupied), default=0)
        self.cells = {(x - cx, z - cz): (0x100 * (x - min_x) + 0x10 * (z - min_z), 0) for x, z in occupied}
        self.symbols = {(x - cx, z - cz): s for (x, z), s in symbols.items()}

    def nets_at(self, cell: Tuple[int, int]) -> List[int]:
        ct = self.check_types.get(self.symbols.get(cell, ""))
        return [n.net for n in ct.nets] if ct else []


@dataclass
class Rul0:
    rules: Dict[int, Rule]
    rings: List[List[int]]  # RotationRing cycles (Home/End in game)
    add_types: List[List[int]]  # AddTypes cycles (Tab in game)


def _ini_sections(text: str) -> Dict[str, List[Tuple[str, str]]]:
    """Section name (lower case) -> [(key lower, value)]; the first section of a name wins."""
    sections: Dict[str, List[Tuple[str, str]]] = {}
    current: Optional[List[Tuple[str, str]]] = None
    for raw in text.splitlines():
        line = raw.lstrip()
        if not line or line[0] == ";":
            continue
        if line[0] == "[":
            close = line.find("]", 1)
            current = None
            if close >= 2:
                name = line[1:close].lower()
                if name not in sections:
                    current = sections[name] = []
            continue
        if current is None or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key, value = key.strip().lower(), value.strip()
        if key and value:
            current.append((key, value))
    return sections


def _id_list(value: str) -> List[int]:
    ids = []
    for tok in value.split(";", 1)[0].split(","):
        tok = tok.strip()
        tok = tok[2:] if tok[:2].lower() == "0x" else tok
        if re.fullmatch(r"[0-9a-fA-F]{1,8}", tok):
            ids.append(int(tok, 16))
    return ids


def parse_rul0(text: str) -> Rul0:
    sections = _ini_sections(text)
    rules: Dict[int, Rule] = {}
    prefix = "highwayintersectioninfo_"
    for name in sorted(sections):
        if not name.startswith(prefix):
            continue
        rid = _num("0x" + name[len(prefix):].removeprefix("0x"))
        rule = Rule(rid)
        layout: List[str] = []
        checks: List[str] = []
        for key, value in sections[name]:
            if key == "copyfrom":
                src = rules.get(_num(value))
                if src is not None:
                    rule = src.clone(rid)
            elif key == "rotate":
                rule.rotate(_num(value))
            elif key == "transpose":
                if _num(value):
                    rule.transpose()
            elif key == "translate":
                parts = value.split(",")
                if len(parts) >= 2:
                    rule.translate(_num(parts[0]), _num(parts[1]))
            elif key == "celllayout":
                layout.append(value)
            elif key == "checktype":
                checks.append(value)
            elif key == "autotilebase":
                rule.auto_tile_base = _num(value)
            elif key == "placequeryid":
                rule.place_query_id = _num(value)
            elif key == "piece":
                parts = value.split(",")
                if len(parts) >= 5:
                    rule.piece_model = _num(parts[4])
            elif key == "previeweffect":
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

    rings: List[List[int]] = []
    add_types: List[List[int]] = []
    for key, value in sections.get("ordering", ()):
        if key == "rotationring":
            rings.append(_id_list(value))
        elif key == "addtypes":
            add_types.append(_id_list(value))
    return Rul0(rules, rings, add_types)


Rul1 = Dict[str, List[Tuple[int, int, int, int, bool]]]  # "roadrail" -> [(edges1, edges2, tile, rot, flip)]


def parse_rul1(text: str) -> Rul1:
    out: Rul1 = {}
    suffix = "intersectionsolutions"
    for name, items in _ini_sections(text).items():
        if not name.endswith(suffix):
            continue
        rules = out.setdefault(name[: -len(suffix)], [])
        for _key, value in items:
            f = value.split(",")
            if len(f) >= 5:
                rules.append((_num(f[0]), _num(f[1]), _num(f[2]), _num(f[3]) & 3, _num(f[4]) != 0))
    return out


def solve_crossing(rul1: Rul1, a: CheckNet, b: CheckNet) -> Optional[Tuple[int, int, bool]]:
    """The tile RUL1 lays where networks *a* and *b* cross with these edges."""
    for first, second in ((a, b), (b, a)):
        if not (0 <= first.net < len(NETWORKS) and 0 <= second.net < len(NETWORKS)):
            return None
        for e1, e2, tile, rot, flip in rul1.get(NETWORKS[first.net] + NETWORKS[second.net], ()):
            if e1 == first.edges and e2 == second.edges:
                return tile, rot, flip
    return None


def solve_single(net: CheckNet) -> Optional[Tuple[int, int, bool]]:
    """Plain straight tile of a base network when the edges run straight through."""
    tile = BASE_STRAIGHT.get(net.net)
    w, n, e, s = ((net.edges >> (8 * i)) & 0xFF for i in range(4))
    if tile is None:
        return None
    if n == s == 2 and not w and not e:
        return tile, 0, False
    if w == e == 2 and not n and not s:
        return tile, 1, False
    return None


@dataclass
class PlacedCell:
    x: int
    z: int
    tile_id: Optional[int]  # None: a stub RUL0 cannot name a tile for
    rotation: int
    flipped: bool
    nets: List[int]
    from_piece: bool  # occupied by the piece itself (not a check/optional stub)


def place_rule(rule: Rule, ox: int, oz: int, rul1: Optional[Rul1] = None) -> List[PlacedCell]:
    """World cells of *rule* with its cursor cell at (ox, oz)."""
    out: List[PlacedCell] = []
    cells = dict(rule.cells)
    if rule.auto_tile_base == FLEX_AUTO_TILE_BASE:
        static = [c for c in cells if rule.symbols.get(c) is None or rule.check_types[rule.symbols[c]].occupied]
        if len(static) == 1 and len(rule.symbols) > 1:
            cells.pop(static[0])
    for (x, z), (off, rf) in cells.items():
        tile = rule.auto_tile_base + off if rule.auto_tile_base is not None else None
        out.append(PlacedCell(ox + x, oz + z, tile, rf & 3, bool(rf & FLIP), rule.nets_at((x, z)), True))
    for (x, z), sym in rule.symbols.items():
        if (x, z) in cells:
            continue
        ct = rule.check_types[sym]
        solved = None
        if len(ct.nets) == 2 and rul1 is not None:
            solved = solve_crossing(rul1, ct.nets[0], ct.nets[1])
        elif len(ct.nets) == 1:
            solved = solve_single(ct.nets[0])
        tile, rot, flip = solved if solved else (None, 0, False)
        out.append(PlacedCell(ox + x, oz + z, tile, rot, flip, [n.net for n in ct.nets], False))
    return out


def rotated(rule: Rule, quarter_turns: int) -> Rule:
    r = rule.clone()
    r.rotate(quarter_turns)
    return r


def piece_name(virtual_dat, rule: Rule) -> str:
    """In-game name of a piece: the first line of the LTEXT of its PlaceQueryID, or ""."""
    if rule.place_query_id is None:
        return ""
    lines = (read_ltext(virtual_dat.getEntry(LTEXT_TYPE, PIECE_NAME_GROUP, rule.place_query_id)) or "").strip()
    return lines.splitlines()[0].strip() if lines else ""


def next_in_ring(rul0: Rul0, rule_id: int) -> Optional[int]:
    """The piece after *rule_id* in its RotationRing (Home/End in the game)."""
    ring = next((r for r in rul0.rings if rule_id in r), None)
    return None if ring is None else ring[(ring.index(rule_id) + 1) % len(ring)]


def load_rul_text(virtual_dat, instance: int) -> Optional[str]:
    """Text of the RUL file *instance*, or None when it is missing or cannot be read."""
    entry = virtual_dat.getEntry(RUL_TYPE, RUL_GROUP, instance)
    if entry is None:
        return None
    try:
        entry.read_file(None, True, True)
    except Exception:
        logger.warning("Cannot read RUL 0x%08X in %s", instance, getattr(entry, "fileName", "?"), exc_info=True)
        return None
    content = entry.content
    return content.decode("latin-1") if isinstance(content, (bytes, bytearray)) else content


def load_network_rules(virtual_dat):
    """(RUL0, RUL1, tile ID -> IDs of the RUL0 pieces that lay it) of the loaded plugins.
    Parses the RUL files each time; network_rules keeps the result."""
    t0 = load_rul_text(virtual_dat, RUL0_IID)
    t1 = load_rul_text(virtual_dat, RUL1_IID)
    rul0 = parse_rul0(t0) if t0 else None
    index: Dict[int, List[int]] = {}
    for rid, rule in (rul0.rules.items() if rul0 else ()):
        if rule.auto_tile_base is not None:
            for off, _rf in rule.cells.values():
                index.setdefault(rule.auto_tile_base + off, []).append(rid)
    return (rul0, parse_rul1(t1) if t1 else {}, index)


def load_tile_piece_names(virtual_dat) -> Dict[int, List[str]]:
    """Tile ID -> in-game names of the RUL0 pieces that lay it. Reads the LTEXTs each time."""
    rul0, _rul1, index = network_rules(virtual_dat)
    by_rule: Dict[int, str] = {}
    names: Dict[int, List[str]] = {}
    for tid, rids in index.items():
        found: List[str] = []
        for rid in rids:
            if rid not in by_rule:
                by_rule[rid] = piece_name(virtual_dat, rul0.rules[rid])
            if by_rule[rid] and by_rule[rid] not in found:
                found.append(by_rule[rid])
        names[tid] = found
    return names


def network_rules(virtual_dat):
    """(RUL0, RUL1, tile ID -> IDs of the RUL0 pieces that lay it) of the loaded plugins, parsed once."""
    return virtual_dat.GetNetworkRules()


def tile_piece_names(virtual_dat) -> Dict[int, List[str]]:
    """Tile ID -> in-game names of the RUL0 pieces that lay it, read once."""
    return virtual_dat.GetTilePieceNames()
