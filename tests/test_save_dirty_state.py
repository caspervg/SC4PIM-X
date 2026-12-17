from types import SimpleNamespace

from sc4pimx.SC4LotPreview import LotEditorWin
from sc4pimx.SC4PIMApp import NoteBookPanel


def test_mark_dirty_enables_save_and_marks_exemplar_modified():
    calls = []
    panel = NoteBookPanel.__new__(NoteBookPanel)
    panel.exemplar = SimpleNamespace(modified=False)
    panel.bSave = SimpleNamespace(Enable=lambda enabled: calls.append(enabled))

    panel.MarkDirty()

    assert panel.exemplar.modified is True
    assert calls == [True]


def test_lot_editor_save_button_delegates_to_the_parent_tab():
    calls = []
    editor = LotEditorWin.__new__(LotEditorWin)
    editor.exemplar = object()
    editor.descPage = SimpleNamespace(OnSaveTab=lambda event: calls.append(event), exemplar=editor.exemplar)

    editor.OnSaveLot(None)

    assert calls == [None]


def test_lot_editor_refresh_marks_the_parent_tab_dirty():
    calls = []
    list_properties = SimpleNamespace(
        Freeze=lambda: calls.append("freeze"),
        DeleteAllItems=lambda: calls.append("delete"),
        Thaw=lambda: calls.append("thaw"),
    )
    exemplar = object()
    desc_page = SimpleNamespace(
        exemplar=exemplar,
        listProperties=list_properties,
        FillTheList=lambda: calls.append("fill"),
        MarkDirty=lambda: calls.append("dirty"),
    )
    editor = LotEditorWin.__new__(LotEditorWin)
    editor.descPage = desc_page
    editor.exemplar = exemplar

    editor.UpdatePIM()

    assert calls == ["freeze", "delete", "fill", "thaw", "dirty"]


class _Editor:
    def __init__(self, parent, *_args, **_kwargs):
        self.descPage = parent

    def Display(self, exemplar, _vdat):
        self.exemplar = exemplar

    def Show(self):
        pass

    _own_page = LotEditorWin._own_page
    OnSaveLot = LotEditorWin.OnSaveLot


def test_the_editor_of_a_new_lot_saves_the_tab_of_the_new_lot(monkeypatch):
    from sc4pimx import SC4PIMApp as App

    monkeypatch.setattr(App, "LotEditorWin", _Editor)
    saved = []
    desc = SimpleNamespace(name="New lot", exemplar=object())
    new_page = SimpleNamespace(exemplar=desc.exemplar, OnSaveTab=saved.append, lotEditorWin=None,
                               _close_editor=lambda: None)
    nb = SimpleNamespace(AddNewDesc=lambda *a: new_page)

    editor = App.SC4NoteBook.open_lot_editor(nb, desc, None)
    editor.OnSaveLot(None)

    assert saved == [None]
    assert new_page.lotEditorWin is editor


class _PropertiesDlg:
    changed = True
    copy_requested = False

    def __init__(self, *_args, **_kwargs):
        pass

    def ShowModal(self):
        import wx

        return wx.ID_OK

    def apply_to_exemplar(self):
        return self.changed

    def Destroy(self):
        pass


def _t21_tab(monkeypatch):
    from sc4pimx import SC4PIMApp as App
    from sc4pimx import T21PropertiesDlg

    monkeypatch.setattr(T21PropertiesDlg, "T21PropertiesDialog", _PropertiesDlg)
    monkeypatch.setattr(App, "is_base_game_entry", lambda *a: False)
    titles, dirty = {}, []
    nb = SimpleNamespace(currentPage=0, SetPageText=titles.__setitem__,
                         parent=SimpleNamespace(listItems=SimpleNamespace(Refresh=lambda: None)))
    page = SimpleNamespace(
        parent=nb, is_shadowed_copy=False, virtual_dat=None, lotEditorWin=None,
        exemplar=SimpleNamespace(IsT21=lambda: True, entry=None),
        descriptor=SimpleNamespace(name="Old"), _maxis_folder=lambda: "",
        _safe_exemplar_name=lambda: "New", listProperties=SimpleNamespace(DeleteAllItems=lambda: None),
        FillTheList=lambda: None, MarkDirty=lambda: dirty.append(True),
    )
    page._show_name_in_tab = lambda: App.NoteBookPanel._show_name_in_tab(page)
    nb.FindPage = lambda p: 2 if p is page else -1
    return page, titles, dirty


def test_t21_properties_rename_their_own_tab_not_the_selected_tab(monkeypatch):
    from sc4pimx import SC4PIMApp as App

    page, titles, dirty = _t21_tab(monkeypatch)

    App.NoteBookPanel.OnEditT21Properties(page, None)

    assert titles == {2: "New"}
    assert dirty == [True]


def test_save_keeps_the_entries_of_the_file_that_a_later_file_overrides(tmp_path):
    import struct

    from conftest import make_vdat

    from sc4pimx.SC4DatTools import DatFile, SC4Entry, WriteADat

    path = str(tmp_path / "lot.dat")
    tgis = [(0x1234, 1, 1), (0x6534284A, 2, 2)]
    written = []
    for i, tgi in enumerate(tgis):
        body = b"body %d" % i
        entry = SC4Entry(struct.pack("<IIIII", *tgi, 0, len(body)), i, path)
        entry.content = entry.rawContent = body
        written.append(entry)
    WriteADat(path, written, None, False)
    kept, overridden = DatFile(path, None, False).entries
    vdat = make_vdat(read_properties=False)
    vdat.allEntries = [kept]
    vdat.shadowed_entries = {overridden.tgi: [overridden]}
    page = SimpleNamespace(virtual_dat=vdat, _maxis_folder=lambda: None)

    assert NoteBookPanel.InternalSave(page, path)

    assert [e.tgi for e in DatFile(path, None, False).entries] == tgis


class _DeadFrame:
    def __bool__(self):
        return False


def test_texture_progress_after_close_does_nothing():
    from sc4pimx.SC4PIMApp import MainFrame

    MainFrame._show_texture_progress(_DeadFrame(), 1, 2)  # no startupPanel: it raises if it uses one


def test_close_stops_the_texture_loader():
    from sc4pimx.SC4Data import ImageListLoaderTexture
    from sc4pimx.SC4PIMApp import MainFrame

    loader = ImageListLoaderTexture(None)
    loader.keepGoing = True
    loader.on_progress = loader.on_done = print
    frame = SimpleNamespace(texLoader=loader)

    MainFrame._stop_texture_loader(frame)

    assert not loader.keepGoing and loader.on_progress is None and loader.on_done is None


def test_t21_properties_without_a_change_leave_the_tab_clean(monkeypatch):
    from sc4pimx import SC4PIMApp as App

    page, titles, dirty = _t21_tab(monkeypatch)
    monkeypatch.setattr(_PropertiesDlg, "changed", False)

    App.NoteBookPanel.OnEditT21Properties(page, None)

    assert titles == {} and dirty == []
