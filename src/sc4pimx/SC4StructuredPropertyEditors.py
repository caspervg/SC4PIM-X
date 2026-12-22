"""Editors for common building and lot property shapes; each returns comma-separated property text."""
import struct

import wx

from .SC4CurveEditor import ValueDialog, ask, selected_row
from .SC4DatTools import format_float_value, hex2str
from .translation import *

POLLUTION_VECTOR_IDS = {0x27812851, 0xAA5832F3, 0x68EE9764}
EFFECT_PAIR_IDS = {0x2781284F, 0x27812850, 0xCA5B9305}
DEMAND_PAIR_IDS = {0x27812834, 0x27812840, 0x27812841}
_INTEGER_TYPES = {"Uint32", "Sint32", "Uint8", "Sint64"}
_NUMERIC_TYPES = _INTEGER_TYPES | {"Float32"}
# keyed by Prop.typeValue
_BOOL, _FLOAT = 2816, 2304
_TYPE_BOUNDS = {256: (0, 0xFF), 768: (0, 0xFFFFFFFF), 1792: (-(2**31), 2**31 - 1), 2048: (-(2**63), 2**63 - 1)}
_TYPE_HEX_SIZE = {256: 8, 768: 32, 1792: 32, 2048: 64}


def option_items(prop_def):
    """[(value, name)] of the numeric OPTIONs, sorted by name."""
    options = getattr(prop_def, "Options", {}) or {}
    return sorted((item for item in options.items() if isinstance(item[0], int)), key=lambda item: item[1].lower())


def editor_kind(prop, prop_def):
    """"vector", "pairs", "bool", "enum", "scalar", "grid", "list" or None."""
    prop_id = int(getattr(prop, "id", 0))
    size = len(getattr(prop, "values", ()))
    prop_type = getattr(prop_def, "Type", "")
    if prop_type in ("Sint32", "Float32") and (
            prop_id in POLLUTION_VECTOR_IDS and size == 4 or prop_id in EFFECT_PAIR_IDS and size == 2):
        return "vector"
    if prop_id in DEMAND_PAIR_IDS and size >= 2 and size % 2 == 0 and prop_type == "Uint32":
        return "pairs"
    count = getattr(prop_def, "Count", 1)
    named = prop_type in _INTEGER_TYPES and bool(option_items(prop_def))
    # Variable length stays a growable list even with one value; Count=0 with one value does so only if named.
    if count <= 0 and named or count == -1 and prop_type in _NUMERIC_TYPES:
        return "list"
    if size == 1 and count <= 1:
        if prop_type == "Bool":
            return "bool"
        if named:
            return "enum"
        if prop_type in _NUMERIC_TYPES:
            return "scalar"
    if prop_type in _NUMERIC_TYPES:
        if count >= 2:
            return "grid"
        if count <= 0:
            return "list"
    return None


def demand_pairs(values):
    return [(int(values[i]), int(values[i + 1])) for i in range(0, len(values), 2)]


def demand_pairs_to_text(pairs):
    return ",".join(text for demand_id, amount in pairs for text in (hex2str(demand_id), str(int(amount))))


def option_label(prop_def, value):
    return (getattr(prop_def, "Options", {}) or {}).get(int(value)) or hex2str(int(value))


def _scalar_to_text(type_value, value, show_as_hex=True):
    if type_value == _BOOL:
        return "True" if value else "False"
    if type_value == _FLOAT:
        return "%.08f" % float(value)
    if show_as_hex:
        return hex2str(int(value), _TYPE_HEX_SIZE.get(type_value, 32), upper=True)
    return str(int(value))


def _parse_scalar(type_value, text):
    text = text.strip()
    return float(text) if type_value == _FLOAT else int(text, 0)


def _scalar_bounds(type_value, prop_def):
    """(min, max) or Nones; a declared XML range narrows the type range."""
    low, high = _TYPE_BOUNDS.get(type_value, (None, None))
    declared_low, declared_high = getattr(prop_def, "minVal", None), getattr(prop_def, "maxVal", None)
    if declared_low is not None and declared_high is not None:
        low = declared_low if low is None else max(low, declared_low)
        high = declared_high if high is None else min(high, declared_high)
    return low, high


def _parse_checked(type_value, prop_def, text):
    """(value, None) or (None, error message)."""
    try:
        value = _parse_scalar(type_value, text)
    except ValueError:
        return None, propEditInvalidNumber
    low, high = _scalar_bounds(type_value, prop_def)
    if low is not None and high is not None and not low <= value <= high:
        return None, propEditRangeError % (low, high)
    return value, None


def _conversion_text(type_value, value):
    """A float with its raw bits, or an integer with its hex form."""
    if type_value == _FLOAT:
        bits = struct.unpack("<I", struct.pack("<f", float(value)))[0]
        return propEditFloatRaw % (format_float_value(float(value)), bits)
    return propEditIntConv % (hex2str(int(value), _TYPE_HEX_SIZE.get(type_value, 32), upper=True), int(value))


def _monospace_font(base_font):
    try:
        available = set(wx.FontEnumerator.GetFacenames())
    except Exception:
        available = set()
    args = (base_font.GetPointSize(), wx.FONTFAMILY_TELETYPE, wx.FONTSTYLE_NORMAL, wx.FONTWEIGHT_NORMAL)
    for name in ("Consolas", "Cascadia Mono", "Courier New"):
        if name in available:
            return wx.Font(*args, faceName=name)
    return wx.Font(*args)


def _gray_text(parent, text):
    label = wx.StaticText(parent, -1, text)
    label.SetForegroundColour(wx.SystemSettings.GetColour(wx.SYS_COLOUR_GRAYTEXT))
    return label


def _form(dialog, rows):
    """Two-column label/control grid."""
    form = wx.FlexGridSizer(len(rows), 2, 6, 8)
    form.AddGrowableCol(1)
    for label, control in rows:
        form.Add(wx.StaticText(dialog, -1, label), 0, wx.ALIGN_CENTER_VERTICAL)
        form.Add(control, 1, wx.EXPAND)
    return form


class _PropertyDialog(ValueDialog):
    def __init__(self, parent, title, heading=None, resizable=False):
        super().__init__(parent, title, resizable)
        self.sizer = wx.BoxSizer(wx.VERTICAL)
        if heading is not None:
            self.sizer.Add(wx.StaticText(self, -1, heading), 0, wx.EXPAND | wx.ALL, 8)

    def finish(self, border=8, min_size=None):
        self.add_footer(self.sizer, border)
        if min_size is None:
            self.SetSizerAndFit(self.sizer)
        else:
            self.SetMinSize(min_size)
            self.SetSizer(self.sizer)
            self._refresh()
            self.Fit()


class VectorEditorDialog(_PropertyDialog):
    def __init__(self, parent, title, prop_name, values, prop_def):
        super().__init__(parent, title, prop_name)
        self._is_float = getattr(prop_def, "Type", "") == "Float32"
        options = getattr(prop_def, "Options", {}) or {}
        self.controls = [
            wx.TextCtrl(self, -1, format_float_value(float(v)) if self._is_float else str(int(v))) for v in values]
        labels = [options.get("COL:%d" % i, "Value %d" % (i + 1)) for i in range(len(values))]
        self.sizer.Add(_form(self, list(zip(labels, self.controls))), 1, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 8)
        self.finish()

    def _on_ok(self, _event):
        try:
            texts = [control.GetValue().strip() for control in self.controls]
            values = [format_float_value(float(t)) if self._is_float else str(int(t, 0)) for t in texts]
        except ValueError:
            self.fail("Enter valid numeric values.", "Invalid values")
            return
        self.accept(",".join(values))


class _RowsDialog(_PropertyDialog):
    """A list of self._values with edit/add/delete/move; subclasses give _cells(row, value) and _prompt(value)."""

    def add_list(self, columns, buttons):
        self.list = wx.ListCtrl(self, -1, style=wx.LC_REPORT | wx.LC_SINGLE_SEL)
        for index, (label, width) in enumerate(columns):
            self.list.InsertColumn(index, label, width=width)
        self.list.Bind(wx.EVT_LIST_ITEM_ACTIVATED, self._on_edit)
        self.sizer.Add(self.list, 1, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 8)
        specs = {
            "add": ("plus", propEditListAdd, self._on_add),
            "edit": ("pencil", propEditListEdit, self._on_edit),
            "delete": ("trash", propEditListDelete, self._on_delete),
            "up": ("arrow-up", propEditListUp, lambda _event: self._move(-1)),
            "down": ("arrow-down", propEditListDown, lambda _event: self._move(1)),
        }
        self.add_buttons(self.sizer, [specs[name] for name in buttons])

    def _refresh(self, selected=None):
        self.list.DeleteAllItems()
        for row, value in enumerate(self._values):
            first, *rest = self._cells(row, value)
            self.list.InsertItem(row, first)
            for column, text in enumerate(rest, 1):
                self.list.SetItem(row, column, text)
        if selected is not None and 0 <= selected < self.list.GetItemCount():
            self.list.Select(selected)
            self.list.Focus(selected)

    def _on_edit(self, _event):
        row = selected_row(self.list)
        if row < 0:
            return
        value = self._prompt(self._values[row])
        if value is not None:
            self._values[row] = value
            self._refresh(row)

    def _on_add(self, _event):
        value = self._prompt(None)
        if value is not None:
            self._values.append(value)
            self._refresh(len(self._values) - 1)

    def _on_delete(self, _event):
        row = selected_row(self.list)
        if row >= 0:
            del self._values[row]
            self._refresh(min(row, len(self._values) - 1))

    def _move(self, step):
        row = selected_row(self.list)
        if row >= 0 and 0 <= row + step < len(self._values):
            self._values[row], self._values[row + step] = self._values[row + step], self._values[row]
            self._refresh(row + step)


class DemandPairEditorDialog(_RowsDialog):
    def __init__(self, parent, title, prop_name, values, prop_def):
        super().__init__(parent, title, prop_name, resizable=True)
        self._prop_def = prop_def
        self._values = demand_pairs(values)
        self.add_list(((propEditDemandColType, 150), (propEditDemandColId, 95), (propEditDemandColAmount, 85)),
                      ("add", "edit", "delete", "up", "down"))
        self.finish(min_size=(420, 320))

    def _cells(self, _row, pair):
        return option_label(self._prop_def, pair[0]), hex2str(pair[0]), str(pair[1])

    def _prompt(self, pair):
        if pair is None:
            items = option_items(self._prop_def)
            pair = (items[0][0] if items else 0, 0)
        return ask(DemandPairDialog(self, self._prop_def, *pair), DemandPairDialog.GetPair)

    def _on_ok(self, _event):
        if not self._values:
            self.fail(propEditDemandEmpty, propEditInvalidTitle)
            return
        self.accept(demand_pairs_to_text(self._values))


class DemandPairDialog(_PropertyDialog):
    def __init__(self, parent, prop_def, demand_id, amount):
        super().__init__(parent, propEditDemandPairTitle)
        self._items = option_items(prop_def)
        self.choice = wx.Choice(self, -1, choices=[name for _, name in self._items])
        self.id_text = wx.TextCtrl(self, -1, hex2str(demand_id))
        self.amount_text = wx.TextCtrl(self, -1, str(int(amount)))
        self.sizer.Add(_form(self, ((propEditDemandKnownType, self.choice), (propEditDemandColId, self.id_text),
                                    (propEditDemandColAmount, self.amount_text))), 1, wx.EXPAND | wx.ALL, 10)
        for index, (value, _) in enumerate(self._items):
            if value == int(demand_id):
                self.choice.SetSelection(index)
                break
        self.choice.Bind(wx.EVT_CHOICE, self._on_choice)
        self.finish(10)

    def GetPair(self):
        return self._result

    def _on_choice(self, _event):
        selection = self.choice.GetSelection()
        if selection >= 0:
            self.id_text.SetValue(hex2str(self._items[selection][0]))

    def _on_ok(self, _event):
        try:
            demand_id, amount = (int(c.GetValue().strip(), 0) for c in (self.id_text, self.amount_text))
        except ValueError:
            self.fail(propEditDemandInvalidInteger, propEditDemandInvalidPairTitle)
            return
        for value, message in ((demand_id, propEditDemandIdRange), (amount, propEditDemandAmountRange)):
            if not 0 <= value <= 0xFFFFFFFF:
                self.fail(message, propEditDemandInvalidPairTitle)
                return
        self.accept((demand_id, amount))


class SingleValuePropertyDialog(_PropertyDialog):
    """Checkbox for "bool", editable combo of OPTIONs for "enum" (raw values allowed), else a text field."""

    def __init__(self, parent, title, prop, prop_def, kind):
        super().__init__(parent, title, getattr(prop_def, "Name", "") or title)
        self._kind, self._prop_def = kind, prop_def
        self._type_value = int(getattr(prop, "typeValue", 0))
        self._show_as_hex = bool(getattr(prop_def, "ShowAsHex", True))
        items = option_items(prop_def)
        self._value_by_label = {label: value for value, label in items}
        mono = _monospace_font(self.GetFont())
        current = prop.values[0]
        if kind == "bool":
            self._control = wx.CheckBox(self, -1, propEditBoolCheckbox)
            self._control.SetValue(bool(current))
        elif kind == "enum":
            self._control = wx.ComboBox(self, -1, choices=[label for _, label in items], style=wx.CB_DROPDOWN)
            known = next((label for value, label in items if value == int(current)), None)
            self._control.SetValue(known if known is not None else self._fmt(current))
        else:
            self._control = wx.TextCtrl(self, -1, self._fmt(current))
            if self._show_as_hex:
                self._control.SetFont(mono)
        self.sizer.Add(self._control, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 8)

        hint = ""
        if kind == "enum":
            hint = propEditEnumHint
        elif kind == "scalar":
            low, high = _scalar_bounds(self._type_value, prop_def)
            if low is not None and high is not None:
                hint = propEditRangeError % (low, high)
        if hint:
            self.sizer.Add(_gray_text(self, hint), 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 8)
        self._conv_label = None
        if kind != "bool":
            self._conv_label = _gray_text(self, "")
            self._conv_label.SetFont(mono)
            self.sizer.Add(self._conv_label, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 8)
            self._control.Bind(wx.EVT_TEXT, self._on_value_changed)
            self._update_conversion()
        self.finish()

    def _fmt(self, value):
        return _scalar_to_text(self._type_value, value, self._show_as_hex)

    def _resolve_value(self, text):
        """The number meant by the text (an option label in "enum" mode), or raise ValueError."""
        text = text.strip()
        if self._kind == "enum" and text in self._value_by_label:
            return self._value_by_label[text]
        return _parse_scalar(self._type_value, text)

    def _on_value_changed(self, event):
        self._update_conversion()
        event.Skip()

    def _update_conversion(self):
        if self._conv_label is None:
            return
        try:
            value = self._resolve_value(self._control.GetValue())
        except ValueError:
            self._conv_label.SetLabel("")
        else:
            self._conv_label.SetLabel(_conversion_text(self._type_value, value))

    def _on_ok(self, _event):
        if self._kind == "bool":
            self.accept(_scalar_to_text(self._type_value, self._control.GetValue()))
            return
        try:
            value = self._resolve_value(self._control.GetValue())
        except ValueError:
            self.fail(propEditInvalidNumber, propEditInvalidTitle)
            return
        low, high = _scalar_bounds(self._type_value, self._prop_def)
        if low is not None and high is not None and not low <= value <= high:
            self.fail(propEditRangeError % (low, high), propEditInvalidTitle)
            return
        self.accept(self._fmt(value))


class TablePropertyDialog(_RowsDialog):
    """Fixed arrays get one labelled row per value; variable ones are indexed and growable.

    The raw comma-separated field is what OK reads.
    """

    def __init__(self, parent, title, prop, prop_def, variable):
        super().__init__(parent, title, getattr(prop_def, "Name", "") or title, resizable=True)
        self._type_value = int(getattr(prop, "typeValue", 0))
        self._prop_def = prop_def
        self._show_as_hex = bool(getattr(prop_def, "ShowAsHex", True))
        self._variable = variable
        mono = _monospace_font(self.GetFont())
        self._values = list(prop.values)
        self._labels = self._expected_n = None
        if not variable:
            size = max(int(getattr(prop_def, "Count", len(self._values))), len(self._values), 1)
            self._values += [0] * (size - len(self._values))
            options = getattr(prop_def, "Options", {}) or {}
            cols = [options.get("COL:%d" % i) for i in range(size)]
            if size == 3 and not any(c is not None for c in cols):
                self._labels = [propEditTgiType, propEditTgiGroup, propEditTgiInstance]
            else:
                self._labels = [c or propEditValueN % (i + 1) for i, c in enumerate(cols)]
            self._expected_n = size
        first = (propEditListColIndex, 48) if variable else (propEditListColField, 130)
        self.add_list((first, (propEditListColValue, 220)),
                      ("edit", "add", "delete", "up", "down") if variable else ("edit",))
        self.list.SetFont(mono)
        self.sizer.Add(wx.StaticText(self, -1, propEditRawLabel), 0, wx.LEFT | wx.RIGHT, 8)
        self.raw = wx.TextCtrl(self, -1, "", style=wx.TE_MULTILINE)
        self.raw.SetFont(mono)
        self.raw.SetMinSize((-1, 48))
        self.raw.Bind(wx.EVT_KILL_FOCUS, self._on_raw_focus)
        self.sizer.Add(self.raw, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 8)
        self.finish(min_size=(360, 320))

    def _fmt(self, value):
        return _scalar_to_text(self._type_value, value, self._show_as_hex)

    def _cells(self, row, value):
        if self._variable:
            label = str(row + 1)
        else:
            label = self._labels[row] if row < len(self._labels) else propEditValueN % (row + 1)
        return label, self._fmt(value)

    def _refresh(self, selected=None, sync_raw=True):
        super()._refresh(selected)
        if sync_raw:  # off while the user's own raw text is the source
            self.raw.SetValue(",".join(map(self._fmt, self._values)))

    def _parse_raw(self):
        """(values, None) or (None, error message)."""
        text = self.raw.GetValue().strip()
        values = []
        for token in text.split(",") if text else ():
            value, error = _parse_checked(self._type_value, self._prop_def, token.strip())
            if error:
                return None, error
            values.append(value)
        return values, None

    def _on_raw_focus(self, event):
        event.Skip()
        values, error = self._parse_raw()
        if error is None and values != self._values:
            self._values = values
            self._refresh(sync_raw=False)

    def _prompt(self, value):
        return ask(NumberEntryDialog(self, self._prop_def, self._type_value, self._show_as_hex,
                                     0 if value is None else value), NumberEntryDialog.GetValue)

    def _on_ok(self, _event):
        values, error = self._parse_raw()
        if not error and self._variable and not values:
            error = propEditListEmpty
        elif not error and not self._variable and len(values) != self._expected_n:
            error = propEditCountMismatch % self._expected_n
        if error:
            self.fail(error, propEditInvalidTitle)
            return
        self.accept(",".join(map(self._fmt, values)))


class NumberEntryDialog(_PropertyDialog):
    def __init__(self, parent, prop_def, type_value, show_as_hex, value):
        super().__init__(parent, propEditEntryTitle)
        self._prop_def, self._type_value = prop_def, type_value
        items = option_items(prop_def)
        self._value_by_label = {label: v for v, label in items}
        text = _scalar_to_text(type_value, value, show_as_hex)
        if items:
            known = next((label for v, label in items if v == int(value)), None)
            self.text = wx.ComboBox(self, -1, known if known is not None else text,
                                    choices=[label for _, label in items], style=wx.CB_DROPDOWN)
        else:
            self.text = wx.TextCtrl(self, -1, text, style=wx.TE_PROCESS_ENTER)
        if show_as_hex:
            self.text.SetFont(_monospace_font(self.GetFont()))
        self.text.Bind(wx.EVT_TEXT_ENTER, self._on_ok)
        self.sizer.Add(self.text, 0, wx.EXPAND | wx.ALL, 10)
        self.finish(10)
        self.text.SetFocus()
        self.text.SelectAll()

    def GetValue(self):
        return self._result

    def _on_ok(self, _event):
        text = self.text.GetValue().strip()
        if text in self._value_by_label:
            self.accept(self._value_by_label[text])
            return
        value, error = _parse_checked(self._type_value, self._prop_def, text)
        if error:
            self.fail(error, propEditInvalidTitle)
            return
        self.accept(value)


def edit_structured_property(parent, title, prop, prop_def):
    """The new property text, or None when cancelled or there is no structured editor."""
    kind = editor_kind(prop, prop_def)
    if kind in ("vector", "pairs"):
        cls = VectorEditorDialog if kind == "vector" else DemandPairEditorDialog
        dlg = cls(parent, title, getattr(prop_def, "Name", title), prop.values, prop_def)
    elif kind in ("bool", "enum", "scalar"):
        dlg = SingleValuePropertyDialog(parent, title, prop, prop_def, kind)
    elif kind in ("grid", "list"):
        dlg = TablePropertyDialog(parent, title, prop, prop_def, variable=kind == "list")
    else:
        return None
    return ask(dlg, parent=parent)
