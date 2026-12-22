"""SC4Path parser; points are (x east, y north, height) in metres from the tile centre."""
from __future__ import annotations

from dataclasses import dataclass, field

SC4PATH_TYPE = 0x296678F7
SC4PATH_MODEL_GID = 0xA966883F
SC4PATH_TEXTURE_GID = 0x69668828
SC4PATH_GIDS = (SC4PATH_MODEL_GID, SC4PATH_TEXTURE_GID)

SUPPORTED_VERSIONS = ("1.0", "1.1", "1.2")
EDGE_TOLERANCE = 0.35
TRANSPORT_TYPES = ((1, "Car"), (2, "Sim"), (3, "Train"), (4, "Subway"), (5, "Unused"),
                   (6, "Elevated train"), (7, "Monorail"))
TRANSPORT_LABELS = dict(TRANSPORT_TYPES)
# side -> (point index on that axis, expected coordinate, edge name); sides name the file's own axes
_SIDES = {0: (0, -8.0, "x = -8"), 1: (1, 8.0, "y = +8"), 2: (0, 8.0, "x = +8"), 3: (1, -8.0, "y = -8")}


@dataclass(frozen=True)
class SC4PathPoint:
    x_east: float
    y_north: float
    z_height: float
    line_no: int = 0


@dataclass(frozen=True)
class SC4PathSegment:
    name: str
    comments: tuple[str, ...]
    transport: int
    path_number: int
    entry_side: int
    exit_side: int
    junction_key: int
    points: tuple[SC4PathPoint, ...]
    line_no: int = 0


@dataclass(frozen=True)
class SC4StopPoint:
    name: str
    comments: tuple[str, ...]
    drive_side: int
    transport: int
    path_number: int
    entry_side: int
    exit_side: int
    point: SC4PathPoint
    line_no: int = 0


@dataclass(frozen=True)
class SC4PathFile:
    version: str
    normal_count: int
    stop_count: int
    terrain_key: int
    paths: tuple[SC4PathSegment, ...] = ()
    stops: tuple[SC4StopPoint, ...] = ()
    warnings: tuple[str, ...] = field(default_factory=tuple)

    @property
    def has_paths(self) -> bool:
        return bool(self.paths or self.stops)


class SC4PathParseError(ValueError):
    pass


class _Scanner:
    def __init__(self, text: str):
        self.lines = enumerate(text.splitlines(), 1)
        self.comments: list[str] = []  # "--" lines seen since the last take_comments()

    def value(self):
        """(next value line, its number), or None at the end."""
        for line_no, raw in self.lines:
            text = raw.strip()
            if text.startswith("--"):
                self.comments.append(text[2:].strip())
            elif text:
                return text, line_no
        return None

    def require(self, label: str) -> tuple[str, int]:
        found = self.value()
        if found is None:
            raise SC4PathParseError("Missing %s" % label)
        return found

    def integer(self, label: str) -> int:
        return _integer(*self.require(label), label)

    def take_comments(self) -> tuple[str, ...]:
        comments, self.comments = tuple(self.comments), []
        return comments

    def record(self, label: str):
        """(first integer of a path or stop, the comments preceding it, its line number)."""
        text, line_no = self.require(label)
        comments = self.take_comments()
        return _integer(text, line_no, label), comments, line_no

    def point(self, label: str) -> SC4PathPoint:
        text, line_no = self.require(label)
        try:
            x, y, z = map(float, text.split(","))
        except ValueError as exc:
            raise SC4PathParseError("Line %d: invalid coordinate: %s" % (line_no, text)) from exc
        return SC4PathPoint(x, y, z, line_no)


def _integer(text: str, line_no: int, label: str) -> int:
    try:
        return int(text, 0)
    except ValueError as exc:
        raise SC4PathParseError("Line %d: invalid %s: %s" % (line_no, label, text)) from exc


def _read_path(scanner: _Scanner, version: str) -> SC4PathSegment:
    transport, comments, line_no = scanner.record("transport type")
    number = scanner.integer("path number")
    entry, exit_ = scanner.integer("entry side"), scanner.integer("exit side")
    junction = scanner.integer("junction key") if version == "1.2" else 0
    points = tuple(scanner.point("path point") for _ in range(scanner.integer("path point count")))
    name = comments[-1] if comments else ""
    return SC4PathSegment(name, comments, transport, number, entry, exit_, junction, points, line_no)


def _read_stop(scanner: _Scanner) -> SC4StopPoint:
    drive_side, comments, line_no = scanner.record("stop drive side")
    transport, number = scanner.integer("stop transport type"), scanner.integer("stop path number")
    entry, exit_ = scanner.integer("stop entry side"), scanner.integer("stop exit side")
    point = scanner.point("stop point")
    name = comments[-1] if comments else ""
    return SC4StopPoint(name, comments, drive_side, transport, number, entry, exit_, point, line_no)


def parse_sc4path(data: bytes | str) -> SC4PathFile:
    scanner = _Scanner(data.decode("latin-1", errors="replace") if isinstance(data, bytes) else str(data))
    warnings: list[str] = []
    header, line_no = scanner.require("SC4PATHS header")
    if header.upper() != "SC4PATHS":
        raise SC4PathParseError("Line %d: expected SC4PATHS header" % line_no)
    version, line_no = scanner.require("path version")
    if version not in SUPPORTED_VERSIONS:
        warnings.append("Line %d: unsupported SC4Path version %s" % (line_no, version))
    normal_count = scanner.integer("normal path count")
    stop_count = 0 if version == "1.0" else scanner.integer("stop path count")
    terrain_key = scanner.integer("terrain variance key")
    paths = tuple(_read_path(scanner, version) for _ in range(normal_count))
    stops = tuple(_read_stop(scanner) for _ in range(stop_count))
    extra = scanner.value()
    if extra:
        warnings.append("Line %d: extra value after expected paths: %s" % (extra[1], extra[0]))
    _validate(paths, warnings)
    return SC4PathFile(version, normal_count, stop_count, terrain_key, paths, stops, tuple(warnings))


def _validate(paths, warnings: list[str]) -> None:
    for path in paths:
        if not path.points:
            warnings.append("Line %d: path has no plotting points" % path.line_no)
            continue
        for side, point, label in ((path.entry_side, path.points[0], "Entry"),
                                   (path.exit_side, path.points[-1], "Exit")):
            if side == 255:
                continue
            if side not in _SIDES:
                warnings.append("Line %d: unknown %s side %d" % (path.line_no, label.lower(), side))
                continue
            axis, target, edge = _SIDES[side]
            if abs((point.x_east, point.y_north)[axis] - target) > EDGE_TOLERANCE:
                warnings.append("Line %d: %s point does not touch %s edge" % (point.line_no, label, edge))
    seen = set()
    for path in paths:
        if path.path_number == 0:
            key = (path.transport, path.entry_side, path.exit_side)
            if key in seen:
                warnings.append("Line %d: duplicate zero path number for transport %d entry %d exit %d"
                                % (path.line_no, *key))
            seen.add(key)


@dataclass
class SC4PathCatalogItem:
    iid: int
    gid: int
    file_name: str = ""
    entry: object = None
    path_file: SC4PathFile | None = None
    error: str = ""

    @property
    def hex_iid(self) -> str:
        return "0x%08X" % (self.iid & 0xFFFFFFFF)

    @property
    def transports(self) -> set[int]:
        if self.path_file is None:
            return set()
        return {p.transport for p in (*self.path_file.paths, *self.path_file.stops)}


def list_sc4path_entries(virtual_dat) -> list[SC4PathCatalogItem]:
    """One unparsed item per (group, instance), sorted by instance then group."""
    items: dict[tuple[int, int], SC4PathCatalogItem] = {}
    for entry in getattr(virtual_dat, "allEntries", ()):
        tgi = getattr(entry, "tgi", None)
        if tgi and tgi[0] == SC4PATH_TYPE and tgi[1] in SC4PATH_GIDS and (tgi[1], tgi[2]) not in items:
            items[tgi[1], tgi[2]] = SC4PathCatalogItem(tgi[2], tgi[1], getattr(entry, "fileName", "") or "", entry)
    return sorted(items.values(), key=lambda item: (item.iid, item.gid))


def load_catalog_item(item: SC4PathCatalogItem) -> SC4PathCatalogItem:
    """Parse on first call; failures are recorded in item.error."""
    if item.path_file is not None or item.error:
        return item
    entry = item.entry
    if entry is None:
        item.error = "missing"
        return item
    try:
        entry.read_file(None, True, True)
        item.path_file = parse_sc4path(entry.content)
    except SC4PathParseError as exc:
        item.error = "parse error: %s" % exc
    except Exception as exc:
        item.error = "load error: %s" % exc
    finally:
        entry.rawContent = None
        entry.content = None
    return item


def rotate_local_point(point: SC4PathPoint, orientation: int) -> SC4PathPoint:
    """Tile-local lot frame (+y south) for an orientation flag.

    At 0 the file's axes sit a half turn from the compass (only then do paths meet the lot's road textures);
    each step turns 90 degrees clockwise like the edge mask.
    """
    x, y = -point.x_east, point.y_north
    for _ in range(int(orientation) & 3):
        x, y = -y, x
    return SC4PathPoint(x, y, point.z_height, point.line_no)


def point_to_lot_2d(tile_x: int, tile_y: int, orientation: int, point: SC4PathPoint) -> tuple[float, float]:
    local = rotate_local_point(point, orientation)
    return tile_x * 16.0 + 8.0 + local.x_east, tile_y * 16.0 + 8.0 + local.y_north


def point_to_lot_3d(tile_x: int, tile_y: int, orientation: int, point: SC4PathPoint,
                    lift: float = 0.15) -> tuple[float, float, float]:
    x, z = point_to_lot_2d(tile_x, tile_y, orientation, point)
    return x, point.z_height + lift, z
