from collections import Counter
from types import SimpleNamespace

import wx

from . import SC4T21Data as T
from .SC4T21Labels import rule_text, status_label, wealth_label, zone_code
from .translation import *  # noqa: F401,F403

# Only two rule columns, so that the list scrolls fast with NAM.
T21_RULE_COLUMNS = ('zones', 'wealth')
# Order of the Status filter values, as in the user guide.
STATUS_ORDER = (T.STATUS_BASE, T.STATUS_BASE_OVERRIDDEN, T.STATUS_PLUGIN, T.STATUS_OVERRIDE, T.STATUS_SHADOWED)
# With more values than this, a column offers no filter list; the search box serves.
COLUMN_FILTER_MAX_VALUES = 60


def t21_column_tokens(desc, key):
    """Set of the values of a column of a T21 row, e.g. one per zone."""
    if key == 'zones':
        return {zone_code(z) for z in desc.zones}
    if key == 'wealth':
        return {wealth_label(w) for w in desc.wealths}
    if key == 'tile_id':
        return {'0x%08X' % tile for tile in desc.tile_ids}
    return {t21_column_text(desc, key)}


def t21_column_text(desc, key):
    return rule_text(desc, key) if key in T21_RULE_COLUMNS else ''


def column_token_sort_key(key, token):
    names = ()
    if key == 'zones':
        names = LEXT21ZoneCodes
    elif key == 'wealth':
        names = [wealth_label(w) for w in T.ALL_WEALTHS]
    elif key == 'status':
        names = [status_label(SimpleNamespace(status=status)) for status in STATUS_ORDER]
    return (0, names.index(token), '') if token in names else (1, 0, token.casefold())


class ColumnFilterPopup(wx.PopupTransientWindow):
    """Checklist of the values of a column; on_change gets the checked set, or None when all are checked."""

    def __init__(self, parent, values, counts, allowed, on_change):
        super().__init__(parent, wx.BORDER_SIMPLE)
        self._values = values
        self._on_change = on_change
        panel = wx.Panel(self)
        sizer = wx.BoxSizer(wx.VERTICAL)
        buttons = wx.BoxSizer(wx.HORIZONTAL)
        for label, state in ((LEXColumnFilterAll, True), (LEXColumnFilterNone, False)):
            button = wx.Button(panel, label=label, style=wx.BU_EXACTFIT)
            button.Bind(wx.EVT_BUTTON, lambda _e, state=state: self._set_all(state))
            buttons.Add(button, 0, wx.RIGHT, 4)
        sizer.Add(buttons, 0, wx.ALL, 4)
        labels = ['%s  (%d)' % (v or LEXColumnFilterEmpty, counts[v]) for v in values]
        self.checks = wx.CheckListBox(panel, choices=labels, size=(220, min(22 * len(labels) + 6, 420)))
        for i, value in enumerate(values):
            self.checks.Check(i, allowed is None or value in allowed)
        self.checks.Bind(wx.EVT_CHECKLISTBOX, lambda _e: self._changed())
        sizer.Add(self.checks, 1, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 4)
        panel.SetSizer(sizer)
        sizer.Fit(panel)
        self.SetClientSize(panel.GetSize())

    def OnDismiss(self):
        # Destroyed, or each right-click leaves a hidden child window; later, as wx is still in the dismiss handler.
        wx.CallAfter(lambda: self and self.Destroy())

    def _set_all(self, state):
        for i in range(self.checks.GetCount()):
            self.checks.Check(i, state)
        self._changed()

    def _changed(self):
        checked = {self._values[i] for i in self.checks.GetCheckedItems()}
        self._on_change(None if len(checked) == len(self._values) else checked)


class ColumnFilterMixin:
    """Column value filters of a wx.ListCtrl. The list provides all_datas, columns, column_filters (key -> allowed
    set), column_labels, scope_filter, _column_value(data, key) and _refilter()."""

    def _column_tokens(self, data, key):
        if key in (*T21_RULE_COLUMNS, 'tile_id') and isinstance(data, T.T21Desc):
            return t21_column_tokens(data, key)
        return {self._column_value(data, key)}

    def SetColumnLabels(self, labels, keep_filters=False):
        self.column_labels = list(labels)
        if not keep_filters:
            self.column_filters = {}
        self._update_header_labels()

    def _update_header_labels(self):
        for col, label in enumerate(self.column_labels[:self.GetColumnCount()]):
            filtered = col < len(self.columns) and self.columns[col] in self.column_filters
            item = self.GetColumn(col)
            # Text only: writing the image field back adds an image slot, which hides the text of a narrow column.
            item.SetMask(wx.LIST_MASK_TEXT)
            item.SetText(label + LEXColumnFilterMark if filtered else label)
            self.SetColumn(col, item)

    def OnListHeaderRightClick(self, event):
        col = event.GetColumn()
        if not 0 <= col < len(self.columns):
            return
        key = self.columns[col]
        rows = self.all_datas if self.scope_filter is None else filter(self.scope_filter, self.all_datas)
        counts = Counter(token for row in rows for token in self._column_tokens(row, key))
        position = wx.GetMousePosition()
        if len(counts) > COLUMN_FILTER_MAX_VALUES:
            # A menu: a popup window without a focusable control can stay open on Windows.
            menu = wx.Menu()
            menu.Append(wx.ID_ANY, LEXColumnFilterTooMany % len(counts)).Enable(False)
            self.PopupMenu(menu)
            menu.Destroy()
            return

        def on_change(allowed):
            if allowed is None:
                self.column_filters.pop(key, None)
            else:
                self.column_filters[key] = allowed
            self._update_header_labels()
            self._refilter()

        values = sorted(counts, key=lambda token: column_token_sort_key(key, token))
        popup = ColumnFilterPopup(self, values, counts, self.column_filters.get(key), on_change)
        popup.Position(position, (0, 0))
        popup.Popup()


def _t21_only(test):
    return lambda data: isinstance(data, T.T21Desc) and test(data)


# (label, row test) of the scope choice; a None test shows all rows.
T21_SCOPES = (
    (LEXT21ScopeAll, None),
    (LEXT21ScopeBaseGame, _t21_only(lambda d: d.is_base_game)),
    (LEXT21ScopePlugins, _t21_only(lambda d: not d.is_base_game)),
    (LEXT21ScopeOverrides, _t21_only(lambda d: d.is_override or d.is_shadowed)),
    (LEXT21ScopeConflicts, _t21_only(lambda d: bool(T.t21_problems(d)))),
)
