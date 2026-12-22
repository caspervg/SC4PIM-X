"""Texts of the T21 rules, problems, statuses, layouts and reasons."""

import struct

import pytest

from sc4pimx import SC4T21Data as T
from sc4pimx import SC4T21Editor
from sc4pimx import SC4T21Labels as L
from sc4pimx.SC4DatTools import SC4Entry


def test_zone_wealth_and_flip_labels():
    assert [L.zone_code(z) for z in (0, 1, 7, 15, 16, -1)] == ["None", "R-L", "Ag", "Plopped", "16", "-1"]
    assert [L.zone_label(z) for z in (1, 6, 7, 16)] == ["Low", "High", "Agriculture", "16"]
    assert [L.wealth_label(w) for w in (0, 1, 3, 4)] == ["None", "$", "$$$", "4"]
    assert [L.flip_label(v) for v in (0, 1, 2, 3)] == ["Flipped and unflipped", "Flipped only", "Unflipped only", "3"]
    assert [L.flip_label(v, short=True) for v in (0, 1, 2, 9)] == ["Any", "Flipped", "Unflipped", "9"]
    assert [L.rotations_text(m) for m in (0, 5, 15)] == ["-", "02", "0123"]


def test_rule_texts_and_summary():
    cfg = T.T21Config(rotations=5, flips=1, zones=(7, 1, 1), wealths=(2, 0), pattern_size=3)
    assert [L.rule_text(cfg, k) for k in ("rot", "flip", "zones", "wealth", "size")] == [
        "02", "Flipped", "R-L Ag", "None,$$", "3x3"]
    assert L.rules_summary(cfg) == "02 Flipped R-L Ag None,$$ 3x3"
    every = T.new_t21_config((1,), "x")
    assert (L.rule_text(every, "zones"), L.rule_text(every, "wealth")) == ("All", "All")
    empty = T.T21Config(rotations=0)
    assert (L.rule_text(empty, "rot"), L.rule_text(empty, "zones"), L.rule_text(empty, "wealth")) == ("-", "", "")
    with pytest.raises(KeyError):
        L.rule_text(cfg, "slope")


def test_problem_texts():
    assert [L.problem_text(c) for c in (
        T.PROBLEM_TILE_ZERO, T.PROBLEM_SIZE_ZERO, T.PROBLEM_SIZE_LARGE, T.PROBLEM_SHADOWED, T.PROBLEM_NO_ZONES,
        T.PROBLEM_NO_WEALTHS, T.PROBLEM_NO_ROTATIONS, T.PROBLEM_EMPTY_PATTERN, T.PROBLEM_EMPTY_SLOPE)] == [
        "tile ID 0 removes the T21 from the game", "pattern size 0 causes the game to crash",
        "pattern size larger than 4 does not work", "a file that loads later has the same TGI", "zone list is empty",
        "wealth list is empty", "no rotation is permitted", "pattern is empty", "slope range is empty"]
    with pytest.raises(KeyError):
        L.problem_text("unknown")


def test_status_badges_in_the_labels_and_the_editor():
    def desc(file_name, shadowed):
        header = struct.pack("IIIII", T.EXEMPLAR_TYPE_ID, T.T21_GROUP_ID, 1, 0, 0)
        return T.T21Desc(SC4Entry(header, 0, file_name), is_shadowed=shadowed)

    descs = [desc("SimCity_1.dat", False), desc("SimCity_1.dat", True), desc("mod.dat", False), desc("mod.dat", True)]
    badges = ["Base", "Base (Overridden)", "Plugin", "Shadowed"]
    assert [L.status_label(d) for d in descs] == badges
    assert [SC4T21Editor.status_label(d) for d in descs] == badges


def test_layout_labels():
    assert [L.layout_label(k) for k in ("single", "run", "avenue", "block", "piece")] == [
        "Single tile", "Straight run", "Avenue (both halves)", "Block 4x4", "Puzzle piece"]
    with pytest.raises(KeyError):
        L.layout_label("ring")


def test_reason_texts():
    reasons = [("pattern", (1, 0)), ("zone", 15), ("wealth", 2), ("rotation", 1), ("flip", False), ("flip", True),
               ("slope", 0.0), ("slope", 12.5)]
    assert [L.why_not_text(r) for r in reasons] == [
        "pattern off at (1, 0)", "zone Plopped not listed", "wealth $$ not listed", "rotation 1 masked", "unflipped",
        "flipped", "slope 0 out of range", "slope 12.5 out of range"]
    with pytest.raises(KeyError):
        L.why_not_text(("size", 1))
