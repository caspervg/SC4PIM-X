"""Transit preset wizard of the building-exemplar editor: previews and applies registry presets."""
from __future__ import annotations

import logging
from typing import Iterable, Optional

import wx

from . import SC4TransitPresetRegistry as tpr
from .SC4TransitSwitchTools import fill_switch_list, switch_list
from .TransitData import (
    PROP_OCCUPANT_GROUPS, PROP_TRANSIT_SWITCH_ENTRY_COST, PROP_TRANSIT_SWITCH_POINT,
    PROP_TRANSIT_SWITCH_TRAFFIC_CAPACITY, APPLY_PROP_IDS, apply_overrides, build_eval_scope, decode_switch_array,
    override_from_field, parse_prop_line, preset_lines, prop_line_bytes)
from .translation import *

logger = logging.getLogger(__name__)


def has_transit_presets(_virtual_dat) -> bool:
    try:
        return bool(tpr.load_registry().presets)
    except Exception:
        logger.exception("Could not load transit switch preset registry")
        return False


def _wrapping_label(parent: wx.Window, lines: int) -> wx.TextCtrl:
    # A read-only TextCtrl wraps at its own width; re-wrapping a StaticText on resize loops the dialog size.
    ctrl = wx.TextCtrl(parent, -1, "", style=wx.TE_MULTILINE | wx.TE_READONLY | wx.BORDER_NONE)
    ctrl.SetBackgroundColour(parent.GetBackgroundColour())
    ctrl.SetMinSize((-1, ctrl.GetCharHeight() * lines + 4))
    return ctrl


class PresetWizardDialog(wx.Dialog):
    def __init__(self, parent: wx.Window, virtual_dat, exemplar, app_GID: int):
        wx.Dialog.__init__(self, parent, -1, LEXTransitPresetTitle,
                           style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER)
        self.virtual_dat = virtual_dat
        self.exemplar = exemplar
        self.app_GID = app_GID
        self._scope = build_eval_scope(virtual_dat, exemplar, app_GID)
        self._base_ids = tpr.bases_with_presets()
        self._appliedCount = 0

        labels = [tpr.label_for_base(base) for base in self._base_ids]
        self.baseChoice = wx.Choice(self, -1, choices=labels or [LEXTransitPresetEmpty])
        if self._base_ids:
            inferred = tpr.infer_base_from_occupant_groups(
                exemplar.GetProp(PROP_OCCUPANT_GROUPS) or (), self._base_ids)
            self.baseChoice.SetSelection(self._base_ids.index(inferred) if inferred in self._base_ids else 0)
        self.placementRadio = wx.RadioBox(
            self, -1, LEXTransitPresetOrientation,
            choices=[tpr.label_for_placement(placement) for placement in tpr.PLACEMENT_IDS],
            majorDimension=3, style=wx.RA_SPECIFY_COLS)
        self.optionsBox = wx.StaticBox(self, -1, LEXTransitPresetOptions)
        self._option_checks = {option: wx.CheckBox(self.optionsBox, -1, tpr.label_for_option(option))
                               for option in tpr.option_ids()}
        # A cost or capacity field overrides the category only once it differs from its seed.
        self.costText = wx.TextCtrl(self, -1, "")
        self.capacityText = wx.TextCtrl(self, -1, "")
        self._seeded_cost = self._seeded_capacity = ""
        self.previewList = switch_list(self, 200)
        self.occupantGroupsText = wx.StaticText(self, -1, "")
        self.noteText = _wrapping_label(self, 6)
        self.statusText = _wrapping_label(self, 2)
        self.statusText.SetForegroundColour(wx.Colour(160, 0, 0))
        self._note_label = self._status_label = ""
        self.applyButton = wx.Button(self, wx.ID_OK, LEXTransitPresetApply)
        self.applyButton.SetDefault()
        buttons = wx.StdDialogButtonSizer()
        buttons.AddButton(self.applyButton)
        buttons.AddButton(wx.Button(self, wx.ID_CANCEL, LEXTransitPresetCancel))
        buttons.Realize()

        sizer = wx.BoxSizer(wx.VERTICAL)
        sides = wx.EXPAND | wx.LEFT | wx.RIGHT
        everywhere = wx.EXPAND | wx.ALL

        def grid(*rows):
            table = wx.FlexGridSizer(0, 2, 4, 8)
            table.AddGrowableCol(1, 1)
            for label, ctrl in rows:
                table.Add(wx.StaticText(self, -1, label), 0, wx.ALIGN_CENTER_VERTICAL)
                table.Add(ctrl, 1, wx.EXPAND)
            sizer.Add(table, 0, everywhere, 8)

        grid((LEXTransitPresetBase, self.baseChoice))
        sizer.Add(self.placementRadio, 0, sides, 8)
        options = wx.StaticBoxSizer(self.optionsBox, wx.VERTICAL)
        checks = wx.GridSizer(0, 2, 4, 8)
        for check in self._option_checks.values():
            checks.Add(check, 0, wx.EXPAND)
        options.Add(checks, 0, everywhere, 6)
        sizer.Add(options, 0, everywhere, 8)
        grid((self._prop_name(PROP_TRANSIT_SWITCH_ENTRY_COST), self.costText),
             (self._prop_name(PROP_TRANSIT_SWITCH_TRAFFIC_CAPACITY), self.capacityText))
        sizer.Add(wx.StaticText(self, -1, self._prop_name(PROP_TRANSIT_SWITCH_POINT)), 0, wx.LEFT | wx.TOP, 8)
        sizer.Add(self.previewList, 1, everywhere, 8)
        for ctrl in (self.occupantGroupsText, self.noteText, self.statusText):
            sizer.Add(ctrl, 0, sides, 8)
        sizer.Add(buttons, 0, everywhere, 8)
        self.SetSizerAndFit(sizer)

        self.baseChoice.Bind(wx.EVT_CHOICE, self._on_changed)
        self.placementRadio.Bind(wx.EVT_RADIOBOX, self._on_changed)
        for check in self._option_checks.values():
            check.Bind(wx.EVT_CHECKBOX, self._on_changed)
        self.costText.Bind(wx.EVT_TEXT, self._on_changed)
        self.capacityText.Bind(wx.EVT_TEXT, self._on_changed)
        self.Bind(wx.EVT_BUTTON, self._on_apply, id=wx.ID_OK)
        self._refresh_base_dependent()
        self._refresh_preset_dependent()
        self._refresh_preview()

    def _selected_base(self) -> Optional[str]:
        index = self.baseChoice.GetSelection()
        return self._base_ids[index] if 0 <= index < len(self._base_ids) else None

    def _selected_placement(self) -> Optional[str]:
        index = max(0, self.placementRadio.GetSelection())
        return tpr.PLACEMENT_IDS[index] if index < len(tpr.PLACEMENT_IDS) else None

    def _selected_options(self) -> tuple[str, ...]:
        return tpr.normalize_options(option for option, check in self._option_checks.items()
                                     if check.IsEnabled() and check.GetValue())

    def _selected_preset(self) -> tuple[Optional[tpr.RegistryPreset], object]:
        """(registry preset, its category); either may be None."""
        base, placement = self._selected_base(), self._selected_placement()
        if base is None or placement is None:
            return None, None
        preset = tpr.find_preset(base, placement, self._selected_options())
        return preset, None if preset is None else self.virtual_dat.categories.get(preset.category_id)

    def _missing_combination_message(self) -> str:
        options = ", ".join(map(tpr.label_for_option, self._selected_options()))
        return LEXTransitPresetMissingCombination % (
            tpr.label_for_base(self._selected_base() or ""),
            tpr.label_for_placement(self._selected_placement() or ""),
            LEXTransitPresetOptionSuffix % options if options else "")

    def _prop_name(self, prop_id: int) -> str:
        try:
            return self.virtual_dat.properties[prop_id].Name
        except (KeyError, AttributeError):
            return "0x%08X" % prop_id

    def _category_lines(self, preset, category):
        # Imported here: SC4PIMApp imports this module. blank_prop_ids suppress the category default.
        from .SC4PIMApp import build_category_props_for_preset

        return build_category_props_for_preset(self.virtual_dat, self.exemplar, category, self._scope,
                                               emit_prop_ids=APPLY_PROP_IDS.difference(preset.blank_prop_ids))

    def _generate_lines(self) -> Optional[list[str]]:
        preset, category = self._selected_preset()
        if preset is None or category is None or self._scope is None:
            return None
        try:
            base_lines = self._category_lines(preset, category)
        except Exception as exc:
            logger.exception("Preset eval failed for %s", preset.id)
            self._set_status(LEXTransitPresetEvalError % exc)
            return None
        return preset_lines(self.virtual_dat, preset, base_lines,
                            override_from_field(self.costText.GetValue(), self._seeded_cost),
                            override_from_field(self.capacityText.GetValue(), self._seeded_capacity))

    def _set_status(self, label: str) -> None:
        if label != self._status_label:
            self._status_label = label
            self.statusText.ChangeValue(label)

    def _refresh_note(self) -> None:
        base = self._selected_base()
        preset, _ = self._selected_preset()
        label = "\n".join(filter(None, (tpr.note_for_base(base) if base else "", preset.note if preset else "")))
        if label != self._note_label:
            self._note_label = label
            self.noteText.ChangeValue(label)

    def _clear_preview(self, groups_label, status=None) -> None:
        self.previewList.DeleteAllItems()
        self.occupantGroupsText.SetLabel(groups_label)
        if status is not None:
            self._set_status(status)
        self.applyButton.Enable(False)

    def _refresh_preview(self) -> None:
        self._refresh_note()
        if not self._base_ids:
            self._clear_preview(LEXTransitPresetEmpty)
        elif self._scope is None:
            self._clear_preview(LEXTransitPresetNotApplicable, LEXTransitPresetNotApplicable)
        elif self._selected_preset()[0] is None:
            self._clear_preview("", self._missing_combination_message())
        else:
            self._set_status("")
            lines = self._generate_lines()
            if lines is None:
                self._clear_preview("")
            else:
                self.applyButton.Enable(True)
                self._populate_preview(lines)

    def _populate_preview(self, prop_lines: Iterable[str]) -> None:
        values = dict(filter(None, map(parse_prop_line, prop_lines)))
        switches = values.get(PROP_TRANSIT_SWITCH_POINT, "")
        fill_switch_list(self.previewList, decode_switch_array(prop_line_bytes(switches)))
        groups = values.get(PROP_OCCUPANT_GROUPS, "").strip()
        self.occupantGroupsText.SetLabel(
            LEXTransitPresetPropLine % (self._prop_name(PROP_OCCUPANT_GROUPS), groups) if groups else "")

    def _on_changed(self, event: wx.Event) -> None:
        source = event.GetEventObject()
        if source is self.baseChoice:
            self._refresh_base_dependent()
        # Reseeding on the text fields' own events would recurse.
        if source not in (self.costText, self.capacityText):
            self._refresh_preset_dependent()
        self._refresh_preview()
        event.Skip()

    def _refresh_base_dependent(self) -> None:
        base = self._selected_base() or ""
        placements = tpr.allowed_placements_for_base(base)
        options = tpr.allowed_options_for_base(base)
        current = self._selected_placement()
        for index, placement in enumerate(tpr.PLACEMENT_IDS):
            self.placementRadio.EnableItem(index, placement in placements)
        if current not in placements and placements:
            self.placementRadio.SetSelection(tpr.PLACEMENT_IDS.index(placements[0]))
        for option, check in self._option_checks.items():
            check.Enable(option in options)
            if option not in options:
                check.SetValue(False)

    def _refresh_preset_dependent(self) -> None:
        """Seed cost and capacity from the selected category."""
        preset, category = self._selected_preset()
        if preset is None or category is None or self._scope is None:
            self.costText.SetValue("")
            self.capacityText.SetValue("")
            return
        try:
            lines = self._category_lines(preset, category)
        except Exception:
            lines = []
        values = dict(filter(None, map(parse_prop_line, lines)))
        self._seeded_cost = values.get(PROP_TRANSIT_SWITCH_ENTRY_COST, "").strip()
        self._seeded_capacity = values.get(PROP_TRANSIT_SWITCH_TRAFFIC_CAPACITY, "").strip()
        self.costText.SetValue(self._seeded_cost)
        self.capacityText.SetValue(self._seeded_capacity)

    def _on_apply(self, event: wx.Event) -> None:
        preset, category = self._selected_preset()
        lines = self._generate_lines()
        if preset is None or category is None or lines is None:
            return
        self._appliedCount = sum(bool(self.exemplar.AddTextProp(line)) for line in lines)
        self.exemplar.modified = True
        label = "%s / %s" % (tpr.label_for_base(preset.base), tpr.label_for_placement(preset.placement))
        self._set_status(LEXTransitPresetApplied % (label, self._appliedCount))
        event.Skip()

    def GetAppliedCount(self) -> int:
        return self._appliedCount
