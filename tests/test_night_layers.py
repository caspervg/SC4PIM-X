import sc4pimx.S3DTexturesHolder as holder

DAY = ((2, 2), b"day")
NIGHT = ((2, 2), b"night")
SMALL_NIGHT = ((1, 1), b"small")


def prepare(monkeypatch, day, night, night_mode):
    decoded = {"day-entry": day, "night-entry": night}
    monkeypatch.setattr(holder, "snapshot_entry_content", lambda entry: entry)
    monkeypatch.setattr(holder, "_decode_layers", lambda content: decoded.get(content))
    return holder._prepare_layers("day-entry", "night-entry", night_mode)


def test_night_layer_stays_separate_from_the_day_layer(monkeypatch):
    # The shader draws the nightlights over the lit day colour, so the day
    # pixels must reach it unblended.
    assert prepare(monkeypatch, [DAY], [NIGHT], True) == [((2, 2), b"day", b"night")]


def test_day_mode_and_mismatched_sizes_have_no_night_layer(monkeypatch):
    assert prepare(monkeypatch, [DAY], [NIGHT], False) == [((2, 2), b"day", None)]
    assert prepare(monkeypatch, [DAY], [SMALL_NIGHT], True) == [((2, 2), b"day", None)]


def test_night_only_texture_is_the_base_layer(monkeypatch):
    assert prepare(monkeypatch, None, [NIGHT], True) == [((2, 2), b"night", None)]
