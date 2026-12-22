"""Menu icon composition (PIL) and the icon maker dialogs."""
import random
from dataclasses import dataclass, replace
from functools import lru_cache

import wx
import wx.lib.filebrowsebutton as filebrowse
from PIL import Image, ImageColor, ImageDraw, ImageOps
from PIL.Image import Resampling

from . import UITheme
from .paths import asset_path
from .TablerIcons import dialog_button_sizer, load_svg_bundle, set_button_icon
from .translation import *  # noqa: F401,F403


def compose_lot_icon(image):
    """176x44 four-state SC4 building icon: the picture at 44x44, tiled and masked into the shipped template."""
    image = image.convert("RGB").resize((44, 44), Resampling.BICUBIC)
    template = Image.open(asset_path("templates", "IconTpl.png"))
    mask = Image.open(asset_path("templates", "IconMaskTpl.png")).convert("L")
    icon = Image.new("RGBA", (44 * 4, 44))
    for cell in range(4):
        icon.paste(image, (44 * cell, 0))
    return Image.composite(icon, template, mask)


SUBMENU_ICON_TEMPLATES = (
    ("folder_blue", (66, 133, 199)),
    ("folder_green", (76, 163, 90)),
    ("folder_orange", (219, 138, 45)),
    ("folder_purple", (140, 90, 199)),
    ("folder_red", (196, 68, 68)),
    ("folder_grey", (120, 120, 120)),
)

# The order matches LEXTemplateIconStyleNames.
ICON_STYLES = ("folder", "solid", "gradient", "diagonal", "radial", "circle", "ring", "rounded", "plate",
               "bevel", "stripes", "banner")
(ICON_STYLE_FOLDER, ICON_STYLE_SOLID, ICON_STYLE_GRADIENT, ICON_STYLE_DIAGONAL, ICON_STYLE_RADIAL,
 ICON_STYLE_CIRCLE, ICON_STYLE_RING, ICON_STYLE_ROUNDED, ICON_STYLE_PLATE, ICON_STYLE_BEVEL, ICON_STYLE_STRIPES,
 ICON_STYLE_BANNER) = ICON_STYLES
# (name, style, colour, accent); the order matches LEXTemplateIconPresetNames.
ICON_PRESETS = (
    ("parks", ICON_STYLE_CIRCLE, (76, 163, 90), None),
    ("transit", ICON_STYLE_PLATE, (52, 108, 168), None),
    ("utility", ICON_STYLE_BEVEL, (219, 138, 45), None),
    ("civic", ICON_STYLE_ROUNDED, (140, 90, 199), None),
    ("landmark", ICON_STYLE_RADIAL, (196, 68, 68), (90, 20, 20)),
    ("industry", ICON_STYLE_STRIPES, (120, 120, 120), (86, 86, 86)),
    ("folder", ICON_STYLE_FOLDER, (66, 133, 199), None),
    ("night", ICON_STYLE_RING, (232, 232, 232), (32, 36, 48)),
    ("banner", ICON_STYLE_BANNER, (44, 128, 120), None),
)

LAYER_GLYPH = "glyph"
LAYER_TEXT = "text"
MAX_TEMPLATE_GLYPHS = 4
MAX_ICON_LAYERS = 8
_DEFAULT_COLOUR = SUBMENU_ICON_TEMPLATES[0][1]


def _shade(colour, factor):
    return tuple(min(255, int(c * factor)) for c in colour[:3])


def _blend(start, end, position):
    return tuple(int(a + (b - a) * position) for a, b in zip(start[:3], end[:3]))


def default_accent_colour(colour):
    return _shade(colour, 0.55)


def _contrast_colour(colour):
    r, g, b = colour[:3]
    return "#FFFFFF" if 0.299 * r + 0.587 * g + 0.114 * b < 140 else "#1A1A1A"


def _inset_box(size, inset):
    return inset, inset, size - inset - 1, size - inset - 1


def _draw_background(draw, style, size, colour, accent):
    if style == ICON_STYLE_GRADIENT:
        for y in range(size):
            draw.line(((0, y), (size, y)), fill=_blend(colour, accent, y / max(1, size - 1)))
    elif style == ICON_STYLE_DIAGONAL:
        span = max(1, 2 * size - 2)
        for offset in range(2 * size):
            draw.line(((offset, 0), (0, offset)), fill=_blend(colour, accent, offset / span))
    elif style == ICON_STYLE_RADIAL:
        steps = max(1, size // 2)
        for step in range(steps, 0, -1):
            inset = (steps - step) * (size / 2 / steps)
            draw.ellipse(_inset_box(size, inset), fill=_blend(accent, colour, step / steps))
    elif style == ICON_STYLE_CIRCLE:
        draw.ellipse(_inset_box(size, int(size * 0.06)), fill=colour)
    elif style == ICON_STYLE_RING:
        draw.ellipse(_inset_box(size, int(size * 0.1)), outline=colour, width=max(2, int(size * 0.09)))
    elif style == ICON_STYLE_ROUNDED:
        draw.rounded_rectangle(_inset_box(size, int(size * 0.08)), radius=max(2, int(size * 0.22)), fill=colour)
    elif style == ICON_STYLE_BEVEL:
        edge = max(2, int(size * 0.09))
        inner = size - edge
        draw.polygon([(0, 0), (size, 0), (inner, edge), (edge, edge), (edge, inner), (0, size)],
                     fill=_shade(colour, 1.3))
        draw.polygon([(size, size), (0, size), (edge, inner), (inner, inner), (inner, edge), (size, 0)],
                     fill=_shade(colour, 0.7))
    elif style == ICON_STYLE_STRIPES:
        step = max(3, int(size * 0.14))
        for offset in range(-size, 2 * size, step * 2):
            draw.polygon([(offset, 0), (offset + step, 0), (offset + step - size, size), (offset - size, size)],
                         fill=accent)
    elif style == ICON_STYLE_BANNER:
        draw.rectangle((0, int(size * 0.68), size, size), fill=accent)
    elif style == ICON_STYLE_PLATE:
        draw.rectangle((0, 0, size, int(size * 0.45)), fill=_shade(colour, 1.18))
    elif style != ICON_STYLE_SOLID:  # folder, also for unknown styles
        fill = _shade(colour, 0.85)
        left, top = int(size * 0.1), int(size * 0.12)
        draw.rectangle((int(size * 0.08), int(size * 0.2), size - int(size * 0.08), size - int(size * 0.14)),
                       fill=fill)
        draw.rectangle((left, top, left + int(size * 0.45), top + int(size * 0.14)), fill=fill)


def generate_template_icon_source(colour, size=44, style=ICON_STYLE_FOLDER, accent=None, border=False):
    """size x size RGB background, not yet run through compose_lot_icon."""
    colour = tuple(colour[:3])
    accent = tuple(accent[:3]) if accent else default_accent_colour(colour)
    on_accent = style in (ICON_STYLE_RADIAL, ICON_STYLE_CIRCLE, ICON_STYLE_RING, ICON_STYLE_ROUNDED)
    image = Image.new("RGB", (size, size), accent if on_accent else colour)
    draw = ImageDraw.Draw(image)
    _draw_background(draw, style, size, colour, accent)
    if border:
        draw.rectangle((0, 0, size - 1, size - 1), outline=_contrast_colour(colour), width=max(1, int(size / 22)))
    return image


_GLYPH_DIR = asset_path("vendor", "tabler-icons-full", "svg")


@lru_cache(maxsize=1)
def list_tabler_icon_names():
    """Stems of the full Tabler set (the picker searches it, unlike the curated set of the buttons)."""
    return tuple(sorted(p.stem for p in _GLYPH_DIR.glob("*.svg")))


@lru_cache(maxsize=4096)
def _glyph_bitmap(name, size, colour):
    return load_svg_bundle(_GLYPH_DIR / (name + ".svg"), size, colour).GetBitmap(wx.Size(size, size))


def _wx_bitmap_to_pil(bitmap):
    source = bitmap.ConvertToImage()
    size = (source.GetWidth(), source.GetHeight())
    image = Image.frombytes("RGB", size, bytes(source.GetData())).convert("RGBA")
    if source.HasAlpha():
        image.putalpha(Image.frombytes("L", size, bytes(source.GetAlpha())))
    return image


def _pil_to_bitmap(image):
    result = wx.Image(*image.size)
    result.SetData(image.convert("RGB").tobytes())
    return result.ConvertToBitmap()


# by glyph count: centres as fractions of the icon, and glyph size as a fraction of it
_GLYPH_LAYOUTS = {
    1: [(0.5, 0.5)],
    2: [(0.28, 0.5), (0.72, 0.5)],
    3: [(0.5, 0.28), (0.28, 0.72), (0.72, 0.72)],
    4: [(0.28, 0.28), (0.72, 0.28), (0.28, 0.72), (0.72, 0.72)],
}
_GLYPH_SCALE = {1: 0.5, 2: 0.34, 3: 0.3, 4: 0.26}


def glyph_layout(count, size, scale=1.0):
    """(positions, glyph size in px) for `count` glyphs on a `size` px icon."""
    count = max(1, min(count, MAX_TEMPLATE_GLYPHS))
    base = _GLYPH_SCALE[count] * max(0.25, min(float(scale), 2.5))
    return _GLYPH_LAYOUTS[count], max(6, min(int(size * base), size))


@dataclass(frozen=True)
class IconLayer:
    """A glyph or text; x/y are its centre as a fraction of the icon, colour None picks a contrasting ink."""

    kind: str = LAYER_GLYPH
    value: str = ""
    colour: tuple = None
    x: float = 0.5
    y: float = 0.5
    scale: float = 1.0
    font: str = None
    bold: bool = False
    italic: bool = False

    @property
    def label(self):
        return self.value or ("?" if self.kind == LAYER_GLYPH else '""')

    def moved(self, x, y):
        return replace(self, x=min(1.0, max(0.0, x)), y=min(1.0, max(0.0, y)))


def glyph_layers(icon_names, scale=1.0):
    names = [name for name in icon_names if name][:MAX_TEMPLATE_GLYPHS]
    if not names:
        return ()
    factor = _GLYPH_SCALE[len(names)] / _GLYPH_SCALE[1] * scale
    return tuple(IconLayer(value=name, x=x, y=y, scale=factor)
                 for name, (x, y) in zip(names, _GLYPH_LAYOUTS[len(names)]))


def _text_layer_image(layer, pixel_size, ink):
    """Tight RGBA text, or None when blank.

    Drawn black on white into a mask: transparent DCs behave differently per platform.
    """
    text = layer.value or ""
    if not text.strip():
        return None
    font = wx.Font(wx.FontInfo(max(4, int(pixel_size))).FaceName(layer.font or "")
                   .Bold(bool(layer.bold)).Italic(bool(layer.italic)))
    measure = wx.MemoryDC()
    measure.SetFont(font)
    width, height = measure.GetTextExtent(text)
    measure.SelectObject(wx.NullBitmap)
    if width <= 0 or height <= 0:
        return None
    bitmap = wx.Bitmap(width, height)
    dc = wx.MemoryDC(bitmap)
    dc.SetBackground(wx.Brush(wx.Colour(255, 255, 255)))
    dc.Clear()
    dc.SetFont(font)
    dc.SetTextForeground(wx.Colour(0, 0, 0))
    dc.DrawText(text, 0, 0)
    dc.SelectObject(wx.NullBitmap)
    image = Image.new("RGBA", (width, height), ImageColor.getrgb(ink) + (0,))
    image.putalpha(ImageOps.invert(_wx_bitmap_to_pil(bitmap).convert("L")))
    return image


def _layer_image(layer, size, background):
    ink = _contrast_colour(background) if layer.colour is None else "#%02X%02X%02X" % tuple(layer.colour[:3])
    scale = max(0.1, min(float(layer.scale), 3.0))
    if layer.kind == LAYER_TEXT:
        return _text_layer_image(layer, size * 0.45 * scale, ink)
    glyph_size = max(6, min(int(size * _GLYPH_SCALE[1] * scale), size * 3))
    try:
        return _wx_bitmap_to_pil(_glyph_bitmap(layer.value, glyph_size, ink))
    except Exception:
        return None


def render_icon(layers, colour, size=44, style=ICON_STYLE_FOLDER, accent=None, border=False):
    """(RGB image, boxes): per layer (index, x0, y0, x1, y1) in pixels, or None when it draws nothing."""
    base = generate_template_icon_source(colour, size, style=style, accent=accent, border=border).convert("RGBA")
    boxes = []
    for index, layer in enumerate(layers or ()):
        image = _layer_image(layer, size, colour)
        if image is None:
            boxes.append(None)
            continue
        width, height = image.size
        x, y = int(size * layer.x - width / 2), int(size * layer.y - height / 2)
        base.alpha_composite(image, (x, y))
        boxes.append((index, x, y, x + width, y + height))
    return base.convert("RGB"), boxes


def compose_icon(layers, colour, size=44, style=ICON_STYLE_FOLDER, accent=None, border=False):
    return render_icon(layers, colour, size, style=style, accent=accent, border=border)[0]


def compose_template_icon(icon_names, colour, size=44, style=ICON_STYLE_FOLDER, accent=None, glyph_colour=None,
                          glyph_scale=1.0, border=False):
    layers = tuple(replace(layer, colour=glyph_colour) for layer in glyph_layers(icon_names, glyph_scale))
    return compose_icon(layers, colour, size, style=style, accent=accent, border=border)


@dataclass(frozen=True)
class TemplateIconSettings:
    layers: tuple = ()
    colour: tuple = _DEFAULT_COLOUR
    accent: tuple = None
    style: str = ICON_STYLE_FOLDER
    border: bool = False

    def render(self, size=44):
        return compose_icon(self.layers, self.colour, size, style=self.style, accent=self.accent,
                            border=self.border)

    @classmethod
    def from_icons(cls, icon_names, colour=_DEFAULT_COLOUR, **kwargs):
        return cls(layers=glyph_layers(icon_names), colour=colour, **kwargs)


class IconPreviewCanvas(wx.Panel):
    """Zoomed preview whose layers can be dragged."""

    def __init__(self, parent, scale=5, on_move=None, on_select=None):
        side = 44 * scale
        wx.Panel.__init__(self, parent, -1, size=(side, side), style=wx.BORDER_SIMPLE)
        self.scale = scale
        self.on_move = on_move
        self.on_select = on_select
        self._bitmap = None
        self._boxes = []
        self._selected = -1
        self._drag = None
        self.SetMinSize((side, side))
        self.Bind(wx.EVT_PAINT, self._on_paint)
        self.Bind(wx.EVT_LEFT_DOWN, self._on_down)
        self.Bind(wx.EVT_LEFT_UP, lambda _evt: self._end_drag())
        self.Bind(wx.EVT_MOTION, self._on_motion)
        self.Bind(wx.EVT_MOUSE_CAPTURE_LOST, lambda _evt: self._end_drag())

    def SetIcon(self, image, boxes, selected=-1):
        self._bitmap = _pil_to_bitmap(image.resize((44 * self.scale, 44 * self.scale), Resampling.NEAREST))
        self._boxes = [box for box in boxes if box is not None]
        self._selected = selected
        self.Refresh()

    def _on_paint(self, _event):
        dc = wx.PaintDC(self)
        if self._bitmap is None:
            return
        dc.DrawBitmap(self._bitmap, 0, 0)
        for index, x0, y0, x1, y1 in self._boxes:
            if index == self._selected:
                dc.SetPen(wx.Pen(wx.Colour(255, 255, 255), 1, wx.PENSTYLE_SHORT_DASH))
                dc.SetBrush(wx.TRANSPARENT_BRUSH)
                s = self.scale
                dc.DrawRectangle(x0 * s, y0 * s, (x1 - x0) * s, (y1 - y0) * s)

    def _on_down(self, event):
        position = event.GetPosition()
        x, y = position.x / self.scale, position.y / self.scale
        for index, x0, y0, x1, y1 in reversed(self._boxes):  # topmost first
            if x0 <= x <= x1 and y0 <= y <= y1:
                self._selected = self._drag = index
                if not self.HasCapture():
                    self.CaptureMouse()
                if self.on_select:
                    self.on_select(index)
                self.Refresh()
                return

    def _on_motion(self, event):
        if self._drag is None or not event.Dragging():
            return
        position = event.GetPosition()
        if self.on_move:
            side = 44.0 * self.scale
            self.on_move(self._drag, position.x / side, position.y / side)

    def _end_drag(self):
        self._drag = None
        if self.HasCapture():
            self.ReleaseMouse()


@lru_cache(maxsize=1)
def _installed_font_names():
    try:
        # "@" faces are the sideways vertical-writing variants on Windows.
        faces = [name for name in wx.FontEnumerator.GetFacenames() if not name.startswith("@")]
    except Exception:
        faces = []
    return tuple(sorted(set(faces)))


@lru_cache(maxsize=1)
def _default_font_name():
    available = _installed_font_names()
    for preferred in ("Arial", "Segoe UI", "Tahoma", "Verdana", "DejaVu Sans"):
        if preferred in available:
            return preferred
    return available[0] if available else None


@lru_cache(maxsize=1)
def _starter_gallery_names():
    """The curated subset shown before the user searches."""
    curated = asset_path("vendor", "tabler-icons", "svg")
    available = set(list_tabler_icon_names())
    if not curated.is_dir():
        return tuple(sorted(available)[:120])
    return tuple(sorted(p.stem for p in curated.glob("*.svg") if p.stem in available))


def _row(*items):
    """Horizontal sizer of (window or sizer, proportion, flags, border) tuples."""
    sizer = wx.BoxSizer(wx.HORIZONTAL)
    for item in items:
        sizer.Add(*item)
    return sizer


def _form(parent, rows):
    """Two-column grid; a row is (label or None, window or sizer, proportion)."""
    grid = wx.FlexGridSizer(cols=2, vgap=6, hgap=8)
    grid.AddGrowableCol(1)
    for label, item, proportion in rows:
        if label is None:
            grid.AddSpacer(0)
        else:
            grid.Add(wx.StaticText(parent, label=label), 0, wx.ALIGN_CENTER_VERTICAL)
        grid.Add(item, proportion, wx.EXPAND if proportion else 0)
    return grid


def _on(control, event, action):
    control.Bind(event, lambda _evt: action())


class TemplateIconDialog(wx.Dialog):
    """Icon editor: a background plus movable glyph and text layers."""

    _GALLERY_ICON_SIZE = 28
    _GALLERY_LIMIT = 150

    def __init__(self, parent, initial_colour=_DEFAULT_COLOUR, settings=None):
        wx.Dialog.__init__(self, parent, -1, LEXTemplateIconDialogTitle,
                           style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER)
        UITheme.apply_app_icon(self)
        settings = settings or TemplateIconSettings(colour=tuple(initial_colour))
        self._names = list_tabler_icon_names()
        self._layers = list(settings.layers)
        self._selected = 0 if self._layers else -1
        self._gallery_names = []
        self._updating = False
        columns = _row((self._build_gallery(), 1, wx.EXPAND | wx.ALL, 8),
                       (self._build_canvas(settings), 0, wx.EXPAND | wx.TOP | wx.BOTTOM, 8),
                       (self._build_layers(), 0, wx.EXPAND | wx.ALL, 8))
        outer = wx.BoxSizer(wx.VERTICAL)
        outer.Add(columns, 1, wx.EXPAND)
        outer.Add(dialog_button_sizer(self), 0, wx.EXPAND | wx.ALL, 10)
        self.SetSizerAndFit(outer)
        self.SetMinSize((1040, 640))
        self.CentreOnParent()
        self._refresh_gallery()
        self._refresh_layer_list()
        self._update_preview()

    def _build_gallery(self):
        column = wx.BoxSizer(wx.VERTICAL)
        self.search = wx.SearchCtrl(self, -1, style=wx.TE_PROCESS_ENTER)
        self.search.SetDescriptiveText(LEXTemplateIconSearchHint)
        self.search.ShowCancelButton(True)
        column.Add(self.search, 0, wx.EXPAND | wx.BOTTOM, 6)
        self.gallery = wx.ListCtrl(self, -1, style=wx.LC_ICON | wx.LC_SINGLE_SEL | wx.LC_AUTOARRANGE)
        self.gallery.SetMinSize((300, 380))
        column.Add(self.gallery, 1, wx.EXPAND)
        self.galleryStatus = wx.StaticText(self, -1, "")
        column.Add(self.galleryStatus, 0, wx.TOP, 4)
        self.addGlyphButton = wx.Button(self, -1, LEXTemplateIconAddIcon)
        set_button_icon(self.addGlyphButton, "plus")
        self.addTextButton = wx.Button(self, -1, LEXTemplateIconAddText)
        column.Add(_row((self.addGlyphButton, 0, wx.RIGHT, 4), (self.addTextButton, 0)), 0, wx.TOP, 6)

        _on(self.search, wx.EVT_TEXT, self._refresh_gallery)
        self.search.Bind(wx.EVT_SEARCHCTRL_CANCEL_BTN, self._on_search_cancel)
        _on(self.gallery, wx.EVT_LIST_ITEM_ACTIVATED, self._add_glyph_layer)
        _on(self.addGlyphButton, wx.EVT_BUTTON, self._add_glyph_layer)
        _on(self.addTextButton, wx.EVT_BUTTON, self._add_text_layer)
        return column

    def _build_canvas(self, settings):
        column = wx.BoxSizer(wx.VERTICAL)
        self.canvas = IconPreviewCanvas(self, scale=6, on_move=self._on_layer_dragged,
                                        on_select=self._on_canvas_select)
        column.Add(self.canvas, 0, wx.ALIGN_CENTER_HORIZONTAL)
        column.Add(wx.StaticText(self, -1, LEXTemplateIconDragHint), 0, wx.ALIGN_CENTER_HORIZONTAL | wx.TOP, 4)
        self.stripPreview = wx.StaticBitmap(self, size=(44 * 4, 44))
        column.Add(self.stripPreview, 0, wx.ALIGN_CENTER_HORIZONTAL | wx.TOP, 8)

        self.presetChoice = wx.Choice(self, -1, choices=[LEXTemplateIconPickPreset, *LEXTemplateIconPresetNames])
        self.presetChoice.SetSelection(0)
        self.styleChoice = wx.Choice(self, -1, choices=list(LEXTemplateIconStyleNames))
        self.styleChoice.SetSelection(ICON_STYLES.index(settings.style) if settings.style in ICON_STYLES else 0)
        self.colourPicker = wx.ColourPickerCtrl(self, -1, wx.Colour(*settings.colour))
        self.accentAuto = wx.CheckBox(self, -1, LEXTemplateIconAuto)
        self.accentAuto.SetValue(settings.accent is None)
        self.accentPicker = wx.ColourPickerCtrl(
            self, -1, wx.Colour(*(settings.accent or default_accent_colour(settings.colour))))
        accent_row = _row((self.accentAuto, 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 6),
                          (self.accentPicker, 1, wx.EXPAND))
        self.borderCheck = wx.CheckBox(self, -1, LEXTemplateIconBorder)
        self.borderCheck.SetValue(bool(settings.border))
        column.Add(_form(self, (
            (LEXTemplateIconPresetLabel, self.presetChoice, 1),
            (LEXTemplateIconStyleLabel, self.styleChoice, 1),
            (LEXTemplateIconColourLabel, self.colourPicker, 1),
            (LEXTemplateIconAccentLabel, accent_row, 1),
            (None, self.borderCheck, 0),
        )), 0, wx.EXPAND | wx.TOP, 10)

        swatches = wx.BoxSizer(wx.HORIZONTAL)
        for _name, colour in SUBMENU_ICON_TEMPLATES:
            button = wx.Button(self, -1, size=(24, 22))
            button.SetBackgroundColour(wx.Colour(*colour))
            button.SetToolTip(LEXTemplateIconSwatchTip)
            button.Bind(wx.EVT_BUTTON, lambda _evt, c=colour: self._apply_colour(c))
            swatches.Add(button, 0, wx.RIGHT, 2)
        self.randomButton = wx.Button(self, -1, LEXTemplateIconRandomize)
        set_button_icon(self.randomButton, "wand")
        swatches.Add(self.randomButton, 0, wx.LEFT, 8)
        column.Add(swatches, 0, wx.TOP, 8)

        self.presetChoice.Bind(wx.EVT_CHOICE, self._on_preset)
        _on(self.styleChoice, wx.EVT_CHOICE, self._update_preview)
        _on(self.colourPicker, wx.EVT_COLOURPICKER_CHANGED, self._on_colour_changed)
        _on(self.accentPicker, wx.EVT_COLOURPICKER_CHANGED, self._on_accent_edited)
        _on(self.accentAuto, wx.EVT_CHECKBOX, self._update_preview)
        _on(self.borderCheck, wx.EVT_CHECKBOX, self._update_preview)
        _on(self.randomButton, wx.EVT_BUTTON, self._randomize)
        return column

    def _build_layers(self):
        column = wx.BoxSizer(wx.VERTICAL)
        column.Add(wx.StaticText(self, label=LEXTemplateIconLayersLabel), 0, wx.BOTTOM, 2)
        self.layerList = wx.ListBox(self, -1, size=(240, 120))
        column.Add(self.layerList, 0, wx.EXPAND)
        self.removeButton = wx.Button(self, -1, LEXTemplateIconRemove)
        self.upButton = wx.Button(self, -1, "▲", size=(34, -1))
        self.downButton = wx.Button(self, -1, "▼", size=(34, -1))
        self.clearButton = wx.Button(self, -1, LEXTemplateIconClear)
        column.Add(_row(*((button, 0, wx.RIGHT, 4) for button in
                          (self.removeButton, self.upButton, self.downButton, self.clearButton))),
                   0, wx.TOP | wx.BOTTOM, 4)

        box = wx.StaticBoxSizer(wx.StaticBox(self, label=LEXTemplateIconLayerLabel), wx.VERTICAL)
        host = box.GetStaticBox()
        self.textCtrl = wx.TextCtrl(host, -1, "")
        self.fontChoice = wx.ComboBox(host, -1, choices=list(_installed_font_names()), style=wx.CB_DROPDOWN)
        self.boldCheck = wx.CheckBox(host, -1, LEXTemplateIconBold)
        self.italicCheck = wx.CheckBox(host, -1, LEXTemplateIconItalic)
        self.layerColourAuto = wx.CheckBox(host, -1, LEXTemplateIconAuto)
        self.layerColourAuto.SetValue(True)
        self.layerColourPicker = wx.ColourPickerCtrl(host, -1, wx.Colour(255, 255, 255))
        self.scaleSlider = wx.Slider(host, -1, 100, 15, 300)  # percent
        self.xSpin, self.ySpin = (wx.SpinCtrl(host, -1, min=0, max=100, initial=50, size=(64, -1))
                                  for _ in range(2))
        self.centreButton = wx.Button(host, -1, LEXTemplateIconCentre)
        box.Add(_form(host, (
            (LEXTemplateIconTextLabel, self.textCtrl, 1),
            (LEXTemplateIconFontLabel, self.fontChoice, 1),
            (None, _row((self.boldCheck, 0, wx.RIGHT, 8), (self.italicCheck, 0)), 0),
            (LEXTemplateIconLayerColourLabel,
             _row((self.layerColourAuto, 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 6),
                  (self.layerColourPicker, 1, wx.EXPAND)), 1),
            (LEXTemplateIconScaleLabel, self.scaleSlider, 1),
            (LEXTemplateIconPositionLabel,
             _row((self.xSpin, 0, wx.RIGHT, 4), (self.ySpin, 0, wx.RIGHT, 8), (self.centreButton, 0)), 1),
        )), 0, wx.EXPAND | wx.ALL, 6)
        column.Add(box, 0, wx.EXPAND | wx.TOP, 4)
        self.arrangeButton = wx.Button(self, -1, LEXTemplateIconArrange)
        column.Add(self.arrangeButton, 0, wx.TOP, 8)

        self.layerList.Bind(wx.EVT_LISTBOX, self._on_layer_selected)
        _on(self.removeButton, wx.EVT_BUTTON, self._remove_layer)
        _on(self.upButton, wx.EVT_BUTTON, lambda: self._move_layer(-1))
        _on(self.downButton, wx.EVT_BUTTON, lambda: self._move_layer(1))
        _on(self.clearButton, wx.EVT_BUTTON, self._clear_layers)
        for control, event in (
            (self.textCtrl, wx.EVT_TEXT), (self.fontChoice, wx.EVT_COMBOBOX), (self.fontChoice, wx.EVT_TEXT),
            (self.boldCheck, wx.EVT_CHECKBOX), (self.italicCheck, wx.EVT_CHECKBOX),
            (self.layerColourAuto, wx.EVT_CHECKBOX), (self.scaleSlider, wx.EVT_SLIDER),
            (self.xSpin, wx.EVT_SPINCTRL), (self.ySpin, wx.EVT_SPINCTRL),
        ):
            _on(control, event, self._apply_layer_edit)
        self.layerColourPicker.Bind(wx.EVT_COLOURPICKER_CHANGED, self._on_layer_colour_picked)
        _on(self.centreButton, wx.EVT_BUTTON, self._centre_layer)
        _on(self.arrangeButton, wx.EVT_BUTTON, self._auto_arrange)
        return column

    def _on_search_cancel(self, event):
        self.search.SetValue("")
        self._refresh_gallery()
        event.Skip()

    def _refresh_gallery(self):
        query = self.search.GetValue().strip().lower().replace(" ", "-")
        matches = [n for n in self._names if query in n] if query else list(_starter_gallery_names())
        total = len(matches)
        if query:
            matches = matches[:self._GALLERY_LIMIT]
        self._gallery_names = matches
        size = self._GALLERY_ICON_SIZE
        ink = UITheme.as_html(wx.SystemSettings.GetColour(wx.SYS_COLOUR_LISTBOXTEXT))
        images = wx.ImageList(size, size, True)
        wx.BeginBusyCursor()
        self.gallery.Freeze()
        try:
            self.gallery.ClearAll()
            for name in matches:
                try:
                    images.Add(_glyph_bitmap(name, size, ink))
                except Exception:
                    images.Add(wx.Bitmap(size, size))
            self.gallery.AssignImageList(images, wx.IMAGE_LIST_NORMAL)
            for index, name in enumerate(matches):
                self.gallery.InsertItem(index, name, index)
        finally:
            self.gallery.Thaw()
            wx.EndBusyCursor()
        if query and total > len(matches):
            self.galleryStatus.SetLabel(LEXTemplateIconMatchesTruncated % (len(matches), total))
        else:
            self.galleryStatus.SetLabel(LEXTemplateIconMatches % len(matches))

    def _selected_gallery_name(self):
        index = self.gallery.GetFirstSelected()
        if index == wx.NOT_FOUND or index >= len(self._gallery_names):
            return None
        return self._gallery_names[index]

    def _inform(self, message):
        wx.MessageBox(message, LEXTemplateIconDialogTitle, wx.OK | wx.ICON_INFORMATION, self)

    def _layers_changed(self):
        self._refresh_layer_list()
        self._update_preview()

    def _add_layer(self, layer):
        if len(self._layers) >= MAX_ICON_LAYERS:
            self._inform(LEXTemplateIconLayersFull % MAX_ICON_LAYERS)
            return
        self._layers.append(layer)
        self._selected = len(self._layers) - 1
        self._layers_changed()

    def _add_glyph_layer(self):
        name = self._selected_gallery_name()
        if name is None:
            self._inform(LEXTemplateIconPickIconFirst)
            return
        # Take the free slot of the grid for the new count, leaving placed layers where they are.
        count = min(sum(layer.kind == LAYER_GLYPH for layer in self._layers) + 1, MAX_TEMPLATE_GLYPHS)
        x, y = _GLYPH_LAYOUTS[count][count - 1]
        self._add_layer(IconLayer(value=name, x=x, y=y, scale=_GLYPH_SCALE[count] / _GLYPH_SCALE[1]))

    def _add_text_layer(self):
        self._add_layer(IconLayer(kind=LAYER_TEXT, value=LEXTemplateIconNewText, font=_default_font_name(),
                                  scale=0.8, y=0.75))

    def _current_layer(self):
        return self._layers[self._selected] if 0 <= self._selected < len(self._layers) else None

    def _remove_layer(self):
        if self._current_layer() is None:
            return
        del self._layers[self._selected]
        self._selected = min(self._selected, len(self._layers) - 1)
        self._layers_changed()

    def _move_layer(self, delta):
        index, target = self._selected, self._selected + delta
        if not (0 <= index < len(self._layers) and 0 <= target < len(self._layers)):
            return
        self._layers[index], self._layers[target] = self._layers[target], self._layers[index]
        self._selected = target
        self._layers_changed()

    def _clear_layers(self):
        self._layers = []
        self._selected = -1
        self._layers_changed()

    def _auto_arrange(self):
        """Put the glyph layers back on the stock grid."""
        glyphs = [i for i, layer in enumerate(self._layers) if layer.kind == LAYER_GLYPH]
        if not glyphs:
            return
        count = min(len(glyphs), MAX_TEMPLATE_GLYPHS)
        factor = _GLYPH_SCALE[count] / _GLYPH_SCALE[1]
        for index, (x, y) in zip(glyphs, _GLYPH_LAYOUTS[count]):
            self._layers[index] = replace(self._layers[index], x=x, y=y, scale=factor)
        self._layers_changed()

    def _centre_layer(self):
        if self._current_layer() is not None:
            self._layers[self._selected] = self._current_layer().moved(0.5, 0.5)
            self._sync_layer_editor()
            self._update_preview()

    def _refresh_layer_list(self):
        labels = ["%s  %s" % (LEXTemplateIconTextTag if layer.kind == LAYER_TEXT else LEXTemplateIconIconTag,
                              layer.label) for layer in self._layers]
        self.layerList.Set(labels)
        if 0 <= self._selected < len(labels):
            self.layerList.SetSelection(self._selected)
        for button in (self.removeButton, self.upButton, self.downButton, self.clearButton):
            button.Enable(bool(self._layers))
        self._sync_layer_editor()

    def _sync_layer_editor(self):
        """Show the selected layer; _updating suppresses the echoed change events."""
        layer = self._current_layer()
        self._updating = True
        try:
            for control in (self.textCtrl, self.fontChoice, self.boldCheck, self.italicCheck):
                control.Enable(layer is not None and layer.kind == LAYER_TEXT)
            for control in (self.layerColourAuto, self.layerColourPicker, self.scaleSlider, self.xSpin,
                            self.ySpin, self.centreButton):
                control.Enable(layer is not None)
            if layer is None:
                self.textCtrl.SetValue("")
                return
            self.textCtrl.SetValue(layer.value)
            self.fontChoice.SetValue(layer.font or "")
            self.boldCheck.SetValue(bool(layer.bold))
            self.italicCheck.SetValue(bool(layer.italic))
            self.layerColourAuto.SetValue(layer.colour is None)
            if layer.colour is not None:
                self.layerColourPicker.SetColour(wx.Colour(*layer.colour))
            self.scaleSlider.SetValue(int(round(layer.scale * 100)))
            self.xSpin.SetValue(int(round(layer.x * 100)))
            self.ySpin.SetValue(int(round(layer.y * 100)))
        finally:
            self._updating = False

    def _on_layer_selected(self, event):
        self._selected = self.layerList.GetSelection()
        self._sync_layer_editor()
        self._update_preview()
        event.Skip()

    def _on_canvas_select(self, index):
        self._selected = index
        self.layerList.SetSelection(index)
        self._sync_layer_editor()

    def _on_layer_dragged(self, index, x, y):
        if 0 <= index < len(self._layers):
            self._layers[index] = self._layers[index].moved(x, y)
            self._selected = index
            self._sync_layer_editor()
            self._update_preview()

    def _on_layer_colour_picked(self, event):
        self.layerColourAuto.SetValue(False)
        self._apply_layer_edit()
        event.Skip()

    def _apply_layer_edit(self):
        layer = self._current_layer()
        if self._updating or layer is None:
            return
        changes = {
            "colour": None if self.layerColourAuto.GetValue() else self._colour_of(self.layerColourPicker),
            "scale": self.scaleSlider.GetValue() / 100.0,
            "x": self.xSpin.GetValue() / 100.0,
            "y": self.ySpin.GetValue() / 100.0,
        }
        if layer.kind == LAYER_TEXT:
            changes.update(value=self.textCtrl.GetValue(), font=self.fontChoice.GetValue() or None,
                           bold=self.boldCheck.GetValue(), italic=self.italicCheck.GetValue())
        updated = self._layers[self._selected] = replace(layer, **changes)
        if updated.label != layer.label:
            self._refresh_layer_list()
        self._update_preview()

    def _colour_of(self, picker):
        colour = picker.GetColour()
        return colour.Red(), colour.Green(), colour.Blue()

    def _apply_colour(self, colour):
        self.colourPicker.SetColour(wx.Colour(*colour))
        self._on_colour_changed()

    def _on_colour_changed(self):
        if self.accentAuto.GetValue():
            accent = default_accent_colour(self._colour_of(self.colourPicker))
            self.accentPicker.SetColour(wx.Colour(*accent))
        self._update_preview()

    def _on_accent_edited(self):
        self.accentAuto.SetValue(False)
        self._update_preview()

    def _on_preset(self, event):
        index = self.presetChoice.GetSelection() - 1
        if 0 <= index < len(ICON_PRESETS):
            _name, style, colour, accent = ICON_PRESETS[index]
            self.styleChoice.SetSelection(ICON_STYLES.index(style))
            self.colourPicker.SetColour(wx.Colour(*colour))
            self.accentAuto.SetValue(accent is None)
            self.accentPicker.SetColour(wx.Colour(*(accent or default_accent_colour(colour))))
            self._update_preview()
        event.Skip()

    def _randomize(self):
        colour = tuple(random.randint(40, 215) for _ in range(3))
        self.styleChoice.SetSelection(random.randrange(len(ICON_STYLES)))
        self.presetChoice.SetSelection(0)
        self._apply_colour(colour)

    def GetSettings(self):
        return TemplateIconSettings(
            layers=tuple(self._layers),
            colour=self._colour_of(self.colourPicker),
            accent=None if self.accentAuto.GetValue() else self._colour_of(self.accentPicker),
            style=ICON_STYLES[max(0, self.styleChoice.GetSelection())],
            border=self.borderCheck.GetValue(),
        )

    def _update_preview(self):
        settings = self.GetSettings()
        image, boxes = render_icon(settings.layers, settings.colour, style=settings.style,
                                   accent=settings.accent, border=settings.border)
        self._composed = image
        self.canvas.SetIcon(image, boxes, self._selected)
        self.stripPreview.SetBitmap(_pil_to_bitmap(compose_lot_icon(image)))

    def GetImage(self):
        return getattr(self, "_composed", None)


def open_template_icon_dialog(parent, initial_colour=_DEFAULT_COLOUR, settings=None):
    """(image, settings), or (None, None) when cancelled."""
    dialog = TemplateIconDialog(parent, initial_colour=initial_colour, settings=settings)
    try:
        if dialog.ShowModal() == wx.ID_OK:
            return dialog.GetImage(), dialog.GetSettings()
        return None, None
    finally:
        dialog.Destroy()


class IconDlg(wx.Dialog):
    """Pick a picture file and preview its four-state icon; the result is `.image`."""

    def __init__(self, parent, img):
        wx.Dialog.__init__(self, parent, -1, IconDlgTitle, style=wx.DEFAULT_DIALOG_STYLE)
        UITheme.apply_app_icon(self)
        sizer = wx.BoxSizer(wx.VERTICAL)
        browse = filebrowse.FileBrowseButton(self, -1, changeCallback=self.fbb_callback, labelText=IconDlgPicture,
                                             buttonText=IconDlgBrowse)
        browse.SetMinSize((420, -1))
        sizer.Add(browse, 0, wx.EXPAND | wx.ALL, 8)
        self.bitmap1 = wx.StaticBitmap(self, wx.ID_ANY,
                                       wx.BitmapBundle(wx.Bitmap(str(asset_path("templates", "IconTpl.png")))))
        sizer.Add(self.bitmap1, 0, wx.ALL | wx.ALIGN_CENTER_HORIZONTAL, 5)
        line = wx.StaticLine(self, wx.ID_ANY, wx.DefaultPosition, wx.DefaultSize, wx.LI_HORIZONTAL)
        sizer.Add(line, 0, wx.ALL | wx.EXPAND, 5)
        sizer.Add(dialog_button_sizer(self), 0, wx.EXPAND | wx.ALL, 8)
        self.SetSizerAndFit(sizer)
        self.CentreOnParent()
        self.image = img
        if img is not None:
            self.replace_img(img)

    def replace_img(self, icon_image):
        self.bitmap1.SetBitmap(_pil_to_bitmap(icon_image))

    def fbb_callback(self, event):
        try:
            image = Image.open(event.GetString())
        except Exception:
            return
        self.image = compose_lot_icon(image)
        self.replace_img(self.image)
