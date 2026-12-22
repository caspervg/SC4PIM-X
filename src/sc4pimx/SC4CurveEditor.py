"""Editor for Float32 response curves (x, y pairs), and the dialog base of the property editors."""
import math

import wx
import wx.lib.plot as wxplot

from .SC4DatTools import format_float_value
from .TablerIcons import dialog_button_sizer, icon_button


def is_curve_property(prop, prop_def):
    """Float32, variable length with an even Count, holding at least one pair."""
    if prop is None or prop_def is None or getattr(prop_def, "Type", None) != "Float32":
        return False
    try:
        count = int(getattr(prop_def, "Count", 1))
    except (TypeError, ValueError):
        return False
    size = len(getattr(prop, "values", ()))
    return count < 0 and count % 2 == 0 and size >= 2 and size % 2 == 0


def values_to_points(values):
    return [(float(values[i]), float(values[i + 1])) for i in range(0, len(values), 2)]


def points_to_value_text(points):
    return ",".join(format_float_value(float(value)) for x, y in points for value in (x, y))


def _require_finite(values):
    if not all(map(math.isfinite, values)):
        raise ValueError("Curve values must be finite numbers.")


def padded_axis_ranges(points, padding=0.08):
    def padded(values):
        _require_finite(values)
        low, high = min(values), max(values)
        span = high - low
        if not math.isfinite(span):
            raise ValueError("Curve range is too large to plot.")
        pad = span * padding if span != 0 else abs(low) * padding if low != 0 else 1.0
        return low - pad, high + pad

    return padded([point[0] for point in points]), padded([point[1] for point in points])


class ValueDialog(wx.Dialog):
    """OK/Cancel dialog whose _on_ok sets the result and calls EndModal."""

    _result = None

    def __init__(self, parent, title, resizable=False):
        wx.Dialog.__init__(self, parent, -1, title,
                           style=wx.DEFAULT_DIALOG_STYLE | (wx.RESIZE_BORDER if resizable else 0))

    def add_footer(self, sizer, border=8, sides=wx.LEFT | wx.RIGHT | wx.BOTTOM):
        sizer.Add(dialog_button_sizer(self), 0, wx.EXPAND | sides, border)
        self.Bind(wx.EVT_BUTTON, self._on_ok, id=wx.ID_OK)

    def add_buttons(self, sizer, specs):
        """A right-aligned row of icon buttons from (icon, tooltip, handler) triples."""
        row = wx.BoxSizer(wx.HORIZONTAL)
        buttons = []
        for icon, tooltip, handler in specs:
            button = icon_button(self, icon, tooltip)
            button.Bind(wx.EVT_BUTTON, handler)
            row.Add(button, 0, wx.RIGHT, 4)
            buttons.append(button)
        sizer.Add(row, 0, wx.ALIGN_RIGHT | wx.LEFT | wx.RIGHT | wx.BOTTOM, 8)
        return buttons

    def accept(self, result):
        self._result = result
        self.EndModal(wx.ID_OK)

    def fail(self, message, title):
        wx.MessageBox(message, title, wx.OK | wx.ICON_ERROR, self)

    def GetValueText(self):
        return self._result


def selected_row(list_ctrl):
    return list_ctrl.GetNextItem(-1, wx.LIST_NEXT_ALL, wx.LIST_STATE_SELECTED)


def ask(dlg, get=ValueDialog.GetValueText, parent=None):
    """Show modally and destroy; get(dlg) on OK, else None. With parent, centre on its top-level window."""
    try:
        top = None if parent is None else wx.GetTopLevelParent(parent)
        if top is None:
            dlg.CentreOnParent()
        else:
            position, outer, inner = top.GetScreenPosition(), top.GetSize(), dlg.GetSize()
            dlg.SetPosition((position.x + max(0, (outer.width - inner.width) // 2),
                             position.y + max(0, (outer.height - inner.height) // 2)))
        return get(dlg) if dlg.ShowModal() == wx.ID_OK else None
    finally:
        dlg.Destroy()


class CurveEditorDialog(ValueDialog):
    def __init__(self, parent, title, prop_name, values):
        super().__init__(parent, title, resizable=True)
        self._points = values_to_points(values)
        sizer = wx.BoxSizer(wx.VERTICAL)
        body = wx.BoxSizer(wx.HORIZONTAL)

        self.plot = wxplot.PlotCanvas(self)
        self.plot.SetInitialSize((520, 340))
        self.plot.SetEnableZoom(True)
        self.plot.SetEnableGrid(True)
        self.plot.SetUseScientificNotation(False)
        # wx.lib.plot's right-click zoom-out can overflow its tick generator, so right-click fits instead.
        self.plot.canvas.Unbind(wx.EVT_RIGHT_DOWN)
        self.plot.canvas.Bind(wx.EVT_RIGHT_DOWN, self._on_zoom_extent)
        body.Add(self.plot, 1, wx.EXPAND | wx.ALL, 6)

        side = wx.BoxSizer(wx.VERTICAL)
        side.Add(wx.StaticText(self, -1, prop_name), 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.TOP, 6)
        self.points = wx.ListCtrl(self, -1, style=wx.LC_REPORT | wx.LC_SINGLE_SEL)
        self.points.InsertColumn(0, "X", width=112)
        self.points.InsertColumn(1, "Y", width=112)
        self.points.Bind(wx.EVT_LIST_ITEM_ACTIVATED, self._on_edit_point)
        side.Add(self.points, 1, wx.EXPAND | wx.ALL, 6)
        extent = self.add_buttons(side, (
            ("plus", "Add", self._on_add), ("pencil", "Edit", self._on_edit_point),
            ("trash", "Delete", self._on_delete), ("sort-ascending", "Sort by X", self._on_sort),
            ("focus-centered", "Zoom to extent", self._on_zoom_extent)))[-1]
        extent.SetToolTip("Zoom to the full curve with padding.")
        body.Add(side, 0, wx.EXPAND | wx.ALL, 0)
        sizer.Add(body, 1, wx.EXPAND)
        self.add_footer(sizer, 6, wx.ALL)

        self.SetSizer(sizer)
        self.SetMinSize((760, 420))
        self._load_grid(self._points)
        self._refresh_plot(fit=True)
        self.Fit()

    def _load_grid(self, points):
        self.points.DeleteAllItems()
        for row, (x, y) in enumerate(points):
            self.points.InsertItem(row, format_float_value(x))
            self.points.SetItem(row, 1, format_float_value(y))

    def _read_grid(self):
        points = []
        for row in range(self.points.GetItemCount()):
            texts = [self.points.GetItemText(row, column).strip() for column in (0, 1)]
            if any(texts):
                point = (float(texts[0]), float(texts[1]))
                _require_finite(point)
                points.append(point)
        if not points:
            raise ValueError("Curve must contain at least one point.")
        return points

    def _read_grid_or_default(self):
        try:
            return self._read_grid()
        except ValueError:
            return list(self._points)

    def _refresh_plot(self, fit=False):
        points = self._read_grid_or_default()
        objects = [wxplot.PolyLine(points, colour=wx.Colour(42, 99, 181), width=2)] if len(points) > 1 else []
        objects.append(wxplot.PolyMarker(points, colour=wx.Colour(201, 68, 59), marker="circle", size=1.6))
        axes = {}
        if fit:
            try:
                axes = dict(zip(("xAxis", "yAxis"), padded_axis_ranges(points)))
            except ValueError:
                pass
        self.plot.Draw(wxplot.PlotGraphics(objects, "", "X", "Y"), **axes)

    def _on_add(self, _event):
        points = self._read_grid_or_default()
        points.append((points[-1][0] + 1.0, points[-1][1]) if points else (0.0, 0.0))
        self._load_grid(points)
        self._refresh_plot()

    def _on_delete(self, _event):
        row = selected_row(self.points)
        if row >= 0:
            self.points.DeleteItem(row)
        self._refresh_plot()

    def _on_sort(self, _event):
        self._load_grid(sorted(self._read_grid_or_default(), key=lambda point: point[0]))
        self._refresh_plot()

    def _on_zoom_extent(self, _event):
        self._refresh_plot(fit=True)

    def _on_ok(self, _event):
        try:
            points = self._read_grid()
        except ValueError as exc:
            self.fail(str(exc), "Invalid curve")
            return
        self.accept(points_to_value_text(points))

    def _on_edit_point(self, _event):
        row = selected_row(self.points)
        if row < 0:
            return
        point = ask(PointEditDialog(self, self.points.GetItemText(row, 0), self.points.GetItemText(row, 1)))
        if point is not None:
            for column, value in enumerate(point):
                self.points.SetItem(row, column, format_float_value(value))
            self._refresh_plot()


class PointEditDialog(ValueDialog):
    """Result: the (x, y) floats."""

    def __init__(self, parent, x_value, y_value):
        super().__init__(parent, "Edit point")
        sizer = wx.BoxSizer(wx.VERTICAL)
        form = wx.FlexGridSizer(2, 2, 6, 8)
        form.AddGrowableCol(1)
        self.x_text, self.y_text = wx.TextCtrl(self, -1, x_value), wx.TextCtrl(self, -1, y_value)
        for label, control in (("X", self.x_text), ("Y", self.y_text)):
            form.Add(wx.StaticText(self, -1, label), 0, wx.ALIGN_CENTER_VERTICAL)
            form.Add(control, 1, wx.EXPAND)
        sizer.Add(form, 1, wx.EXPAND | wx.ALL, 10)
        self.add_footer(sizer, 10)
        self.SetSizerAndFit(sizer)

    def _on_ok(self, _event):
        try:
            point = (float(self.x_text.GetValue()), float(self.y_text.GetValue()))
        except ValueError:
            self.fail("Enter numeric X and Y values.", "Invalid point")
            return
        if not all(map(math.isfinite, point)):
            self.fail("Enter finite numeric X and Y values.", "Invalid point")
            return
        self.accept(point)


def edit_curve_property(parent, title, prop_name, values):
    return ask(CurveEditorDialog(parent, title, prop_name, values), parent=parent)
