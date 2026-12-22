import os
import struct

from sc4pimx.SC4DatTools import SC4Entry
from sc4pimx.SC4T21Data import (
    PROP_NETWORK_TILE_ID,
    PROP_PATTERN,
    PROP_WEALTH,
    PROP_ZONES,
    T21Desc,
)
from sc4pimx.T21ListColumns import column_token_sort_key, t21_column_text, t21_column_tokens
from sc4pimx.T21ManagerDlg import (
    COPY_COMPLEMENT,
    COPY_NEW,
    COPY_OVERRIDE,
    COPY_REMOVE,
    COPY_VARIANT,
    copy_default_path,
    copy_path_problem,
)

KEYS = ("zones", "wealth", "tile_id", "name", "status", "file", "")


def int_prop(prop_id, type_code, fmt, values):
    head = struct.pack("<IHHBHH", prop_id, type_code, 0x80, 0, len(values), 0)
    return head + struct.pack("<%d%s" % (len(values), fmt), *values)


def row(tmp_path, tiles, zones, wealths):
    props = [
        int_prop(PROP_NETWORK_TILE_ID, 0x300, "I", tiles),
        int_prop(PROP_PATTERN, 0x100, "B", [15, 15, 15, 15]),
        int_prop(PROP_ZONES, 0x100, "B", zones),
        int_prop(PROP_WEALTH, 0x100, "B", wealths),
    ]
    body = b"EQZB1###" + struct.pack("<IIII", 0, 0, 0, len(props)) + b"".join(props)
    path = tmp_path / "mod.dat"
    path.write_bytes(body)
    header = struct.pack("IIIII", 0x6534284A, 0x89AC5643, 0x1001, 0, len(body))
    desc = T21Desc(SC4Entry(header, 0, str(path)))
    desc.refresh_from_exemplar(desc.exemplar)
    return desc


def shown(desc):
    return [(key, t21_column_text(desc, key), sorted(t21_column_tokens(desc, key))) for key in KEYS]


def scenario_row_with_one_tile_one_zone_one_wealth(tmp_path):
    return shown(row(tmp_path, [0x4B00], [7], [0]))


def scenario_row_with_repeated_and_unknown_codes(tmp_path):
    return shown(row(tmp_path, [0x4B00, 0x4B00, 0xFFFFFFFF], [9, 2, 2, 200], [3, 3, 9]))


def scenario_row_without_zones_and_wealths(tmp_path):
    return shown(row(tmp_path, [0], [], []))


def scenario_mixed_case_and_unknown_filter_values():
    values = ["b", "A", "a", "", "B", "Plopped", "None", "$$", "Shadowed", "Base", "_", "10", "9"]
    return {key: sorted(values, key=lambda token: column_token_sort_key(key, token))
            for key in ("zones", "wealth", "status", "name")}


def scenario_copy_file_names_of_an_empty_and_a_dotted_stem():
    modes = (COPY_NEW, COPY_OVERRIDE, COPY_VARIANT, COPY_REMOVE, COPY_COMPLEMENT)
    source = os.path.join("a", "b", "c.SC4Lot")
    return [(mode, copy_default_path(mode, stem, source, False, "P"), copy_default_path(mode, stem, "c.dat", False, "P"))
            for mode in modes for stem in ("", "x.y z")]


def scenario_copy_file_without_an_extension_or_a_name():
    paths = ("", " \t ", "dat", ".dat", "P/.dat", "P/x.dat.bak", "P/x.DaT", "P/x.", "P/x.sc4")
    return [(path, copy_path_problem(COPY_NEW, path, "", lambda p: False)) for path in paths]


def scenario_copy_onto_the_source_in_each_mode():
    modes = (COPY_NEW, COPY_OVERRIDE, COPY_VARIANT, COPY_REMOVE, COPY_COMPLEMENT)
    return [(mode, copy_path_problem(mode, "P/x.dat", "P/../P/x.dat", lambda p: False, lambda p: True))
            for mode in modes]


def scenario_copy_file_that_fails_several_checks():
    def loaded(path):
        return path.endswith("a.dat")

    return [copy_path_problem(COPY_NEW, path, "", lambda p: True, loaded) for path in ("P/x.txt", "P/b.dat", "P/a.dat")]
