"""New T21s, copies of T21s and the .dat files that hold them."""

import functools
import io
import struct
import xml.dom.minidom

import pytest

from sc4pimx import SC4T21Data as T
from sc4pimx import T21ManagerDlg
from sc4pimx.paths import data_file_path
from sc4pimx.SC4DataFunctions import readPropertyDef
from sc4pimx.SC4DatTools import CreateAProp, DatFile, NoFreeIIDError, SC4Entry, SC4Exemplar

KIND, GROUP = 0x6534284A, 0x89AC5643
# Properties of a Maxis T21 without its lot object.
MAXIS_IDS = (0x10, 0x20, 0x21, 0x49D55951, 0x88EDC789, 0x88EDC793, 0x88EDC795, 0xAA120972, 0xAA120973,
             0xC9A5A1BE, 0xCA81B8D4, 0xCC3E4755, 0xEC3BD470)


@functools.cache
def property_definitions():
    """The property definitions of the bundled new_properties.xml."""
    document = xml.dom.minidom.parse(str(data_file_path("new_properties.xml")))
    sections = [n for n in document.documentElement.childNodes if n.nodeName == "PROPERTIES"]
    definitions = [readPropertyDef(n) for section in sections for n in section.childNodes if n.nodeName == "PROPERTY"]
    return {definition.ID: definition for definition in definitions}


class GameData:
    """The loaded game data, as the public virtual_dat arguments take it."""

    def __init__(self):
        self.properties = property_definitions()
        self.entries = {}

    def getEntry(self, t, g, i):
        return self.entries.get((t, g, i))


def unsaved(data, path, iid=0x500, name="Lamps", pattern=(1, 2, 4, 8), size=None):
    """A new entry of a T21 for the file *path*, not written yet."""
    body = b"EQZB1###" + struct.pack("IIII", 0, 0, 0, 0)
    entry = SC4Entry(struct.pack("IIIII", KIND, GROUP, iid, 0, len(body)), 0, path)
    entry.read_file(io.BytesIO(body), True, True)
    exemplar = SC4Exemplar(entry, data)
    values = {0x10: [33], 0x21: [iid], T.PROP_NETWORK_TILE_ID: [0x4B00], T.PROP_PATTERN: list(pattern),
              T.PROP_ZONES: [1]}
    if name:
        values[0x20] = [name]
    if size is not None:
        values[T.PROP_PATTERN_SIZE] = [size]
    for prop_id, found in values.items():
        exemplar.AddTextProp(CreateAProp(data.properties[prop_id], found))
    exemplar.Maj()
    return entry


def source(data, path, **options):
    """The entry of a T21 as it is loaded from the new file *path*."""
    T.write_t21_entries_to_dat(path, [unsaved(data, path, **options)])
    [entry] = DatFile(path, None, True).entries
    return entry


def read_dat(path, data):
    """{(group, instance): exemplar} of the file, read from disk."""
    out = {}
    for entry in DatFile(path, None, True).entries:
        entry.read_file(None, True, True)
        out[entry.tgi[1], entry.tgi[2]] = SC4Exemplar(entry, data)
    return out


def names(path, data):
    return {key: ex.GetProp(0x20) for key, ex in read_dat(path, data).items()}


def test_copy_modes_and_property_ids():
    modes = (T.COPY_OVERRIDE, T.COPY_VARIANT, T.COPY_REMOVE, T.COPY_COMPLEMENT, T.COPY_NEW)
    assert modes == ("override", "variant", "remove", "complement", "new")
    assert (T21ManagerDlg.COPY_OVERRIDE, T21ManagerDlg.COPY_VARIANT, T21ManagerDlg.COPY_REMOVE,
            T21ManagerDlg.COPY_COMPLEMENT, T21ManagerDlg.COPY_NEW) == modes
    assert sorted(T.NEW_ID_MODES) == ["complement", "new", "variant"]
    assert sorted(T.SAME_ID_MODES) == ["override", "remove"]


def test_new_t21_has_the_properties_of_a_maxis_t21(tmp_path):
    data = GameData()
    path = str(tmp_path / "new" / "new.dat")
    entry, exemplar = T.build_new_t21((0x5C500000, 0x5C500100), data, path, name="Lamps", new_iid=0x5EC40001)
    assert tuple(entry.tgi) == (KIND, GROUP, 0x5EC40001)
    assert entry.fileName == path
    [written] = read_dat(path, data).values()
    for ex in (exemplar, written):
        assert [ex.GetProp(i) is not None for i in MAXIS_IDS] == [True] * len(MAXIS_IDS)
        assert (ex.GetProp(0x10), ex.GetProp(0x21), ex.GetProp(0x88EDC789)) == ([33], [0x5EC40001], [2])
        cfg = T.parse_t21_config(ex)
        assert (cfg.name, cfg.tile_ids) == ("Lamps", (0x5C500000, 0x5C500100))
        assert cfg.zones == tuple(range(16)) and cfg.wealths == (0, 1, 2, 3)


def test_new_t21_picks_a_free_id_and_takes_another_group(tmp_path):
    data = GameData()
    entry, exemplar = T.build_new_t21((0x4B00,), data, str(tmp_path / "a.dat"), name="A", gid=0x123)
    assert entry.tgi[1] == 0x123 and 0 < entry.tgi[2] <= 0xFFFFFFFF
    assert exemplar.GetProp(0x21) == [entry.tgi[2]]


def test_no_free_instance_id_is_an_error():
    class Full:
        def getEntry(self, t, g, i):
            return object()

    assert 0 < T.allocate_unique_t21_iid(GameData()) <= 0xFFFFFFFF
    with pytest.raises(NoFreeIIDError):
        T.allocate_unique_t21_iid(Full())


def test_appending_keeps_siblings_and_replaces_the_same_tgi(tmp_path):
    data = GameData()
    path = str(tmp_path / "pack.dat")
    a, b = unsaved(data, path, 1, "A"), unsaved(data, path, 2, "B")
    assert T.write_t21_entries_to_dat(path, [a, b]) == path
    assert names(path, data) == {(GROUP, 1): ["A"], (GROUP, 2): ["B"]}
    T.write_t21_entries_to_dat(path, [unsaved(data, path, 3, "C")], append_existing=True)
    T.write_t21_entries_to_dat(path, [unsaved(data, path, 1, "A2")], append_existing=True)
    assert names(path, data) == {(GROUP, 1): ["A2"], (GROUP, 2): ["B"], (GROUP, 3): ["C"]}
    T.write_t21_entries_to_dat(path, [unsaved(data, path, 4, "D")])
    assert names(path, data) == {(GROUP, 4): ["D"]}


def test_write_refuses_a_game_archive_and_a_file_that_is_not_dbpf(tmp_path):
    data = GameData()
    archive = tmp_path / "SimCity_1.dat"
    with pytest.raises(PermissionError):
        T.write_t21_entries_to_dat(str(archive), [], maxis_folder=str(tmp_path))
    assert not archive.exists()
    notes = tmp_path / "notes.dat"
    notes.write_bytes(b"These are my notes.")
    with pytest.raises(ValueError):
        T.write_t21_entries_to_dat(str(notes), [unsaved(data, str(notes))], append_existing=True)
    assert notes.read_bytes() == b"These are my notes."


def test_protected_archives(tmp_path):
    install = tmp_path / "install"
    assert T.is_protected_archive(str(tmp_path / "SIMCITY_1.DAT")) is True
    assert T.is_protected_archive(str(tmp_path / "mine.dat")) is False
    assert T.is_protected_archive(str(install / "EP1.dat"), str(install)) is True
    assert T.is_protected_archive(str(install / "English" / "SimCityLocale.dat"), str(install)) is True
    assert T.is_protected_archive(str(install / "Plugins" / "SimCity_1.dat"), str(install)) is False


def test_override_keeps_the_tgi_and_refuses_the_source_file(tmp_path):
    data = GameData()
    src_path = str(tmp_path / "src.dat")
    src = source(data, src_path)
    out = str(tmp_path / "zzz.dat")
    entry, _ = T.build_override_t21(src, data, out)
    assert tuple(entry.tgi) == (KIND, GROUP, 0x500)
    assert entry.fileName == out
    assert names(out, data) == {(GROUP, 0x500): ["Lamps"]}
    with pytest.raises(ValueError):
        T.build_override_t21(src, data, src_path)
    with pytest.raises(ValueError):
        T.build_cancellation_t21(src, data, src_path)
    assert names(src_path, data) == {(GROUP, 0x500): ["Lamps"]}


def test_variant_and_complement_get_new_ids_and_names(tmp_path):
    data = GameData()
    src = source(data, str(tmp_path / "src.dat"))
    out = str(tmp_path / "out.dat")
    variant, _ = T.build_variant_t21(src, data, out, new_iid=0x501)
    other, _ = T.build_complementary_t21(src, data, out, new_iid=0x502, gid=0x123, append_existing=True)
    assert (tuple(variant.tgi), tuple(other.tgi)) == ((KIND, GROUP, 0x501), (KIND, 0x123, 0x502))
    found = read_dat(out, data)
    assert {k: (ex.GetProp(0x20), ex.GetProp(0x21), ex.GetProp(T.PROP_PATTERN)) for k, ex in found.items()} == {
        (GROUP, 0x501): (["Lamps (Variant)"], [0x501], [1, 2, 4, 8]),
        (0x123, 0x502): (["Lamps (Complement)"], [0x502], [14, 13, 11, 7])}
    assert names(str(tmp_path / "src.dat"), data) == {(GROUP, 0x500): ["Lamps"]}


def test_copies_of_an_unnamed_t21_are_named_after_their_own_id(tmp_path):
    data = GameData()
    src = source(data, str(tmp_path / "src.dat"), name=None)
    _, variant = T.build_variant_t21(src, data, str(tmp_path / "v.dat"), new_iid=0x2222)
    _, removed = T.build_cancellation_t21(src, data, str(tmp_path / "r.dat"))
    assert variant.GetProp(0x20) == ["T21 0x00002222 (Variant)"]
    assert removed.GetProp(0x20) == ["[Removed] T21 0x00000500"]


def test_complement_refuses_a_full_pattern_and_a_bad_size(tmp_path):
    data = GameData()
    out = tmp_path / "comp.dat"
    for src in (source(data, str(tmp_path / "full.dat"), pattern=(15, 15, 15, 15)),
                source(data, str(tmp_path / "zero.dat"), size=0),
                source(data, str(tmp_path / "five.dat"), size=5)):
        with pytest.raises(ValueError):
            T.build_complementary_t21(src, data, str(out), new_iid=0x501)
    assert not out.exists()
    assert T.complement_pattern(T.T21Config(pattern=(1, 0, 0, 0), pattern_size=2)) == (2, 3, 0, 0)
    assert T.complement_pattern(T.T21Config(pattern=(3, 3, 0, 0), pattern_size=2)) is None
    assert T.complement_pattern(T.T21Config(pattern=(1, 0, 0, 0), pattern_size=5)) is None


def test_remove_copy_keeps_only_type_name_and_id(tmp_path):
    data = GameData()
    src = source(data, str(tmp_path / "src.dat"))
    out = str(tmp_path / "zzz.dat")
    T.build_cancellation_t21(src, data, out)
    [(key, removed)] = read_dat(out, data).items()
    assert key == (GROUP, 0x500)
    assert (removed.GetProp(0x10), removed.GetProp(0x20), removed.GetProp(0x21)) == (
        [33], ["[Removed] Lamps"], [0x500])
    assert [removed.GetProp(i) for i in MAXIS_IDS[3:]] == [None] * 10
    assert T.t21_problems(T.parse_t21_config(removed)) == []
    # A Remove copy of a Remove copy keeps one prefix.
    again = str(tmp_path / "zzzz.dat")
    [entry] = DatFile(out, None, True).entries
    entry.read_file(None, True, True)
    T.build_cancellation_t21(entry, data, again)
    assert names(again, data) == {(GROUP, 0x500): ["[Removed] Lamps"]}


def test_copy_by_mode(tmp_path):
    data = GameData()
    src = source(data, str(tmp_path / "src.dat"))
    expected = {T.COPY_OVERRIDE: (0x500, ["Lamps"]), T.COPY_REMOVE: (0x500, ["[Removed] Lamps"]),
                T.COPY_VARIANT: (0x777, ["Lamps (Variant)"]), T.COPY_COMPLEMENT: (0x777, ["Lamps (Complement)"])}
    for mode, (iid, name) in expected.items():
        entry, exemplar = T.build_t21_copy(mode, src, data, str(tmp_path / (mode + ".dat")), new_iid=0x777)
        assert (entry.tgi[2], exemplar.GetProp(0x20)) == (iid, name)
    for mode in (T.COPY_NEW, "Complement", ""):
        with pytest.raises(ValueError):
            T.build_t21_copy(mode, src, data, str(tmp_path / "x.dat"), new_iid=0x778)
    assert not (tmp_path / "x.dat").exists()
