import logging
from types import SimpleNamespace

from sc4pimx import SC4TransitLotTools as tlt
from sc4pimx import SC4TransitPresetRegistry as tpr
from sc4pimx import SC4TransitSwitchTools as tsw
from sc4pimx.SC4PathReader import SC4PathFile
from sc4pimx.SC4TransitPresets import apply_overrides


def scenario_decode_every_row_field_with_a_partial_tail():
    logging.disable(logging.CRITICAL)
    try:
        rows = tsw.decode_switch_array([0x81, 0xF0, 0, 8, 0x99, 0x01, 0xFE, 0x7F, 0x82, 0x10])
    finally:
        logging.disable(logging.NOTSET)
    return [(r.art, r.edges, r.frm, r.to, r.expert, r.as_bytes()) for r in rows]


def scenario_switch_text_with_every_separator():
    return tsw.parse_switch_bytes_text(" 0x81;f0 ,, 0\n2\t0X82;A0 7 7 ; ")


def scenario_switch_text_invalid_prefixed_token():
    return tsw.parse_switch_bytes_text("0x81,0xG0,0x00,0x00")


def scenario_switch_text_first_bad_token_wins():
    return tsw.parse_switch_bytes_text("81,1FF,zz")


def scenario_raw_preset_bytes_wrong_count():
    return tpr.parse_switch_bytes("1,2,3,4,5")


def scenario_raw_preset_bytes_two_unrecognised_rows():
    return tpr.parse_switch_bytes("0x83,0xF0,0,0,0x81,0xF0,0,0,0x81,0xF5,0,0")


def scenario_every_base_rule_of_the_shipped_registry():
    return [
        (base.id, base.label, base.placements, base.options, len(base.note))
        for base in tpr.load_registry().bases
    ]


def scenario_every_shipped_preset():
    return [
        "%s %s %08X %s %s" % (
            p.base, p.placement, p.category_id, "+".join(p.options), bytes(p.switches).hex())
        for p in tpr.load_registry().presets
    ]


def scenario_every_network_label_and_one_outside():
    return [tlt.network_label(value) for value in range(-1, 14)]


def scenario_direction_mask_labels():
    masks = [0, 0x200, 0x02000000, 2, 0x20000, 0x20200, 0x02020000, 0x02000002, 0x202, 0x02000200,
             0x20002, 0x20202, 0x02000202, 0x02020002, 0x02020200, 0x02020202, 0x02040200,
             0x02000204, 0x04020002, 0x20402, 1, 0x100000200, -1]
    return [tlt.mask_label(mask) for mask in masks]


def scenario_path_status_with_an_empty_error_and_text_id():
    return [
        tlt.transit_path_status([0, 0, 0, (0, 0), 0, 1, 0, 0, info])
        for info in (
            {"iid": None},
            {"iid": "66", "error": ""},
            {"iid": 5, "error": "parse error", "path_file": None},
            {"iid": 5, "error": "ignored",
             "path_file": SC4PathFile(version="1.0", normal_count=0, stop_count=0, terrain_key=0)},
        )
    ]


def scenario_overrides_keep_line_order_and_unknown_lines():
    def prop(prop_id, name, kind, count):
        return SimpleNamespace(ID=prop_id, Name=name, Type=kind, Count=count)

    catalogue = SimpleNamespace(properties={
        0xE90E25A1: prop(0xE90E25A1, "Transit Switch Point", "Uint8", -4),
        0xE90E25A2: prop(0xE90E25A2, "Transit Switch Entry Cost", "Float32", 1),
        0xE90E25A3: prop(0xE90E25A3, "Transit Switch Traffic Capacity", "Float32", 1),
    })
    lines = [
        "free text",
        '0xE90E25A1:{"Old name"}=Uint8:12:(0x81,0xF0,0x01,0x01,0x82,0xF0,0x06,0x06,0x81,0xF0,0x00,0x06)',
        '0xe90e25a3:{"Capacity"}=Float32:0:(7)',
    ]
    return apply_overrides(catalogue, lines, 0x50, True, 0.25, 10)
