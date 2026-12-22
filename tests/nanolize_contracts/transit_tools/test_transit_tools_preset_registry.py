import pytest

from sc4pimx import SC4TransitPresetRegistry as tpr


def test_placement_ids_and_labels():
    assert tpr.PLACEMENT_IDS == ("proximity", "on_top_we", "on_top_ns")
    assert [tpr.label_for_placement(p) for p in tpr.PLACEMENT_IDS] == [
        "Proximity (network beside lot)",
        "On-top, W\u2013E through traffic",
        "On-top, N\u2013S through traffic",
    ]
    assert tpr.label_for_placement("sideways") == "sideways"


def test_option_ids_keep_declaration_order():
    assert tpr.option_ids() == (
        "garage",
        "bus_stop",
        "subway_station",
        "freight_train_pass_through",
        "passenger_train_pass_through",
        "railway_pass_through",
        "roadway_pass_through",
        "eltrain_pass_through",
        "monorail_pass_through",
        "hwr_pass_through",
    )


def test_labels_of_known_and_unknown_ids():
    assert tpr.label_for_base("bus_stop") == "Bus Stop"
    assert tpr.label_for_base("toll_booth") == "Toll Booth"
    assert tpr.label_for_base("no_such_base") == "no_such_base"
    assert tpr.label_for_option("garage") == "Parking (Garage)"
    assert tpr.label_for_option("no_such_option") == "no_such_option"


def test_base_rules():
    assert tpr.allowed_placements_for_base("bus_stop") == ("proximity", "on_top_we", "on_top_ns")
    assert tpr.allowed_placements_for_base("multipurpose_proximity_hub") == ("proximity",)
    assert tpr.allowed_placements_for_base("toll_booth") == ("on_top_ns", "on_top_we")
    assert tpr.allowed_options_for_base("subway_station") == ("bus_stop", "garage")
    assert tpr.allowed_options_for_base("toll_booth") == ()
    assert tpr.allowed_placements_for_base("no_such_base") == ()
    assert tpr.allowed_options_for_base("no_such_base") == ()


def test_base_notes():
    assert tpr.note_for_base("garage").startswith("These presets are for car parks only")
    assert tpr.note_for_base("toll_booth") == ""
    assert tpr.note_for_base("no_such_base") == ""


def test_find_preset_returns_compiled_switches():
    preset = tpr.find_preset("bus_stop", "proximity", [])

    assert (preset.id, preset.base, preset.placement, preset.options) == (
        "bus_stop.proximity", "bus_stop", "proximity", ())
    assert preset.category_id == 0x6C8FBCEF
    assert preset.switches == (
        0x81, 0xF0, 0, 0, 0x82, 0xF0, 0, 0, 0x81, 0xF0, 2, 0, 0x82, 0xF0, 0, 2)

    with_garage = tpr.find_preset("bus_stop", "proximity", iter([" garage ", "  "]))
    assert with_garage.id == "bus_stop.proximity.garage"
    assert with_garage.options == ("garage",)
    assert with_garage.switches == preset.switches + (0x81, 0xF0, 1, 0)


def test_find_preset_ignores_option_order():
    first = tpr.find_preset("elevated_rail_station", "on_top_we", ["subway_station", "bus_stop", "garage"])
    second = tpr.find_preset("elevated_rail_station", "on_top_we", ("garage", "subway_station", "bus_stop"))

    assert first.options == ("bus_stop", "garage", "subway_station")
    assert first == second


@pytest.mark.parametrize(
    "base, placement, options",
    [
        ("no_such_base", "proximity", []),
        ("elevated_rail_station", "proximity", []),
        ("bus_stop", "proximity", ["subway_station"]),
        ("bus_stop", "proximity", ["garage", "garage"]),
    ],
)
def test_find_preset_without_an_authored_combination(base, placement, options):
    assert tpr.find_preset(base, placement, options) is None


def test_load_registry_holds_every_shipped_preset():
    loaded = tpr.load_registry()

    assert len(loaded.bases) == 23
    assert len(loaded.presets) == 224
    assert [base.id for base in loaded.bases][:3] == ["bus_stop", "subway_station", "elevated_rail_station"]
    for preset in loaded.presets:
        assert len(preset.switches) > 0 and len(preset.switches) % 4 == 0
        assert tpr.find_preset(preset.base, preset.placement, preset.options) == preset


@pytest.mark.parametrize(
    "groups, base",
    [
        ([0x1301], "bus_stop"),
        ([0xB5C00DF2], "bus_stop"),
        ([0x100001301], "bus_stop"),
        ([0x1302], "subway_station"),
        ([0x130A], "garage"),
        ([0x130B], "toll_booth"),
        ([0x1305, 0x1306], "passenger_freight_station"),
        ([0x1303, 0xB5C00DF9], "el_rail_glr_dual_network_station"),
        ([0x1301, 0x1302, 0x1303, 0x1305, 0x1307, 0xB5C00DFA], "multipurpose_proximity_station"),
        ([0x9999], None),
        ([], None),
        (None, None),
    ],
)
def test_infer_base_from_occupant_groups(groups, base):
    assert tpr.infer_base_from_occupant_groups(groups) == base


def test_infer_base_is_limited_to_allowed_bases():
    groups = [0x1305, 0x1303]

    assert tpr.infer_base_from_occupant_groups(groups) == "rail_elevated_rail_station"
    assert tpr.infer_base_from_occupant_groups(
        groups, ["passenger_train_station", "elevated_rail_station"]) == "elevated_rail_station"
    assert tpr.infer_base_from_occupant_groups(groups, ["bus_stop"]) is None
    assert tpr.infer_base_from_occupant_groups(groups, []) is None


def test_parse_switch_bytes():
    assert tpr.parse_switch_bytes("") == ()
    assert tpr.parse_switch_bytes("0x81,0xF0,0x00,0x00") == (0x81, 0xF0, 0, 0)
    assert tpr.parse_switch_bytes(" 130, 160 ,0x108,8, ") == (0x82, 0xA0, 8, 8)


@pytest.mark.parametrize(
    "text, message",
    [
        ("0x81,0xF0,0x00", "not a multiple of 4"),
        ("0x99,0xF0,0x00,0x00", "unrecognised bytes: 99 F0 00 00"),
        ("0x81 0xF0 0x00 0x00", None),
        ("81,F0,00,00", None),
    ],
)
def test_parse_switch_bytes_rejects(text, message):
    with pytest.raises(ValueError, match=message):
        tpr.parse_switch_bytes(text)


def test_parse_prop_ids_converts_and_removes_duplicates_in_order():
    values = ["0xE90E25A3", " 3910018466 ", 0xAA1DD396, 0xE90E25A2, "0xe90e25a3", 0x1AA1DD396]

    assert tpr.parse_prop_ids(values) == (0xE90E25A3, 0xE90E25A2, 0xAA1DD396)
    assert tpr.parse_prop_ids([]) == ()
    assert tpr.parse_prop_ids(None) == ()


def test_parse_prop_ids_rejects_names():
    with pytest.raises(ValueError):
        tpr.parse_prop_ids(["entry_cost"])
