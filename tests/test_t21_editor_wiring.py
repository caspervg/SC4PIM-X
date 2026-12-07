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
