import logging
import os

from sc4pimx import SC4TransitPresetRegistry as tpr
from sc4pimx.SC4TransitPresets import has_transit_presets

OPTION = '[[option]]\nid = "garage"\nlabel = "Car park"\n'
OTHER_OPTION = '[[option]]\nid = "bus_stop"\n'
BASE = '[[base]]\nid = "b"\nlabel = ""\nplacements = ["proximity"]\noptions = ["garage"]\nnote = " a note "\n'
ROWSET = '[[rowset]]\nid = "walk"\nrows = [["outside_in", "all", "walk", "walk"]]\n'
HEAD = OPTION + OTHER_OPTION + BASE + ROWSET


def preset(extra='rowsets = ["walk"]\n', name="p", base="b", placement="proximity", options="[]"):
    return ('[[preset]]\nid = "%s"\nbase = "%s"\nplacement = "%s"\noptions = %s\n'
            'category_id = "0x6c8fbcef"\n%s' % (name, base, placement, options, extra))


BROKEN = {
    "option_without_id": '[[option]]\nid = ""\n',
    "duplicate_option": OPTION + OPTION,
    "duplicate_base": OPTION + BASE + BASE,
    "unknown_base_placement": '[[base]]\nid = "b"\nplacements = ["beside"]\n',
    "unknown_base_option": '[[base]]\nid = "b"\noptions = ["pool"]\n',
    "inference_unknown_base": HEAD + '[[inference]]\nbase = "zz"\nrequires = [[1]]\n',
    "inference_without_requires": HEAD + '[[inference]]\nbase = "b"\nrequires = []\n',
    "inference_empty_list": HEAD + '[[inference]]\nbase = "b"\nrequires = [[1], []]\n',
    "duplicate_rowset": HEAD + ROWSET,
    "rowset_without_rows": '[[rowset]]\nid = "r"\nrows = []\n',
    "short_row": '[[rowset]]\nid = "r"\nrows = [["outside_in", "all", "walk"]]\n',
    "unknown_travel_name": '[[rowset]]\nid = "r"\nrows = [["outside_in", "all", "boat", "walk"]]\n',
    "unrecognised_row_bytes": '[[rowset]]\nid = "r"\nrows = [["outside_in", "all", 9, "walk"]]\n',
    "preset_unknown_rowset": HEAD + preset('rowsets = ["nope"]\n'),
    "preset_without_switches": HEAD + preset(""),
    "preset_unknown_base": HEAD + preset(base="zz"),
    "preset_unknown_placement": HEAD + preset(placement="beside"),
    "preset_unknown_option": HEAD + preset(options='["pool"]'),
    "preset_option_not_allowed": HEAD + preset(options='["bus_stop"]'),
    "preset_placement_not_allowed": HEAD + preset(placement="on_top_we"),
    "preset_duplicate_key": HEAD + preset() + preset(name="q"),
}

GOOD = (
    HEAD
    + '[[inference]]\nbase = "b"\nrequires = [["0x10"]]\n'
    + preset('rowsets = ["walk"]\nrows = [["inside_out", "we", "car", "subway"], [130, "north", 8, "0x02"]]\n'
             'blank_props = ["0xE90E25A2"]\nnote = " hi "\n', options='["garage"]')
    + preset('switches = "0x81,0x50,0x03,0x03"\n', name="raw")
)


def scenario_override_file_broken_then_valid_then_changed(tmp_path):
    """One sequence: a failed load is tried again, a successful one is kept."""
    saved = os.environ.get("APPDATA")
    os.environ["APPDATA"] = str(tmp_path)
    logging.disable(logging.CRITICAL)
    shown = []
    try:
        folder = tmp_path / "sc4pimx"
        folder.mkdir()
        target = folder / "transit_switch_presets.toml"
        for name, text in BROKEN.items():
            target.write_text(text, encoding="utf-8")
            try:
                tpr.load_registry()
            except ValueError as error:
                shown.append((name, str(error)))
            else:
                shown.append((name, "loaded"))
        shown.append(("presets available while broken", has_transit_presets(None)))
        target.write_text(GOOD, encoding="utf-8")
        shown.append(("presets available when valid", has_transit_presets(None)))
        target.write_text("", encoding="utf-8")
        shown.append(("option ids", tpr.option_ids()))
        shown.append(("base label", tpr.label_for_base("b")))
        shown.append(("base note", tpr.note_for_base("b")))
        shown.append(("option labels", [tpr.label_for_option("garage"), tpr.label_for_option("bus_stop")]))
        shown.append(("inferred", [tpr.infer_base_from_occupant_groups([16]),
                                   tpr.infer_base_from_occupant_groups([17])]))
        for options in (["garage"], []):
            found = tpr.find_preset("b", "proximity", options)
            shown.append(("preset found", options, found is not None))
    finally:
        logging.disable(logging.NOTSET)
        if saved is None:
            del os.environ["APPDATA"]
        else:
            os.environ["APPDATA"] = saved
    return shown
