from types import SimpleNamespace

import wx

from sc4pimx.SC4PIMApp import LEXColumnFilterMark, VirtualListCtrl, _same_tab, _t21_column_text, _t21_column_tokens
from sc4pimx.SC4T21Data import T21Desc


def _desc(**fields):
    desc = T21Desc.__new__(T21Desc)
    base = dict(rotations=0x0F, flips=0, zones=tuple(range(16)), wealths=(0, 1, 2, 3), pattern_size=4, prop_count=2)
    base.update(fields)
    for name, value in base.items():
        setattr(desc, name, value)
    return desc


def _list(rows, filters):
    lc = SimpleNamespace(all_datas=rows, scope_filter=None, column_filters=filters, filter_text='',
                         on_filter_change=None, DeleteAllItems=lambda: None, SetItemCount=lambda n: None)
    lc._column_value = lambda d, k: VirtualListCtrl._column_value(lc, d, k)
    lc._column_tokens = lambda d, k: VirtualListCtrl._column_tokens(lc, d, k)
    VirtualListCtrl._refilter(lc)
    return lc.list_datas


def test_rule_columns_split_the_t21_rules():
    desc = _desc(zones=(7, 1), wealths=(2,))
    assert _t21_column_text(desc, 'zones') == 'R-L Ag'
    assert _t21_column_text(desc, 'wealth') == '$$'
    assert _t21_column_text(_desc(), 'zones') == 'All'
    assert _t21_column_tokens(_desc(), 'zones') >= {'None', 'Ag', 'Civic'}


def test_column_filter_keeps_rows_with_any_checked_value():
    farm = _desc(zones=(7,))
    every = _desc()
    houses = _desc(zones=(1, 2), wealths=(1,))
    assert _list([farm, every, houses], {'zones': {'Ag'}}) == [farm, every]
    assert _list([farm, every, houses], {'zones': {'Ag', 'R-L'}}) == [farm, every, houses]
    assert _list([farm, every, houses], {'zones': {'R-L'}, 'wealth': {'$$$'}}) == [every]


def test_header_label_update_writes_only_the_text():
    class Item:
        def __init__(self):
            self.mask = None
            self.text = ''

        def SetMask(self, mask):
            self.mask = mask

        def SetText(self, text):
            self.text = text

    written = []
    lc = SimpleNamespace(column_labels=['Name', 'Zones'], columns=['name', 'zones'], column_filters={'zones': {'Ag'}},
                         GetColumnCount=lambda: 2, GetColumn=lambda col: Item(),
                         SetColumn=lambda col, item: written.append(item))
    VirtualListCtrl._update_header_labels(lc)
    # An image field in the mask gives the header an image slot, which hides the text of a narrow column.
    assert [i.mask for i in written] == [wx.LIST_MASK_TEXT] * 2
    assert [i.text for i in written] == ['Name', 'Zones' + LEXColumnFilterMark]


def test_t21_list_does_not_fill_the_last_column(monkeypatch):
    import wx.lib.mixins.listctrl as listmix

    # Each fill is one more full redraw, which is slow with the 15,000 T21s of NAM.
    calls = []
    monkeypatch.setattr(listmix.ListCtrlAutoWidthMixin, "_doResize", lambda self: calls.append(self))
    VirtualListCtrl._doResize(SimpleNamespace(fill_last_column=False))
    assert calls == []
    VirtualListCtrl._doResize(SimpleNamespace(fill_last_column=True))
    assert len(calls) == 1


def test_a_shadowed_t21_does_not_reuse_the_tab_of_the_active_copy():
    tgi = (0x6534284A, 0x89AC5643, 0x1234)
    def desc(shadowed):
        return SimpleNamespace(is_shadowed=shadowed, exemplar=SimpleNamespace(entry=SimpleNamespace(tgi=tgi)))
    active, shadowed, reloaded = desc(False), desc(True), desc(False)
    assert _same_tab(reloaded, active)
    assert not _same_tab(shadowed, active)
    assert not _same_tab(active, shadowed)
    assert _same_tab(shadowed, shadowed)
