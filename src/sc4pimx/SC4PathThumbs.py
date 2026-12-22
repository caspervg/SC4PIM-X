"""SC4Path thumbnails and picker metadata, safe to run on worker threads (no wx)."""
from __future__ import annotations

import functools
import logging
import math
from typing import Optional

from PIL import Image, ImageDraw

from .paths import SC4PATH_THUMB_SIZE
from .SC4PathReader import SC4PathCatalogItem, SC4PathFile, load_catalog_item

logger = logging.getLogger(__name__)

THUMB_BACKGROUND = (30, 36, 42)
TRANSPORT_COLORS = {
    1: (115, 215, 115), 2: (60, 130, 235), 3: (235, 115, 115), 4: (235, 220, 60),
    5: (170, 170, 170), 6: (235, 110, 200), 7: (175, 130, 235),
}
# Fixed height range in metres above the tile, so all thumbnails share one scale.
WALL_BOTTOM, WALL_TOP = -15.0, 30.0
_HALF = 8.0  # half a tile
_COS, _SIN = math.cos(math.radians(45.0)), math.sin(math.radians(45.0))  # azimuth
_FLAT, _UP = math.sin(math.radians(50.0)), math.cos(math.radians(50.0))  # camera pitch
_SUPERSAMPLE = 2


def transport_color(transport: int) -> tuple[int, int, int]:
    return TRANSPORT_COLORS.get(int(transport), (235, 235, 235))


def _projector(size):
    """(project (east, north, height) to pixels, painter sort key of a point list)."""
    width, height = size
    floor_w = 2 * _HALF * (_COS + _SIN)
    floor_h = 2 * _HALF * (_SIN + _COS) * _FLAT
    top = WALL_TOP * _UP
    scale = min((width - 8) / floor_w, (height - 8) / (floor_h + top + abs(WALL_BOTTOM) * _UP))
    if scale <= 0:
        scale = 1.0
    cx, cy = width / 2, 4 + (floor_h / 2 + top) * scale

    def project(x, y, z):
        return cx + (x * _COS - y * _SIN) * scale, cy + (x * _SIN + y * _COS) * _FLAT * scale - z * _UP * scale

    def depth_key(points):
        # lower and farther first, so elevated paths cross above
        count = max(1, len(points))
        return (sum(p.z_height for p in points) / count,
                sum((p.x_east * _SIN + p.y_north * _COS) * _UP + p.z_height * _FLAT for p in points) / count)

    return project, depth_key


def _dotted_line(draw, start, end, colour, width, dash=4.0, gap=6.0):
    (x1, y1), (x2, y2) = start, end
    length = math.hypot(x2 - x1, y2 - y1)
    if length <= 0.5:
        return
    ux, uy = (x2 - x1) / length, (y2 - y1) / length
    position = 0.0
    while position < length:
        stop = min(position + dash, length)
        draw.line(((x1 + ux * position, y1 + uy * position), (x1 + ux * stop, y1 + uy * stop)),
                  fill=colour, width=width)
        position += dash + gap


@functools.lru_cache(maxsize=8)
def _backdrop(size, background):
    """Floor grid and back walls, drawn once per size."""
    size = (size[0] * _SUPERSAMPLE, size[1] * _SUPERSAMPLE)
    image = Image.new("RGB", size, background)
    draw = ImageDraw.Draw(image)
    project, _ = _projector(size)
    half, width = _HALF, _SUPERSAMPLE

    def line(start, end, colour):
        draw.line((project(*start), project(*end)), fill=colour, width=width)

    def dotted(start, end, colour):
        _dotted_line(draw, project(*start), project(*end), colour, width)

    for n in (-half, half):
        line((-half, n, 0), (half, n, 0), (72, 82, 92))
        line((n, -half, 0), (n, half, 0), (72, 82, 92))
    for t in (-4.0, 0.0, 4.0):
        dotted((t, -half, 0), (t, half, 0), (55, 62, 70))
        dotted((-half, t, 0), (half, t, 0), (55, 62, 70))
    edge = (70, 78, 86)
    for stroke, heights in ((dotted, (-7.5, 7.5, 15.0, 22.5)), (line, (WALL_BOTTOM, 0.0, WALL_TOP))):
        for z in heights:
            stroke((-half, -half, z), (-half, half, z), edge)
            stroke((-half, -half, z), (half, -half, z), edge)
    for x, y in ((-half, -half), (-half, half), (half, -half)):
        line((x, y, WALL_BOTTOM), (x, y, WALL_TOP), edge)
    return image


def render_path_thumbnail_pil(
    path_file: Optional[SC4PathFile],
    size: tuple[int, int] = SC4PATH_THUMB_SIZE,
    background: tuple[int, int, int] = THUMB_BACKGROUND,
) -> Image.Image:
    if path_file is None:
        return Image.new("RGB", size, background)
    image = _backdrop(size, background).copy()
    draw = ImageDraw.Draw(image)
    project, depth_key = _projector((size[0] * _SUPERSAMPLE, size[1] * _SUPERSAMPLE))

    shapes = []  # (sort key, points, colour, arrow); one point is a stop
    for path in path_file.paths:
        points = path.points
        colour = transport_color(path.transport)
        below = tuple(int(part * 0.62) for part in colour)
        for index in range(len(points) - 1):
            segment = points[index:index + 2]
            underground = (segment[0].z_height + segment[1].z_height) * 0.5 < 0.0
            shapes.append((depth_key(segment), segment, below if underground else colour, index == len(points) - 2))
    for stop in path_file.stops:
        shapes.append((depth_key((stop.point,)), (stop.point,), transport_color(stop.transport), False))

    line_width, arrow_size, radius = 2 * _SUPERSAMPLE, 5.0 * _SUPERSAMPLE, 2.5 * _SUPERSAMPLE
    for _, points, colour, arrow in sorted(shapes, key=lambda shape: shape[0]):
        flat = [project(p.x_east, p.y_north, p.z_height) for p in points]
        if len(flat) == 1:
            sx, sy = flat[0]
            draw.ellipse((sx - radius, sy - radius, sx + radius, sy + radius), fill=colour,
                         outline=(20, 20, 20), width=_SUPERSAMPLE)
            continue
        (x1, y1), (x2, y2) = flat
        draw.line(((x1, y1), (x2, y2)), fill=colour, width=line_width)
        length = math.hypot(x2 - x1, y2 - y1)
        if arrow and length >= 0.5:
            dx, dy = (x2 - x1) / length, (y2 - y1) / length
            bx, by = x2 - dx * arrow_size, y2 - dy * arrow_size
            px, py = -dy * arrow_size * 0.55, dx * arrow_size * 0.55
            draw.line(((x2, y2), (bx + px, by + py)), fill=colour, width=line_width)
            draw.line(((x2, y2), (bx - px, by - py)), fill=colour, width=line_width)
    return image.resize(size, Image.Resampling.LANCZOS)


def metadata_from_item(item: SC4PathCatalogItem) -> dict:
    parsed = item.path_file
    return {
        "transports": item.transports if parsed else set(),
        "paths": len(parsed.paths) if parsed else 0,
        "stops": len(parsed.stops) if parsed else 0,
        "warnings": len(parsed.warnings) if parsed else 0,
        "warning_text": "\n".join(parsed.warnings) if parsed else "",
        "file_name": item.file_name or "",
        "error": item.error,
    }


def populate_sc4path_cache_worker(
    item: SC4PathCatalogItem,
    png_path: Optional[str] = None,
) -> tuple[dict, Optional[Image.Image]]:
    """Parse the item and save its thumbnail to png_path; returns (metadata, image or None)."""
    load_catalog_item(item)
    metadata = metadata_from_item(item)
    if png_path is None or item.path_file is None:
        return metadata, None
    try:
        image = render_path_thumbnail_pil(item.path_file)
        image.save(png_path, format="PNG", compress_level=1)
        return metadata, image
    except Exception:
        logger.debug("Failed to render SC4Path thumbnail %s", png_path, exc_info=True)
        return metadata, None
