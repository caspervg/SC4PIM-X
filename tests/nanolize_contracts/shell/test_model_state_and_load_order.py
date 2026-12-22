from sc4pimx.SC4PIMApp import load_order_key, model_state_choices

RKT0 = 0x27812820
RKT1 = 0x27812821
RKT2 = 0x27812822
RKT3 = 0x27812823


def record(state, kind, size):
    return [state, 0, 0, 0, kind, *range(1, size + 1)]


def test_model_state_choices_cover_every_state_up_to_the_highest():
    assert model_state_choices([]) == []
    assert model_state_choices(record(0, RKT1, 3)) == [("Model #0", 0)]
    # Only state 2 has a record. The states below it are choices too.
    assert model_state_choices(record(2, RKT2, 30)) == [
        ("Model #0", 0), ("Model #1", 1), ("Model #2", 2)]
    # The order of the records does not matter.
    rkt4 = record(1, RKT3, 5) + record(0, RKT0, 3)
    assert model_state_choices(rkt4) == [("Model #0", 0), ("Model #1", 1)]


def test_model_state_choices_stop_at_a_record_that_cannot_be_read():
    good = record(0, RKT0, 3)
    short = record(3, RKT3, 5)[:-1]
    unknown = record(4, 0x12345678, 3)
    assert model_state_choices(good + short) == [("Model #0", 0)]
    assert model_state_choices(good + unknown + record(2, RKT0, 3)) == [("Model #0", 0)]
    assert model_state_choices(short) == []


def test_load_order_key_is_none_for_a_path_that_no_job_loads(tmp_path):
    plugins = tmp_path / "Plugins"
    path = str(plugins / "sub" / "a.dat")
    assert load_order_key(path, []) is None
    assert load_order_key(str(tmp_path / "other" / "a.dat"), [("folder", str(plugins), True)]) is None
    # A folder whose name only starts like the scanned one is another folder.
    assert load_order_key(str(tmp_path / "Plugins2" / "a.dat"), [("folder", str(plugins), True)]) is None
    # Without recursion a folder job loads only its own files.
    assert load_order_key(path, [("folder", str(plugins), False)]) is None
    assert load_order_key(path, [("folder", str(plugins), True)]) is not None
    assert load_order_key(str(plugins / "a.dat"), [("folder", str(plugins), False)]) is not None
    assert load_order_key(str(plugins / "a.dat"), [("file", str(plugins / "b.dat"), False)]) is None


def test_load_order_key_sorts_files_before_subfolders_and_names_without_case(tmp_path):
    jobs = [("folder", str(tmp_path), True)]

    def key(*parts):
        return load_order_key(str(tmp_path.joinpath(*parts)), jobs)

    loaded = [
        key("B.dat"),
        key("a.dat"),
        key("c.dat"),
        key("a_folder", "z.dat"),
        key("a_folder", "deeper", "a.dat"),
        key("B_folder", "a.dat"),
    ]
    expected = [loaded[1], loaded[0], loaded[2], loaded[3], loaded[4], loaded[5]]
    assert sorted(loaded) == expected
    assert all(earlier < later for earlier, later in zip(expected, expected[1:], strict=False))


def test_load_order_key_puts_a_later_job_after_an_earlier_one(tmp_path):
    first, second = tmp_path / "first", tmp_path / "second"
    single = str(tmp_path / "single.dat")
    jobs = [("folder", str(first), True), ("file", single, False), ("folder", str(second), True)]

    early = load_order_key(str(first / "z" / "z.dat"), jobs)
    middle = load_order_key(single, jobs)
    late = load_order_key(str(second / "a.dat"), jobs)

    assert early < middle < late


def test_load_order_key_takes_the_last_job_that_loads_a_file_again(tmp_path):
    path = str(tmp_path / "plugins" / "a.dat")
    other = str(tmp_path / "other.dat")
    once = [("folder", str(tmp_path / "plugins"), True), ("file", other, False)]
    again = [*once, ("file", path, False)]

    assert load_order_key(path, once) < load_order_key(other, once)
    assert load_order_key(path, again) > load_order_key(other, again)
