"""Drag and drop onto tree controls."""
import pickle

import wx


class DropData(wx.CustomDataObject):
    def __init__(self):
        wx.CustomDataObject.__init__(self, wx.DataFormat("SC4FilterDropData"))
        self.setObject(None)

    def setObject(self, obj):
        self.SetData(pickle.dumps(obj))

    def getObject(self):
        return pickle.loads(self.GetData())


class DropTarget(wx.DropTarget):
    """Calls callbackFile(filenames, item) for files, else callbackItem(dragged object, item)."""

    def __init__(self, tree, callbackItem, callbackFile):
        wx.DropTarget.__init__(self)
        self._makeObjects()
        self.tree = tree
        self.selections = []
        self.callbackItem = callbackItem
        self.callbackFile = callbackFile

    def _makeObjects(self):
        self.data = DropData()
        self.fileObject = wx.FileDataObject()
        self.comp = wx.DataObjectComposite()
        self.comp.Add(self.data)
        self.comp.Add(self.fileObject)
        self.SetDataObject(self.comp)

    def _restoreSelection(self):
        # The tree's selection is set aside during the drag.
        self.tree.UnselectAll()
        for item in self.selections:
            self.tree.SelectItem(item)
        self.selections = []

    def OnEnter(self, x, y, d):
        self.selections = self.tree.GetSelections()
        self.tree.UnselectAll()
        return d

    def OnLeave(self):
        self._restoreSelection()

    def OnDrop(self, x, y):
        self.item, self.flags = self.tree.HitTest((x, y))
        self._restoreSelection()
        return True

    def OnDragOver(self, x, y, d):
        item, _ = self.tree.HitTest((x, y))
        if item:
            self.tree.EnsureVisible(item)
            try:
                data = self.tree.GetPyData(item)
            except Exception:
                data = None
            # only childless categories accept drops
            if data and data.__class__.__name__ == "DictWrapper" and len(data.childs) == 0:
                return d
        return wx.DragNone

    def OnData(self, x, y, d):
        if self.GetData():
            filenames = self.fileObject.GetFilenames()
            data = self.data.getObject()
            if filenames and self.callbackFile is not None:
                self.callbackFile(filenames, self.item)
            elif data is not None and self.callbackItem is not None:
                self.callbackItem(data, self.item)
            self._makeObjects()
        return d
