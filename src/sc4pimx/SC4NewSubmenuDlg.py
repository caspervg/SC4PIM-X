"""Dialogs for a new submenu button and for replacing a submenu's icon. No DBPF writing here."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, Optional

import wx
from PIL import Image

from . import UITheme
from .SC4IconMakerDlg import (
    SUBMENU_ICON_TEMPLATES,
    _pil_to_bitmap,
    compose_lot_icon,
    generate_template_icon_source,
    open_template_icon_dialog,
)
from .SC4SubmenuWidgets import ParentMenuCombo, error_box, parse_menu_id, show_modal
from .TablerIcons import dialog_button_sizer, set_button_icon
from .translation import *  # noqa: F401,F403


@dataclass(frozen=True)
class NewSubmenuResult:
    name: str
    description: str
    parent_id: int
    icon_image: Image.Image  # 176x44, four states
    button_id: int
    item_order: int


class IconSourcePanel(wx.Panel):
    """Icon preview and the three sources of a submenu icon."""

    def __init__(self, parent, source_icon=None, initial_image=None, source_label=None):
        wx.Panel.__init__(self, parent, -1)
        self._source_icon = source_icon
        self._icon_image = None
        self._template_settings = None

        box = wx.StaticBoxSizer(wx.StaticBox(self, label=LEXNewSubmenuIconLabel), wx.HORIZONTAL)
        host = box.GetStaticBox()
        self.iconPreview = wx.StaticBitmap(host, size=(44, 44))
        box.Add(self.iconPreview, 0, wx.ALL | wx.ALIGN_CENTER_VERTICAL, 6)
        buttons = wx.BoxSizer(wx.VERTICAL)
        self.templateButton = wx.Button(host, -1, LEXNewSubmenuTemplate)
        set_button_icon(self.templateButton, "wand")
        buttons.Add(self.templateButton, 0, wx.BOTTOM | wx.EXPAND, 4)
        self.chooseImageButton = wx.Button(host, -1, LEXNewSubmenuChooseImage)
        set_button_icon(self.chooseImageButton, "photo")
        buttons.Add(self.chooseImageButton, 0, wx.BOTTOM | wx.EXPAND, 4)
        self.fromLotButton = wx.Button(host, -1, source_label or LEXNewSubmenuFromSourceLot)
        self.fromLotButton.Enable(source_icon is not None)
        buttons.Add(self.fromLotButton, 0, wx.EXPAND)
        box.Add(buttons, 1, wx.ALL | wx.EXPAND, 6)
        sizer = wx.BoxSizer(wx.VERTICAL)
        sizer.Add(box, 1, wx.EXPAND)
        self.SetSizer(sizer)

        self.templateButton.Bind(wx.EVT_BUTTON, self._on_template)
        self.chooseImageButton.Bind(wx.EVT_BUTTON, self._on_choose_image)
        self.fromLotButton.Bind(wx.EVT_BUTTON, self._on_from_lot)

        if initial_image is not None:
            self.SetComposedImage(initial_image)
        else:
            self.SetSourceImage(source_icon if source_icon is not None
                                else generate_template_icon_source(SUBMENU_ICON_TEMPLATES[0][1]))

    def SetSourceImage(self, source_image: Image.Image) -> None:
        self.SetComposedImage(compose_lot_icon(source_image))

    def SetComposedImage(self, composed: Image.Image) -> None:
        self._icon_image = composed
        self.iconPreview.SetBitmap(_pil_to_bitmap(composed.crop((0, 0, 44, 44))))

    def GetImage(self) -> Optional[Image.Image]:
        return self._icon_image

    def _on_choose_image(self, event):
        with wx.FileDialog(self, LEXNewSubmenuChooseImage, wildcard="Images|*.png;*.jpg;*.jpeg;*.bmp",
                           style=wx.FD_OPEN | wx.FD_FILE_MUST_EXIST) as chooser:
            if chooser.ShowModal() != wx.ID_OK:
                return
            try:
                image = Image.open(chooser.GetPath())
            except Exception:
                error_box(self, LEXNewSubmenuImageLoadFailed, LEXNewSubmenuDialogTitle)
                return
        self.SetSourceImage(image)
        event.Skip()

    def _on_from_lot(self, event):
        if self._source_icon is not None:
            self.SetSourceImage(self._source_icon)
        event.Skip()

    def _on_template(self, event):
        image, settings = open_template_icon_dialog(
            self, initial_colour=SUBMENU_ICON_TEMPLATES[0][1], settings=self._template_settings)
        if image is not None:
            self._template_settings = settings
            self.SetSourceImage(image)
        event.Skip()


class NewSubmenuDialog(wx.Dialog):
    def __init__(self, parent: wx.Window, virtual_dat, suggested_button_id: int,
                 iid_provider: Callable[[], int], source_icon: Optional[Image.Image] = None,
                 title: Optional[str] = None, parent_id: Optional[int] = None):
        wx.Dialog.__init__(self, parent, -1, title or LEXNewSubmenuDialogTitle,
                           style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER)
        UITheme.apply_app_icon(self)
        self.virtual_dat = virtual_dat
        self.iid_provider = iid_provider

        grid = wx.FlexGridSizer(cols=2, vgap=8, hgap=8)
        grid.AddGrowableCol(1)

        def label(text):
            grid.Add(wx.StaticText(self, label=text), 0, wx.ALIGN_CENTER_VERTICAL)

        label(LEXNewSubmenuNameLabel)
        self.nameCtrl = wx.TextCtrl(self, -1, "")
        grid.Add(self.nameCtrl, 1, wx.EXPAND)
        label(LEXNewSubmenuDescriptionLabel)
        self.descriptionCtrl = wx.TextCtrl(self, -1, "")
        grid.Add(self.descriptionCtrl, 1, wx.EXPAND)
        label(LEXNewSubmenuParentLabel)
        self.parentCombo = ParentMenuCombo(self, virtual_dat, selected=parent_id)
        grid.Add(self.parentCombo, 1, wx.EXPAND)
        label(LEXNewSubmenuButtonIdLabel)
        id_row = wx.BoxSizer(wx.HORIZONTAL)
        self.buttonIdCtrl = wx.TextCtrl(self, -1, "0x%08X" % (int(suggested_button_id) & 0xFFFFFFFF))
        id_row.Add(self.buttonIdCtrl, 1, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 6)
        self.randomizeButton = wx.Button(self, -1, LEXNewSubmenuRandomize)
        set_button_icon(self.randomizeButton, "wand")
        id_row.Add(self.randomizeButton, 0)
        grid.Add(id_row, 1, wx.EXPAND)
        label(LEXNewSubmenuOrderLabel)
        self.orderCtrl = wx.SpinCtrl(self, -1, min=-2147483648, max=2147483647, initial=0)
        grid.Add(self.orderCtrl, 0)

        self.iconPanel = IconSourcePanel(self, source_icon=source_icon)
        buttons = dialog_button_sizer(self)
        ok_button = self.FindWindowById(wx.ID_OK)
        if ok_button is not None:
            ok_button.Bind(wx.EVT_BUTTON, self._on_ok)

        root = wx.BoxSizer(wx.VERTICAL)
        root.Add(grid, 0, wx.EXPAND | wx.ALL, 10)
        root.Add(self.iconPanel, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 10)
        root.Add(buttons, 0, wx.EXPAND | wx.ALL, 10)
        self.SetSizerAndFit(root)
        self.SetMinSize((420, self.GetSize().height))
        self.CentreOnParent()
        self.randomizeButton.Bind(wx.EVT_BUTTON, self._on_randomize)

    def _on_randomize(self, event):
        try:
            new_id = int(self.iid_provider()) & 0xFFFFFFFF
        except Exception:
            return
        self.buttonIdCtrl.SetValue("0x%08X" % new_id)
        event.Skip()

    def _parse_button_id(self):
        """A nonzero Uint32, else None."""
        raw = self.buttonIdCtrl.GetValue()
        return (parse_menu_id(raw) or None) if len(raw.split()) == 1 else None

    def _on_ok(self, event):
        name = self.nameCtrl.GetValue().strip()
        button_id = self._parse_button_id()
        parent_id = self.parentCombo.GetMenuId()
        icon_image = self.iconPanel.GetImage()
        for missing, message in ((not name, LEXNewSubmenuNameRequired),
                                 (button_id is None, LEXNewSubmenuInvalidButtonId),
                                 (parent_id is None, LEXNewSubmenuInvalidParent),
                                 (icon_image is None, LEXNewSubmenuNoIcon)):
            if missing:
                error_box(self, message, LEXNewSubmenuDialogTitle)
                return
        self._result = NewSubmenuResult(name, self.descriptionCtrl.GetValue().strip(), parent_id, icon_image,
                                        button_id, int(self.orderCtrl.GetValue()))
        self.EndModal(wx.ID_OK)

    def GetResult(self) -> Optional[NewSubmenuResult]:
        return getattr(self, "_result", None)


class SubmenuIconDialog(wx.Dialog):
    def __init__(self, parent, menu_label, current_image=None, title=None):
        wx.Dialog.__init__(self, parent, -1, title or LEXSubmenuIconDialogTitle, style=wx.DEFAULT_DIALOG_STYLE)
        UITheme.apply_app_icon(self)
        heading = wx.StaticText(self, -1, LEXSubmenuIconFor % menu_label)
        self.iconPanel = IconSourcePanel(self, initial_image=current_image, source_label=LEXSubmenuIconRestore)
        if current_image is not None:  # the third button restores the current icon here
            self.iconPanel.fromLotButton.Enable(True)
            self.iconPanel.fromLotButton.Bind(wx.EVT_BUTTON, lambda event: (
                self.iconPanel.SetComposedImage(current_image), event.Skip()))
        root = wx.BoxSizer(wx.VERTICAL)
        root.Add(heading, 0, wx.ALL, 10)
        root.Add(self.iconPanel, 0, wx.EXPAND | wx.LEFT | wx.RIGHT, 10)
        root.Add(dialog_button_sizer(self), 0, wx.EXPAND | wx.ALL, 10)
        self.SetSizerAndFit(root)
        self.CentreOnParent()

    def GetImage(self):
        return self.iconPanel.GetImage()


def open_submenu_icon_dialog(parent, menu_label, current_image=None, title=None):
    dialog = SubmenuIconDialog(parent, menu_label, current_image=current_image, title=title)
    return show_modal(dialog, parent, dialog.GetImage)


def open_new_submenu_dialog(parent: wx.Window, virtual_dat, suggested_button_id: int,
                            iid_provider: Callable[[], int], source_icon: Optional[Image.Image] = None,
                            title: Optional[str] = None,
                            parent_id: Optional[int] = None) -> Optional[NewSubmenuResult]:
    dialog = NewSubmenuDialog(parent, virtual_dat, suggested_button_id, iid_provider,
                              source_icon=source_icon, title=title, parent_id=parent_id)
    return show_modal(dialog, parent, dialog.GetResult)
