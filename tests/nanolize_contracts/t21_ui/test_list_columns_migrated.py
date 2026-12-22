"""The T21 list column texts, the scope filter and the copy file check, on T21s read from exemplar files."""

import struct

from sc4pimx.SC4DatTools import SC4Entry
from sc4pimx.SC4T21Data import (
    COPY_NEW,
    PROP_NETWORK_TILE_ID,
    PROP_PATTERN,
    PROP_WEALTH,
    PROP_ZONES,
    STATUS_BASE,
    STATUS_OVERRIDE,
    STATUS_PLUGIN,
    T21Desc,
)
from sc4pimx.T21ListColumns import T21_RULE_COLUMNS, T21_SCOPES, t21_column_text, t21_column_tokens
from sc4pimx.T21ManagerDlg import copy_path_problem
from sc4pimx.translation import LEXT21ColumnAll, LEXT21WealthNames, LEXT21ZoneCodes


def int_prop(prop_id, type_code, fmt, values):
    head = struct.pack("<IHHBHH", prop_id, type_code, 0x80, 0, len(values), 0)
    return head + struct.pack("<%d%s" % (len(values), fmt), *values)


def make_desc(tmp_path, file_name="mod.dat", zones=tuple(range(16)), wealths=(0, 1, 2, 3), **ctor):
    """A T21 for tile 0x05004B00 that is on every pattern cell, read from a file that holds its exemplar."""
    props = [
        int_prop(PROP_NETWORK_TILE_ID, 0x300, "I", [0x05004B00]),
        int_prop(PROP_PATTERN, 0x100, "B", [15, 15, 15, 15]),
        int_prop(PROP_ZONES, 0x100, "B", zones),
        int_prop(PROP_WEALTH, 0x100, "B", wealths),
    ]
    body = b"EQZB1###" + struct.pack("<IIII", 0, 0, 0, len(props)) + b"".join(props)
    path = tmp_path / file_name
    path.write_bytes(body)
    header = struct.pack("IIIII", 0x6534284A, 0x89AC5643, 0x1001, 0, len(body))
    desc = T21Desc(SC4Entry(header, 0, str(path)), **ctor)
    desc.refresh_from_exemplar(desc.exemplar)
    return desc


def test_rule_columns_split_the_t21_rules(tmp_path):
    desc = make_desc(tmp_path, "some.dat", zones=(7, 1), wealths=(2, 0))
    texts = {k: t21_column_text(desc, k) for k in T21_RULE_COLUMNS}
    codes, wealths = LEXT21ZoneCodes, LEXT21WealthNames
    assert texts == {"zones": codes[1] + " " + codes[7], "wealth": wealths[0] + "," + wealths[2]}
    every = make_desc(tmp_path, "every.dat")
    assert t21_column_text(every, "zones") == LEXT21ColumnAll
    assert t21_column_tokens(every, "zones") == set(codes)


class TwoProviders:
    """What T21Desc asks of its virtual_dat: the files that provide a TGI. Here a later file replaces one."""

    maxis_folder = None

    def providerFiles(self, tgi):
        return ["earlier.dat", "later.dat"]


def test_each_t21_scope_shows_its_t21s(tmp_path):
    base = make_desc(tmp_path, "SimCity_1.dat", maxis_folder=str(tmp_path))
    plugin = make_desc(tmp_path, "plugin.dat")
    override = make_desc(tmp_path, "override.dat", zones=(), virtual_dat=TwoProviders())
    assert [d.status for d in (base, plugin, override)] == [STATUS_BASE, STATUS_PLUGIN, STATUS_OVERRIDE]
    scopes = dict(T21_SCOPES)
    shown = {label: [d for d in (base, plugin, override) if test is None or test(d)] for label, test in T21_SCOPES}
    assert shown == {
        label: rows for label, rows in (
            (T21_SCOPES[0][0], [base, plugin, override]),
            ("Base Game Only", [base]),
            ("Plugins Only", [plugin, override]),
            ("Overrides Only", [override]),
            ("Errors Only", [override]),
        )
    }

    class NotAT21:
        is_base_game = False

    assert not scopes["Plugins Only"](NotAT21())


def test_a_copy_goes_only_in_a_file_that_the_game_loads():
    def never(path):
        return False

    message = "The game loads only .dat, .SC4Lot, .SC4Desc and .SC4Model files."
    assert copy_path_problem(COPY_NEW, "P/Lamps", "", never) == message
    assert copy_path_problem(COPY_NEW, "P/Lamps.txt", "", never) == message
    assert copy_path_problem(COPY_NEW, "P/Lamps.DAT", "", never) is None
    assert copy_path_problem(COPY_NEW, "P/Lamps.SC4Lot", "", never) is None
