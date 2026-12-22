import pytest
import wx

from sc4pimx.treeDnD import DropData, DropTarget
from sc4pimx.util import DictWrapper


class Tree:
    """The tree control a caller hands to DropTarget."""

    def __init__(self, selected=(), hit=None, data=None, data_error=None):
        self.selected = list(selected)
        self.hit = hit
        self.data = data
        self.data_error = data_error
        self.points = []
        self.visible = []

    def GetSelections(self):
        return list(self.selected)

    def UnselectAll(self):
        self.selected = []

    def SelectItem(self, item):
        self.selected.append(item)

    def HitTest(self, point):
        self.points.append(tuple(point))
        return self.hit, 0

    def EnsureVisible(self, item):
        self.visible.append(item)

    def GetPyData(self, item):
        if self.data_error is not None:
            raise self.data_error
        return self.data


def test_drop_data_is_empty_until_an_object_is_set_and_keeps_the_last_one():
    data = DropData()
    assert data.getObject() is None

    data.setObject({"iid": 0x1234, "names": ["a", "b"]})
    assert data.getObject() == {"iid": 0x1234, "names": ["a", "b"]}

    data.setObject([])
    assert data.getObject() == []
    assert data.getObject() == []


def test_drop_data_uses_its_own_data_format():
    assert DropData().GetFormat().GetId() == "SC4FilterDropData"


def test_selection_is_cleared_on_enter_and_restored_once_on_leave():
    tree = Tree(selected=["a", "b"])
    target = DropTarget(tree, None, None)

    assert target.OnEnter(1, 2, wx.DragCopy) == wx.DragCopy
    assert tree.selected == []

    tree.SelectItem("hovered")
    target.OnLeave()
    assert tree.selected == ["a", "b"]

    target.OnLeave()
    assert tree.selected == []


def test_drop_restores_the_selection_and_hit_tests_the_drop_point():
    tree = Tree(selected=["a"], hit="node")
    target = DropTarget(tree, None, None)
    target.OnEnter(0, 0, wx.DragMove)

    assert target.OnDrop(7, 9) is True
    assert tree.selected == ["a"]
    assert tree.points == [(7, 9)]


@pytest.mark.parametrize("result", [wx.DragCopy, wx.DragMove])
def test_drag_over_accepts_a_category_without_children(result):
    tree = Tree(hit="node", data=DictWrapper({"childs": []}))
    target = DropTarget(tree, None, None)

    assert target.OnDragOver(3, 4, result) == result
    assert tree.visible == ["node"]
    assert tree.points == [(3, 4)]


@pytest.mark.parametrize(
    "data",
    [DictWrapper({"childs": ["one"]}), DictWrapper({}), None, {"childs": []}, "text"],
)
def test_drag_over_refuses_other_items_but_scrolls_to_them(data):
    tree = Tree(hit="node", data=data)
    target = DropTarget(tree, None, None)

    assert target.OnDragOver(0, 0, wx.DragCopy) == wx.DragNone
    assert tree.visible == ["node"]


def test_drag_over_refuses_an_item_whose_data_cannot_be_read():
    tree = Tree(hit="node", data_error=RuntimeError("gone"))
    target = DropTarget(tree, None, None)

    assert target.OnDragOver(0, 0, wx.DragCopy) == wx.DragNone


def test_drag_over_empty_space_is_refused_without_scrolling():
    tree = Tree(hit=None, data=DictWrapper({"childs": []}))
    target = DropTarget(tree, None, None)

    assert target.OnDragOver(0, 0, wx.DragCopy) == wx.DragNone
    assert tree.visible == []


def test_data_event_without_transferred_data_calls_no_callback():
    calls = []
    target = DropTarget(
        Tree(hit="node"),
        lambda data, item: calls.append((data, item)),
        lambda names, item: calls.append((names, item)),
    )
    target.OnDrop(0, 0)

    assert target.OnData(0, 0, wx.DragCopy) == wx.DragCopy
    assert calls == []
