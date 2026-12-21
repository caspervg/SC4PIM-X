"""The T21 columns of the resource list, the column filters in the list header, and the T21 scope filter."""

from types import SimpleNamespace

import wx

from .SC4T21Data import (
    ALL_WEALTHS,
    STATUS_BASE,
    STATUS_BASE_OVERRIDDEN,
    STATUS_OVERRIDE,
    STATUS_PLUGIN,
    STATUS_SHADOWED,
    T21Desc,
    t21_problems,
)
from .SC4T21Labels import rule_text, status_label, wealth_label, zone_code
from .translation import *  # noqa: F401,F403

# The rule columns of the T21 layout. Few columns, so that the list scrolls fast with NAM.
T21_RULE_COLUMNS = ('zones', 'wealth')
# The order of the statuses in the Status column filter, as in the user guide.
STATUS_ORDER = (STATUS_BASE, STATUS_BASE_OVERRIDDEN, STATUS_PLUGIN, STATUS_OVERRIDE, STATUS_SHADOWED)
# Above this many values, a column filter list is too long to use. The search box is better there.
COLUMN_FILTER_MAX_VALUES = 60


def t21_column_tokens(desc, key):
    """The values of a T21 rule column. A row can have several, for example one per zone."""
    if key == 'zones':
        return {zone_code(z) for z in desc.zones}
    if key == 'wealth':
        return {wealth_label(w) for w in desc.wealths}
    if key == 'tile_id':
        return {'0x%08X' % tid for tid in desc.tile_ids}
    return {t21_column_text(desc, key)}


def t21_column_text(desc, key):
    return rule_text(desc, key) if key in T21_RULE_COLUMNS else ''


def column_token_sort_key(key, token):
    if key == 'zones' and token in LEXT21ZoneCodes:
        return (0, LEXT21ZoneCodes.index(token), '')
    if key == 'wealth':
        names = [wealth_label(w) for w in ALL_WEALTHS]
        if token in names:
            return (0, names.index(token), '')
    if key == 'status':
        names = [status_label(SimpleNamespace(status=st)) for st in STATUS_ORDER]
        if token in names:
            return (0, names.index(token), '')
    return (1, 0, token.casefold())


class _OneShotPopup(wx.PopupTransientWindow):
    """A popup that destroys itself when it closes. Else each right-click adds one more hidden child window."""

    def __init__(self, parent):
        wx.PopupTransientWindow.__init__(self, parent, wx.BORDER_SIMPLE)

    def OnDismiss(self):
        # Not at once: wx is still in the dismiss handler of this window.
        wx.CallAfter(lambda: self and self.Destroy())


class ColumnFilterPopup(_OneShotPopup):
    """Checklist of the values of one list column. A change filters the list at once."""

    def __init__(self, parent, values, counts, allowed, on_change):
        _OneShotPopup.__init__(self, parent)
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
        if key in T21_RULE_COLUMNS + ('tile_id',) and isinstance(data, T21Desc):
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
            # A menu, not a popup window: a popup without a control that takes the focus can stay open on Windows.
            menu = wx.Menu()
            menu.Append(wx.ID_ANY, LEXColumnFilterTooMany % len(counts)).Enable(False)
            self.PopupMenu(menu)
            menu.Destroy()
            return
        values = sorted(counts, key=lambda t: column_token_sort_key(key, t))

        def on_change(allowed):
            if allowed is None:
                self.column_filters.pop(key, None)
            else:
                self.column_filters[key] = allowed
            self._update_header_labels()
            self._refilter()

        popup = ColumnFilterPopup(self, values, counts, self.column_filters.get(key), on_change)
        popup.Position(pos, (0, 0))
        popup.Popup()


def _t21_only(test):
    return lambda d: isinstance(d, T21Desc) and test(d)


# The T21 scope choice: (label, row test). None shows all rows.
T21_SCOPES = (
    (LEXT21ScopeAll, None),
    (LEXT21ScopeBaseGame, _t21_only(lambda d: d.is_base_game)),
    (LEXT21ScopePlugins, _t21_only(lambda d: not d.is_base_game)),
    (LEXT21ScopeOverrides, _t21_only(lambda d: d.is_override or d.is_shadowed)),
    (LEXT21ScopeConflicts, _t21_only(lambda d: bool(t21_problems(d)))),
)
