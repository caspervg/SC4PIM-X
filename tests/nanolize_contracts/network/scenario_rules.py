from sc4pimx import SC4NetworkRules as R


def rule_values(rule):
    return {
        "id": rule.id,
        "cells": sorted(rule.cells.items()),
        "symbols": sorted(rule.symbols.items()),
        "checks": sorted(
            (name, [(n.net, n.edges, n.mask) for n in ct.nets], ct.check, ct.optional)
            for name, ct in rule.check_types.items()
        ),
        "base": rule.auto_tile_base,
        "query": rule.place_query_id,
        "model": rule.piece_model,
        "effect": rule.preview_effect,
    }


def parsed_rules(text):
    rul0 = R.parse_rul0(text)
    return [rule_values(rul0.rules[k]) for k in sorted(rul0.rules)], rul0.rings, rul0.add_types


def scenario_rul0_number_formats():
    return parsed_rules(
        "[HighwayIntersectionInfo_1F]\nAutoTileBase = 0X5C00zz\nPlaceQueryID = 12abc\n"
        "[HighwayIntersectionInfo_0x20]\nAutoTileBase = 0x\nPlaceQueryID = -3\nPreviewEffect = a = b\n"
        "[HighwayIntersectionInfo_zz]\nAutoTileBase = junk\nPiece = 1,2,3\n"
    )


def scenario_rul0_malformed_lines_and_headers():
    return parsed_rules(
        "AutoTileBase = 1\n  ; comment\n  [highwayintersectioninfo_2] trailing\n  AutoTileBase = 2\n"
        "PlaceQueryID =\n= 5\nno equals sign\n[]\nPlaceQueryID = 6\n[unclosed\nPlaceQueryID = 7\n"
    )


def scenario_rul0_check_type_spellings():
    return parsed_rules(
        "[HighwayIntersectionInfo_0x1]\nCellLayout=ABC<\nCellLayout=DE+^\n"
        "CheckType = A - ROAD : 0x01020304 , 0x000000FF CHECK\n"
        "CheckType = B - unknownnet:0x2 optional check\n"
        "CheckType = C road:0x2\n"
        "CheckType = D - road 0x2 rail:123456789\n"
        "CheckType = E - road:\n"
        "CheckType = E - street:0x00000002, \n"
    )


def scenario_rul0_copy_of_a_later_section_name():
    return parsed_rules(
        "[HighwayIntersectionInfo_0x2]\nAutoTileBase = 0x100\n"
        "[HighwayIntersectionInfo_0x10]\nCopyFrom = 0x2\n"
        "[HighwayIntersectionInfo_0x3]\nCopyFrom = 0x10\nRotate = 6\n"
    )


def scenario_set_layout_without_cursor_marks_or_check_types():
    rule = R.Rule(1)
    rule.set_layout(["..A", ".++", "+ "])
    return rule_values(rule)


def scenario_rotate_zero_and_five_quarter_turns():
    rule = R.Rule(1, cells={(1, 2): (0x10, 0x81)}, symbols={(1, 2): "A"},
                  check_types={"A": R.CheckType([R.CheckNet(0, 0x04030201, 0x000000FF)])})
    rule.rotate(0)
    before = rule_values(rule)
    rule.rotate(5)
    return before, rule_values(rule)


def scenario_clone_of_an_empty_rule():
    return rule_values(R.Rule(3).clone(0))


def scenario_rul1_rotation_and_flip_values():
    return R.parse_rul1(
        "[GroundHighwayRoadIntersectionSolutions]\n"
        "a = 0x1, 2, 0xABCDEF01, -1, -1\nb = q,w,e,r,t\nc = 1,2,3,6,0x0,9\nd = ,,,,\n"
        "[IntersectionSolutions]\ne = 1,2,3,4,5\n"
    )


def scenario_solve_crossing_prefers_the_given_order():
    rul1 = {"roadrail": [(1, 2, 10, 0, False), (1, 2, 11, 1, True)], "railroad": [(2, 1, 20, 2, False)]}
    a, b = R.CheckNet(0, 1), R.CheckNet(1, 2)
    return R.solve_crossing(rul1, a, b), R.solve_crossing(rul1, b, a)


def scenario_place_rule_with_a_stub_that_has_three_networks():
    nets = [R.CheckNet(0, 0x02000200), R.CheckNet(1, 0x00020002), R.CheckNet(3, 0x02000200)]
    rule = R.Rule(1, symbols={(0, 0): "A", (1, 0): "B"},
                  check_types={"A": R.CheckType(nets, check=True), "B": R.CheckType([], check=True)})
    return [(c.x, c.z, c.tile_id, c.rotation, c.flipped, c.nets, c.from_piece) for c in R.place_rule(rule, -1, 4)]


def scenario_place_rule_flex_piece_with_two_static_cells():
    road = R.CheckType([R.CheckNet(0, 0x02000200)])
    rule = R.Rule(1, cells={(0, 0): (0, 0), (1, 0): (0x100, 0)}, symbols={(0, 0): "A", (1, 0): "A"},
                  check_types={"A": road}, auto_tile_base=R.FLEX_AUTO_TILE_BASE)
    return [(c.x, c.z, c.tile_id, c.from_piece) for c in R.place_rule(rule, 0, 0)]


def scenario_place_rule_flex_piece_static_cell_beside_a_stub():
    rule = R.Rule(1, cells={(0, 0): (0, 0)}, symbols={(1, 0): "b", (2, 0): "b"},
                  check_types={"b": R.CheckType([R.CheckNet(0, 0x00020002)], check=True)},
                  auto_tile_base=R.FLEX_AUTO_TILE_BASE)
    return sorted((c.x, c.z, c.tile_id, c.rotation, c.from_piece) for c in R.place_rule(rule, 0, 0))


def scenario_next_in_ring_with_a_repeated_piece():
    rul0 = R.parse_rul0("[Ordering]\nRotationRing = 1, 2, 1, 3\nRotationRing = \nRotationRing = zz\n")
    return rul0.rings, [R.next_in_ring(rul0, n) for n in (1, 2, 3)]


class TextEntry:
    fileName = "text.dat"

    def __init__(self, content):
        self.content = content

    def read_file(self, *args):
        return True


class Plugins:
    def __init__(self, content):
        self.entry = TextEntry(content)

    def getEntry(self, t, g, i):
        return self.entry


def scenario_rul_text_of_bytes_with_high_characters():
    return R.load_rul_text(Plugins(b"a\xe9\x80\r\nb"), R.RUL0_IID)


def scenario_piece_name_of_an_odd_length_ltext():
    return R.piece_name(Plugins(b"\x00\x00\x00\x10abc"), R.Rule(1, place_query_id=5))


def scenario_piece_name_of_an_empty_ltext():
    return R.piece_name(Plugins(b""), R.Rule(1, place_query_id=0))
