"""Label and zone tests taken over from the T21 data model and dialog tests."""

import struct

from sc4pimx import SC4T21Data as T
from sc4pimx.SC4DatTools import SC4Entry
from sc4pimx.SC4T21Labels import problem_text, status_label, zone_code
from sc4pimx.translation import LEXT21ZoneCodes, LEXT21ZoneLabels


def test_problem_and_status_codes_have_texts():
    codes = [T.PROBLEM_TILE_ZERO, T.PROBLEM_SIZE_ZERO, T.PROBLEM_SIZE_LARGE, T.PROBLEM_SHADOWED,
             T.PROBLEM_NO_ZONES, T.PROBLEM_NO_WEALTHS, T.PROBLEM_NO_ROTATIONS, T.PROBLEM_EMPTY_PATTERN,
             T.PROBLEM_EMPTY_SLOPE]
    assert problem_text(T.PROBLEM_SIZE_ZERO) == "pattern size 0 causes the game to crash"
    assert all(problem_text(c) for c in codes)
    header = struct.pack("IIIII", T.EXEMPLAR_TYPE_ID, T.T21_GROUP_ID, 1, 0, 0)
    desc = T.T21Desc(SC4Entry(header, 0, "SimCity_1.dat"), is_shadowed=True)
    assert status_label(desc) == "Base (Overridden)"


def test_zone_rows_cover_every_zone_value_once():
    # 0x00 unzoned to 0x0F plopped, as in the SC4 Evermore T21 tutorial.
    flat = [z for group in T.ZONE_GROUPS for z in group]
    assert sorted(flat) == list(range(16))
    assert len(T.ZONE_GROUPS) == 6
    assert len(LEXT21ZoneLabels) == len(LEXT21ZoneCodes) == len(T.ZONES) == 16
    assert [z.code for z in T.ZONES] == list(range(16))
    # Zone 0x07 is agriculture and 0x0F is plopped buildings, as in cISC4ZoneManager::ZoneType.
    assert LEXT21ZoneCodes[7] == "Ag" and LEXT21ZoneCodes[15] == "Plopped"
    assert zone_code(7) == "Ag" and zone_code(15) == "Plopped"
    assert T.ZONE_GROUPS[3][0] == 7
