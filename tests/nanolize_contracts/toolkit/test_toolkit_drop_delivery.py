import wx

from sc4pimx.treeDnD import DropTarget


class Tree:
    """The tree control a caller hands to DropTarget."""

    def __init__(self):
        self.hit = None

    def UnselectAll(self):
        pass

    def SelectItem(self, item):
        pass

    def HitTest(self, point):
        return self.hit, 0


class DeliveringTarget(DropTarget):
    """Plays the part of the toolkit, which fills the target's data object when GetData() is called."""

    def __init__(self, tree, on_item, on_file):
        super().__init__(tree, on_item, on_file)
        self.pending_object = None
        self.pending_files = []

    def GetData(self):
        composite = self.GetDataObject()
        if self.pending_object is not None:
            composite.GetObject(wx.DataFormat("SC4FilterDropData")).setObject(self.pending_object)
        for name in self.pending_files:
            composite.GetObject(wx.DataFormat(wx.DF_FILENAME)).AddFile(name)
        return True

    def drop(self, hit, obj=None, files=()):
        self.tree.hit = hit
        self.pending_object = obj
        self.pending_files = list(files)
        self.OnDrop(1, 1)
        return self.OnData(1, 1, wx.DragCopy)


def make_target(calls, item_callback=True, file_callback=True):
    return DeliveringTarget(
        Tree(),
        (lambda data, item: calls.append(("item", data, item))) if item_callback else None,
        (lambda names, item: calls.append(("file", list(names), item))) if file_callback else None,
    )


def test_dropped_object_and_then_files_reach_their_callbacks_with_the_item_under_the_drop():
    calls = []
    target = make_target(calls)

    assert target.drop("first", obj={"iid": 5}) == wx.DragCopy
    assert target.drop("second", files=["one.dat", "two words.dat"]) == wx.DragCopy
    assert target.drop("third") == wx.DragCopy

    assert calls == [
        ("item", {"iid": 5}, "first"),
        ("file", ["one.dat", "two words.dat"], "second"),
    ]


def test_an_earlier_drop_does_not_carry_over_to_the_next():
    calls = []
    target = make_target(calls)

    target.drop("first", files=["one.dat"])
    target.drop("second", obj=[1, 2])
    target.drop("third", files=["two.dat"])

    assert calls == [
        ("file", ["one.dat"], "first"),
        ("item", [1, 2], "second"),
        ("file", ["two.dat"], "third"),
    ]


def test_files_win_over_an_object():
    calls = []
    make_target(calls).drop("node", obj=3, files=["one.dat"])

    assert calls == [("file", ["one.dat"], "node")]


def test_without_a_file_callback_the_object_is_delivered():
    calls = []
    make_target(calls, file_callback=False).drop("node", obj=3, files=["one.dat"])

    assert calls == [("item", 3, "node")]


def test_without_an_item_callback_a_dropped_object_is_ignored():
    calls = []
    target = make_target(calls, item_callback=False)

    assert target.drop("node", obj=3) == wx.DragCopy
    assert calls == []
