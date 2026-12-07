"""The T21 columns of the resource list, the column filters in the list header, and the T21 scope filter."""

import wx

from .SC4T21Data import ALL_WEALTHS, T21Desc, allowed_rotations, t21_problems
from .SC4T21Labels import RULE_KEYS, rule_text, wealth_label, zone_code
from .translation import *  # noqa: F401,F403

T21_RULE_COLUMNS = (*RULE_KEYS, 'props')
# Above this many values, a column filter list is too long to use. The search box is better there.
COLUMN_FILTER_MAX_VALUES = 60


def t21_column_tokens(desc, key):
    """The values of a T21 rule column. A row can have several, for example one per zone."""
    if key == 'rot':
        return {str(r) for r in allowed_rotations(desc.rotations)}
    if key == 'zones':
        return {zone_code(z) for z in desc.zones}
    if key == 'wealth':
        return {wealth_label(w) for w in desc.wealths}
    return {t21_column_text(desc, key)}


def t21_column_text(desc, key):
    if key == 'props':
        return str(desc.prop_count)
    return rule_text(desc, key) if key in RULE_KEYS else ''


def column_token_sort_key(key, token):
    if key == 'zones' and token in LEXT21ZoneCodes:
        return (0, LEXT21ZoneCodes.index(token), '')
    if key == 'wealth':
        names = [wealth_label(w) for w in ALL_WEALTHS]
        if token in names:
            return (0, names.index(token), '')
    if key in ('props', 'size') and token[:1].isdigit():
        return (0, int(token.split('x')[0]), '')
    return (1, 0, token.casefold())


class ColumnFilterPopup(wx.PopupTransientWindow):
    """Checklist of the values of one list column. A change filters the list at once."""

    def __init__(self, parent, values, counts, allowed, on_change):
        wx.PopupTransientWindow.__init__(self, parent, wx.BORDER_SIMPLE)
        self._values = values
        self._on_change = on_change
        panel = wx.Panel(self)
        sizer = wx.BoxSizer(wx.VERTICAL)
        buttons = wx.BoxSizer(wx.HORIZONTAL)
        for label, state in ((LEXColumnFilterAll, True), (LEXColumnFilterNone, False)):
            btn = wx.Button(panel, label=label, style=wx.BU_EXACTFIT)
            btn.Bind(wx.EVT_BUTTON, lambda _e, st=state: self._set_all(st))
            buttons.Add(btn, 0, wx.RIGHT, 4)
        sizer.Add(buttons, 0, wx.ALL, 4)
        labels = ['%s  (%d)' % (v if v else LEXColumnFilterEmpty, counts[v]) for v in values]
        self.checks = wx.CheckListBox(panel, choices=labels, size=(220, min(22 * len(labels) + 6, 420)))
        for i, v in enumerate(values):
            self.checks.Check(i, allowed is None or v in allowed)
        self.checks.Bind(wx.EVT_CHECKLISTBOX, lambda _e: self._changed())
        sizer.Add(self.checks, 1, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 4)
        panel.SetSizer(sizer)
        sizer.Fit(panel)
        self.SetClientSize(panel.GetSize())

    def _set_all(self, state):
        for i in range(self.checks.GetCount()):
            self.checks.Check(i, state)
        self._changed()

    def _changed(self):
        checked = {self._values[i] for i in self.checks.GetCheckedItems()}
        self._on_change(None if len(checked) == len(self._values) else checked)


class ColumnFilterMixin:
    """Filters a wx.ListCtrl by the values of its columns. The list sets all_datas, columns, column_filters,
    column_labels and scope_filter, and has _column_value and _refilter."""

    def _column_tokens(self, data, key):
        if key in ('rot', 'zones', 'wealth') and isinstance(data, T21Desc):
            return t21_column_tokens(data, key)
        return {self._column_value(data, key)}

    def SetColumnLabels(self, labels, keep_filters=False):
        """Header texts of the active layout. A filtered column gets a mark after its text.
        Without *keep_filters*, the column filters go."""
        self.column_labels = list(labels)
        if not keep_filters:
            self.column_filters = {}
        self._update_header_labels()

    def _update_header_labels(self):
        for col, label in enumerate(self.column_labels[:self.GetColumnCount()]):
            key = self.columns[col] if col < len(self.columns) else None
            item = self.GetColumn(col)
            # Change only the text. Writing back the image field gives the header an image slot,
            # which hides the text of a narrow column.
            item.SetMask(wx.LIST_MASK_TEXT)
            item.SetText(label + LEXColumnFilterMark if key in self.column_filters else label)
            self.SetColumn(col, item)

    def OnListHeaderRightClick(self, event):
        col = event.GetColumn()
        if col < 0 or col >= len(self.columns):
            return
        key = self.columns[col]
        rows = self.all_datas
        if self.scope_filter is not None:
            rows = [d for d in rows if self.scope_filter(d)]
        counts = {}
        for d in rows:
            for token in self._column_tokens(d, key):
                counts[token] = counts.get(token, 0) + 1
        pos = wx.GetMousePosition()
        if len(counts) > COLUMN_FILTER_MAX_VALUES:
            popup = wx.PopupTransientWindow(self, wx.BORDER_SIMPLE)
            text = wx.StaticText(popup, label=LEXColumnFilterTooMany % len(counts))
            text.SetPosition((6, 6))
            popup.SetClientSize(text.GetSize() + (12, 12))
            popup.Position(pos, (0, 0))
            popup.Popup()
            return
        values = sorted(counts, key=lambda t: column_token_sort_key(key, t))

        def on_change(allowed):
            if allowed is None:
                self.column_filters.pop(key, None)
            else:
                self.column_filters[key] = allowed
            self._update_header_labels()
            self._refilter()

        popup = self.filter_popup = ColumnFilterPopup(self, values, counts, self.column_filters.get(key), on_change)
        popup.Position(pos, (0, 0))
        popup.Popup()


def t21_scope_filter(index):
    """The row test for an index of the T21 scope choice. None shows all rows."""
    if index == 1:
        return lambda d: isinstance(d, T21Desc) and d.is_base_game
    if index == 2:
        return lambda d: isinstance(d, T21Desc) and not d.is_base_game
    if index == 3:
        return lambda d: isinstance(d, T21Desc) and (d.is_override or d.is_shadowed)
    if index == 4:
        return lambda d: isinstance(d, T21Desc) and bool(t21_problems(d))
    return None
