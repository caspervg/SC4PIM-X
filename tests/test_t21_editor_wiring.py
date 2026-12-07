from types import SimpleNamespace

from sc4pimx import SC4PIMApp as App
from sc4pimx.SC4PIMApp import SC4NoteBook


class FakeEditor:
    made = []

    def __init__(self, parent, _id, title, size):
        FakeEditor.made.append(self)
        self.title, self.size = title, size
        self.raised = 0
        self.closed = False
        self.is_t21 = False

    def __bool__(self):
        return not self.closed

    def Display(self, exemplar, _vdat):
        self.exemplar = exemplar
        self.is_t21 = True

    def Show(self):
        pass

    def Raise(self):
        self.raised += 1

    def IsIconized(self):
        return False

    def IsBeingDeleted(self):
        return False

    def Close(self, _force=False):
        self.closed = True


def _page(desc):
    return SimpleNamespace(descriptor=desc, exemplar=desc.exemplar, virtual_dat=None, lotEditorWin=None)


def _notebook(page):
    return SimpleNamespace(GetCurrentPage=lambda: page, AddNewDesc=lambda *a: page)


def test_a_second_open_raises_the_t21_editor_of_the_tab(monkeypatch):
    monkeypatch.setattr(App, "LotEditorWin", FakeEditor)
    FakeEditor.made = []
    desc = SimpleNamespace(name="T21", exemplar=object())
    page = _page(desc)
    nb = _notebook(page)

    first = SC4NoteBook.open_t21_editor(nb, desc, None)
    second = SC4NoteBook.open_t21_editor(nb, desc, None)

    assert second is first
    assert FakeEditor.made == [first]
    assert first.raised == 1
    assert first.size == App.T21_EDITOR_SIZE


def test_an_editor_of_another_exemplar_closes_before_a_new_one_opens(monkeypatch):
    monkeypatch.setattr(App, "LotEditorWin", FakeEditor)
    FakeEditor.made = []
    desc = SimpleNamespace(name="T21", exemplar=object())
    page = _page(desc)
    old = FakeEditor(page, -1, "", None)
    old.Display(object(), None)
    page.lotEditorWin = old

    editor = SC4NoteBook.open_t21_editor(_notebook(page), desc, None)

    assert old.closed
    assert editor is not old and page.lotEditorWin is editor


def test_a_tab_that_shows_another_item_closes_its_editor():
    editor = FakeEditor(None, -1, "", None)
    panel = SimpleNamespace(
        lotEditorWin=editor, UndoInCaseModified=lambda: None, FillTheList=lambda: None,
        listProperties=SimpleNamespace(DeleteAllItems=lambda: None),
    )
    panel._close_editor = lambda: App.NoteBookPanel._close_editor(panel)
    other = SimpleNamespace(exemplar=object())

    App.NoteBookPanel.Change(panel, other)

    assert editor.closed and panel.lotEditorWin is None
    assert panel.exemplar is other.exemplar


def _t21_editor(monkeypatch, page_exemplar):
    from sc4pimx import SC4LotPreview as LP

    monkeypatch.setattr(LP, "parse_t21_config", lambda ex: None)
    monkeypatch.setattr(LP, "t21_display_name", lambda ex, entry: "New name")
    titles, refreshed = {}, []
    exemplar = SimpleNamespace(entry=None)
    nb = SimpleNamespace(currentPage=0, SetPageText=titles.__setitem__,
                         parent=SimpleNamespace(listItems=SimpleNamespace(Refresh=lambda: None)))
    page = SimpleNamespace(parent=nb, descriptor=SimpleNamespace(name="Old"),
                           exemplar=exemplar if page_exemplar is None else page_exemplar)
    nb.FindPage = lambda p: 3 if p is page else -1
    ed = SimpleNamespace(exemplar=exemplar, descPage=page,
                         virtualDAT=SimpleNamespace(RefreshT21Descriptor=lambda d, ex: refreshed.append(d)))
    for name in ("_load_t21_backdrop", "_update_lot_context", "UpdateSelectionInspector", "_request_draw",
                 "UpdatePIM"):
        setattr(ed, name, lambda: None)
    ed._own_page = lambda: LP.LotEditorWin._own_page(ed)
    LP.LotEditorWin._t21_config_changed(ed)
    return page, titles, refreshed


def test_the_t21_editor_renames_its_own_tab(monkeypatch):
    page, titles, refreshed = _t21_editor(monkeypatch, None)

    assert titles == {3: "New name"}
    assert refreshed == [page.descriptor]


def test_the_t21_editor_does_not_change_a_tab_that_shows_another_item(monkeypatch):
    page, titles, refreshed = _t21_editor(monkeypatch, object())

    assert page.descriptor.name == "Old"
    assert titles == {} and refreshed == []


def test_the_editor_does_not_save_a_tab_that_shows_another_item():
    from sc4pimx.SC4LotPreview import LotEditorWin

    saved = []
    ed = SimpleNamespace(exemplar=object(),
                         descPage=SimpleNamespace(exemplar=object(), OnSaveTab=saved.append))
    ed._own_page = lambda: LotEditorWin._own_page(ed)

    LotEditorWin.OnSaveLot(ed, None)

    assert saved == []
