import dataclasses
from types import SimpleNamespace

import pytest
import wx

from sc4pimx import translation
from sc4pimx.SC4PIMApp import LEXColumnFilterMark, VirtualListCtrl
from sc4pimx.SC4T21Data import T21Config, T21Desc
from sc4pimx.T21ListColumns import T21_RULE_COLUMNS, T21_SCOPES, t21_column_text, t21_column_tokens
from sc4pimx.translation import LEXT21ScopeBaseGame, LEXT21ScopeConflicts, LEXT21ScopeOverrides, LEXT21ScopePlugins


def _desc(**fields):
    desc = T21Desc.__new__(T21Desc)
    for field in dataclasses.fields(T21Config):
        setattr(desc, field.name, field.default)
    base = dict(name='T21', tile_ids=(0x5004B00,), rotations=0x0F, flips=0, zones=tuple(range(16)), wealths=(0, 1, 2, 3),
                pattern_size=4, prop_count=2, prop_iids=(), is_base_game=False, is_override=False, is_shadowed=False)
    base.update(fields)
    for name, value in base.items():
        setattr(desc, name, value)
    return desc


def test_rule_columns_split_the_t21_rules():
    desc = _desc(zones=(7, 1), wealths=(2, 0))
    texts = {k: t21_column_text(desc, k) for k in T21_RULE_COLUMNS}
    codes, wealths = translation.LEXT21ZoneCodes, translation.LEXT21WealthNames
    assert texts == {'zones': codes[1] + ' ' + codes[7], 'wealth': wealths[0] + ',' + wealths[2]}
    assert t21_column_text(_desc(), 'zones') == translation.LEXT21ColumnAll
    assert t21_column_tokens(_desc(), 'zones') == set(codes)


def test_column_filter_keeps_rows_with_any_checked_value(frame):
    codes, wealths = translation.LEXT21ZoneCodes, translation.LEXT21WealthNames
    farm = _desc(zones=(7,), wealths=(0,))
    every = _desc()
    houses = _desc(zones=(1, 2), wealths=(3,))
    frame.FillItemsList(_t21_category(farm, every, houses))
    lc = frame.listItems

    def shown(filters):
        lc.column_filters = filters
        lc._refilter()
        return lc.list_datas

    assert shown({'zones': {codes[7]}}) == [farm, every]
    assert shown({'zones': {codes[7], codes[1]}}) == [farm, every, houses]
    assert shown({'zones': {codes[7], codes[1]}, 'wealth': {wealths[3]}}) == [every, houses]


def test_a_filtered_column_has_a_mark_in_its_header(frame):
    frame.FillItemsList(_t21_category(_desc()))
    lc = frame.listItems
    lc.column_filters = {'zones': {translation.LEXT21ZoneCodes[7]}}
    lc.SetColumnLabels(lc.column_labels, keep_filters=True)
    texts = [lc.GetColumn(col).GetText() for col in range(lc.GetColumnCount())]
    assert texts == [translation.itemColumName, translation.LEXT21ColTileId,
                     translation.LEXT21ColZones + LEXColumnFilterMark, translation.LEXT21ColWealth,
                     translation.LEXT21ColStatus, translation.itemColumFilename]


def test_t21_rows_show_status_and_file_name_and_filter_by_each_tile_id(frame):
    from sc4pimx.T21ListColumns import column_token_sort_key

    two_tiles = _desc(tile_ids=(0x5004B00, 0x5004B10), is_override=True)
    two_tiles.entry = SimpleNamespace(fileName='/plugins/NAM/z_overrides.dat')
    one_tile = _desc()
    one_tile.entry = SimpleNamespace(fileName='/plugins/one.dat')
    frame.FillItemsList(_t21_category(two_tiles, one_tile))
    lc = frame.listItems
    cols = {key: col for col, key in enumerate(lc.columns)}
    assert lc.OnGetItemText(0, cols['file']) == 'z_overrides.dat'
    assert lc.OnGetItemText(0, cols['status']) == translation.LEXT21BadgeOverride
    assert lc.OnGetItemText(0, cols['tile_id']) == '0x05004B00 (+1)'
    assert 'nam' in lc._haystack(two_tiles)  # the filter text still finds the folders

    lc.column_filters = {'tile_id': {'0x05004B10'}}
    lc._refilter()
    assert lc.list_datas == [two_tiles]

    base, override = (translation.LEXT21BadgeBase, translation.LEXT21BadgeOverride)
    assert sorted([override, base], key=lambda t: column_token_sort_key('status', t)) == [base, override]


def test_t21_list_does_not_fill_the_last_column(frame):
    # Each fill is one more full redraw, which is slow with the 15,000 T21s of NAM.
    frame.FillItemsList(_t21_category(_desc()))
    lc = frame.listItems
    lc.GetParent().SetSize((1600, 600))
    lc.GetParent().Layout()
    wx.GetApp().ProcessPendingEvents()
    assert lc.GetColumnWidth(lc.GetColumnCount() - 1) == frame._mw_settings['ColFile']


def test_search_text_has_the_column_texts():
    from sc4pimx.SC4PIMApp import t21_rules_summary

    desc = _desc(zones=(7, 1), wealths=(0,))
    summary = t21_rules_summary(desc)
    for key in T21_RULE_COLUMNS:
        assert t21_column_text(desc, key) in summary


def test_every_descriptor_kind_has_entry_and_tgi():
    from sc4pimx.SC4Data import LotDesc

    entry = SimpleNamespace(tgi=(0x6534284A, 0xA8FBD372, 0x10), dateUpdated=0, fileName='a.dat')
    entry.exemplar = SimpleNamespace(entry=entry, GetProp=lambda _p: ['Lot'])
    lot = LotDesc(entry)
    assert lot.entry is entry and lot.tgi == entry.tgi
    t21 = _desc()
    t21.entry = SimpleNamespace(tgi=[0x6534284A, 0x89AC5643, 0x20], dateUpdated=0)
    lc = SimpleNamespace()
    texts = [VirtualListCtrl._column_value(lc, d, 'tgi') for d in (lot, t21)]
    assert texts == ['6534284A-A8FBD372-00000010', '6534284A-89AC5643-00000020']
    assert all(VirtualListCtrl._column_value(lc, d, 'date') for d in (lot, t21))


def _width_list(columns, widths, fill_last_column):
    return SimpleNamespace(columns=columns, fill_last_column=fill_last_column,
                           GetColumnCount=lambda: len(columns), GetColumnWidth=widths.__getitem__)


def test_column_widths_are_saved_by_column_key():
    from sc4pimx.SC4PIMApp import list_width_settings

    t21 = _width_list(['name', 'tile_id', 'zones', 'wealth', 'status', 'file'], [300, 110, 160, 95, 125, 222], False)
    assert list_width_settings(t21) == {'ColName': 300, 'ColFile': 222}
    normal = _width_list(['name', 'tgi', 'file', 'date'], [250, 190, 180, 400], True)
    assert list_width_settings(normal) == {'ColName': 250, 'ColTGI': 190, 'ColFile': 180}
    # The last column fills the list, so its width is not saved.
    models = _width_list(['name', 'file'], [260, 700], True)
    assert list_width_settings(models) == {'ColName': 260}


class _Frame:
    """The list part of MainFrame, with real wx controls."""

    from sc4pimx.SC4PIMApp import MainFrame

    FillItemsList = MainFrame.FillItemsList
    FillItemsListModel = MainFrame.FillItemsListModel
    OnT21ScopeChange = MainFrame.OnT21ScopeChange
    _hide_t21_scope = MainFrame._hide_t21_scope
    _show_list_rows = MainFrame._show_list_rows
    _resource_name_col_width = MainFrame._resource_name_col_width
    _model_thumb_path = staticmethod(MainFrame._model_thumb_path)
    del MainFrame

    def __init__(self, window):
        self.listItems = VirtualListCtrl(window)
        self.t21ScopeChoice = wx.Choice(window, choices=[label for label, _test in T21_SCOPES])
        self.t21ScopeChoice.SetSelection(0)
        self.t21ScopeChoice.Hide()
        self._mw_settings = {'ColName': 240, 'ColTGI': 190, 'ColFile': 200}
        self.listItemsCat = self.backupCat = None
        self.virtualDAT = SimpleNamespace(standardModels=[])


@pytest.fixture
def frame():
    app = wx.App.Get() or wx.App(False)
    window = wx.Frame(None, size=(800, 600))
    frame = _Frame(window)
    window.SetSizer(wx.BoxSizer(wx.VERTICAL))
    window.GetSizer().Add(frame.listItems, 1, wx.EXPAND)
    window.Show()
    window.Layout()
    yield frame
    window.Destroy()
    del app


def _t21_category(*descs):
    from sc4pimx.SC4PIMApp import T21_CATEGORY_ID

    return SimpleNamespace(ID=T21_CATEGORY_ID, descriptors=list(descs))


def test_a_model_list_after_the_t21_list_shows_every_model(frame):
    plugin = _desc(is_base_game=False)
    frame.FillItemsList(_t21_category(plugin))
    frame.t21ScopeChoice.SetStringSelection(LEXT21ScopeBaseGame)
    frame.OnT21ScopeChange(True)
    assert frame.listItems.list_datas == []

    models = [SimpleNamespace(name='Model', fileName='m.dat')]
    frame.FillItemsListModel(models)

    assert frame.listItems.list_datas == models
    assert not frame.t21ScopeChoice.IsShown()


def test_a_refill_of_the_same_category_keeps_filters_widths_and_scroll(frame):
    descs = [_desc(name='T%03d' % i, zones=(7,) if i % 2 else (1,), tile_ids=(i + 1,))
             for i in range(400)]
    cat = _t21_category(*descs)
    frame.FillItemsList(cat)
    lc = frame.listItems
    lc.column_filters['zones'] = {'Ag'}
    lc._refilter()
    lc.SetColumnWidth(2, 222)
    lc.EnsureVisible(150)
    top = lc.GetTopItem()
    assert top > 0

    frame.FillItemsList(cat)  # as after Save

    assert lc.column_filters == {'zones': {'Ag'}} and len(lc.list_datas) == 200
    assert lc.GetColumnWidth(2) == 222
    assert lc.GetTopItem() == top

    frame.FillItemsList(_t21_category(*descs))

    assert lc.column_filters == {} and len(lc.list_datas) == 400


def test_each_t21_scope_shows_its_t21s():
    base = _desc(is_base_game=True, is_override=False, is_shadowed=False)
    plugin = _desc(is_base_game=False, is_override=False, is_shadowed=False)
    override = _desc(is_base_game=False, is_override=True, is_shadowed=False, zones=())
    scopes = dict(T21_SCOPES)
    shown = {label: [d for d in (base, plugin, override) if test is None or test(d)] for label, test in T21_SCOPES}
    assert shown == {
        label: rows for label, rows in (
            (T21_SCOPES[0][0], [base, plugin, override]),
            (LEXT21ScopeBaseGame, [base]),
            (LEXT21ScopePlugins, [plugin, override]),
            (LEXT21ScopeOverrides, [override]),
            (LEXT21ScopeConflicts, [override]),
        )
    }
    assert not scopes[LEXT21ScopePlugins](SimpleNamespace(is_base_game=False))


def test_search_builds_the_text_of_a_t21_once_until_a_refresh(frame, monkeypatch):
    from sc4pimx import SC4PIMApp

    calls = []
    real = SC4PIMApp.t21_rules_summary
    monkeypatch.setattr(SC4PIMApp, "t21_rules_summary", lambda d: calls.append(d) or real(d))
    lamps = _desc(name='Lamps')
    frame.FillItemsList(_t21_category(lamps, _desc(name='Trees')))
    lc = frame.listItems
    lc.SetFilter('l')
    lc.SetFilter('la')
    assert lc.list_datas == [lamps] and len(calls) == 2

    lamps.name = 'Benches'
    lc.Refresh()
    lc.SetFilter('bench')
    assert lc.list_datas == [lamps]


def test_a_closed_column_filter_leaves_no_window(frame):
    frame.FillItemsList(_t21_category(_desc(), _desc(zones=(7,))))
    lc = frame.listItems

    def popups():
        return [w for w in lc.GetChildren() if isinstance(w, wx.PopupTransientWindow)]

    event = wx.ListEvent(wx.wxEVT_LIST_COL_RIGHT_CLICK, lc.GetId())
    event.SetColumn(2)  # Zones
    lc.ProcessEvent(event)
    [popup] = popups()
    popup.OnDismiss()  # wx calls it when the user clicks outside
    loop = wx.GUIEventLoop()  # wx deletes a popup when the app is idle
    wx.CallLater(500, loop.Exit)  # GTK needs more than 50 ms to become idle
    loop.Run()
    assert popups() == []


def test_a_column_with_too_many_values_shows_a_menu_and_no_popup(monkeypatch):
    from sc4pimx import T21ListColumns

    labels, shown = [], []

    class Menu:
        def Append(self, _id, label):
            labels.append(label)
            return SimpleNamespace(Enable=lambda on: None)

        def Destroy(self):
            shown.append("destroyed")

    monkeypatch.setattr(wx, "Menu", Menu)
    monkeypatch.setattr(wx, "GetMousePosition", lambda: (0, 0))
    monkeypatch.setattr(T21ListColumns, "ColumnFilterPopup", lambda *a: pytest.fail("a popup opened"))
    count = T21ListColumns.COLUMN_FILTER_MAX_VALUES + 1
    lc = SimpleNamespace(columns=["name"], all_datas=list(range(count)), scope_filter=None,
                         _column_tokens=lambda d, key: {str(d)}, PopupMenu=lambda menu: shown.append("menu"))

    T21ListColumns.ColumnFilterMixin.OnListHeaderRightClick(lc, SimpleNamespace(GetColumn=lambda: 0))

    assert labels == [translation.LEXColumnFilterTooMany % count]
    assert shown == ["menu", "destroyed"]
