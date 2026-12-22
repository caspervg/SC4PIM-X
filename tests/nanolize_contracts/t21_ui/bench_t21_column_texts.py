import struct
import tempfile
from pathlib import Path

from sc4pimx.SC4DatTools import SC4Entry
from sc4pimx.SC4T21Data import (
    PROP_NETWORK_TILE_ID,
    PROP_PATTERN,
    PROP_WEALTH,
    PROP_ZONES,
    T21Desc,
    format_tile_ids,
)
from sc4pimx.SC4T21Labels import status_label
from sc4pimx.T21ListColumns import T21_RULE_COLUMNS, t21_column_text

ROWS = 6000
BUILT = {}


def int_prop(prop_id, type_code, fmt, values):
    head = struct.pack("<IHHBHH", prop_id, type_code, 0x80, 0, len(values), 0)
    return head + struct.pack("<%d%s" % (len(values), fmt), *values)


def build_rows():
    zone_sets = [range(16), (1, 2, 3), (7,), (4, 5, 6, 8, 9), ()]
    wealth_sets = [(0, 1, 2, 3), (1,), (2, 3)]
    rows = []
    with tempfile.TemporaryDirectory() as folder:
        for i in range(ROWS):
            tiles = [0x4B00 + 0x10 * (i % 200 + k) for k in range(1 + i % 3)]
            zones = list(zone_sets[i % len(zone_sets)])
            wealths = list(wealth_sets[i % len(wealth_sets)])
            props = [
                int_prop(PROP_NETWORK_TILE_ID, 0x300, "I", tiles),
                int_prop(PROP_PATTERN, 0x100, "B", [15, 15, 15, 15]),
                int_prop(PROP_ZONES, 0x100, "B", zones),
                int_prop(PROP_WEALTH, 0x100, "B", wealths),
            ]
            body = b"EQZB1###" + struct.pack("<IIII", 0, 0, 0, len(props)) + b"".join(props)
            path = Path(folder) / "mod.dat"
            path.write_bytes(body)
            header = struct.pack("IIIII", 0x6534284A, 0x89AC5643, i + 1, 0, len(body))
            desc = T21Desc(SC4Entry(header, 0, str(path)))
            desc.refresh_from_exemplar(desc.exemplar)
            rows.append(desc)
    return rows


def setup_texts_of_all_rows():
    if "rows" not in BUILT:
        BUILT["rows"] = build_rows()
    return BUILT["rows"]


def bench_texts_of_all_rows(data):
    """Make the tile ID, status, zones and wealth column texts of 6000 T21 list rows."""
    texts = []
    for desc in data:
        texts.append(format_tile_ids(desc.tile_ids))
        texts.append(status_label(desc))
        for key in T21_RULE_COLUMNS:
            texts.append(t21_column_text(desc, key))
    return len(texts)
