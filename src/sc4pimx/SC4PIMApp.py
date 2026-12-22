"""SC4PIM-X main window."""
import faulthandler
import io
import itertools
import logging
import os.path
import re
import struct
import sys
import threading
import time
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait

import wx
import wx.adv
import wx.lib.agw.ultimatelistctrl as ULC
import wx.lib.mixins.listctrl as listmix
import wx.lib.sized_controls as sc
from PIL import Image

from . import SC4IconMakerDlg, UITheme, config, treeDnD
from . import translation as translation_catalog
from .AppData import *  # noqa: F401,F403
from .ATCReader import ATC
from .ATCViewer import ATCViewer
from .ConvertLotBuildingDlg import MODE_OVERRIDE, ConvertLotBuildingDialog
from .DependenciesDlg import DependenciesDlg
from .LotDialogs import ComputeStagePurposeWealth, ImageDBBuilder, LotCreatorDlg
from .logsetup import configure_logging
from .paths import (asset_path, ensure_user_data_dir, image_db_dir, image_db_path, is_user_override, override_label,
                    user_data_path)
from .S3DViewer import S3DViewer
from .SC4BaseGame import MAXIS_LOAD_ARCHIVES, is_base_game_entry, is_protected_archive
from .SC4Constants import EXEMPLAR_TYPE, LTEXT_TYPE
from .SC4Data import ImageListLoaderProps, ImageListLoaderTexture
from .SC4DataFunctions import FinalizeCategory, model_is_prelit, night_state_for
from .SC4DatTools import COHORT_TYPE, Prop, SC4Exemplar, WriteADat, hex2str, write_entries_atomic
from .SC4LotPreview import LotEditorWin
from .SC4MenuScanner import (EXEMPLAR_PATCH_GROUP, SUBMENU_BUTTON_GROUP, SUBMENU_BUTTON_KIND, invalidate_menu_cache)
from .SC4OpenGL import MyCanvasBase
from .SC4Resources import (ATCProxy, BuildingDesc, Categorize, ConvertAPropToReadable, FloraDesc, FoundationDesc,
                           GetCategories, IsFromCategory, IsFromCategoryDesc, LotDesc, PropDesc, SC4Model,
                           SC4Model1MeshPerZoom, SC4ModelMesh, StandardModel, list_convertible_categories,
                           model_viewer)
from .SC4T21Data import (EXEMPLAR_TYPE_ID, PROP_PATTERN_SIZE, SAME_ID_MODES, T21_CATEGORY_ID, T21_GROUP_ID, T21Desc,
                         allocate_unique_t21_iid, build_new_t21, build_t21_copy, format_tile_ids, t21_display_name)
from .SC4T21Labels import rules_summary as t21_rules_summary
from .SC4T21Labels import status_label
from .settings import *  # noqa: F401,F403
from .T21ListColumns import T21_RULE_COLUMNS, T21_SCOPES, ColumnFilterMixin, t21_column_text
from .TablerIcons import dialog_button, dialog_button_sizer, icon_bitmap, icon_button, set_button_icon
from .textutil import decode_sc4_string_prop, decode_sc4_text, decode_unicode_escape, encode_sc4_text, read_ltext
from .translation import *  # noqa: F401,F403
from .UITheme import alternating_list_colours, property_table_colours
from .util import DictWrapper
from .version import get_version
from .SC4VirtualDat import VirtualDat

logger = logging.getLogger(__name__)

T21_EDITOR_SIZE = (960, 820)
_GREEN = ((20, 115, 55), (74, 222, 128))
_RED = ((170, 35, 35), (248, 113, 113))
_AMBER = ((150, 95, 0), (251, 191, 36))
_GREY = ((95, 100, 105), (156, 163, 175))
_PROP_VALUE_MAX_WIDTH = 6000
_STARTUP_TIMESLICE_SECONDS = 0.010  # GUI-thread work between two event pumps
_USER_GUIDE = 'https://caspervg.github.io/SC4PIM-X/'
_LIST_WIDTH_SETTINGS = {'name': 'ColName', 'tgi': 'ColTGI', 'file': 'ColFile'}
_PROP_COL_SETTINGS = ('PropColName', 'PropColNameValue', 'PropColType', 'PropColRep')
_HEX_VALUE_RE = re.compile(r'^0x[0-9A-Fa-f]+(?:[\s,]+0x[0-9A-Fa-f]+)*$')
# property ID -> (type, group) of the resource its value names
_LINKED_RESOURCES = {709468037: (0, 2527069872), ITEM_ICON: (PNG_TYPE, PIM_GROUP),
                     LOT_RESOURCE_KEY: (EXEMPLAR_TYPE, LOT_GROUP)}
_PLAIN_EDITABLE = {32, OCCUPANT_SIZE, ITEM_NAME, ITEM_DESCRIPTION, ITEM_ICON, 1246398704, 1771767972,
                   SLOPE_BEFORE_FOUNDATION, 3919251084, WEALTH, PURPOSE, FAMILY, FILLING_DEGREE, 2854081430, SUBMENUS}
# (category, first CAM occupant group, lowest CAM stage); the last matching category counts
_CAM_STAGES = ((747617173, 3049261992, 9), (1821359013, 3049262000, 9), (210746286, 3049262008, 9),
               (2358229964, 3049261736, 9), (210746332, 3049261744, 9), (2895100907, 3049261752, 9),
               (1821359093, 3049261760, 9), (3431971841, 3049261768, 9), (749358378, 3049262112, 1),
               (747617303, 3049262760, 4), (1820235835, 3049262768, 4), (1821359580, 3049262776, 4))
_GROW_CATEGORIES = {
    'R$': 747617173, 'R$$': 1821359013, 'R$$$': 210746286, 'CS$': 2358229964, 'CS$$': 210746332,
    'CS$$$': 2895100907, 'CO$$': 1821359093, 'CO$$$': 3431971841, 'IA': 749358378, 'ID Anchor': 747617304,
    'ID Mech': 747617305, 'ID Out': 747617306, 'IM Anchor': 1820235836, 'IM Mech': 1820235837,
    'IM Out': 1820235838, 'IHT Anchor': 1821359581, 'IHT Mech': 1821359582, 'IHT Out': 1821359583}
_FAMILY_MESSAGE = ('Enter the family ID you want this building/prop to be part of\n\nPlease make sure you get your '
                   'own family range\nTo get your own range go to \n   http://www.sc4devotion.com\n'
                   '   http://www.simtropolis.com')
_preload_config_result = None
_faulthandler_file = None


def _env_true(name):
    return os.environ.get(name, '').strip().lower() in ('1', 'true', 'yes', 'on')


def _exit_after(stage):
    target = os.environ.get('SC4PIM_EXIT_AFTER', '').strip()
    if target and target == stage:
        logger.debug('exit after %s', stage)
        sys.exit(0)


def _default_plugins_root():
    return os.path.join(wx.StandardPaths.Get().GetDocumentsDir(), 'SimCity 4', 'Plugins')


def _modal(dlg, getter):
    """The result of method *getter* if the dialog is accepted, else None; destroys the dialog."""
    try:
        return getattr(dlg, getter)() if dlg.ShowModal() == wx.ID_OK else None
    finally:
        dlg.Destroy()


def _message(parent, message, title, style=wx.OK | wx.ICON_INFORMATION):
    dlg = wx.MessageDialog(parent, message, title, style)
    result = dlg.ShowModal()
    dlg.Destroy()
    return result


def _colour(pair):
    return UITheme.select(*pair)


def _png_bytes(image):
    output = io.BytesIO()
    image.save(output, 'PNG')
    return output.getvalue()


def _render_lot_icon(parent, virtual_dat, exemplar, title):
    frame = LotEditorWin(parent, -1, title, size=(800, 800))
    try:
        frame.Display(exemplar, virtual_dat, True)
        frame.Show()
        frame.on_draw()
        frame.on_draw()
        return SC4IconMakerDlg.compose_lot_icon(frame.Save())
    finally:
        # Destroy() would skip EVT_CLOSE and leave the redraw timer pending.
        frame.Close(True)


def _draw_model(frame, model):
    """Draw *model* in the preview of the main window with the chosen zoom, rotation and state."""
    zoom = frame.cbZoom.GetClientData(frame.cbZoom.GetSelection())
    rot = frame.cbRotation.GetClientData(frame.cbRotation.GetSelection())
    state, night = frame._resolve_state()
    frame._apply_night_mode(night)
    model.draw(frame.viewer, frame.staticFileName, zoom, rot, state)


def _free_preview_mesh(frame):
    viewer = frame.viewer
    if viewer is not None and viewer.s3d_mesh is not None:
        viewer.s3d_mesh.free_3d(viewer.s3d_textures_holder)
        viewer.s3d_mesh = None
        viewer.refresh(False)


# -- submenu actions -------------------------------------------------------------

def _submenu_done(window, message, title, style=wx.OK | wx.ICON_INFORMATION):
    wx.MessageBox(message, title, style, window)


def create_submenu_flow(window, frame, virtual_dat, source_icon=None, parent_id=None):
    """Author a new submenu button and offer to fill it. Returns its button ID, or None."""
    from .SC4NewSubmenuDlg import open_new_submenu_dialog

    prefixes = [(EXEMPLAR_TYPE, SUBMENU_BUTTON_GROUP), (PNG_TYPE, PIM_GROUP), (LTEXT_TYPE, PIM_GROUP)]
    taken = used_occupant_group_ids(virtual_dat)

    def next_iid():
        return free_iid(virtual_dat, prefixes, forbidden_ids=taken)

    result = open_new_submenu_dialog(window, virtual_dat, next_iid(), next_iid, source_icon=source_icon,
                                     parent_id=parent_id)
    if result is None:
        return None
    iid = result.button_id
    error = None
    if any(virtual_dat.getEntry(t, g, iid) is not None for t, g in prefixes):
        error = LEXNewSubmenuIdCollision
    elif iid in taken:
        error = LEXNewSubmenuOccupantGroupCollision % iid
    if error:
        _submenu_done(window, error, LEXNewSubmenuDialogTitle, wx.OK | wx.ICON_ERROR)
        return None
    file_name = unused_output_path(frame.rootFolder, safe_file_stem(result.name), '.SC4Desc')
    entries = submenu_button_entries(virtual_dat, result, file_name, frame.GID)
    write_entries_atomic(file_name, entries)
    publish_new_entries(virtual_dat, entries)
    _submenu_done(window, LEXNewSubmenuSuccess % (result.name, iid, os.path.basename(file_name)),
                  LEXNewSubmenuDialogTitle)
    assignment = _choose_post_create_assignment(window, result.name)
    if assignment == 'exemplar':
        exemplar_into_submenu_flow(window, virtual_dat, parent_id=iid)
    elif assignment == 'patch':
        patch_into_submenu_flow(window, frame, virtual_dat, parent_id=iid)
    return iid


def _choose_post_create_assignment(window, submenu_name):
    dlg = wx.Dialog(window, -1, LEXSubmenuPostCreateTitle, style=wx.DEFAULT_DIALOG_STYLE)
    choice = {'value': None}
    root = wx.BoxSizer(wx.VERTICAL)
    message = wx.StaticText(dlg, -1, LEXSubmenuPostCreateHelp % submenu_name)
    message.Wrap(520)
    root.Add(message, 0, wx.EXPAND | wx.ALL, 12)
    buttons = wx.BoxSizer(wx.HORIZONTAL)
    for label, value in ((LEXSubmenuPostCreateExemplar, 'exemplar'), (LEXSubmenuPostCreatePatch, 'patch'),
                         (LEXSubmenuPostCreateDone, None)):
        button = wx.Button(dlg, -1, label)
        button.Bind(wx.EVT_BUTTON,
                    lambda _event, value=value: (choice.update(value=value), dlg.EndModal(wx.ID_OK)))
        buttons.Add(button, 0, wx.LEFT, 8)
    root.Add(buttons, 0, wx.ALIGN_RIGHT | wx.LEFT | wx.RIGHT | wx.BOTTOM, 12)
    dlg.SetSizerAndFit(root)
    dlg.CentreOnParent()
    try:
        dlg.ShowModal()
        return choice['value']
    finally:
        dlg.Destroy()


def exemplar_into_submenu_flow(window, virtual_dat, seed=None, parent_id=None):
    """Assign buildings by editing their exemplars. Returns the number updated, or None if cancelled."""
    from .SC4SubmenuPatchDlg import MODE_EXEMPLAR, open_submenu_assignment_dialog

    result = open_submenu_assignment_dialog(window, virtual_dat, seed_target=seed, parent_id=parent_id,
                                            mode=MODE_EXEMPLAR)
    if result is None:
        return None
    removals = list(getattr(result, 'removals', ()))
    packages, skipped = plan_exemplar_submenu_updates(result.targets, result.parent_id, removals=removals)
    count = sum(len(targets) for targets in packages.values())
    if not count:
        _submenu_done(window, LEXSubmenuExemplarNothingToUpdate, LEXSubmenuExemplarBatchDialogTitle)
        return 0
    if wx.MessageBox(LEXSubmenuExemplarConfirm % (count, len(packages), len(skipped)),
                     LEXSubmenuExemplarConfirmTitle, wx.YES_NO | wx.NO_DEFAULT | wx.ICON_WARNING,
                     window) != wx.YES:
        return None
    updated, failures, backups = execute_exemplar_submenu_updates(
        virtual_dat, packages, result.parent_id, create_backups=result.create_backups,
        remove_tgis={target.tgi for target in removals})
    if failures:
        details = '\n'.join('%s: %s' % (os.path.basename(path), error) for path, error in failures)
        _submenu_done(window, LEXSubmenuExemplarResultPartial % (len(updated), len(failures), details),
                      LEXSubmenuExemplarResultTitle, wx.OK | wx.ICON_WARNING)
    else:
        _submenu_done(window, LEXSubmenuExemplarResultSuccess % (len(updated), len(packages), len(backups)),
                      LEXSubmenuExemplarResultTitle)
    return len(updated)


def patch_into_submenu_flow(window, frame, virtual_dat, seed=None, parent_id=None):
    """Assign items with Exemplar Patch cohorts. Returns the number patched, or None if cancelled."""
    from .SC4SubmenuPatchDlg import open_submenu_patch_dialog

    result = open_submenu_patch_dialog(window, virtual_dat, seed_target=seed, parent_id=parent_id)
    if result is None:
        return None
    buildings, flora = ([t for t in result.targets if t.kind == kind] for kind in ('building', 'flora'))
    prefixes = [(COHORT_TYPE, EXEMPLAR_PATCH_GROUP)]
    first_id = second_id = free_iid(virtual_dat, prefixes)
    while buildings and flora and second_id == first_id:
        second_id = free_iid(virtual_dat, prefixes)
    file_name = unused_output_path(frame.rootFolder, 'SubmenuPatch_0x%08X' % result.parent_id, '.SC4Desc')
    entries, count = [], 0
    for iid, targets, values in ((first_id, buildings, ((SUBMENUS, (result.parent_id,)),)),
                                 (second_id, flora, ((SUBMENU_PARENT, (result.parent_id,)), (0x8A2602CC, (4,))))):
        if not targets:
            continue
        flat = tuple(v for t in targets for v in (t.tgi[1], t.tgi[2]))
        lines = [prop_line(virtual_dat, key, value) for key, value in ((PATCH_TARGETS, flat), *values)]
        entries.append(saved_exemplar(virtual_dat, (COHORT_TYPE, EXEMPLAR_PATCH_GROUP, int(iid) & 0xFFFFFFFF),
                                      file_name, lines, cohort=True))
        count += len(targets)
    write_entries_atomic(file_name, entries)
    publish_new_entries(virtual_dat, entries)
    _submenu_done(window, LEXSubmenuPatchSuccess % (count, os.path.basename(file_name)), LEXSubmenuPatchDialogTitle)
    return count


def change_submenu_icon_flow(window, virtual_dat, menu_entry):
    """Replace or add the PNG icon of a submenu button, rewriting only that entry of its package."""
    from .SC4MenuScanner import menu_icon_entry, menu_icon_png
    from .SC4NewSubmenuDlg import open_submenu_icon_dialog

    def fail(message, style=wx.OK | wx.ICON_ERROR):
        _submenu_done(window, message, LEXSubmenuIconDialogTitle, style)
        return False

    icon_entry = menu_icon_entry(virtual_dat, menu_entry)
    if icon_entry is not None:
        target_file, old_tgi = icon_entry.fileName, tuple(icon_entry.tgi)
    elif menu_entry.tgi is not None and menu_entry.file_name:
        target_file, old_tgi = menu_entry.file_name, None
    else:
        return fail(LEXSubmenuIconNoTarget, wx.OK | wx.ICON_INFORMATION)
    current = None
    png = menu_icon_png(virtual_dat, menu_entry)
    if png:
        try:
            current = Image.open(io.BytesIO(png)).convert('RGB')
        except Exception:
            current = None
    image = open_submenu_icon_dialog(window, menu_entry.label, current_image=current)
    if image is None:
        return False
    entries = list(virtual_dat.LoadedEntriesOfFile(target_file))
    if not entries:
        return fail(LEXSubmenuIconWriteFailed % target_file)
    icon_id = menu_entry.icon_id if menu_entry.icon_id is not None else menu_entry.value
    replacement = new_entry((PNG_TYPE, PIM_GROUP, icon_id), target_file, _png_bytes(image))
    try:
        for entry in entries:
            entry.read_file(None, True, False)
        rewritten = [replacement if tuple(entry.tgi) == old_tgi else entry for entry in entries]
        if all(entry is not replacement for entry in rewritten):
            rewritten.append(replacement)
        write_entries_atomic(target_file, rewritten)
    except Exception as exc:
        logger.exception('Failed to write submenu icon into %s', target_file)
        return fail(LEXSubmenuIconWriteFailed % exc)
    publish_new_entries(virtual_dat, [replacement])
    _submenu_done(window, LEXSubmenuIconSuccess % (menu_entry.label, os.path.basename(target_file)),
                  LEXSubmenuIconDialogTitle)
    return True


def remove_member_from_submenu_flow(window, virtual_dat, menu_id, member):
    from .SC4MenuScanner import VIA_PATCH

    title = LEXSubmenuTreeRemoveConfirmTitle

    def done(message, style=wx.OK | wx.ICON_INFORMATION, result=True):
        _submenu_done(window, message, title, style)
        return result

    def refused():
        return done(LEXSubmenuTreeRemoveNotWritable % member.name, wx.OK | wx.ICON_WARNING, False)

    if wx.MessageBox(LEXSubmenuTreeRemoveConfirm % member.name, title,
                     wx.YES_NO | wx.NO_DEFAULT | wx.ICON_WARNING, window) != wx.YES:
        return False
    try:
        if member.via == VIA_PATCH:
            if not remove_patch_submenu_member(virtual_dat, menu_id, member.tgi):
                return refused()
            return done(LEXSubmenuTreeRemoveSuccess % member.name)
        exemplar = getattr(getattr(member, 'descriptor', None), 'exemplar', None)
        file_name = getattr(getattr(exemplar, 'entry', None), 'fileName', None)
        if exemplar is None or not writable(file_name):
            return refused()
        if member.kind == 'flora':
            exemplar.RemoveProp(SUBMENU_PARENT)
            exemplar.RemoveProp(0x8A2602CC)
            exemplar.Maj()
        else:
            remove_submenu_membership(virtual_dat, exemplar, menu_id)
        write_entries_atomic(file_name, list(virtual_dat.LoadedEntriesOfFile(file_name)), bRecompress=False)
        invalidate_menu_cache(virtual_dat)
        return done(LEXSubmenuTreeRemoveSuccess % member.name)
    except Exception as exc:
        logger.exception('Could not remove %s from submenu 0x%08X', member.name, menu_id)
        return done(LEXSubmenuTreeRemoveFailed % (member.name, exc), wx.OK | wx.ICON_ERROR, False)


def open_submenu_tree_view(frame, virtual_dat):
    from .SC4SubmenuTreeDlg import SubmenuTreeActions, open_submenu_tree

    def open_menu(tgi):
        # Submenu buttons have no descriptor of their own; wrap the entry for the property page.
        entry = virtual_dat.getEntry(*tgi)
        if getattr(entry, 'exemplar', None) is not None:
            frame.FillPropList(BuildingDesc(entry), False)

    actions = SubmenuTreeActions(
        new_submenu=lambda parent_id: create_submenu_flow(frame, frame, virtual_dat, parent_id=parent_id),
        edit_exemplars=lambda parent_id: exemplar_into_submenu_flow(frame, virtual_dat, parent_id=parent_id),
        create_patch=lambda parent_id: patch_into_submenu_flow(frame, frame, virtual_dat, parent_id=parent_id),
        open_descriptor=lambda descriptor: frame.FillPropList(descriptor, False),
        open_menu=open_menu,
        change_icon=lambda menu_entry: change_submenu_icon_flow(frame, virtual_dat, menu_entry),
        remove_member=lambda menu_id, member: remove_member_from_submenu_flow(frame, virtual_dat, menu_id, member))
    return open_submenu_tree(frame, virtual_dat, actions=actions)


# -- T21 --------------------------------------------------------------------------

def _ask_t21_copy(parent, virtual_dat, plugins_dir, *, name, src_path, gid, modes, scan_jobs=(), tgi=None):
    """Copy T21 / New T21 dialog. Returns (mode, path, iid, name, wins) or None;
    *wins* is False when the file loads before the one that gives the T21 of *tgi* now."""
    from .T21ManagerDlg import CopyT21Dlg

    maxis = virtual_dat.maxis_folder
    loaded = virtual_dat.TGIIndex
    winner = virtual_dat.getEntry(*tgi) if tgi is not None else None
    dlg = CopyT21Dlg(
        parent, name=name, src_path=src_path,
        src_protected=bool(src_path) and is_protected_archive(src_path, maxis),
        plugins_dir=plugins_dir, stem_of=safe_file_stem,
        suggested_iid=allocate_unique_t21_iid(virtual_dat, gid),
        iid_in_use=lambda iid: (EXEMPLAR_TYPE_ID, gid, iid) in loaded,
        is_protected=lambda path: is_protected_archive(path, maxis), modes=modes,
        load_key=(lambda path: load_order_key(path, scan_jobs)) if scan_jobs else None,
        winner_path=winner.fileName if winner is not None else '',
        src_iid=tgi[2] if tgi is not None else None)
    try:
        return (dlg.mode, dlg.path, dlg.iid, dlg.name, dlg.wins) if dlg.ShowModal() == wx.ID_OK else None
    finally:
        dlg.Destroy()


def publish_new_t21_entry(nb, virtual_dat, entry, is_override=False, shadowed=False, open_tab=True):
    """Register and list a new T21 entry, and open it in a tab of *nb* if *open_tab*. Returns its descriptor.
    *shadowed*: its file loads before the file of the same TGI, so the game keeps that T21."""
    tgi = tuple(entry.tgi)
    if shadowed:
        virtual_dat.shadowed.setdefault(tgi, []).append(entry.fileName)
        virtual_dat.shadowed_entries.setdefault(tgi, []).append(entry)
        is_override = False
    else:
        if is_override:
            for old in [d for d in virtual_dat.t21Descriptors if d.tgi == tgi]:
                virtual_dat.UnregisterT21Descriptor(old)
                old.is_shadowed = True
                virtual_dat.RegisterT21Descriptor(old, shadowed=True)
            remove_descriptors_for_tgis(virtual_dat, (tgi,))
        virtual_dat.addEntries([entry], None, False, False)
    category = virtual_dat.categories.get(T21_CATEGORY_ID)
    if category is not None and is_override:
        for other in virtual_dat.t21ShadowedDescriptors:
            if other.tgi == tgi and other not in category.descriptors:
                category.descriptors.append(other)
    desc = virtual_dat.AddT21Entry(entry, shadowed=shadowed, release_exemplar=False)
    if is_override:
        nb.RefreshOpenDescriptor(desc, virtual_dat)
    if open_tab:
        nb.AddNewDesc(desc, virtual_dat, False)
    if nb.parent.listItemsCat is category:
        nb.parent.FillItemsList(category)
    nb.parent.tree.RefreshCounts()
    return desc


# -- widgets -----------------------------------------------------------------------

class StartupPanel(wx.Panel):
    """Startup status and progress; its updates may come from any thread."""

    def __init__(self, parent, title='please wait'):
        wx.Panel.__init__(self, parent, -1)
        self.SetBackgroundColour(wx.SystemSettings.GetColour(wx.SYS_COLOUR_WINDOW))
        self.errors = []
        self.value = 0
        outer = wx.BoxSizer(wx.VERTICAL)
        row = wx.BoxSizer(wx.HORIZONTAL)
        texts = wx.BoxSizer(wx.VERTICAL)
        self.label_g1 = wx.StaticText(self, -1, title, style=wx.ST_ELLIPSIZE_MIDDLE)
        font = self.label_g1.GetFont()
        font.SetWeight(wx.FONTWEIGHT_BOLD)
        self.label_g1.SetFont(font)
        texts.Add(self.label_g1, 0, wx.EXPAND | wx.BOTTOM, 3)
        self.label_detail = wx.StaticText(self, -1, '', style=wx.ST_ELLIPSIZE_MIDDLE)
        texts.Add(self.label_detail, 0, wx.EXPAND)
        row.Add(texts, 1, wx.EXPAND | wx.RIGHT, 12)
        self.g1 = wx.Gauge(self, -1, 1000, size=wx.Size(240, -1))
        row.Add(self.g1, 0, wx.ALIGN_CENTER_VERTICAL)
        outer.Add(row, 0, wx.EXPAND | wx.ALL, 10)
        self.SetSizer(outer)
        self._pulse_timer = wx.Timer(self)
        self.Bind(wx.EVT_TIMER, lambda _event: self.g1.Pulse(), self._pulse_timer)

    def StartPulse(self):
        if not wx.IsMainThread():
            wx.CallAfter(self.StartPulse)
            return
        self._pulse_timer.Start(120)

    def StopPulse(self):
        if not wx.IsMainThread():
            wx.CallAfter(self.StopPulse)
            return
        if self._pulse_timer.IsRunning():
            self._pulse_timer.Stop()
        self.g1.SetValue(0)  # stopping the timer alone leaves the native marquee running

    def SetProgress(self, value, maximum=None):
        if not wx.IsMainThread():
            wx.CallAfter(self.SetProgress, value, maximum)
            return
        if maximum is None or maximum <= 0:
            if not self._pulse_timer.IsRunning():
                self._pulse_timer.Start(120)
            return
        if self._pulse_timer.IsRunning():
            self._pulse_timer.Stop()
        maximum = int(maximum)
        if self.g1.GetRange() != maximum:
            self.g1.SetRange(maximum)
        self.g1.SetValue(max(0, min(int(value), maximum)))

    def Increment(self):
        self.value += 1

    def SetStatus(self, text, detail='', progress=None):
        """*progress* is (value, maximum)."""
        if not wx.IsMainThread():
            wx.CallAfter(self.SetStatus, text, detail, progress)
            return
        if self.label_g1.GetLabel() != text:
            self.label_g1.SetLabel(text)
        self.label_detail.SetLabel(detail)
        if progress is not None:
            self.SetProgress(progress[0], progress[1])

    def LogError(self, what):
        self.errors.append(str(what))

    def SetReady(self, background_work=False):
        self.SetStatus(startupWorkspaceReady, startupFinishingPreviewCache if background_work else '')


class StartupPreviewPanel(wx.Panel):
    """Startup thumbnail rendering, in the place of the model viewer."""

    def __init__(self, parent):
        wx.Panel.__init__(self, parent, -1, size=wx.Size(288, 256))
        self.SetMinSize(wx.Size(288, 256))
        self.SetBackgroundColour(wx.SystemSettings.GetColour(wx.SYS_COLOUR_WINDOW))
        self.preview_sizer = wx.BoxSizer(wx.VERTICAL)
        self.preview_bitmap = wx.StaticBitmap(self, -1, wx.Bitmap(1, 1))
        self.preview_label = wx.StaticText(self, -1, '')
        self.preview_sizer.Add(self.preview_bitmap, 0, wx.ALIGN_CENTER | wx.TOP, 6)
        self.preview_sizer.Add(self.preview_label, 0, wx.ALIGN_CENTER | wx.ALL, 5)
        self.SetSizer(self.preview_sizer)
        self.preview_bitmap.Hide()
        self.preview_label.Hide()
        self._embedded_preview = None

    def AttachPreview(self, panel, label=''):
        self.ClearPreview(destroy_embedded=True)
        self._embedded_preview = panel
        self.preview_sizer.Insert(0, panel, 0, wx.ALIGN_CENTER)
        self.preview_label.SetLabel(label)
        self.preview_label.Show(bool(label))
        panel.Show()
        self.Layout()
        self.GetParent().Layout()

    def ShowBitmapPreview(self, item, bitmap):
        if bitmap is None or not bitmap.IsOk():
            return
        if self._embedded_preview is not None:
            self.ClearPreview(destroy_embedded=True)
        image = bitmap.ConvertToImage().Scale(256, 171, wx.IMAGE_QUALITY_BICUBIC)
        self.preview_bitmap.SetBitmap(image.ConvertToBitmap())
        self.preview_label.SetLabel(getattr(item, 'hex_iid', str(item)))
        self.preview_bitmap.Show()
        self.preview_label.Show()
        self.Layout()
        self.GetParent().Layout()

    def ClearPreview(self, destroy_embedded=False):
        panel = self._embedded_preview
        if panel is not None:
            self.preview_sizer.Detach(panel)
            panel.Hide()
            if destroy_embedded:
                panel.Destroy()
            self._embedded_preview = None
        self.preview_bitmap.Hide()
        self.preview_label.SetLabel('')
        self.preview_label.Hide()
        self.Layout()


class _TextListCtrl(ULC.UltimateListCtrl):
    """Owner-drawn report list whose last column follows the client width."""

    def __init__(self, parent, extra_style=0):
        ULC.UltimateListCtrl.__init__(
            self, parent, -1, agwStyle=ULC.ULC_REPORT | ULC.ULC_HRULES | ULC.ULC_SHOW_TOOLTIPS | extra_style)
        self.Bind(wx.EVT_SIZE, self._on_size)

    def _text_info(self, index, label, col=None):
        info = ULC.UltimateListItem()
        info._itemId = index
        if col is not None:
            info._col = col
        info._mask = ULC.ULC_MASK_TEXT
        label = label or ''
        info._text = label
        if '\n' in label or '\r' in label:  # ULC refuses multiline cells without variable row heights
            info._text = re.sub(r'\r\n|\r|\n', ' ', label)
            info._tooltip = label
            info._mask |= ULC.ULC_MASK_TOOLTIP
        return info

    def _on_size(self, event):
        event.Skip()
        wx.CallAfter(self.AutoFillLastColumn)

    def AutoFillLastColumn(self):
        if not self:
            return
        count = self.GetColumnCount()
        if count >= 2:
            used = sum(self.GetColumnWidth(c) for c in range(count - 1))
            self._fit_last_column(count - 1, self.GetClientSize().width - used - 4)


class RecomputePreviewListCtrl(_TextListCtrl):
    def __init__(self, parent):
        _TextListCtrl.__init__(self, parent, ULC.ULC_SINGLE_SEL)

    def InsertItem(self, index, label):
        info = self._text_info(index, label)
        info._mask |= ULC.ULC_MASK_KIND
        info._kind = 1  # checkbox
        self._mainWin.InsertItem(info)
        return index

    def InsertHeaderItem(self, index, label):
        info = self._text_info(index, label)
        info.SetTextColour(wx.Colour(78, 86, 94))
        font = self.GetFont()
        font.SetWeight(wx.FONTWEIGHT_BOLD)
        info.SetFont(font)
        info._mask |= ULC.ULC_MASK_FONTCOLOUR | ULC.ULC_MASK_FONT
        self._mainWin.InsertItem(info)
        return index

    def SetItem(self, index, col, label):
        self._mainWin.SetItem(self._text_info(index, label, col))
        return True

    def SetCellImage(self, index, col, image):
        self.SetItemColumnImage(index, col, image)

    def CheckItem(self, index, checked, send_event=False):
        item = self._mainWin.GetItem(ULC.CreateListItem(index, 0), 0)
        self._mainWin.CheckItem(item, checked, send_event)

    def SetCellTextColour(self, index, col, colour):
        info = ULC.UltimateListItem()
        info._itemId = index
        info._col = col
        info._mask = ULC.ULC_MASK_FONTCOLOUR
        info.SetTextColour(colour)
        self._mainWin.SetItem(info)

    def SetRowTextColour(self, index, colour):
        for col in range(self.GetColumnCount()):
            self.SetCellTextColour(index, col, colour)

    def _fit_last_column(self, col, remaining):
        if remaining > 80:
            self.SetColumnWidth(col, remaining)


class PropListCtrl(_TextListCtrl):
    """The property table, with monospace hex cells. It takes wx.ListCtrl style (index, col, label) calls."""

    def __init__(self, parent):
        _TextListCtrl.__init__(self, parent)
        self._mono = _monospace_font(self.GetFont())
        self._value_cells = {}  # row -> (text, font) of the last column
        self._value_width = None  # None: to be measured again

    def _text_info(self, index, label, col=None):
        info = _TextListCtrl._text_info(self, index, label, col)
        # An explicit colour stays readable on the pale selection background.
        info.SetTextColour(self.GetForegroundColour())
        info._mask |= ULC.ULC_MASK_FONTCOLOUR
        return info

    def InsertItem(self, *args):
        if len(args) == 1:
            return ULC.UltimateListCtrl.InsertItem(self, args[0])
        self._mainWin.InsertItem(self._text_info(*args))
        return args[0]

    def SetItem(self, *args):
        if len(args) == 1:
            return ULC.UltimateListCtrl.SetItem(self, args[0])
        index, col, label = args
        info = self._text_info(index, label, col)
        mono = col == 1 or (col == 4 and _is_hex_value(info._text))
        if mono:
            info.SetFont(self._mono)
            info._mask |= ULC.ULC_MASK_FONT
        if col == self.GetColumnCount() - 1:
            self._value_cells[index] = (info._text, self._mono if mono else None)
            self._value_width = None
        self._mainWin.SetItem(info)
        return True

    def DeleteAllItems(self):
        self._value_cells = {}
        self._value_width = None
        return ULC.UltimateListCtrl.DeleteAllItems(self)

    def DeleteItem(self, index):
        self._value_cells = {i - (i > index): cell for i, cell in self._value_cells.items() if i != index}
        self._value_width = None
        return ULC.UltimateListCtrl.DeleteItem(self, index)

    def _fit_last_column(self, col, remaining):
        # The last column may grow past the client width to show its longest value.
        if self._value_width is None:
            widest = max((self.GetFullTextExtent(text, font)[0]
                          for text, font in self._value_cells.values() if text), default=0)
            self._value_width = min(widest + 16, _PROP_VALUE_MAX_WIDTH) if widest else 0
        width = max(remaining, self._value_width)
        if width > 60 and width != self.GetColumnWidth(col):
            self.SetColumnWidth(col, width)


def _is_hex_value(text):
    return bool(_HEX_VALUE_RE.match(text.strip())) if text else False


def _monospace_font(base_font):
    # Consolas first: the list draws into a buffer (no ClearType), where thin faces look blurred.
    try:
        available = set(wx.FontEnumerator.GetFacenames())
    except Exception:
        available = set()
    face = next((n for n in ('Consolas', 'Cascadia Mono', 'Courier New') if n in available), '')
    return wx.Font(base_font.GetPointSize(), wx.FONTFAMILY_TELETYPE, wx.FONTSTYLE_NORMAL, wx.FONTWEIGHT_NORMAL,
                   faceName=face)


class RecomputePreviewDialog(wx.Dialog):
    """Dry run of a category property rebuild."""

    def __init__(self, parent, category, filling_degree):
        wx.Dialog.__init__(self, parent, -1, "%s - %s" % (recomputePreviewTitle, category.Name),
                           style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER)
        UITheme.apply_app_icon(self)
        self.page = parent
        self.category = category
        self.rows = []
        self._apply_all = False
        self._visible_row_indices = []
        self._preview_timer = wx.Timer(self)
        root = wx.BoxSizer(wx.VERTICAL)
        bottom = wx.LEFT | wx.RIGHT | wx.BOTTOM
        degree = wx.BoxSizer(wx.HORIZONTAL)
        degree.Add(wx.StaticText(self, -1, recomputePreviewFillingDegree), 0,
                   wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 8)
        self.fillingDegree = wx.TextCtrl(self, -1, str(filling_degree), style=wx.TE_PROCESS_ENTER)
        self.showUnchanged = wx.CheckBox(self, -1, recomputePreviewShowUnchanged)
        degree.Add(self.fillingDegree, 0, wx.RIGHT, 6)
        degree.Add(self.showUnchanged, 0, wx.ALIGN_CENTER_VERTICAL)
        root.Add(degree, 0, wx.EXPAND | wx.ALL, 8)
        self.list = RecomputePreviewListCtrl(self)
        for col, (label, width) in enumerate((
                (recomputePreviewColApply, 55), (recomputePreviewColStatus, 90), (recomputePreviewColTrend, 38),
                (recomputePreviewColProperty, 220), (recomputePreviewColCurrent, 260),
                (recomputePreviewColRecomputed, 260))):
            self.list.InsertColumn(col, label, width=width)
        self._trend_images = wx.ImageList(16, 16, True)
        self._trend_icon_indices = {
            delta: self._trend_images.Add(icon_bitmap(name, 16, UITheme.as_html(_colour(pair))))
            for delta, name, pair in ((1, "arrow-up", _GREEN), (-1, "arrow-down", _RED), (0, "minus", _GREY))}
        self.list.SetImageList(self._trend_images, wx.IMAGE_LIST_SMALL)
        root.Add(self.list, 1, wx.EXPAND | bottom, 8)
        self.status = wx.StaticText(self, -1, "")
        root.Add(self.status, 0, wx.EXPAND | bottom, 8)

        def button(label, icon, handler, window_id=-1):
            control = wx.Button(self, window_id, label)
            set_button_icon(control, icon)
            self.Bind(wx.EVT_BUTTON, handler, control)
            return control

        selectors = wx.BoxSizer(wx.HORIZONTAL)
        self.selectAll = button(recomputePreviewSelectAll, "select-all", self.OnSelectAll)
        self.selectNone = button(recomputePreviewSelectNone, "deselect", self.OnSelectNone)
        selectors.Add(self.selectAll, 0, wx.RIGHT, 4)
        selectors.Add(self.selectNone, 0, wx.RIGHT, 4)
        root.Add(selectors, 0, wx.ALIGN_RIGHT | bottom, 8)
        buttons = wx.BoxSizer(wx.HORIZONTAL)
        self.applySelected = button(recomputePreviewApplySelected, "check", self.OnApplySelected, wx.ID_OK)
        self.applyAll = button(recomputePreviewApplyAll, "checks", self.OnApplyAll)
        self.cancel = dialog_button(self, wx.ID_CANCEL)
        self.applySelected.SetDefault()
        buttons.AddStretchSpacer(1)
        buttons.Add(self.applySelected, 0, wx.RIGHT, 6)
        buttons.Add(self.applyAll, 0, wx.RIGHT, 6)
        buttons.Add(self.cancel, 0)
        root.Add(buttons, 0, wx.EXPAND | bottom, 8)
        self.SetSizer(root)
        self.SetMinSize((900, 480))
        self.SetSize((980, 560))
        self.Bind(wx.EVT_TEXT_ENTER, self.OnPreview, self.fillingDegree)
        self.Bind(wx.EVT_TEXT, self.OnFillingDegreeChanged, self.fillingDegree)
        self.Bind(wx.EVT_TIMER, self.OnPreviewTimer, self._preview_timer)
        self.Bind(wx.EVT_CHECKBOX, self.OnShowUnchanged, self.showUnchanged)
        self.list.Bind(ULC.EVT_LIST_ITEM_CHECKED, self.OnTableChecked)
        self.RefreshPreview()
        self.Layout()
        self.CentreOnParent()

    def _update_apply_summary(self):
        selected = sum(1 for row in self.rows if row["selected"])
        self.applySelected.SetLabel(recomputePreviewApplySelectedCount % selected)
        self.applySelected.Enable(selected > 0)
        self.Layout()

    def FillingDegreeValue(self):
        try:
            value = float(self.fillingDegree.GetValue().strip())
        except ValueError:
            raise ValueError(recomputePreviewInvalidFillingDegree)
        if value < 0.0:
            raise ValueError(recomputePreviewInvalidFillingDegree)
        return value

    def RefreshPreview(self):
        try:
            filling_degree = self.FillingDegreeValue()
        except ValueError as exc:
            self.status.SetLabel(str(exc))
            return
        self.rows = build_recompute_preview_rows(self.page.virtual_dat, self.page.exemplar, self.category,
                                                 self.page.parent.parent.GID, filling_degree)
        self.RefreshList()

    def RefreshList(self):
        groups = [(recomputePreviewStatusAdd, recomputePreviewGroupAdd, _GREEN),
                  (recomputePreviewStatusUpdate, recomputePreviewGroupUpdate, _AMBER),
                  (recomputePreviewStatusRemove, recomputePreviewGroupRemove, _RED)]
        if self.showUnchanged.GetValue():
            groups.append((recomputePreviewStatusSame, recomputePreviewGroupSame, _GREY))
        table = self.list
        table.Freeze()
        try:
            table.DeleteAllItems()
            self._visible_row_indices = []
            for status, label, colour in groups:
                group = [(index, row) for index, row in enumerate(self.rows) if row["status"] == status]
                if not group:
                    continue
                header = table.InsertHeaderItem(table.GetItemCount(), "%s (%d)" % (label, len(group)))
                table.SetRowTextColour(header, _colour(((78, 86, 94), (186, 194, 204))))
                for index, row in group:
                    item = table.InsertItem(table.GetItemCount(), "")
                    self._visible_row_indices.append((item, index))
                    table.SetItem(item, 1, "[%s]" % status)
                    table.SetItem(item, 2, "")
                    if row["delta"] in self._trend_icon_indices:
                        table.SetCellImage(item, 2, self._trend_icon_indices[row["delta"]])
                    for col, key in ((3, "name"), (4, "current"), (5, "recomputed")):
                        table.SetItem(item, col, row[key])
                    table.SetCellTextColour(item, 1, _colour(colour))
                    if row["delta"] in (1, -1):
                        table.SetCellTextColour(item, 5, _colour(_GREEN if row["delta"] == 1 else _RED))
                    table.CheckItem(item, bool(row["selected"]))
            if not self._visible_row_indices:
                table.SetItem(table.InsertItem(0, ""), 3, recomputePreviewNoChanges)
            self.status.SetLabel(recomputePreviewCount % (
                sum(1 for row in self.rows if row["status"] != recomputePreviewStatusSame),
                sum(1 for row in self.rows if row["selected"])))
            self._update_apply_summary()
        finally:
            table.Thaw()

    def _sync_checks(self):
        if not hasattr(self.list, "IsItemChecked"):
            return
        for item, index in self._visible_row_indices:
            if 0 <= index < len(self.rows):
                self.rows[index]["selected"] = self.list.IsItemChecked(item)
        self._update_apply_summary()

    def SelectedRows(self):
        self._sync_checks()
        return [row for row in self.rows if row["selected"]]

    def OnPreview(self, event):
        if self._preview_timer.IsRunning():
            self._preview_timer.Stop()
        self.RefreshPreview()

    def OnFillingDegreeChanged(self, event):
        self._preview_timer.StartOnce(250)
        event.Skip()

    def OnPreviewTimer(self, event):
        self.RefreshPreview()

    def OnShowUnchanged(self, event):
        self._sync_checks()
        self.RefreshList()

    def OnTableChecked(self, event):
        self._sync_checks()
        event.Skip()

    def _select_changes(self):
        for row in self.rows:
            if row["status"] != recomputePreviewStatusSame:
                row["selected"] = True

    def OnSelectAll(self, event):
        self._select_changes()
        self.RefreshList()

    def OnSelectNone(self, event):
        for row in self.rows:
            row["selected"] = False
        self.RefreshList()

    def OnApplySelected(self, event):
        self._apply_all = False
        self.EndModal(wx.ID_OK)

    def OnApplyAll(self, event):
        self._select_changes()
        self._apply_all = True
        self.EndModal(wx.ID_OK)


def _load_exemplar(entry, virtual_dat):
    """Parse the exemplar once and drop the body; False if the file cannot be read."""
    if 'exemplar' not in entry.__dict__:
        try:
            entry.read_file(None, True, True)
        except OSError as exc:  # e.g. a path too long for Windows: skip the entry, not the startup
            logger.warning('Skipping unreadable entry %s in %s: %s', entry.tgi, entry.fileName, exc)
            return False
        entry.exemplar = SC4Exemplar(entry, virtual_dat)
    entry.rawContent = entry.content = None
    return True


class MyTreeCtrl(wx.TreeCtrl):

    def __init__(self, virtual_dat, wx_parent, main_frame, style, size):
        wx.TreeCtrl.__init__(self, wx_parent, -1, style=style | wx.TR_EDIT_LABELS, size=size)
        self.parent = main_frame
        self.virtual_dat = virtual_dat

        def node(parent, label, data=None):
            item = self.AppendItem(parent, label)
            if data is not None:
                self.SetItemData(item, data)
            return item

        self.root = self.AddRoot(treeRootMsg)
        self.resources_item = node(self.root, treeResourceMsg)
        self.standard_models_item = node(self.resources_item, treeStdModelMsg, virtual_dat.standardModels)
        self.other_models_item = node(self.resources_item, treeOtherModelMsg, virtual_dat.otherModels)
        self.atcs_item = node(self.resources_item, treeAnimMsg, virtual_dat.atcs)
        self.descriptions_item = node(self.root, treeDescMsg)

        def add_category(category, parent):
            category.item = node(parent, category.Name, category)
            for child in category.childs:
                add_category(child, category.item)

        add_category(virtual_dat.rootCategory, self.descriptions_item)
        self.entry2Item = {}
        self.families = {}
        self.Bind(wx.EVT_RIGHT_DOWN, self.OnRightDown)
        self.Bind(wx.EVT_TREE_BEGIN_LABEL_EDIT, self.OnBeginEdit)
        self.Bind(wx.EVT_TREE_END_LABEL_EDIT, self.OnEndEdit)

    def _walk(self, item=None):
        """All items, parents before children."""
        if item is None:
            item = self.GetRootItem()
        yield item
        child, _cookie = self.GetFirstChild(item)
        while child.IsOk():
            yield from self._walk(child)
            child = self.GetNextSibling(child)

    def _item_key(self, item):
        """A stable string for the saved expansion state, or None."""
        for fixed, key in ((self.root, 'root'), (self.resources_item, 'res'), (self.standard_models_item, 'std'),
                           (self.other_models_item, 'oth'), (self.atcs_item, 'atc'),
                           (self.descriptions_item, 'desc')):
            if item == fixed:
                return key
        data = self.GetItemData(item)
        if data is not None and hasattr(data, 'ID') and hasattr(data, 'descriptors'):
            return 'cat:%s' % (data.ID,)
        return None

    def RefreshCounts(self):
        """Append the descriptor count to the labels."""
        self.Freeze()
        try:
            for item, base in ((self.standard_models_item, treeStdModelMsg),
                               (self.other_models_item, treeOtherModelMsg), (self.atcs_item, treeAnimMsg)):
                data = self.GetItemData(item)
                self.SetItemText(item, '%s (%d)' % (base, len(data) if data is not None else 0))
            for category in self.virtual_dat.categories.values():
                item = getattr(category, 'item', None)
                if item is None or not item.IsOk():
                    continue
                count = len(category.descriptors)
                self.SetItemText(item, '%s (%d)' % (category.Name, count) if count else category.Name)
        finally:
            self.Thaw()

    def GetExpandedKeys(self):
        keys = (self._item_key(item) for item in self._walk()
                if self.ItemHasChildren(item) and self.IsExpanded(item))
        return [key for key in keys if key is not None]

    def ApplyExpandedKeys(self, keys):
        wanted = set(keys or [])
        if not wanted:
            return
        self.Freeze()
        try:
            self.CollapseAll()
            for item in self._walk():
                if self._item_key(item) in wanted:
                    self.Expand(item)
        finally:
            self.Thaw()

    def _show(self, item):
        self.EnsureVisible(item)
        self.SelectItem(item)

    def FindCategory(self, text, after_selection=False):
        """Select the next item whose label contains *text*; with *after_selection* start past the selection."""
        needle = (text or '').strip().lower()
        if not needle:
            return False
        items = list(self._walk())
        start = 0
        if after_selection:
            current = self.GetSelection()
            start = next((i + 1 for i, item in enumerate(items) if item == current), 0)
        for item in items[start:] + items[:start]:
            if needle in self.GetItemText(item).lower():
                self._show(item)
                return True
        return False

    @staticmethod
    def _is_unnamed_family(data):
        return data is not None and data.__class__ == DictWrapper and data.parentID == 4089087265

    def OnBeginEdit(self, event):
        if not self._is_unnamed_family(self.GetItemData(event.GetItem())):
            event.Veto()

    def OnEndEdit(self, event):
        """Naming a family writes its cohort file."""
        if event.IsEditCancelled():
            return
        item = event.GetItem()
        data = self.GetItemData(item)
        label = event.GetLabel()
        vdat = self.virtual_dat
        family = data.ID
        iid = family + 0x10000000 & 0xFFFFFFFF
        path = os.path.join(self.parent.rootFolder, 'Family %s-0x%08x-0x%08x-0x%08x.SC4Desc' % (
            label, COHORT_TYPE, FAMILY_GROUP, iid))
        members = vdat.categories[family].descriptors
        kind = members[0].exemplar.GetProp(16)[0] if members else 30
        lines = [text_line(vdat, 16, '0x%08X' % kind), text_line(vdat, 32, str(label)),
                 text_line(vdat, FAMILY, '0x%08X' % family)]
        entry = new_exemplar(vdat, (COHORT_TYPE, FAMILY_GROUP, iid), path, lines, 'CQZT1###')
        entry.virtualDAT = vdat
        entry.exemplar.sig = 'CQZB1###'
        descriptor = BuildingDesc(entry)
        self.parent.FillPropList(descriptor, False)
        entry.exemplar.Maj()
        WriteADat(entry.fileName, [entry], None, True)
        vdat.addEntries([entry], None, False, False)
        vdat.cohorts.append(entry)
        members.append(descriptor)
        self.Delete(item)
        vdat.categories[data.parentID].childs.remove(data)
        data.parentID = 4089086497  # named families
        data.parent = vdat.categories[data.parentID]
        data.parent.childs.append(data)
        data.Name = label + ' - [0x%08X]' % family
        data.item = self.AppendItem(data.parent.item, data.Name)
        self.SetItemData(data.item, data)
        self._show(data.item)

    def OnRightDown(self, event):
        item, _flags = self.HitTest(event.GetPosition())
        if item:
            self.SelectItem(item)
            if self._is_unnamed_family(self.GetItemData(item)):
                self.EditLabel(item)

    def Recategorize(self, desc, is_old=True, do_finalize=True):
        vdat = self.virtual_dat
        if is_old:
            for category in vdat.categories.values():
                if desc in category.descriptors:
                    category.descriptors.remove(desc)
        if not Categorize(vdat.rootCategory, desc):
            fallback = {2: 3540939231, 16: 3379372343}.get(desc.exemplar.GetProp(16)[0])
            if fallback:
                vdat.categories[fallback].descriptors.append(desc)
                desc.cats = [fallback]
        for raw in desc.exemplar.GetProp(FAMILY) or ():
            family = raw & 0xFFFFFFFF
            if family not in vdat.categories:
                category, cohort = family_category(vdat, family)
                if category is None:
                    return
                parent = category.parent = vdat.categories[category.parentID]
                category.imgName, category.imgIdx = parent.imgName, parent.imgIdx
                parent.childs.append(category)
                vdat.categories[category.ID] = category
                category.item = self.AppendItem(parent.item, category.Name)
                self.SetItemData(category.item, category)
                if cohort and load_cohort_exemplar(vdat, cohort):
                    vdat.categories[family].descriptors.append(BuildingDesc(cohort))
            try:
                vdat.categories[family].descriptors.append(desc)
            except Exception:
                logger.warning('Bizarre problem with family 0x%08X in %s', family, desc.exemplar.entry.fileName)
        if do_finalize:
            FinalizeCategory(vdat.rootCategory)
            self.parent.RefreshItemsList()
            self.RefreshCounts()

    def UpdateEntry(self, entry, virtual_dat, is_standard, dlg):
        """Index one loaded entry by its kind."""
        if dlg:
            dlg.Increment()
        kind, group, iid = entry.tgi
        if kind == 2058686020 and group == 159781726 and iid & 15 in (3, 8, 13):
            virtual_dat.allTextures.append(entry)
        if kind == 1523640343 and iid & 4095 == 0:
            model = SC4Model(group, iid, virtual_dat, complete_only=True)
            if model.complete:
                virtual_dat.standardModelsDict[entry.tgi] = model
                virtual_dat.standardModels.append(StandardModel(entry, model))
            else:
                # Animated and single-mesh S3Ds lack the zoom/rotation variants.
                mesh = SC4ModelMesh(group, iid, virtual_dat)
                if mesh.is_valid:
                    virtual_dat.otherModels.append(StandardModel(entry, mesh))
                    virtual_dat.otherModelsDict[entry.tgi] = mesh
        if kind == 698733036:
            atc = ATC(entry, virtual_dat)
            virtual_dat.atcsDict[entry.tgi] = atc
            virtual_dat.atcs.append(ATCProxy(entry, atc))
        if kind == COHORT_TYPE and not _load_exemplar(entry, virtual_dat):
            return
        if kind != EXEMPLAR_TYPE:
            return
        if is_standard:
            # Of the game files only the base T21s are indexed; their exemplars are not parsed.
            if group == T21_GROUP_ID:
                if 'exemplar' in entry.__dict__:
                    entry.rawContent = entry.content = None
                try:
                    virtual_dat.AddT21Entry(entry)
                except OSError as exc:
                    logger.warning('Skipping unreadable entry %s in %s: %s', entry.tgi, entry.fileName, exc)
            return
        if not _load_exemplar(entry, virtual_dat):
            return
        if entry.exemplar.IsT21():
            virtual_dat.AddT21Entry(entry)
            return
        values = entry.exemplar.GetProp(16)
        value = None if values is None else values[0]
        if value == SUBMENU_BUTTON_KIND:  # not an asset, but the submenu tools read its properties
            return
        make = {30: PropDesc, 2: BuildingDesc, 17: FoundationDesc, 15: FloraDesc, 16: LotDesc}.get(value)
        if make:
            self.Recategorize(make(entry), False, False)
        else:
            entry.exemplar.free()
            del entry.exemplar


def list_width_settings(list_ctrl):
    """The width settings of the columns that *list_ctrl* shows, by column key."""
    keys = list(list_ctrl.columns[:list_ctrl.GetColumnCount()])
    if list_ctrl.fill_last_column:
        keys = keys[:-1]  # that width is the free space, not a choice of the user
    return {_LIST_WIDTH_SETTINGS[key]: int(list_ctrl.GetColumnWidth(col))
            for col, key in enumerate(keys) if key in _LIST_WIDTH_SETTINGS}


class VirtualListCtrl(ColumnFilterMixin, wx.ListCtrl, listmix.ListCtrlAutoWidthMixin):

    def __init__(self, parent):
        wx.ListCtrl.__init__(self, parent, -1,
                             style=wx.LC_REPORT | wx.LC_VIRTUAL | wx.TAB_TRAVERSAL | wx.LC_SINGLE_SEL)
        listmix.ListCtrlAutoWidthMixin.__init__(self)
        self.SetItemCount(0)
        self.all_datas = []
        self.list_datas = []  # the filtered rows shown; item indices refer to it
        self.filter_text = ''
        self.scope_filter = None
        self.column_filters = {}  # column key -> allowed values
        self.column_labels = []
        self.on_filter_change = None
        self._t21_haystacks = {}  # cache: a keystroke searches about 15,000 NAM T21s
        self.columns = ['name', 'file']
        self.fill_last_column = True  # False for the T21 list: each fill is one more redraw
        self.sort_col = -1
        self.sort_ascending = True
        self.attr1, self.attr2 = wx.ItemAttr(), wx.ItemAttr()
        for attr, colour in zip((self.attr1, self.attr2), alternating_list_colours()):
            attr.SetBackgroundColour(colour)
        self.thumb_size = 32
        self.thumbs = None
        self.thumbs_empty = None  # 1x1: wxMSW keeps tall rows after SetImageList(None)
        self.thumb_index = {}  # path -> image list index
        self.thumb_provider = None
        self.Bind(wx.EVT_LIST_COL_CLICK, self.OnListHeaderClick)
        self.Bind(wx.EVT_LIST_COL_RIGHT_CLICK, self.OnListHeaderRightClick)

    def _doResize(self):
        if self.fill_last_column:
            listmix.ListCtrlAutoWidthMixin._doResize(self)

    def SetThumbnailProvider(self, provider):
        """*provider* maps a row to a JPG path or None; None turns thumbnails off."""
        self.thumb_provider = provider
        if self.thumbs is None:
            self.thumbs = wx.ImageList(self.thumb_size, self.thumb_size, True)
        if self.thumbs_empty is None:
            self.thumbs_empty = wx.ImageList(1, 1, True)
        self.SetImageList(self.thumbs if provider is not None else self.thumbs_empty, wx.IMAGE_LIST_SMALL)

    def _thumb_index(self, path):
        key = str(path)
        cached = self.thumb_index.get(key)
        if cached is not None:
            return cached
        index = -1
        try:
            if os.path.exists(key):
                image = wx.Image(key, wx.BITMAP_TYPE_JPEG)
                if image.IsOk():
                    if (image.GetWidth(), image.GetHeight()) != (self.thumb_size, self.thumb_size):
                        image = image.Scale(self.thumb_size, self.thumb_size, wx.IMAGE_QUALITY_HIGH)
                    index = self.thumbs.Add(image.ConvertToBitmap())
        except Exception:
            logger.exception('Failed to load list thumbnail %s', key)
        self.thumb_index[key] = index
        return index

    def SetData(self, datas):
        self.all_datas = datas if datas is not None else []
        self._t21_haystacks.clear()
        self._refilter()

    def SetFilter(self, text):
        self.filter_text = (text or '').strip().lower()
        self._refilter()

    def _haystack(self, data):
        if not isinstance(data, T21Desc):
            return self._make_haystack(data)
        text = self._t21_haystacks.get(data)
        if text is None:
            text = self._t21_haystacks[data] = self._make_haystack(data)
        return text

    def _make_haystack(self, data):
        parts = [self._column_value(data, 'name'), self._column_value(data, 'tgi')]
        if isinstance(data, T21Desc):
            parts += ['0x%08X' % ident for ident in (*data.tile_ids, *data.prop_iids)]
            parts += [t21_rules_summary(data), status_label(data)]
        parts.append(getattr(data, 'fileName', '') or '')
        model = getattr(data, 'sc4Model', None)
        if model is not None:
            try:
                parts.append('%08X-%08X' % (model.GID, model.IID))
            except Exception:
                pass
        return ' '.join(filter(None, parts)).lower()

    def _refilter(self):
        rows = self.all_datas
        if self.scope_filter is not None:
            rows = [d for d in rows if self.scope_filter(d)]
        for key, allowed in self.column_filters.items():
            rows = [d for d in rows if self._column_tokens(d, key) & allowed]
        if self.filter_text:
            rows = [d for d in rows if self.filter_text in self._haystack(d)]
        self.list_datas = rows
        self.DeleteAllItems()
        self.SetItemCount(len(rows))
        if self.on_filter_change is not None:
            self.on_filter_change()

    def _column_value(self, data, key):
        try:
            t21 = isinstance(data, T21Desc)
            if key == 'name':
                return data.name or ''
            if key == 'file':
                # A T21 row shows the file name; the filter text still finds the folders.
                return os.path.basename(data.fileName or '') if t21 else data.fileName or ''
            if key == 'tile_id':
                return format_tile_ids(getattr(data, 'tile_ids', ()))
            if key == 'status':
                return status_label(data) if t21 else ''
            if key in T21_RULE_COLUMNS:
                return t21_column_text(data, key) if t21 else ''
            if key == 'tgi':
                return '%08X-%08X-%08X' % (data.tgi[0], data.tgi[1], data.tgi[2])
            if key == 'date':
                return time.ctime(data.entry.dateUpdated)
        except Exception:
            pass
        return ''

    def Refresh(self, **kwargs):
        self._t21_haystacks.clear()  # a row may have changed
        if len(self.list_datas) != self.GetItemCount():
            self.SetItemCount(len(self.list_datas))
        wx.ListCtrl.Refresh(self)

    def OnGetItemText(self, item, col):
        if col >= len(self.columns) or item >= len(self.list_datas):
            return ''
        return self._column_value(self.list_datas[item], self.columns[col])

    def OnListHeaderClick(self, event):
        col = event.GetColumn()
        if not self.all_datas or col >= len(self.columns):
            return
        self.sort_ascending = not self.sort_ascending if self.sort_col == col else True
        self.sort_col = col
        key = self.columns[col]

        def sort_key(data):
            try:
                if key == 'tgi':
                    return data.tgi
                if key == 'date':
                    return data.entry.dateUpdated
            except Exception:
                return () if key == 'tgi' else 0
            return self._column_value(data, key).upper()

        try:
            self.all_datas.sort(key=sort_key, reverse=not self.sort_ascending)
        except Exception:
            logger.exception('Failed to sort resource list')
            return
        self._refilter()

    def OnGetItemImage(self, item):
        if self.thumb_provider is None or item >= len(self.list_datas):
            return -1
        try:
            path = self.thumb_provider(self.list_datas[item])
        except Exception:
            return -1
        return self._thumb_index(path) if path else -1

    def OnGetItemAttr(self, item):
        return self.attr1 if item % 2 == 1 else self.attr2


class EditDialog(sc.SizedDialog):

    def __init__(self, parent, title, txt):
        sc.SizedDialog.__init__(self, parent, -1, title, style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER)
        pane = self.GetContentsPane()
        pane.SetSizerType('vertical')
        wx.StaticText(pane, 1, editUnicodeWarning)
        self.editor = wx.TextCtrl(pane, -1, txt, style=wx.TE_MULTILINE, size=wx.Size(400, 100))
        self.editor.SetSizerProps(expand=True, proportion=1)
        self.SetButtonSizer(dialog_button_sizer(self))
        self.Fit()
        self.SetMinSize(self.GetSize())

    def GetValue(self):
        return self.editor.GetValue()


# -- property page -----------------------------------------------------------------

class NoteBookPanel(wx.Panel):

    def __init__(self, parent, descriptor, virtual_dat):
        wx.Panel.__init__(self, parent)
        self.parent = parent
        self.descriptor = descriptor
        self.exemplar = descriptor.exemplar
        self.virtual_dat = virtual_dat
        self.lotEditorWin = None
        self.is_shadowed_copy = bool(getattr(descriptor, 'is_shadowed', False))
        self.RebuildViewer()
        self.bClose = wx.Button(self, -1, propertyPageClose)
        set_button_icon(self.bClose, "x")
        self.Bind(wx.EVT_BUTTON, self.parent.OnCloseTab, self.bClose)
        self.bSave = UITheme.UnsavedChangesButton(self, -1, propertyPageSave)
        set_button_icon(self.bSave, "device-floppy")
        self.bSave.Enable(False)
        self.Bind(wx.EVT_BUTTON, self.OnSaveTab, self.bSave)
        self.cbCompressOnSave = wx.CheckBox(self, -1, propertyPageCompressOnSave)
        self.cbCompressOnSave.SetValue(bool(self.exemplar.entry.compressed))
        self.cbCompressOnSave.SetToolTip(propertyPageCompressOnSaveTooltip)
        self.listProperties = table = PropListCtrl(self)
        for col, label in enumerate((propertyPageColumnName, propertyPageColumnNameValue,
                                     propertyPageColumnDataType, propertyPageColumnRep, propertyPageColumnValue)):
            table.InsertColumn(col, label)
        # The widths are session settings of the main window, shared by the tabs.
        settings = self.parent.parent._mw_settings
        for col, key in enumerate(_PROP_COL_SETTINGS):
            table.SetColumnWidth(col, int(settings[key]))
        self.Bind(wx.EVT_SET_FOCUS, self.parent.OnFocus, table)
        self.Bind(wx.EVT_LIST_ITEM_ACTIVATED, self.OnActivated, table)
        table.Bind(wx.EVT_LIST_COL_END_DRAG, self.OnPropColResize)
        accelerators = []
        for attr, flags, key, handler in (
                ('selectLotObjectsID', wx.ACCEL_CTRL | wx.ACCEL_SHIFT, ord('A'), self.OnSelectLotObjectsExceptBuilding),
                ('copyPropertiesShortcutID', wx.ACCEL_CTRL, ord('C'), self.OnShortcutCopyProperties),
                ('pastePropertiesShortcutID', wx.ACCEL_CTRL, ord('V'), self.OnShortcutPasteProperties),
                ('deletePropertiesShortcutID', wx.ACCEL_NORMAL, wx.WXK_DELETE, self.OnShortcutDeleteProperties),
                ('addPropertyShortcutID', wx.ACCEL_NORMAL, wx.WXK_INSERT, self.OnShortcutAddProperty)):
            ident = wx.NewIdRef()
            setattr(self, attr, ident)
            self.Bind(wx.EVT_MENU, handler, id=ident)
            accelerators.append((flags, key, int(ident)))
        self.SetAcceleratorTable(wx.AcceleratorTable(accelerators))
        table.DeleteAllItems()
        self.FillTheList()
        box = wx.BoxSizer(wx.VERTICAL)
        box.Add(table, 1, wx.ALL | wx.GROW, 0)
        buttons = wx.BoxSizer(wx.HORIZONTAL)
        buttons.Add(self.bSave, 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 6)
        buttons.Add(self.bClose, 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 8)
        buttons.Add(self.cbCompressOnSave, 0, wx.ALIGN_CENTER_VERTICAL)
        box.Add(buttons, 0, wx.ALIGN_CENTER_HORIZONTAL | wx.ALL, 6)
        self.SetSizer(box)
        table.Bind(wx.EVT_RIGHT_DOWN, self.OnRightClick)

    # -- view refresh

    def OnPropColResize(self, event):
        event.Skip()
        wx.CallAfter(self._capture_prop_col_widths)

    def _capture_prop_col_widths(self):
        if self.listProperties.GetColumnCount() < 4:
            return
        self.listProperties.AutoFillLastColumn()
        for col, key in enumerate(_PROP_COL_SETTINGS):
            self.parent.parent._mw_settings[key] = int(self.listProperties.GetColumnWidth(col))

    def RebuildViewer(self):
        self.view = model_viewer(self.exemplar, self.virtual_dat, self.parent.parent, self.exemplar.entry.tgi)

    def _safe_exemplar_name(self):
        return t21_display_name(self.exemplar, self.exemplar.entry)

    def _refresh_t21_editor(self):
        editor = getattr(self, 'lotEditorWin', None)
        if editor:
            editor.RefreshT21State()

    def _refresh_t21_descriptor(self):
        self.virtual_dat.RefreshT21Descriptor(self.descriptor, self.exemplar)

    def _show_name_in_tab(self):
        index = self.parent.FindPage(self)  # this tab need not be the selected one
        if index != wx.NOT_FOUND:
            self.parent.SetPageText(index, self.descriptor.name)

    def _refill(self):
        self.listProperties.DeleteAllItems()
        self.FillTheList()

    def _edited(self, t21=False, recategorize=False):
        """Show an unsaved change of the exemplar."""
        frame = self.parent.parent
        self._refill()
        self.bSave.Enable(True)
        self.descriptor.name = self._safe_exemplar_name()
        if t21 and isinstance(self.descriptor, T21Desc):
            self._refresh_t21_descriptor()
            self._refresh_t21_editor()
        self.parent.SetPageText(self.parent.currentPage, self.descriptor.name)
        if recategorize:
            frame.tree.Recategorize(self.descriptor)
        frame.listItems.Refresh()

    def _refresh_tree_list(self):
        frame = self.parent.parent
        item = frame.tree.GetSelection()
        try:
            data = frame.tree.GetItemData(item)
        except Exception:
            return
        if data:
            if data.__class__.__name__ == 'list':
                frame.FillItemsListModel(data)
            elif data.__class__.__name__ == 'DictWrapper':
                frame.FillItemsList(data)

    def _sync_views(self):
        self._show_name_in_tab()
        self.parent.parent.listItems.Refresh()
        self._refill()
        self._refresh_tree_list()

    def _drop_cached_icon(self):
        icon = self.virtual_dat.getEntry(PNG_TYPE, PIM_GROUP, self.exemplar.entry.tgi[2])
        if icon is not None:
            icon.content = icon.rawContent = None

    def UndoInCaseModified(self):
        self._drop_cached_icon()
        if not self.exemplar.modified:
            return
        self.exemplar.Reread()
        self.descriptor.name = self._safe_exemplar_name()
        if isinstance(self.descriptor, T21Desc):
            self._refresh_t21_descriptor()
        else:
            self.parent.parent.tree.Recategorize(self.descriptor)
        self._sync_views()

    def OnClose(self):
        self.UndoInCaseModified()
        self._close_editor()

    def _close_editor(self):
        # Destroying the page would skip the EVT_CLOSE teardown of its child window.
        editor = getattr(self, 'lotEditorWin', None)
        if editor:
            editor.Close(True)
        self.lotEditorWin = None

    def Change(self, descriptor):
        self.UndoInCaseModified()
        self._close_editor()
        self.listProperties.DeleteAllItems()
        self.descriptor = descriptor
        self.exemplar = descriptor.exemplar
        self.is_shadowed_copy = bool(getattr(descriptor, 'is_shadowed', False))
        self.FillTheList()

    # -- property table

    def FillTheList(self):
        self.listProperties.Freeze()  # the owner-drawn list would repaint on each insert
        try:
            self._fill_the_list()
        finally:
            self.listProperties.Thaw()
            self.listProperties.AutoFillLastColumn()

    def _add_row(self, label, colour, cells):
        """*cells* is {column: text}."""
        table = self.listProperties
        index = table.InsertItem(table.GetItemCount(), label)
        if colour is not None:
            table.SetItemBackgroundColour(index, colour)
        for col, text in cells.items():
            table.SetItem(index, col, text)
        return index

    def _add_prop_rows(self, props, colour):
        definitions = self.virtual_dat.properties
        rows = []
        for prop in props:
            try:
                name = definitions[prop.id].Name
                value = ConvertAPropToReadable(prop, definitions[prop.id])
            except KeyError:
                name, value = '0x%08X' % prop.id, prop.ToStr()
            cells = {1: '0x%08X' % prop.id, 2: '%s' % Prop.format2String[prop.typeValue], 3: '%d' % prop.count,
                     4: '%s' % value}
            rows.append((prop, self._add_row(name, colour, cells)))
        return rows

    def _fill_the_list(self):
        colours = property_table_colours()
        exemplar, vdat = self.exemplar, self.virtual_dat
        for label, value in ((propertyPageFilename, '%s' % exemplar.entry.fileName),
                             ('TGI', tgi_text(exemplar.entry.tgi)),
                             (propertyPageParentCohort, tgi_text(exemplar.parentCohort))):
            self._add_row(label, colours["metadata"], {4: value})
        for prop, index in self._add_prop_rows(exemplar.props, None):
            if prop.id == 138265735:
                invalid = prop.values != [0.0] * 256
            elif prop.id in _LINKED_RESOURCES:
                invalid = vdat.getEntry(*_LINKED_RESOURCES[prop.id], prop.values[0]) is None
            else:
                continue
            if invalid:
                self.listProperties.SetItemBackgroundColour(index, colours["invalid"])

        def inherited(link, label, header, value):
            if link is None:
                return
            self._add_row(label, colours[header], {4: tgi_text(link.tgi)})
            self._add_prop_rows(link.exemplar.props, colours[value])
            inherited(link.exemplar.link, propertyPageInherited, "inherited_header", "inherited_value")

        inherited(exemplar.link, propertyPageInherited, "inherited_header", "inherited_value")
        uvnk, idk = exemplar.GetProp(UVNK), exemplar.GetProp(IDK)
        if uvnk or idk:
            self._add_row(propertyPageLTEXT, colours["ltext_header"], {})
            # The item data marks a language row for OnActivated.
            for key, prop_id, marker in ((uvnk, UVNK, 0x30000000), (idk if idk != uvnk else None, IDK, 0x40000000)):
                if not key:
                    continue
                try:
                    texts = language_entries(vdat, key)
                except Exception:
                    texts = []
                for number, text in enumerate(texts):
                    if text:
                        index = self._add_row(vdat.properties[prop_id].Name, None, {
                            4: read_ltext(text) or '', 1: '0x%08X' % text.tgi[1], 2: namedLang[number]})
                        self.listProperties.SetItemData(index, marker + offsetGID[number])
                        self.listProperties.SetItemBackgroundColour(index, colours["ltext_value"])
        for family in exemplar.GetProp(FAMILY) or ():
            for cohort in family_cohorts(vdat, family)[1]:
                if cohort:
                    inherited(cohort, propertyPageFamily, "family_header", "family_value")
                    break
        self.RebuildViewer()
        frame = self.parent.parent
        if self.view:
            _draw_model(frame, self.view)
            frame.currentModel = self.view
        else:
            frame.currentModel = None
            frame.staticFileName.SetLabel(unknownRK)

    def OnEditLTEXT(self, ltext_entry):
        ltext_entry.read_file(None, True, True)
        text = _modal(EditDialog(self, editUnicodeTitle, decode_sc4_text(ltext_entry.content[4:])), 'GetValue')
        if text is None:
            return False
        ltext_entry.content = ltext_entry.rawContent = struct.pack('<HH', len(text), 4096) + encode_sc4_text(text)
        ltext_entry.Maj()
        self.InternalSave(ltext_entry.fileName)
        return True

    def MarkDirty(self):
        self.exemplar.modified = True
        self.bSave.Enable(True)

    def OnAddToFamily(self, event):
        dlg = wx.TextEntryDialog(self, _FAMILY_MESSAGE, 'Add to family', '')
        try:
            if dlg.ShowModal() != wx.ID_OK:
                return
            if not self.exemplar.AddTextProp(text_line(self.virtual_dat, FAMILY, dlg.GetValue())):
                return
            self._edited(recategorize=True)
        finally:
            dlg.Destroy()

    def _ask_choice(self, message, title, choices, getter='GetStringSelection'):
        return _modal(wx.SingleChoiceDialog(self, message, title, choices, wx.CHOICEDLG_STYLE), getter)

    def ChangeCohort(self):
        parent_cohort = (0, 0, 0)
        if bAdvancedUser:
            def title(cohort):
                try:
                    return cohort.exemplar.GetProp(32)[0]
                except Exception:
                    return '-'.join(hex2str(part) for part in cohort.tgi)

            cohorts = sorted(((title(c), c) for c in self.virtual_dat.cohorts),
                             key=lambda choice: (choice[0], choice[1].tgi))
            selected = self._ask_choice(chooseParentCohortMsg, appTitle,
                                        [resetParentCohortMsg] + [name for name, _c in cohorts],
                                        'GetSelection')
            if selected is None:
                return
            if selected:
                parent_cohort = cohorts[selected - 1][1].tgi
        self.exemplar.parentCohort = parent_cohort
        self.exemplar.LinkToParent()
        self.MarkDirty()
        self.parent.parent.tree.Recategorize(self.descriptor)
        self._refill()

    def _refresh_lot_editor_geometry(self):
        # The open editor reads the lot size only in Display().
        if self.lotEditorWin is None:
            return
        try:
            self.lotEditorWin.Display(self.exemplar, self.virtual_dat)
        except RuntimeError:
            self.lotEditorWin = None

    def OnActivated(self, event):
        table = event.GetEventObject()
        index = event.GetIndex()
        if index < 3:
            if index == 2:
                self.ChangeCohort()
            return
        if index - 3 >= len(self.exemplar.props):
            marker = table.GetItemData(index)
            for flag, key_prop in ((0x30000000, UVNK), (0x40000000, IDK)):
                if marker & flag == flag:
                    key = self.exemplar.GetProp(key_prop)
                    if self.OnEditLTEXT(self.virtual_dat.getEntry(key[0], key[1] + (marker & 255), key[2])):
                        self._refill()
                    break
            return
        title = self._safe_exemplar_name()
        prop = self.exemplar.props[index - 3]
        if not bAdvancedUser and prop.id not in _PLAIN_EDITABLE:
            return
        if prop.id == FILLING_DEGREE:
            return self.OnRebuildProperties(1)
        special = {0xE90E25A1: self.OnEditTransitSwitches, OCCUPANT_GROUPS: self.OnEditOccupantGroups,
                   SUBMENUS: self.OnEditBuildingSubmenus}.get(prop.id)
        if special:
            return special(event)
        definition = self.virtual_dat.properties.get(prop.id)
        name = definition.Name if definition is not None else '0x%08X' % prop.id
        curve = structured = False
        if definition is not None:
            from .SC4CurveEditor import edit_curve_property, is_curve_property
            from .SC4StructuredPropertyEditors import edit_structured_property, editor_kind
            curve = is_curve_property(prop, definition)
            structured = not curve and editor_kind(prop, definition)
        if structured:
            value = edit_structured_property(self, title, prop, definition)
        elif curve:
            value = edit_curve_property(self, title, name, prop.values)
        else:
            value = _modal(wx.TextEntryDialog(self, valuePropertyMsg % name, title, prop.ToStr()), 'GetValue')
        if value is None:
            return
        changed = Prop(text_line(self.virtual_dat, prop.id, value), False, self.exemplar)
        self.exemplar.props[index - 3] = changed
        self.exemplar.modified = True
        if changed.id == LOT_SIZE:
            self._refresh_lot_editor_geometry()
        self._edited(t21=True)
        self._refresh_tree_list()

    # -- saving

    def _maxis_folder(self):
        return self.virtual_dat.maxis_folder

    def InternalSave(self, fileName):
        if is_protected_archive(fileName, self._maxis_folder()):
            _message(self, legacyFileErrorMsg % fileName, legacyFileErrorTitle)
            return False
        entries = self.virtual_dat.LoadedEntriesOfFile(fileName)  # also the overridden ones: they stay in the file
        lots = []
        for entry in entries:
            entry.read_file(None, True, False)
            if entry.tgi[0] == EXEMPLAR_TYPE and entry.tgi[1] == LOT_GROUP:
                lots.append(entry)
        old_name = None
        # A file with one lot is named after that lot.
        if os.path.splitext(fileName)[1] == '.SC4Lot' and len(lots) == 1:
            lot = lots[0]
            name = lot.exemplar.GetProp(32) if getattr(lot, 'exemplar', None) else None
            renamed = os.path.join(os.path.split(fileName)[0], '%s_%08x.SC4Lot' % (
                name[0] if name else '0x%08X' % lot.tgi[2], lot.tgi[2]))
            if renamed != fileName:
                old_name, fileName = fileName, renamed
            for entry in entries:
                entry.fileName = fileName
        write_entries_atomic(fileName, entries, bRecompress=False)
        if old_name:
            os.remove(old_name)
        return True

    def OnSaveTab(self, event):
        exemplar = self.exemplar
        filename = exemplar.entry.fileName
        if is_protected_archive(filename, self._maxis_folder()):
            if exemplar.IsT21():
                _message(self, LEXT21ReadOnlyBaseMsg, LEXT21ReadOnlyBaseTitle)
            else:
                _message(self, legacyFileErrorMsg % filename, legacyFileErrorTitle)
            return
        if exemplar.IsT21():
            size = exemplar.GetProp(PROP_PATTERN_SIZE)
            if size and int(size[0]) == 0:
                if wx.MessageBox(LEXT21SizeZeroMsg, LEXT21SizeZeroTitle, wx.YES_NO | wx.ICON_WARNING, self) != wx.YES:
                    return
                exemplar.AddTextProp(prop_line(self.virtual_dat, PROP_PATTERN_SIZE, [4]))
                self._refill()
                self._refresh_t21_editor()
            exemplar.ReindexLotConfig(False)
        exemplar.entry.compressOnSave = self.cbCompressOnSave.GetValue()
        exemplar.Maj()
        if not self.InternalSave(exemplar.entry.fileName):
            return
        exemplar.modified = False
        self.bSave.Enable(False)
        # Content too small for QFS stays uncompressed even when asked.
        self.cbCompressOnSave.SetValue(bool(exemplar.entry.compressed))
        self._drop_cached_icon()
        self.descriptor.name = self._safe_exemplar_name()
        if isinstance(self.descriptor, T21Desc):
            self._refresh_t21_descriptor()
        self._sync_views()

    def OnCloseTab(self, event):
        self.UndoInCaseModified()
        self.parent.OnCloseTab(event)

    # -- context menu

    def _menu_id(self, handler):
        ids = self.__dict__.setdefault('_menu_ids', {})
        if handler not in ids:
            ids[handler] = wx.NewIdRef()
            self.Bind(wx.EVT_MENU, handler, id=ids[handler])
        return ids[handler]

    def _language_menu(self, key_prop, attr, handler):
        """A submenu of the languages that the localized text of *key_prop* lacks, or None."""
        ids = self.__dict__.get(attr)
        if ids is None:
            ids = [wx.NewIdRef() for _ in offsetGID]
            setattr(self, attr, ids)
            for ident in ids:
                self.Bind(wx.EVT_MENU, handler, id=ident)
        key = self.exemplar.GetProp(key_prop)
        if key[0] != LTEXT_TYPE:
            return None
        missing = [number for number, entry in enumerate(language_entries(self.virtual_dat, key)) if entry is None]
        if not missing:
            return None
        submenu = wx.Menu()
        for number in missing:
            submenu.Append(ids[number], namedLang[number])
        return submenu

    def OnRightClick(self, event):
        exemplar, vdat = self.exemplar, self.virtual_dat
        prop = exemplar.GetProp
        kind = prop(16)[0]
        menu = wx.Menu()
        separated = True

        def add(label, handler, submenu=None):
            nonlocal separated
            if not separated:
                menu.AppendSeparator()
                separated = True
            ident = wx.ID_ANY if handler is None else self._menu_id(handler)
            if submenu is None:
                menu.Append(ident, label)
            else:
                menu.Append(ident, label, submenu)

        def in_category(ident):
            return IsFromCategory(vdat.categories[ident], exemplar)

        if kind == 16:
            menu.Append(self.selectLotObjectsID, popupPropertyMenuSelectLotObjects)
            menu.AppendSeparator()
        if bAdvancedUser or self.SelectedPropForNonAdvanced():
            add(popupPropertyMenuItem1, self.OnCopy)
        if bAdvancedUser or len(self.parent.clipboard) > 0:
            add(popupPropertyMenuItem2, self.OnPaste)
        if bAdvancedUser or self.SelectedPropForNonAdvanced():
            add(popupPropertyMenuItem3, self.OnDelete)
        if bAdvancedUser:
            add(popupPropertyMenuItem4, self.OnAddProperty)
        separated = False
        for category in (2895100787, 210746660):
            if in_category(category) and prop(UVNK) is None:
                add(popupPropertyMenuItem6, self.OnConvertToUVNK)
        if kind == 30:
            localized = not (prop(UVNK) is None or prop(UVNK) == [0, 0, 0])
            if prop(ITEM_NAME) is None and not localized:
                add(popupPropertyMenuItem5, self.OnAddItemName)
            if not localized:
                add(popupPropertyMenuItem6, self.OnConvertToUVNK)
        if prop(UVNK) is not None:
            submenu = self._language_menu(UVNK, 'AddLangUVNK_IDs', self.OnAddLangUVNK)
            if submenu:
                add(popupPropertyMenuItem7, None, submenu)
        if in_category(3431971885) and prop(LOT_RESOURCE_KEY) and prop(LOT_RESOURCE_KEY)[0] != 0:
            if prop(UVNK) is None:
                if prop(ITEM_NAME) is None:
                    add(popupPropertyMenuItem5, self.OnAddItemName)
                else:
                    add(popupPropertyMenuItem6, self.OnConvertToUVNK)
            if prop(IDK) is None:
                if prop(ITEM_DESCRIPTION) is None:
                    add(popupPropertyMenuItem8, self.OnAddDescription)
                else:
                    add(popupPropertyMenuItem9, self.OnConvertToIDK)
            else:
                submenu = self._language_menu(IDK, 'AddLangIDK_IDs', self.OnAddLangIDK)
                if submenu:
                    add(popupPropertyMenuItem10, None, submenu)
        if bAdvancedUser:
            if in_category(3431971885):
                add(popupPropertyMenuItem26, self.OnConvertReward)
            else:
                separated = False
                families = prop(FAMILY)
                if families:
                    submenu = wx.Menu()
                    self.familyMenuIDs = [wx.NewIdRef() for _ in families]
                    for ident, family in zip(self.familyMenuIDs, families):
                        submenu.Append(ident, '0x%08X' % family)
                        self.Bind(wx.EVT_MENU, self.OnOpenFamily, id=ident)
                    add(popupPropertyMenuItem12, None, submenu)
                if kind in (2, 30) and families is None:
                    add(popupPropertyMenuItem25, self.OnAddToFamily)
        if kind == 30:
            add(popupPropertyMenuItem36, self.OnOpenLotWithProp)
        if kind == 2:
            add(popupPropertyMenuItem17, self.OnOpenLotWithBuilding)
            add(LEXBuildingSubmenuMenuItem, self.OnEditBuildingSubmenus)
            add(LEXSubmenuPatchMenuItem, self.OnPatchIntoSubmenu)
            if vdat.HasLotForBuilding(exemplar):
                add(popupPropertyMenuItem41, self.OnConvertLotBuilding)
            if can_create_growable_lot(in_category, exemplar.entry.tgi[0]):
                add(popupPropertyMenuItem28, self.OnCreateLot)
            if in_category(3431971885) and exemplar.entry.tgi[0] == EXEMPLAR_TYPE:
                add(popupPropertyMenuItem29, self.OnCreatePlopLot)
        if in_category(2895100787) and not IsFromCategoryDesc(vdat.categories[749358634], self.descriptor):
            if not IsFromCategoryDesc(vdat.categories[2358230027], self.descriptor):
                add(popupPropertyMenuItem34, self.OnTileset)
            add('CAM Stage', self.OnCamStage)
        separated = False
        if prop(OCCUPANT_SIZE) is not None:
            add(popupPropertyMenuItem16, self.OnRebuildOccupantSize)
        categorized, included = GetCategories(vdat.rootCategory, self.descriptor)
        if categorized and included:
            add(popupPropertyMenuItem14 % included[0][0], self.OnRebuildProperties)
        separated = False
        if kind != 16 and not exemplar.IsT21():
            for label, handler, own in ((popupPropertyMenuItem20, self.OnConvertToRKT0, RKT0),
                                        (popupPropertyMenuItem21, self.OnConvertToRKT1, RKT1),
                                        (popupPropertyMenuItem24, self.OnConvertToRKT4, RKT4)):
                if prop(own) is None and prop(662775843) is None:
                    add(label, handler)
        separated = False
        if kind == 16:
            add(popupPropertyMenuItem18, self.OnBuildingsFromLot)
            add(popupPropertyMenuItem19, self.OnLotInfoDebug)
            add(popupPropertyMenuItem27, self.OnDependenciesListing)
            separated = False
            if len(lot_building_rows(exemplar)) == 1:
                add(popupPropertyMenuItem41, self.OnConvertLotBuilding)
            desc = vdat.FindBuildingFromLot(exemplar)
            if desc and desc.exemplar.entry.tgi[0] == EXEMPLAR_TYPE:
                if desc in vdat.categories[3431971885].descriptors:
                    add(popupPropertyMenuItem30, self.OnPlop2Grow)
                    add(popupPropertyMenuItem35, self.OnChangeIcon)
                if desc in vdat.categories[3540939231].descriptors:
                    add(popupPropertyMenuItem30, self.OnPlop2Grow)
                if desc in vdat.categories[2895100787].descriptors:
                    add(popupPropertyMenuItem31, self.OnRecomputeStage)
        if kind == 2 and prop(OCCUPANT_SIZE) is not None:
            from .SC4TransitPresets import has_transit_presets
            if has_transit_presets(vdat):
                separated = False
                add(LEXTransitPresetMenuItem, self.OnApplyTransitPreset)
        if exemplar.IsT21():
            separated = False
            add(LEXT21VisualEditorMenuItem, self.OnOpenT21Editor)
            add(LEXT21PropertiesMenuItem, self.OnEditT21Properties)
            add(LEXT21CopyMenuItem, self.OnCopyT21)
        self.PopupMenu(menu)
        menu.Destroy()

    # -- selection and clipboard

    def OnSelectLotObjectsExceptBuilding(self, event):
        if self.exemplar.GetProp(16)[0] != 16:
            return
        rows = non_building_lot_object_rows(self.exemplar.props)
        table = self.listProperties
        table.Freeze()
        try:
            for row in range(table.GetItemCount()):
                table.Select(row, False)
            for row in rows:
                table.Select(row)
            if rows:
                table.Focus(rows[0])
        finally:
            table.Thaw()
        table.SetFocus()

    def OnShortcutCopyProperties(self, event):
        if bAdvancedUser or self.SelectedPropForNonAdvanced():
            self.OnCopy(event)

    def OnShortcutPasteProperties(self, event):
        if bAdvancedUser or self.parent.clipboard:
            self.OnPaste(event)

    def OnShortcutDeleteProperties(self, event):
        if bAdvancedUser or self.SelectedPropForNonAdvanced():
            self.OnDelete(event)

    def OnShortcutAddProperty(self, event):
        if bAdvancedUser:
            self.OnAddProperty(event)

    def _selected_rows(self):
        index = self.listProperties.GetFirstSelected()
        while index != -1:
            yield index
            index = self.listProperties.GetNextSelected(index)

    def _selected_props(self):
        return [self.exemplar.props[row - 3] for row in self._selected_rows() if 0 <= row - 3 < len(self.exemplar.props)]

    def SelectedPropForNonAdvanced(self):
        """Only lot objects other than the building may be edited without advanced mode."""
        rows = list(self._selected_rows())
        for row in rows:
            if 0 <= row - 3 < len(self.exemplar.props):
                prop = self.exemplar.props[row - 3]
                if not ROW_FIRST <= prop.id <= ROW_LAST or prop.values[0] == 0:
                    return False
        return bool(rows)

    def OnCopy(self, event):
        self.parent.clipboard = [prop.TextRep() for prop in self._selected_props()]

    def OnPaste(self, event):
        objects = []
        for line in self.parent.clipboard:
            if ROW_FIRST <= int(line[2:10], 16) <= ROW_LAST:
                objects.append(line)
            else:
                self.exemplar.AddTextProp(line)
        if objects:
            free = next((i for i in range(ROW_FIRST, ROW_LAST + 1) if self.exemplar.GetProp(i) is None), ROW_FIRST)
            for number, line in enumerate(objects, free):
                self.exemplar.AddTextProp(hex2str(number) + line[10:])
            self.exemplar.ReindexLotConfig(True)
        if self.parent.clipboard != []:
            self._edited(t21=True, recategorize=True)

    def OnDelete(self, event):
        ids = [prop.id for prop in self._selected_props()]
        for prop_id in ids:
            self.exemplar.RemoveProp(prop_id)
        if any(ROW_FIRST <= prop_id <= ROW_LAST for prop_id in ids):
            self.exemplar.ReindexLotConfig()
        if ids:
            self._edited(t21=True, recategorize=True)

    def OnAddProperty(self, event):
        definitions = self.virtual_dat.properties
        chosen = self._ask_choice(addPropertyMsg, addPropertyTitle,
                                  sorted((d.Name for d in definitions.values()), key=str.lower))
        if chosen is None:
            return
        prop_id = next((key for key, d in definitions.items() if d.Name == chosen), None)
        if not prop_id:
            return
        value = _modal(wx.TextEntryDialog(self, valuePropertyMsg % chosen, addPropertyTitle, ''), 'GetValue')
        if value is not None and self.exemplar.AddTextProp(text_line(self.virtual_dat, prop_id, value)):
            self._edited(t21=True, recategorize=True)

    # -- special property editors

    def OnEditTransitSwitches(self, event):
        from . import SC4TransitPresets as presets
        from . import SC4TransitSwitchTools as switches

        def current():
            cost = self.exemplar.GetProp(switches.PROP_TRANSIT_SWITCH_ENTRY_COST)
            capacity = self.exemplar.GetProp(switches.PROP_TRANSIT_SWITCH_TRAFFIC_CAPACITY)
            return (self.exemplar.GetProp(switches.PROP_TRANSIT_SWITCH_POINT) or [],
                    cost[0] if cost else None, capacity[0] if capacity else None)

        dlg = wx.Dialog(self, -1, LEXTransitSwitchEditorTitle, style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER)
        sizer = wx.BoxSizer(wx.VERTICAL)

        def open_wizard():
            wizard = presets.PresetWizardDialog(dlg, self.virtual_dat, self.exemplar, self.parent.parent.GID)
            try:
                if wizard.ShowModal() == wx.ID_OK and wizard.GetAppliedCount() > 0:
                    panel.set_state(*current())  # the preset wrote the properties: show them
                    self.bSave.Enable(True)
            finally:
                wizard.Destroy()

        panel = switches.TSECTablePanel(dlg, on_apply_preset=open_wizard)
        panel.set_state(*current())
        sizer.Add(panel, 1, wx.EXPAND | wx.ALL, 6)
        buttons = wx.StdDialogButtonSizer()
        ok = dialog_button(dlg, wx.ID_OK)
        ok.SetDefault()
        buttons.AddButton(ok)
        buttons.AddButton(dialog_button(dlg, wx.ID_CANCEL))
        buttons.Realize()
        sizer.Add(buttons, 0, wx.EXPAND | wx.ALL, 6)
        dlg.SetSizerAndFit(sizer)
        ok.Bind(wx.EVT_BUTTON, lambda _event: panel.validate() and dlg.EndModal(wx.ID_OK))
        try:
            if dlg.ShowModal() == wx.ID_OK:
                self._write_transit_switch_props(*panel.get_state())
                self._refill()
                self.bSave.Enable(True)
        finally:
            dlg.Destroy()

    def _write_transit_switch_props(self, rows, cost, capacity):
        """An empty table or a blank number removes its property."""
        from . import SC4TransitSwitchTools as switches

        encoded = switches.encode_switch_array(rows)
        for prop_id, value in (
                (switches.PROP_TRANSIT_SWITCH_POINT, ','.join('0x%02x' % b for b in encoded) if encoded else None),
                (switches.PROP_TRANSIT_SWITCH_ENTRY_COST, None if cost is None else str(float(cost))),
                (switches.PROP_TRANSIT_SWITCH_TRAFFIC_CAPACITY, None if capacity is None else str(float(capacity)))):
            if value is None:
                self.exemplar.RemoveProp(prop_id)
            else:
                self.exemplar.AddTextProp(text_line(self.virtual_dat, prop_id, value))
        self.exemplar.modified = True

    def OnApplyTransitPreset(self, event):
        from .SC4TransitPresets import PresetWizardDialog

        dlg = PresetWizardDialog(self, self.virtual_dat, self.exemplar, self.parent.parent.GID)
        try:
            if dlg.ShowModal() == wx.ID_OK and dlg.GetAppliedCount() > 0:
                self._refill()
                self.bSave.Enable(True)
        finally:
            dlg.Destroy()

    def _add_icon(self, image):
        png = _png_bytes(image)
        entry = raw_entry((PNG_TYPE, PIM_GROUP, self.exemplar.entry.tgi[2]), self.exemplar.entry.fileName, png)
        self.virtual_dat.addEntries([entry], None, False, False)

    def OnChangeIcon(self, event):
        icon = self.virtual_dat.getEntry(PNG_TYPE, PIM_GROUP, self.exemplar.entry.tgi[2])
        image = None
        if icon is not None:
            if getattr(icon, 'content', None) is None:
                icon.read_file(None, True, True)
            try:
                image = Image.open(io.BytesIO(icon.content)).convert('RGB')
            except Exception:
                pass
        dlg = SC4IconMakerDlg.IconDlg(self, image)
        if dlg.ShowModal() == wx.ID_OK and dlg.image is not None:
            self._add_icon(dlg.image)
            self.bSave.Enable(True)
        dlg.Destroy()

    def OnUpdateIcon(self, image):
        icon = SC4IconMakerDlg.compose_lot_icon(image)
        self._add_icon(icon)
        return icon

    def _pick_occupant_groups(self, current, **options):
        from .SC4OccupantGroupPicker import pick_occupant_groups

        chosen = pick_occupant_groups(self, self.virtual_dat, current, preserve_unlisted=True, **options)
        if chosen is None:
            return False
        self.exemplar.AddTextProp(prop_line(self.virtual_dat, OCCUPANT_GROUPS, tuple(sorted(set(chosen)))))
        self._edited()
        return True

    def OnTileset(self, event):
        self._pick_occupant_groups(self.exemplar.GetProp(OCCUPANT_GROUPS) or [], candidates=[8192, 8193, 8194, 8195],
                                   title=tilesetSelectorMsg, allow_manual=False)

    def OnCamStage(self, event):
        lots = self.virtual_dat.FindAllLotsFromBuilding(self.exemplar)
        first, lowest = [(group, stage) for category, group, stage in _CAM_STAGES
                         if IsFromCategory(self.virtual_dat.categories[category], self.exemplar)][-1]
        industrial_agriculture = first == 3049262112
        candidates = range(first + 1, first + (11 if industrial_agriculture else 8))
        current = list(self.exemplar.GetProp(OCCUPANT_GROUPS) or [])
        for lot in lots:
            stage = lot.exemplar.GetProp(662775863)[0]
            if stage >= lowest and stage - lowest < len(candidates):
                current.append(candidates[stage - lowest])
        if self._pick_occupant_groups(current, candidates=candidates, title=camStageSelectorMsg,
                                      force_include=() if industrial_agriculture else (first,), allow_manual=False):
            self.parent.parent.listItems.Refresh()

    def OnEditOccupantGroups(self, _event):
        self._pick_occupant_groups(self.exemplar.GetProp(OCCUPANT_GROUPS) or [], title=LEXOccupantGroupPickerTitle)

    def OnEditBuildingSubmenus(self, _event):
        from .SC4BuildingSubmenuPicker import pick_building_submenus

        chosen = pick_building_submenus(self, self.virtual_dat, self.exemplar.GetProp(SUBMENUS) or [],
                                        title=LEXBuildingSubmenuPickerTitle, preserve_unlisted=True)
        if chosen is not None:
            self._write_building_submenus(chosen)

    def _write_building_submenus(self, submenus):
        values = sorted(set(submenus))
        if values:
            self.exemplar.AddTextProp(prop_line(self.virtual_dat, SUBMENUS, tuple(values)))
        else:
            self.exemplar.RemoveProp(SUBMENUS)
            self.exemplar.modified = True
        self._edited()

    def OnPatchIntoSubmenu(self, _event):
        from .SC4SubmenuPatchDlg import PatchTarget

        kind = {2: "building", 15: "flora"}.get(self.exemplar.GetProp(16)[0])
        seed = PatchTarget(kind, self.exemplar, self.descriptor.name) if kind else None
        patch_into_submenu_flow(self, self.parent.parent, self.virtual_dat, seed=seed)

    def OnRemoveUVNK(self, event):
        pass

    def OnRemoveUVNKTrans(self, event):
        pass

    # -- lots

    def OnRecomputeStage(self, event):
        building = self.virtual_dat.FindBuildingFromLot(self.exemplar)
        dlg = LotCreatorDlg(self, building.exemplar, self.virtual_dat, True, True, self.exemplar.GetProp(LOT_SIZE))
        if dlg.ShowModal() != wx.ID_OK:
            return
        vdat = self.virtual_dat
        self.exemplar.AddTextProp(prop_line(vdat, 662775863, (int(dlg.stageCtrl.GetValue()),)))
        purposes = {ident: name for name, ident in PURPOSE_IDS.items()}
        zoning = vdat.ComputeZoning(purposes[self.exemplar.GetProp(PURPOSE)[0]],
                                    building.exemplar.GetProp(OCCUPANT_SIZE)[1])
        self.exemplar.AddTextProp(prop_line(vdat, ZONING, tuple(zoning)))
        self._edited()

    def _building_choice(self, building_id):
        """*building_id* or a family the user picks for the lot; None when cancelled."""
        families = self.exemplar.GetProp(FAMILY)
        if families is None:
            return building_id
        selected = self._ask_choice(lotBuildingChoiceMsg, lotCreationTitle,
                                    [lotBuildingChoiceSelf] + ['Family %s' % hex2str(f) for f in families])
        if selected is None:
            return None
        return building_id if selected == lotBuildingChoiceSelf else int(selected[7:], 16)

    def _write_lot(self, entry):
        vdat = self.virtual_dat
        descriptor = LotDesc(entry)
        entry.exemplar.Maj()
        WriteADat(entry.fileName, [entry], None, True)
        vdat.addEntries([entry], None, False, False)
        self.parent.parent.tree.Recategorize(descriptor, False)
        self.parent.open_lot_editor(descriptor, vdat)

    def _lot_path(self, stem, iid):
        return os.path.join(self.parent.parent.rootFolder, '%s_%08x.SC4Lot' % (stem, iid))

    def OnPlop2Grow(self, event):
        selected = self._ask_choice(plopLotCategoryMsg, plopLotCategoryTitle, list(_GROW_CATEGORIES))
        if selected is None:
            return
        vdat = self.virtual_dat
        old = vdat.FindBuildingFromLot(self.exemplar).exemplar
        rtk = old.GetProp(RKT0)
        if rtk is None:
            rtk = old.GetProp(RKT1)
        building = self.parent.parent.CreateAnExamplar(
            old.GetProp(32)[0] + '_GROW', rtk, old.GetProp(OCCUPANT_SIZE),
            vdat.categories[_GROW_CATEGORIES[selected]], old.GetProp(FILLING_DEGREE))
        if building is None:
            return
        new = building.exemplar
        width, depth = self.exemplar.GetProp(LOT_SIZE)[:2]
        stage, purpose, wealth = ComputeStagePurposeWealth(new.GetProp(CAPACITY), new.GetProp(OCCUPANT_GROUPS),
                                                           width, depth)
        iid = new.entry.tgi[2]
        name = '%s%s%s_%sx%s_%s' % (purpose, '$' * (wealth + 1), stage, width, depth, new.GetProp(32)[0])
        kept = {key: self.exemplar.GetProp(key) for key in LOT_DEFAULTS if self.exemplar.GetProp(key) is not None}
        zoning = vdat.ComputeZoning(purpose, new.GetProp(OCCUPANT_SIZE)[1])
        lines = lot_lines(vdat, name, int(stage), (int(width), int(depth)), tuple(zoning), (wealth + 1,),
                          PURPOSE_IDS[purpose], kept)
        rows, _removed = converted_lot_row_values(lot_config_rows(self.exemplar), iid, False)
        lines += [prop_line(vdat, prop_id, values) for prop_id, values in rows]
        self._write_lot(new_exemplar(vdat, (EXEMPLAR_TYPE, LOT_GROUP, iid), self._lot_path(name, iid), lines))

    def OnCreateLot(self, event):
        vdat = self.virtual_dat
        dlg = LotCreatorDlg(self, self.exemplar, vdat, True)
        if dlg.ShowModal() == wx.ID_OK:
            iid = time_id(0, 15)
            width, depth = int(dlg.widthCtrl.GetValue()), int(dlg.depthCtrl.GetValue())
            stage = dlg.stageCtrl.GetValue()
            name = '%s%s%s_%sx%s_%s' % (dlg.purpose, '$' * (dlg.wealth + 1), stage, dlg.widthCtrl.GetValue(),
                                        dlg.depthCtrl.GetValue(), self.exemplar.GetProp(32)[0])
            size = self.exemplar.GetProp(OCCUPANT_SIZE)
            building_id = self._building_choice(self.exemplar.entry.tgi[2])
            if building_id is None:
                return
            before, allowed = max_slopes(vdat, width, depth, size[0] + 0.3, size[1], size[2] + 0.3)
            lines = lot_lines(vdat, name, int(stage), (width, depth),
                              tuple(vdat.ComputeZoning(dlg.purpose, size[1])), (dlg.wealth + 1,),
                              PURPOSE_IDS[dlg.purpose], {SLOPE_BEFORE_FOUNDATION: (before,), 0xE99B068C: (allowed,)})
            lines += lot_object_lines(vdat, width, depth, (size[0] / 16.0, size[2] / 16.0), iid & 0xFFFFFF,
                                      building_id, vdat.baseTex[dlg.purpose, dlg.wealth])
            self._write_lot(new_exemplar(vdat, (EXEMPLAR_TYPE, LOT_GROUP, iid), self._lot_path(name, iid), lines))
        dlg.Destroy()

    def _copy_texts(self, building, key, group, lines):
        """Copy each language text of *key* to instance of *building* under *group*."""
        for text in language_entries(self.virtual_dat, key):
            if text is not None:
                content = ltext_of(text)
                text.content = text.rawContent = None
                lines.append(self.DuplicateLTEXTEntry(building, content, LTEXT_TYPE, group + text.tgi[1] - key[1],
                                                      building.entry.tgi[2]))

    def OnCreatePlopLot(self, event):
        vdat, source = self.virtual_dat, self.exemplar
        dlg = LotCreatorDlg(self, source, vdat, False)
        if dlg.ShowModal() != wx.ID_OK:
            dlg.Destroy()
            return

        def matches(category_id):
            return IsFromCategory(vdat.categories[category_id], source)

        iid = time_id(0, 15)
        width, depth = int(dlg.widthCtrl.GetValue()), int(dlg.depthCtrl.GetValue())
        name = 'PLOP_%sx%s_%s' % (width, depth, source.GetProp(32)[0])
        path = self._lot_path(name, iid)
        stage, zoning, wealth = plop_lot_configuration(matches)
        building_id = self._building_choice(iid)
        if building_id is None:
            dlg.Destroy()
            return
        size = source.GetProp(OCCUPANT_SIZE)
        before, allowed = max_slopes(vdat, width, depth, size[0], size[1], size[2])
        if matches(SEAPORT):
            before = 0
        lines = lot_lines(vdat, name, stage, (width, depth), (zoning,), wealth, 0,
                          {SLOPE_BEFORE_FOUNDATION: (before,), 0xE99B068C: (allowed,)})
        lines += lot_object_lines(vdat, width, depth, ((size[0] + 0.3) / 16.0, (size[2] + 0.3) / 16.0),
                                  iid & 0xFFFFFF, building_id, vdat.baseTex[('None', 0)])
        lot = new_exemplar(vdat, (EXEMPLAR_TYPE, LOT_GROUP, iid), path, lines)
        descriptor = LotDesc(lot)
        # The building of the lot is a copy of this one, with its own IID and icon.
        clone = new_exemplar(vdat, (EXEMPLAR_TYPE, source.entry.tgi[1], iid), path, content=source.Rep())
        building = clone.exemplar
        for key in (0x6A871B82, ITEM_ICON, LOT_RESOURCE_KEY):
            building.AddTextProp(prop_line(vdat, key, (iid,)))
        building.Maj()
        building_descriptor = BuildingDesc(clone)
        vdat.addEntries([clone], None, False, False)
        tree = self.parent.parent.tree
        tree.Recategorize(building_descriptor, False)
        icon = _png_bytes(_render_lot_icon(self, vdat, lot.exemplar, 'LotPreview ' + descriptor.name))
        entries = [lot, clone, raw_entry((PNG_TYPE, PIM_GROUP, iid), path, icon)]
        uvnk = source.GetProp(UVNK)
        if uvnk is not None and uvnk[0] == LTEXT_TYPE:
            building.AddTextProp(prop_line(vdat, UVNK, (uvnk[0], PIM_GROUP, iid)))
            self._copy_texts(building, uvnk, PIM_GROUP, entries)
        idk = source.GetProp(IDK)
        if idk is not None:
            building.AddTextProp(prop_line(vdat, IDK, (idk[0], clone.tgi[1], iid)))
            self._copy_texts(building, idk, clone.tgi[1], entries)
        building.Maj()
        lot.exemplar.Maj()
        vdat.addEntries(entries, None, False, False)
        tree.Recategorize(descriptor, False)
        notebook = self.parent
        dlg.Destroy()
        notebook.CloseCurrentTab()  # destroys this panel: use only locals from here
        page = notebook.AddNewDesc(building_descriptor, vdat, False)
        page.OnRebuildProperties(None)
        page.exemplar.Maj()
        page.bSave.Enable(False)
        building.Maj()
        lot.exemplar.Maj()
        WriteADat(lot.fileName, entries, None, True)
        notebook.AddNewDesc(descriptor, vdat, False)

    def OnDependenciesListing(self, event):
        dlg = DependenciesDlg(self.parent.parent, self.exemplar)
        dlg.ShowModal()
        dlg.Destroy()

    def OnLotInfoDebug(self, event):
        self.exemplar.ReindexLotConfig(True)
        frame = LotEditorWin(self, -1, 'LotPreview ' + self.descriptor.name, size=(800, 800))
        frame.Display(self.exemplar, self.virtual_dat)
        frame.Show()
        self.lotEditorWin = frame
        self.MarkDirty()

    def _open_lots_using(self, object_type):
        """Open each lot with an object of *object_type* that is this exemplar or one of its families."""
        self.openedLots = []
        wx.BeginBusyCursor()
        wanted = list(self.exemplar.GetProp(FAMILY) or []) + [self.exemplar.entry.tgi[2]]

        def uses(desc):
            for row_id in range(ROW_FIRST, ROW_LAST):
                values = desc.exemplar.GetProp(row_id)
                if values is None:
                    return False
                if values[0] == object_type and values[12] in wanted:
                    return True
            return False

        for desc in filter(uses, self.virtual_dat.categories[210091300].descriptors):
            self.openedLots.append(self.parent.AddNewDesc(desc, self.virtual_dat, False))
        wx.EndBusyCursor()

    def OnOpenLotWithBuilding(self, event):
        self._open_lots_using(0)

    def OnOpenLotWithProp(self, event):
        self._open_lots_using(1)

    def OnBuildingsFromLot(self, event):
        building_id = None
        for row_id in range(ROW_FIRST, ROW_LAST):
            values = self.exemplar.GetProp(row_id)
            if values is None:
                break
            if values[0] == 0:
                building_id = values[12]
                break
        if building_id is None:
            return
        vdat = self.virtual_dat
        found = []
        if building_id in vdat.categories:
            found = [d for d in vdat.categories[building_id].descriptors if d.exemplar.GetProp(16)[0] == 2]
        if not found:
            found = [d for d in vdat.categories[210746197].descriptors if d.exemplar.entry.tgi[2] == building_id]
        for desc in found:
            self.parent.AddNewDesc(desc, vdat, False)

    # -- category rules, models and families

    def OnRebuildProperties(self, event):
        """With an *event* the user previews and picks the changes; with None all are applied."""
        vdat, exemplar = self.virtual_dat, self.exemplar
        categorized, included = GetCategories(vdat.rootCategory, self.descriptor)
        if not categorized or not included:
            return
        category = vdat.categories[included[0][1]]
        try:
            filling_degree = exemplar.GetProp(FILLING_DEGREE)[0]
        except Exception:
            filling_degree = 0.5
        if event is not None:
            dlg = RecomputePreviewDialog(self, category, filling_degree)
            try:
                dlg.CentreOnParent()
                if dlg.ShowModal() != wx.ID_OK:
                    return
                rows = dlg.SelectedRows()
            finally:
                dlg.Destroy()
            if not rows:
                return
            for row in rows:
                if row["status"] == recomputePreviewStatusRemove:
                    exemplar.RemoveProp(row["id"])
                elif row["line"]:
                    exemplar.AddTextProp(row["line"])
        else:
            scope = recompute_scope(vdat, exemplar, category, self.parent.parent.GID, filling_degree)
            lines = build_category_props_for_preset(vdat, exemplar, category, scope)
            for prop_id in category.removeProperties.keys():
                exemplar.RemoveProp(prop_id)
            for line in lines:
                exemplar.AddTextProp(line)
        self._edited()
        self.OnOpenLotWithBuilding(event)
        if IsFromCategory(vdat.categories[2895100787], exemplar):
            for page in self.openedLots:
                page.OnRecomputeStage(event)

    def OnRebuildOccupantSize(self, event):
        if not self.view:
            return
        try:
            box = model_occupant_bbox(self.view.viewingData[0])
            if box is None:
                raise ValueError('No readable model mesh for Occupant Size rebuild')
            size = (round(clamp_to_tile(box[0]), 4), round(box[1], 4), round(clamp_to_tile(box[2]), 4))
        except Exception:
            logger.exception('Failed to rebuild Occupant Size from model')
            return
        if self.exemplar.AddTextProp(text_line(self.virtual_dat, OCCUPANT_SIZE, '%f,%f,%f' % size)):
            self._edited()

    def OnOpenFamily(self, event):
        family = self.exemplar.GetProp(FAMILY)[self.familyMenuIDs.index(event.GetId())]
        for desc in self.virtual_dat.categories[family].descriptors:
            self.parent.AddNewDesc(desc, self.virtual_dat, False)

    def OnConvertLotBuilding(self, event):
        """Wizard that clones or overrides a lot and building pair."""
        try:
            self._convert_lot_building()
        except Exception as exc:
            logger.exception('Lot/building conversion failed')
            wx.MessageBox(str(exc), convertBuildingFailedTitle, wx.OK | wx.ICON_ERROR, self)

    def _convert_lot_building(self):
        vdat = self.virtual_dat

        def pick(message, title, descriptors):
            choices = ['%s  [0x%08X-0x%08X-0x%08X]' % (d.name, *d.exemplar.entry.tgi) for d in descriptors]
            index = self._ask_choice(message, title, choices, 'GetSelection')
            return None if index is None else descriptors[index]

        kind = self.exemplar.GetProp(16)[0]
        if kind == 16:
            lot = self.descriptor
        else:
            lots = vdat.FindAllLotsFromBuilding(self.exemplar) if kind == 2 else None
            if not lots:
                raise ValueError(convertBuildingSourceNotFound)
            lot = lots[0] if len(lots) == 1 else pick(convertBuildingSelectLotMessage, convertBuildingSelectLotTitle,
                                                      lots)
            if lot is None:
                return
        if len(lot_building_rows(lot.exemplar)) != 1:
            raise ValueError(convertBuildingAmbiguousRow)
        candidates = source_building_candidates(vdat, lot.exemplar, self.exemplar if kind == 2 else None)
        if not candidates:
            raise ValueError(convertBuildingSourceNotFound)
        building = candidates[0] if len(candidates) == 1 else pick(
            convertBuildingSelectFamilyMessage, convertBuildingSelectFamilyTitle, candidates)
        if building is None:
            return
        categories = list_convertible_categories(vdat.categories.get(BUILDINGS_CATEGORY))
        if not categories:
            raise ValueError(convertBuildingNoCategories)
        wizard = ConvertLotBuildingDialog(self, categories, lot.name, lot.exemplar.entry.tgi, building.name,
                                          building.exemplar.entry.tgi, building.name)
        selection = _modal(wizard, 'GetSelection')
        if selection is None:
            return
        frame = self.parent.parent
        override = selection['mode'] == MODE_OVERRIDE
        result = build_conversion(vdat, building, lot.exemplar, selection, override, frame.GID, frame.rootFolder)
        entries, file_name = result['entries'], result['file']
        if result['icon_iid'] is not None:
            icon = _render_lot_icon(self, vdat, lot.exemplar, convertBuildingIconPreviewTitle)
            entries.append(new_entry((PNG_TYPE, PIM_GROUP, result['icon_iid']), file_name, _png_bytes(icon)))
        entries = list({entry.tgi: entry for entry in entries}.values())
        write_entries_atomic(file_name, entries)
        if override:
            remove_descriptors_for_tgis(vdat, result['tgis'])
        vdat.addEntries(entries, None, False, False)
        new_building, new_lot = BuildingDesc(result['building']), LotDesc(result['lot'])
        frame.tree.Recategorize(new_building, False, False)
        frame.tree.Recategorize(new_lot, False, True)
        if override:
            # Open tabs still hold the replaced entries with the same TGIs.
            self.parent.RefreshOpenDescriptor(new_building, vdat)
            self.parent.RefreshOpenDescriptor(new_lot, vdat)
        self.parent.open_lot_editor(new_lot, vdat)
        logger.info('Converted lot "%s" with building "%s" to %s (%s), wrote %s', lot.name, building.name,
                    selection['category'].Name, result['kind'], file_name)
        wx.MessageBox(convertBuildingSuccess % file_name, convertBuildingSuccessTitle, wx.OK | wx.ICON_INFORMATION,
                      self)

    # -- T21

    def OnOpenT21Editor(self, event):
        if self.exemplar.IsT21():
            self.parent.open_t21_editor(self.descriptor, self.virtual_dat)

    def OnEditT21Properties(self, event):
        if not self.exemplar.IsT21():
            return
        from .T21PropertiesDlg import T21PropertiesDialog

        read_only = is_base_game_entry(self.exemplar.entry, self._maxis_folder())
        reason = ""
        if read_only:
            reason = LEXT21ShadowedReadOnlyBar if self.is_shadowed_copy else LEXT21ReadOnlyBaseBar
        dlg = T21PropertiesDialog(self, self.exemplar, self.virtual_dat, read_only=read_only,
                                  read_only_reason=reason, can_copy=read_only and not self.is_shadowed_copy)
        try:
            result = dlg.ShowModal()
            if dlg.copy_requested:
                wx.CallAfter(self.copy_t21, self.descriptor)
            elif result == wx.ID_OK and not read_only and dlg.apply_to_exemplar():
                self.descriptor.name = self._safe_exemplar_name()
                if isinstance(self.descriptor, T21Desc):
                    self._refresh_t21_descriptor()
                self._show_name_in_tab()
                self._refill()
                self.MarkDirty()
                self.parent.parent.listItems.Refresh()
                self._refresh_t21_editor()
        finally:
            dlg.Destroy()

    def _open_t21_desc_from_inspector(self, desc):
        return self.parent.open_t21_editor(desc, self.virtual_dat)

    def copy_t21(self, desc, modes=None, open_tab=True):
        """Ask how to copy *desc*, write the copy and open it if *open_tab*. Returns the new descriptor or None."""
        from .T21ManagerDlg import COPY_OVERRIDE, COPY_REMOVE, COPY_VARIANT

        frame = self.parent.parent
        choice = _ask_t21_copy(self, self.virtual_dat, getattr(frame, 'rootFolder', '') or _default_plugins_root(),
                               name=desc.name, src_path=desc.fileName, gid=desc.tgi[1],
                               modes=modes or (COPY_OVERRIDE, COPY_VARIANT, COPY_REMOVE),
                               scan_jobs=getattr(frame, 'scanJobs', ()), tgi=desc.tgi)
        if choice is None:
            return None
        mode, path, iid, _name, wins = choice
        try:
            entry, _exemplar = build_t21_copy(mode, desc.entry, self.virtual_dat, path, new_iid=iid,
                                              append_existing=os.path.exists(path), maxis_folder=self._maxis_folder())
        except Exception as exc:
            logger.exception('Copying T21 %s to %s failed', desc.name, path)
            wx.MessageBox(str(exc), LEXT21CopyFailedTitle, wx.OK | wx.ICON_ERROR, self)
            return None
        return publish_new_t21_entry(self.parent, self.virtual_dat, entry, mode in SAME_ID_MODES, not wins, open_tab)

    def OnCopyT21(self, event):
        if isinstance(self.descriptor, T21Desc):
            self.copy_t21(self.descriptor)

    # -- conversions

    def OnConvertReward(self, event):
        vdat, exemplar = self.virtual_dat, self.exemplar
        groups = list(exemplar.GetProp(OCCUPANT_GROUPS)) + [5387]
        iid = exemplar.entry.tgi[2]
        for prop_id, value in ((OCCUPANT_GROUPS, ','.join(hex2str(v) for v in groups)), (3928885131, hex2str(iid)),
                               (3929147896, 'True')):
            exemplar.AddTextProp(text_line(vdat, prop_id, value))
        iid &= 0x0FFFFFFF
        signature = '--#-package:%s# -- package signature' % hex2str(iid)[2:]
        lua = new_entry((3395543715, 1247710966, iid), exemplar.entry.fileName, signature)
        vdat.addEntries([lua], None, False, False)
        self._refill()
        self.bSave.Enable(True)
        self.parent.parent.tree.Recategorize(self.descriptor)

    def _set_resource_key(self, prop_id, values, drop):
        self.exemplar.AddTextProp(text_line(self.virtual_dat, prop_id, ','.join(hex2str(v) for v in values)))
        for other in drop:
            self.exemplar.RemoveProp(other)
        self._edited()

    def OnConvertToRKT4(self, event):
        source, key = RKT0, self.exemplar.GetProp(RKT0)
        if key is None:
            source, key = RKT1, self.exemplar.GetProp(RKT1)
        if key is None:
            logger.warning('No RKT4 or RKT1 property found')
        self._set_resource_key(RKT4, [0, 0, 0, 0, source, key[0], key[1], key[2]], (RKT0, RKT1))

    def _convert_to_simple_key(self, target, other, warning):
        """RKT0 or RKT1 from the last RKT4 state, else from *other*."""
        rkt4, key = self.exemplar.GetProp(RKT4), self.exemplar.GetProp(other)
        values = []
        if rkt4 is not None:
            values = rkt4[-3:]
        elif key is not None:
            values = key[:3]
        else:
            logger.warning(warning)
        self._set_resource_key(target, values, (RKT4, other))

    def OnConvertToRKT0(self, event):
        self._convert_to_simple_key(RKT0, RKT1, 'No RKT4 or RKT1 property found')

    def OnConvertToRKT1(self, event):
        self._convert_to_simple_key(RKT1, RKT0, 'No RKT4 or RKT0 property found')

    # -- names and descriptions

    def _new_ltext(self, text, tgi, file_name):
        entry = make_ltext_entry(*tgi, text, file_name)
        self.virtual_dat.addEntries([entry], None, False, False)
        return entry

    def DuplicateLTEXTEntry(self, exemplar, utxt, t, g, i):
        return self._new_ltext(utxt, (t, g, i), exemplar.entry.fileName)

    def CreateLTEXTEntry(self, utxt, t, g, i, propid2add, propid2remove=0):
        """Add an LTEXT, point *propid2add* at it instead of *propid2remove*, and save the file."""
        entry = self._new_ltext(utxt, (t, g, i), self.exemplar.entry.fileName)
        self.exemplar.RemoveProp(propid2remove)
        if propid2add:
            self.exemplar.AddTextProp(text_line(self.virtual_dat, propid2add, '0x%08X,0x%08X,0x%08X' % (t, g, i)))
        self.InternalSave(entry.fileName)
        self._refill()
        if propid2add:
            self.bSave.Enable(True)
        self.descriptor.name = self._safe_exemplar_name()
        self.parent.SetPageText(self.parent.currentPage, self.descriptor.name)
        self.parent.parent.listItems.Refresh()

    def _raw_text(self, *prop_ids):
        """Raw value of the first of *prop_ids* that the exemplar has."""
        for prop_id in prop_ids[:-1]:
            found = self.exemplar.GetPropObject(prop_id)
            if found is not None:
                return found.rawdata
        return self.exemplar.GetPropObject(prop_ids[-1]).rawdata

    def _add_language(self, key_prop, group, number):
        text = decode_sc4_string_prop(self._raw_text(32))
        key = self.exemplar.GetProp(key_prop)
        if key:
            existing = next(filter(None, language_entries(self.virtual_dat, key)), None)
            if existing is not None:
                text = ltext_of(existing)
        self.CreateLTEXTEntry(text, LTEXT_TYPE, group + offsetGID[number], self.exemplar.entry.tgi[2], 0)

    def OnAddLangUVNK(self, event):
        self._add_language(UVNK, PIM_GROUP, self.AddLangUVNK_IDs.index(event.GetId()))

    def OnAddLangIDK(self, event):
        self._add_language(IDK, self.exemplar.entry.tgi[1], self.AddLangIDK_IDs.index(event.GetId()))

    def _clear_name_flag(self):
        if self.exemplar.GetProp(1788208387) and self.exemplar.GetProp(1788208387)[0]:
            self.exemplar.AddTextProp(prop_line(self.virtual_dat, 1788208387, (False,)))

    def OnConvertToUVNK(self, event):
        text = decode_sc4_string_prop(self._raw_text(ITEM_NAME, 32))
        self._clear_name_flag()
        self.CreateLTEXTEntry(text, LTEXT_TYPE, PIM_GROUP, self.exemplar.entry.tgi[2], UVNK, ITEM_NAME)

    def OnConvertToIDK(self, event):
        text = decode_sc4_string_prop(self._raw_text(ITEM_DESCRIPTION))
        tgi = self.exemplar.entry.tgi
        self.CreateLTEXTEntry(text, LTEXT_TYPE, tgi[1], tgi[2], IDK, ITEM_DESCRIPTION)

    def OnAddItemName(self, event):
        if not self.exemplar.AddTextProp(text_line(self.virtual_dat, ITEM_NAME, self._raw_text(32))):
            return
        self._clear_name_flag()
        self._edited()

    def OnAddDescription(self, event):
        line = text_line(self.virtual_dat, ITEM_DESCRIPTION, self._raw_text(ITEM_NAME, 32))
        if self.exemplar.AddTextProp(line):
            self._edited()


class SC4NoteBook(wx.Notebook):

    def __init__(self, parent, mainFrame):
        wx.Notebook.__init__(self, parent, -1, style=wx.BK_DEFAULT | wx.CLIP_CHILDREN | wx.TAB_TRAVERSAL)
        self.parent = mainFrame
        self.currentPage = None
        self.descriptors = []
        self.Bind(wx.EVT_NOTEBOOK_PAGE_CHANGED, self.OnPageChanged)
        self.Bind(wx.EVT_SET_FOCUS, self.OnFocus)
        self.Bind(wx.EVT_MIDDLE_DOWN, self.OnMiddleDown)
        self.Bind(wx.EVT_RIGHT_DOWN, self.OnRightDown)
        self.clipboard = []

    def LoadPics(self, virtualDAT):
        if _env_true('SC4PIM_SKIP_NOTEBOOK_PICS'):
            return
        images = wx.ImageList(47, 37)
        for category in virtualDAT.categories.values():
            path = str(asset_path('icons', category.imgName))
            image = wx.Image(path)
            if not image.IsOk():
                logger.debug('Missing category icon: %s', path)
                image = wx.Image(1, 1)
            category.imgIdx = images.Add(image.ConvertToBitmap())
        self.AssignImageList(images)

    def OnPageChanged(self, event):
        self.RestorePage(event.GetSelection())
        event.Skip()

    def OnFocus(self, event):
        if self.currentPage is None:
            return
        self.ChangeSelection(self.currentPage)
        self.RestorePage(self.currentPage)
        event.Skip()

    def _close_tab_at(self, index):
        if 0 <= index < self.GetPageCount():
            page = self.GetPage(index)
            if page is not None and hasattr(page, 'OnCloseTab'):
                page.OnCloseTab(None)

    def OnMiddleDown(self, event):
        index, _flags = self.HitTest(event.GetPosition())
        if index != wx.NOT_FOUND:
            self._close_tab_at(index)
            return
        event.Skip()

    def OnRightDown(self, event):
        index, _flags = self.HitTest(event.GetPosition())
        if index == wx.NOT_FOUND:
            event.Skip()
            return
        menu = wx.Menu()

        def add(label, action):
            item = menu.Append(wx.ID_ANY, label)
            self.Bind(wx.EVT_MENU, lambda _event: action(), item)
            return item

        add('Close Tab', lambda: self._close_tab_at(index))
        add('Close Other Tabs', lambda: self._close_other_tabs(index)).Enable(self.GetPageCount() > 1)
        add('Close All Tabs', self._close_all_tabs)
        menu.AppendSeparator()
        add('Save All', self._save_all_tabs)
        self.PopupMenu(menu, event.GetPosition())
        menu.Destroy()

    def _close_other_tabs(self, keep):
        for index in range(self.GetPageCount() - 1, -1, -1):
            if index != keep:
                self._close_tab_at(index)

    def _close_all_tabs(self):
        self._close_other_tabs(None)

    def _save_all_tabs(self):
        for index in range(self.GetPageCount()):
            page = self.GetPage(index)
            if page is not None and hasattr(page, 'OnSaveTab'):
                page.OnSaveTab(None)

    def RestorePage(self, newPage):
        frame = self.parent
        self.Freeze()
        frame.staticFileName.SetLabel(unknownRK)
        self.currentPage = newPage
        if getattr(frame.viewer, 's3d_mesh', None) is not None:
            frame.viewer.s3d_mesh = None
        exemplar = self.descriptors[newPage].exemplar
        frame.SetModelStateChoices(model_state_choices(exemplar.GetProp(RKT4)), exemplar=exemplar)
        try:
            self.GetPage(newPage).RebuildViewer()
            view = self.GetPage(newPage).view
        except Exception:
            view = None
        if view:
            _draw_model(frame, view)
        else:
            frame.staticFileName.SetLabel(unknownRK)
        frame.currentModel = view or None
        self.Thaw()

    def CloseCurrentTab(self):
        page = self.GetCurrentPage()
        if page is None:
            return
        page.UndoInCaseModified()
        page.OnClose()
        closed = self.currentPage
        del self.descriptors[closed]
        if closed >= len(self.descriptors):
            self.currentPage = len(self.descriptors) - 1 if self.descriptors else None
        self.DeletePage(closed)
        if self.currentPage is not None:
            self.ChangeSelection(self.currentPage)
            self.RestorePage(self.currentPage)
        self.Refresh(False)

    def OnCloseTab(self, event):
        self.CloseCurrentTab()

    def ReplaceCurrentPage(self, descriptor, virtualDAT):
        _free_preview_mesh(self.parent)
        index = self._find_tab(descriptor)
        if index is not None:
            self.ChangeSelection(index)
            self.RestorePage(index)
            return
        self.Freeze()
        self.descriptors[self.currentPage] = descriptor
        panel = self.GetCurrentPage()
        self.SetPageText(self.currentPage, descriptor.name)
        panel.Change(descriptor)
        self.Thaw()

    def RefreshOpenDescriptor(self, descriptor, virtualDAT):
        """Point a tab with a superseded entry of the same TGI at *descriptor*. Not through Change: its undo
        would reread the superseded source."""
        tgi = descriptor.exemplar.entry.tgi
        if virtualDAT.getEntry(*tgi) is not descriptor.exemplar.entry:
            return False
        title = decode_unicode_escape(str(descriptor.name))
        for index, existing in enumerate(self.descriptors):
            if existing.exemplar.entry.tgi != tgi or self.GetPage(index).is_shadowed_copy:
                continue
            if existing is not descriptor:
                panel = self.GetPage(index)
                self.descriptors[index] = descriptor
                # Not closed: the editor can be the parent of the modal dialog that made the override.
                panel.lotEditorWin = None
                panel.listProperties.DeleteAllItems()
                panel.descriptor = descriptor
                panel.exemplar = descriptor.exemplar
                panel.virtual_dat = virtualDAT
                panel.FillTheList()
                panel.bSave.Enable(False)
            self.SetPageText(index, title)
            return True
        return False

    def _find_tab(self, descriptor):
        """A shadowed T21 and the T21 that replaces it share a TGI but have their own tabs."""
        entry = descriptor.exemplar.entry
        for index, desc in enumerate(self.descriptors):
            if desc.exemplar.entry is entry:
                return index
        if not getattr(descriptor, 'is_shadowed', False):
            for index, desc in enumerate(self.descriptors):
                if desc.exemplar.entry.tgi == entry.tgi and not self.GetPage(index).is_shadowed_copy:
                    return index
        return None

    def rename_tab(self, page, name):
        self.SetPageText(self.FindPage(page), name)
        self.parent.listItems.Refresh()

    def open_t21_editor(self, descriptor, virtualDAT):
        """Open the T21 Editor of the tab of *descriptor* and return it."""
        page = self.GetCurrentPage()
        if page is None or page.descriptor is not descriptor:
            page = self.AddNewDesc(descriptor, virtualDAT, False)
        frame = page.lotEditorWin
        if frame and not frame.IsBeingDeleted():
            if frame.is_t21 and frame.exemplar is page.exemplar:
                if frame.IsIconized():
                    frame.Iconize(False)
                frame.Raise()
                return frame
            frame.Close(True)  # its OnClose closes only the editor that the page keeps
        frame = LotEditorWin(page, -1, LEXT21EditorTitle + ' - ' + page.descriptor.name, size=T21_EDITOR_SIZE)
        frame.descPage = page
        frame.Display(page.exemplar, page.virtual_dat)
        frame.Show()
        page.lotEditorWin = frame
        return frame

    def open_lot_editor(self, descriptor, virtualDAT):
        page = self.AddNewDesc(descriptor, virtualDAT, False)
        page._close_editor()
        frame = LotEditorWin(page, -1, 'LotPreview ' + descriptor.name, size=(800, 800))
        frame.Display(page.exemplar, virtualDAT)
        frame.Show()
        page.lotEditorWin = frame
        return frame

    def AddNewDesc(self, descriptor, virtualDAT, bAdd):
        """Show *descriptor* in a tab; *bAdd* reuses an unmodified current tab. Returns the page or its index."""
        try:
            image = virtualDAT.categories[descriptor.cats[0]].imgIdx
        except Exception:
            image = virtualDAT.categories[4089082401].imgIdx
        if bAdd and len(self.descriptors):
            panel = self.GetCurrentPage()
            if not panel.exemplar.modified and not panel.lotEditorWin:
                self.ReplaceCurrentPage(descriptor, virtualDAT)
                self.SetPageImage(self.currentPage, image)
                return self.currentPage
        _free_preview_mesh(self.parent)
        index = self._find_tab(descriptor)
        if index is not None:
            self.RefreshOpenDescriptor(descriptor, virtualDAT)
            self.SetPageText(index, decode_unicode_escape(str(descriptor.name)))
            self.ChangeSelection(index)
            self.RestorePage(index)
            self.SetPageImage(index, image)
            return self.GetPage(index)
        self.Freeze()
        page = NoteBookPanel(self, descriptor, virtualDAT)
        self.descriptors.append(descriptor)
        self.AddPage(page, decode_unicode_escape(str(descriptor.name)), True, image)
        self.ChangeSelection(self.GetPageCount() - 1)
        self.Thaw()
        return page


class ConfigureDialog(sc.SizedDialog):

    def __init__(self, parent):
        sc.SizedDialog.__init__(self, parent, -1, configurationDialogTitle,
                                style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER)
        UITheme.apply_app_icon(self)
        self.ReadConfig()
        pane = self.GetContentsPane()
        pane.SetSizerType('vertical')
        wx.StaticText(pane, -1, configurationDialogGID % parent.GID)
        self.maxisFolder = parent.maxisFolder
        self.rootFolder = parent.rootFolder
        self.listFolder = []
        row = sc.SizedPanel(pane, -1)
        row.SetSizerType('horizontal')
        row.SetSizerProp('expand', True)
        wx.StaticText(row, -1, configurationDialogPluginsRoot).SetSizerProp('valign', 'center')
        self.rootFolderCtrl = wx.TextCtrl(row, -1, self.rootFolder, size=wx.Size(520, -1))
        for key, value in (('expand', True), ('proportion', 1), ('valign', 'center')):
            self.rootFolderCtrl.SetSizerProp(key, value)
        self.bBrowseRoot = wx.Button(row, -1, configurationDialogBrowse)
        set_button_icon(self.bBrowseRoot, "folder-open")
        self.bBrowseRoot.SetSizerProp('valign', 'center')
        self.bBrowseRoot.Bind(wx.EVT_BUTTON, self.OnBrowseRoot)
        self.game_folders = existing_unique_paths([parent.maxisFolder] + getattr(parent, 'gameFolders', []))
        self._visible_folders = []
        self._build_folder_choices()
        self._checked_paths = {self._normalise_path(self.listFolder[i]) for i in self.to_check}
        self.folderSearch = wx.SearchCtrl(pane, -1)
        self.folderSearch.SetDescriptiveText(configurationDialogSearchHint)
        self.folderSearch.ShowCancelButton(True)
        self.folderSearch.SetSizerProp('expand', True)
        self.folderSearch.Bind(wx.EVT_TEXT, self.OnFilterFolders)
        self.folderSearch.Bind(wx.EVT_SEARCHCTRL_CANCEL_BTN, self.OnClearFolderFilter)
        self.lb1 = wx.CheckListBox(pane, -1, choices=[], style=wx.LB_SINGLE | wx.LB_HSCROLL, size=wx.Size(700, 260))
        self.lb1.SetSizerProp('expand', True)
        self.lb1.SetSizerProp('proportion', 1)
        self.lb1.Bind(wx.EVT_CHECKLISTBOX, self.OnToggleFolder)
        self._apply_folder_filter()
        self.showAtStartup = wx.CheckBox(pane, -1, configurationDialogShowAtStartup)
        self.showAtStartup.SetValue(self.showFileConfigurationAtStartup)
        self.SetButtonSizer(dialog_button_sizer(self))
        self.Fit()
        self.SetMinSize(self.GetSize())
        self.CentreOnParent()
        self.Bind(wx.EVT_BUTTON, self.OnOK, id=wx.ID_OK)
        self.Bind(wx.EVT_BUTTON, self.OnCancel, id=wx.ID_CANCEL)

    def _build_folder_choices(self):
        """Game folders, their Plugins, the plugins root and its direct subfolders; to_check holds the
        indices checked by default."""
        self.listFolder, self.to_check = [], []
        seen = set()

        def add(folder, checked):
            normalised = self._normalise_path(folder)
            if normalised not in seen:
                seen.add(normalised)
                self.listFolder.append(os.path.normpath(folder))
                if checked or normalised in self.pathToScan:
                    self.to_check.append(len(self.listFolder) - 1)

        candidates = [(os.path.join(game, *tail), bool(tail))
                      for game in self.game_folders for tail in ((), ('Plugins',), ('plugins',))]
        for folder, checked in candidates + [(self.rootFolder, True)]:
            if folder and os.path.isdir(folder):
                add(folder, checked)
        if os.path.isdir(self.rootFolder):
            for name in next(os.walk(self.rootFolder), (None, [], []))[1]:
                add(os.path.join(self.rootFolder, name), False)

    def _refresh_folder_list(self):
        previous = set(self._checked_paths)
        self._build_folder_choices()
        self._checked_paths = {self._normalise_path(path) for i, path in enumerate(self.listFolder)
                               if self._normalise_path(path) in previous or i in self.to_check}
        self._apply_folder_filter()

    @staticmethod
    def _filter_folder_paths(folders, query):
        needle = (query or '').strip().lower()
        return [path for path in folders if needle in path.lower()]

    def _apply_folder_filter(self):
        query = self.folderSearch.GetValue() if hasattr(self, 'folderSearch') else ''
        self._visible_folders = self._filter_folder_paths(self.listFolder, query)
        self.lb1.Set(self._visible_folders)
        for i, path in enumerate(self._visible_folders):
            if self._normalise_path(path) in self._checked_paths:
                self.lb1.Check(i)
        if self._visible_folders:
            self.lb1.SetSelection(0)

    def OnFilterFolders(self, event):
        self._apply_folder_filter()

    def OnClearFolderFilter(self, event):
        self.folderSearch.SetValue('')
        self._apply_folder_filter()

    def OnToggleFolder(self, event):
        index = event.GetInt()
        if 0 <= index < len(self._visible_folders):
            normalised = self._normalise_path(self._visible_folders[index])
            if self.lb1.IsChecked(index):
                self._checked_paths.add(normalised)
            else:
                self._checked_paths.discard(normalised)

    def OnBrowseRoot(self, event):
        dlg = wx.DirDialog(self, chooseFolderMsg, defaultPath=self.rootFolder,
                           style=wx.DD_DEFAULT_STYLE | wx.DD_DIR_MUST_EXIST)
        if dlg.ShowModal() == wx.ID_OK:
            self.rootFolder = os.path.normpath(dlg.GetPath())
            self.rootFolderCtrl.SetValue(self.rootFolder)
            self._refresh_folder_list()
        dlg.Destroy()

    def OnOK(self, event):
        self.OnSave(None)
        self.EndModal(wx.ID_OK)

    def OnCancel(self, event):
        self.EndModal(wx.ID_CANCEL)

    def ReadConfig(self):
        self.pathToScan = [self._normalise_path(path) for path, _recurse in config.load_folders()]
        self.showFileConfigurationAtStartup = bool(config.load_startup()['ShowFileConfigurationAtStartup'])

    @staticmethod
    def _normalise_path(path):
        return os.path.normcase(os.path.normpath(path))

    def OnSave(self, parent):
        typed = self.rootFolderCtrl.GetValue().strip()
        if typed and self._normalise_path(typed) != self._normalise_path(self.rootFolder):
            self.rootFolder = os.path.normpath(typed)
            self._refresh_folder_list()
        if parent is not None:
            parent.rootFolder = self.rootFolder
        config.save_user_plugins_root(self.rootFolder)
        roots = [self._normalise_path(p) if p else '' for p in (self.maxisFolder, self.rootFolder)]
        config.save_folders([(path, self._normalise_path(path) not in roots) for path in self.listFolder
                             if path and self._normalise_path(path) in self._checked_paths])
        config.save_startup({'ShowFileConfigurationAtStartup': bool(self.showAtStartup.GetValue())})


class MainFrame(wx.Frame):

    def __init__(self):
        self._mw_settings = settings = config.load_main_window()
        title = '%s %s' % (appTitle, get_version())
        if is_user_override('new_properties.xml'):
            title += ' [new_properties.xml: %s]' % (override_label('new_properties.xml') or 'user override')
        wx.Frame.__init__(self, None, title=title,
                          size=wx.Size(int(settings['Width']), int(settings['Height'])))
        UITheme.apply_app_icon(self)
        position = int(settings['X']), int(settings['Y'])
        if min(position) >= 0:
            self.SetPosition(position)
        self.GID = user_group_id_from_registry()
        if self.GID is None:
            self.GID = time_id(1, 15, 2)
        self.GID &= 0xFFFFFFFF  # a DBPF group id has 32 bits
        self._build_menus()
        splitter = wx.SplitterWindow(self, -1, style=wx.CLIP_CHILDREN | wx.SP_LIVE_UPDATE | wx.SP_3D)
        horizontal = wx.SplitterWindow(splitter, -1, style=wx.CLIP_CHILDREN | wx.SP_LIVE_UPDATE | wx.SP_3D)
        self.splitter, self.splitterHoriz = splitter, horizontal
        upper, lower = wx.Panel(horizontal), wx.Panel(horizontal)
        self.leftPanel = left = wx.Panel(splitter)
        self.currentModel = None
        self.listItemsCat = None
        self.backupCat = None
        # Tells a navigation (clear the filter) from a re-selection such as drag and drop makes (keep it).
        self._current_list_node = None
        self.virtualDAT = VirtualDat(None)
        self.virtualDAT.getEntry(0, 0, 0)
        self.tree = MyTreeCtrl(self.virtualDAT, left, self,
                               style=wx.TR_HAS_BUTTONS | wx.TR_ROW_LINES | wx.TAB_TRAVERSAL, size=(400, 400))
        if not _env_true('SC4PIM_SAFE_MODE'):
            self.tree.ExpandAll()
        self._saved_tree_expanded = settings.get('TreeExpanded', [])

        def search(parent, hint, on_text, on_cancel, on_enter=None):
            control = wx.SearchCtrl(parent, -1, style=wx.TE_PROCESS_ENTER)
            control.SetDescriptiveText(hint)
            control.ShowCancelButton(True)
            control.Bind(wx.EVT_TEXT, on_text)
            control.Bind(wx.EVT_SEARCHCTRL_CANCEL_BTN, on_cancel)
            if on_enter:
                control.Bind(wx.EVT_TEXT_ENTER, on_enter)
                control.Bind(wx.EVT_SEARCHCTRL_SEARCH_BTN, on_enter)
            return control

        self.treeSearch = search(left, treeSearchHint, self.OnTreeSearch, self.OnTreeSearchCancel,
                                 self.OnTreeSearchNext)
        self.bTreeExpand = icon_button(left, "fold-down", treeExpandAllTip)
        self.bTreeExpand.Bind(wx.EVT_BUTTON, lambda _event: self.tree.ExpandAll())
        self.bTreeCollapse = icon_button(left, "fold-up", treeCollapseAllTip)
        self.bTreeCollapse.Bind(wx.EVT_BUTTON, self.OnTreeCollapseAll)
        self.virtualDAT.tree = self.tree
        self.tree.SetDropTarget(treeDnD.DropTarget(self.tree, self.OnDrop, self.OnDropFile))
        self.Bind(wx.EVT_TREE_SEL_CHANGED, self.OnSelChanged, self.tree)
        if _env_true('SC4PIM_SKIP_VIEWER'):
            logger.info('Skipping viewer (SC4PIM_SKIP_VIEWER)')
            self.glCanvas = wx.Panel(left)
            self.s3dviewer = self.atcviewer = self.viewer = None
        else:
            self.glCanvas = MyCanvasBase(left)
            self.s3dviewer = S3DViewer(None, self.glCanvas)
            self.atcviewer = ATCViewer(None, self.glCanvas)
            ATCProxy.viewer = ATC.viewer = self.atcviewer
            for cls in (StandardModel, SC4Model, SC4ModelMesh, SC4Model1MeshPerZoom):
                cls.viewer = self.s3dviewer
            self.viewer = self.atcviewer
        self.startupPreview = StartupPreviewPanel(left)
        self.glCanvas.Hide()

        def combo(first, choices, handler):
            """A choice box of (label, first + position), showing the first."""
            box = wx.ComboBox(left, -1, choices[0], style=wx.CB_READONLY)
            for value, label in enumerate(choices, first):
                box.Append(label, value)
            box.SetValue(choices[0])
            self.Bind(wx.EVT_COMBOBOX, handler, box)
            return box

        self.cbZoom = combo(-1, (viewerZoomBest, viewerZoom1, viewerZoom2, viewerZoom3, viewerZoom4, viewerZoom5),
                            self.EvtComboBoxZoom)
        self.cbRotation = combo(0, (viewerRotSouth, viewerRotEast, viewerRotNorth, viewerRotWest),
                                self.EvtComboBoxRotation)
        self.cbStateChoice = wx.ComboBox(left, -1, viewerModel, style=wx.CB_READONLY)
        self.Bind(wx.EVT_COMBOBOX, self.EvtComboBoxState, self.cbStateChoice)
        self.SetModelStateChoices([])
        self.staticFileName = wx.StaticText(left, -1, '', style=wx.ST_ELLIPSIZE_MIDDLE)
        self.t21ScopeChoice = wx.Choice(upper, choices=[label for label, _test in T21_SCOPES])
        self.t21ScopeChoice.SetSelection(0)
        self.t21ScopeChoice.Bind(wx.EVT_CHOICE, self.OnT21ScopeChange)
        self.t21ScopeChoice.Hide()
        self.listSearch = search(upper, listSearchHint, self.OnListSearch, self.OnListSearchCancel)
        self.listCount = wx.StaticText(upper, -1, '')
        self.listItems = items = VirtualListCtrl(upper)
        items.on_filter_change = self._update_list_count
        items.InsertColumn(0, itemColumName)
        items.InsertColumn(1, itemColumFilename)
        items.SetColumnWidth(0, self._resource_name_col_width())
        items.Bind(wx.EVT_LIST_BEGIN_DRAG, self.OnBeginDrag)
        items.Bind(wx.EVT_LIST_COL_END_DRAG, self.OnListColResize)
        self.Bind(wx.EVT_LIST_ITEM_SELECTED, self.OnItemListSelected, items)
        self.Bind(wx.EVT_LIST_ITEM_ACTIVATED, self.OnItemListActivated, items)
        self.Bind(wx.EVT_LIST_ITEM_FOCUSED, self.OnItemListSelected, items)
        self.nb = SC4NoteBook(lower, self)

        def box(orientation, *rows):
            """rows: (window or sizer, proportion, flags, border)."""
            sizer = wx.BoxSizer(orientation)
            for row in rows:
                sizer.Add(*row)
            return sizer

        middle = wx.ALIGN_CENTRE_VERTICAL
        edges = wx.LEFT | wx.RIGHT
        left.SetSizer(box(
            wx.VERTICAL,
            (box(wx.HORIZONTAL, (self.treeSearch, 1, middle | wx.RIGHT, 4),
                 (self.bTreeExpand, 0, middle | wx.RIGHT, 2), (self.bTreeCollapse, 0, middle, 0)),
             0, wx.EXPAND | edges | wx.TOP, 5),
            (self.tree, 1, wx.ALL | wx.EXPAND, 5),
            (self.startupPreview, 0, wx.ALL | wx.CENTRE, 5),
            (self.glCanvas, 0, wx.ALL | wx.CENTRE, 5),
            (box(wx.HORIZONTAL, (self.cbZoom, 1, middle | wx.RIGHT, 4), (self.cbRotation, 1, middle | wx.RIGHT, 4),
                 (self.cbStateChoice, 1, middle)), 0, wx.EXPAND | edges | wx.BOTTOM, 5),
            (self.staticFileName, 0, wx.EXPAND | edges | wx.BOTTOM, 5)))
        upper.SetSizer(box(
            wx.VERTICAL,
            (box(wx.HORIZONTAL, (self.t21ScopeChoice, 0, middle | wx.RIGHT, 6),
                 (self.listSearch, 1, middle | wx.RIGHT, 6), (self.listCount, 0, middle)),
             0, wx.EXPAND | edges | wx.TOP, 5),
            (items, 1, wx.ALL | wx.GROW, 5)))
        lower.SetSizer(box(wx.VERTICAL, (self.nb, 1, wx.ALL | wx.EXPAND, 5)))
        horizontal.SplitHorizontally(upper, lower, int(settings['ListSash']))
        horizontal.SetMinimumPaneSize(200)
        splitter.SplitVertically(left, horizontal, int(settings['TreeSash']))
        splitter.SetMinimumPaneSize(300)
        self.startupPanel = StartupPanel(self, loadingDialogMsg)
        self.SetSizer(box(wx.VERTICAL, (self.startupPanel, 0, wx.EXPAND), (splitter, 1, wx.EXPAND)))
        splitter.Enable(False)
        if settings.get('Maximized'):
            self.Maximize(True)
        if not _env_true('SC4PIM_SAFE_MODE'):
            self.nb.LoadPics(self.virtualDAT)
        self.Bind(wx.EVT_CLOSE, self.OnCloseWindow)
        self._bind_global_shortcuts()
        self.bLoaded = True
        self._startup_started = False
        self._startup_waiting_for_configuration = False
        self._startup_steps = None
        self._startup_timer = None

    def _build_menus(self):
        def add(menu, label, handler, ident=wx.ID_ANY):
            item = menu.Append(ident, label)
            self.Bind(wx.EVT_MENU, handler, item)
            return item

        bar = wx.MenuBar()
        file_menu = wx.Menu()
        self.configureMenuItem = add(file_menu, configurationDialogTitle + '...', self.OnConfigure, 201)

        def radio_menu(label, options, selected, handler):
            menu, values = wx.Menu(), {}
            for value, title in options:
                ident = wx.NewIdRef()
                item = menu.AppendRadioItem(ident, title)
                values[int(ident)] = value
                item.Check(value == selected)
                self.Bind(wx.EVT_MENU, handler, id=int(ident))
            file_menu.AppendSubMenu(menu, label)
            return menu, values

        language = str(config.load_settings().get('Language', translation_catalog.DEFAULT_LANGUAGE))
        codes = translation_catalog.available_languages()
        self.languageMenu, self._language_menu_codes = radio_menu(
            languageMenuLabel, [(code, translation_catalog.language_display_name(code)) for code in codes],
            language if language in codes else translation_catalog.DEFAULT_LANGUAGE, self.OnSelectLanguage)
        self.appearanceMenu, self._appearance_menu_modes = radio_menu(
            appearanceMenuLabel, (('system', appearanceSystemLabel), ('light', appearanceLightLabel),
                                  ('dark', appearanceDarkLabel)), UITheme.appearance_mode(), self.OnSelectAppearance)
        self.confirmExitMenuItem = file_menu.AppendCheckItem(wx.ID_ANY, menuConfirmExit)
        self.confirmExitMenuItem.Check(config.confirm_exit_enabled())
        self.Bind(wx.EVT_MENU, self.OnToggleConfirmExit, self.confirmExitMenuItem)
        file_menu.AppendSeparator()
        add(file_menu, menuItem1_1, self.OnQuit, 104)
        bar.Append(file_menu, menuItem1)
        submenus = wx.Menu()
        self.newSubmenuMenuItem = add(submenus, LEXNewSubmenuMenuItem, self.OnNewSubmenu)
        assign = wx.Menu()
        self.exemplarBatchMenuItem = add(assign, LEXSubmenuExemplarBatchMenuItem, self.OnBatchEditSubmenuExemplars)
        self.patchSubmenuMenuItem = add(assign, LEXSubmenuBatchPatchMenuItem, self.OnPatchIntoSubmenu)
        submenus.AppendSubMenu(assign, LEXSubmenuAssignMenuItem)
        submenus.AppendSeparator()
        self.submenuTreeMenuItem = add(submenus, LEXSubmenuTreeMenuItem, self.OnShowSubmenuTree)
        bar.Append(submenus, LEXSubmenuMenuTitle)
        t21 = wx.Menu()
        self.t21NewMenuItem = add(t21, LEXT21NewMenuItem, lambda _event: self.new_t21())
        self.t21ConflictInspectorMenuItem = add(t21, LEXT21TilesMenuItem, self.OnOpenT21ConflictInspector)
        bar.Append(t21, LEXT21MenuTitle)
        help_menu = wx.Menu()
        self.userGuideMenuItem = add(help_menu, 'User Guide...', self.OnOpenUserGuide, wx.ID_HELP)
        help_menu.AppendSeparator()
        self.aboutMenuItem = add(help_menu, aboutMenuItem, self.OnAbout, wx.ID_ABOUT)
        bar.Append(help_menu, helpMenuTitle)
        self.SetMenuBar(bar)
        self._set_submenu_tools_enabled(False)  # they read the plugin index

    def _bind_global_shortcuts(self):
        accelerators = []
        for flags, key, handler in ((wx.ACCEL_CTRL, 'F', self.OnShortcutFocusListSearch),
                                    (wx.ACCEL_CTRL | wx.ACCEL_SHIFT, 'F', self.OnShortcutFocusTreeSearch),
                                    (wx.ACCEL_CTRL, 'S', self.OnShortcutSaveTab),
                                    (wx.ACCEL_CTRL, 'W', self.OnShortcutCloseTab),
                                    (wx.ACCEL_CTRL, 'Q', self.OnQuit)):
            ident = wx.NewIdRef()
            self.Bind(wx.EVT_MENU, handler, id=ident)
            accelerators.append((flags, ord(key), int(ident)))
        self.SetAcceleratorTable(wx.AcceleratorTable(accelerators))

    def _focus_search(self, name):
        control = getattr(self, name, None)
        if control is not None and control.IsShownOnScreen():
            control.SetFocus()
            control.SelectAll()

    def OnShortcutFocusListSearch(self, event):
        self._focus_search('listSearch')

    def OnShortcutFocusTreeSearch(self, event):
        self._focus_search('treeSearch')

    def _current_tab_action(self, name):
        page = self.nb.GetCurrentPage() if hasattr(self, 'nb') else None
        if page is not None and hasattr(page, name):
            getattr(page, name)(None)

    def OnShortcutSaveTab(self, event):
        self._current_tab_action('OnSaveTab')

    def OnShortcutCloseTab(self, event):
        self._current_tab_action('OnCloseTab')

    # -- window and menu commands

    def OnToggleConfirmExit(self, event):
        config.save_confirm_exit(self.confirmExitMenuItem.IsChecked())

    def _has_unsaved_tabs(self):
        return any(getattr(getattr(self.nb.GetPage(i), 'exemplar', None), 'modified', False)
                   for i in range(self.nb.GetPageCount()))

    def OnCloseWindow(self, event):
        if config.confirm_exit_enabled():
            message = quitMsg
        else:
            message = quitUnsavedMsg if self._has_unsaved_tabs() else None
        if message is not None:
            if _message(self, message, appTitle, wx.YES_NO | wx.YES_DEFAULT | wx.ICON_INFORMATION) == wx.ID_NO:
                event.Veto()
                return
        self._save_main_window_state()
        self._stop_texture_loader()
        self.Destroy()
        sys.exit(0)

    def _stop_texture_loader(self):
        loader = getattr(self, 'texLoader', None)
        if loader is not None:
            loader.on_progress = loader.on_done = None  # they use windows of this frame
            loader.Stop()

    def _save_main_window_state(self):
        try:
            settings = dict(self._mw_settings)
            settings['Maximized'] = bool(self.IsMaximized())
            if not self.IsMaximized():
                (width, height), (x, y) = self.GetSize(), self.GetPosition()
                settings.update(Width=int(width), Height=int(height), X=int(x), Y=int(y))
            settings['TreeSash'] = int(self.splitter.GetSashPosition())
            settings['TreeExpanded'] = self.tree.GetExpandedKeys()
            settings['ListSash'] = int(self.splitterHoriz.GetSashPosition())
            settings.update(list_width_settings(self.listItems))
            page = self.nb.GetCurrentPage() if hasattr(self, 'nb') else None
            table = getattr(page, 'listProperties', None)
            if table is not None and table.GetColumnCount() >= 4:
                for col, key in enumerate(_PROP_COL_SETTINGS):
                    settings[key] = int(table.GetColumnWidth(col))
            config.save_main_window(settings)
        except Exception:
            logger.exception('Failed to save main window state')

    def OnOpenUserGuide(self, event):
        wx.LaunchDefaultBrowser(_USER_GUIDE)

    def OnAbout(self, event):
        info = wx.adv.AboutDialogInfo()
        info.SetName(appTitle)
        info.SetVersion(get_version())
        info.SetDescription(aboutDescription)
        info.SetCopyright(aboutCopyright)
        info.SetDevelopers(aboutDevelopers)
        info.SetTranslators(aboutTranslators)
        info.SetLicence(aboutLicence)
        info.SetWebSite(_USER_GUIDE, 'User Guide')
        bundle = UITheme.app_icon_bundle()
        if bundle is not None:
            info.SetIcon(bundle.GetIcon(wx.Size(64, 64)))
        wx.adv.AboutBox(info, self)

    def OnConfigure(self, event):
        global _preload_config_result
        dlg = ConfigureDialog(self)
        if dlg.ShowModal() == wx.ID_OK:
            dlg.OnSave(self)
            if self._startup_waiting_for_configuration:
                self._startup_waiting_for_configuration = False
                _preload_config_result = True
                self.startupPanel.StartPulse()
                self.LoadDatas()
        dlg.Destroy()

    def OnSelectLanguage(self, event):
        code = self._language_menu_codes.get(event.GetId())
        if code is None or code == str(config.load_settings().get('Language', translation_catalog.DEFAULT_LANGUAGE)):
            return
        config.save_language(code)
        _message(self, languageRestartMessage, languageMenuLabel.replace('&', ''))

    def OnSelectAppearance(self, event):
        mode = self._appearance_menu_modes.get(event.GetId())
        if mode is None or mode == UITheme.appearance_mode():
            return
        config.save_appearance(mode)
        _message(self, appearanceRestartMessage, appearanceMenuLabel.replace('&', ''))

    def OnQuit(self, event):
        self.OnCloseWindow(event)

    def new_t21(self, tile_id=None, open_tab=True):
        """Ask for a tile, a name and a file, write a new T21 and open it in the T21 Editor.
        Returns the editor, the descriptor when *open_tab* is False, or None."""
        from .T21ManagerDlg import COPY_NEW, pick_network_tile

        vdat = self.virtualDAT
        if tile_id is None:
            tile_id = pick_network_tile(self, vdat)
            if tile_id is None:
                return None
        choice = _ask_t21_copy(self, vdat, getattr(self, 'rootFolder', '') or _default_plugins_root(),
                               name="T21 0x%08X" % tile_id, src_path="", gid=T21_GROUP_ID, modes=(COPY_NEW,),
                               scan_jobs=getattr(self, 'scanJobs', ()))
        if choice is None:
            return None
        _mode, path, iid, name, _wins = choice
        try:
            entry, _exemplar = build_new_t21([tile_id], vdat, path, name=name, new_iid=iid,
                                             append_existing=os.path.exists(path), maxis_folder=vdat.maxis_folder)
        except Exception as exc:
            logger.exception('Writing a new T21 to %s failed', path)
            wx.MessageBox(str(exc), LEXT21NewTitle, wx.OK | wx.ICON_ERROR, self)
            return None
        desc = publish_new_t21_entry(self.nb, vdat, entry, open_tab=open_tab)
        return self.nb.open_t21_editor(desc, vdat) if open_tab else desc

    def OnOpenT21ConflictInspector(self, _event):
        from .T21ManagerDlg import ConflictInspectorDlg

        dlg = ConflictInspectorDlg(
            self, self.virtualDAT, on_open_t21=lambda desc: self.nb.open_t21_editor(desc, self.virtualDAT),
            on_copy=lambda desc: self.nb.AddNewDesc(desc, self.virtualDAT, False).copy_t21(desc))
        try:
            dlg.ShowModal()
        finally:
            dlg.Destroy()

    def OnShowSubmenuTree(self, _event):
        open_submenu_tree_view(self, self.virtualDAT)

    def OnNewSubmenu(self, _event):
        create_submenu_flow(self, self, self.virtualDAT)

    def OnBatchEditSubmenuExemplars(self, _event):
        exemplar_into_submenu_flow(self, self.virtualDAT)

    def OnPatchIntoSubmenu(self, _event):
        patch_into_submenu_flow(self, self, self.virtualDAT)

    # -- new exemplars and drag and drop

    def OnDrop(self, data, item):
        if data < 0 or data >= len(self.listItems.list_datas):
            return
        what = self.listItems.list_datas[data]
        category = self.tree.GetItemData(item)
        box = (8, 1, 8)
        try:
            box = model_occupant_bbox(what.sc4Model) or box
        except Exception:
            logger.exception('Failed to read dropped model bounds for %s', getattr(what, 'name', what))
        self.CreateAnExamplar(what.name, (1523640343, what.sc4Model.GID, what.sc4Model.IID), box, category)

    def CreateAnExamplar(self, whatName, whatRTK, bbox, category, fd=None):
        """Ask for a name, then write and categorise a description of the model *whatRTK*."""
        name = _modal(wx.TextEntryDialog(self, descCreationDialogMsg, descCreationDialogTitle, whatName), 'GetValue')
        if name is None:
            return None
        vdat = self.virtualDAT
        entry = description_exemplar(vdat, name, whatRTK, bbox, category, self.GID, self.rootFolder, fd)
        descriptor = BuildingDesc(entry)
        self.FillPropList(descriptor, False)
        entries = [entry] + description_texts(entry, name)
        entry.exemplar.Maj()
        WriteADat(entry.fileName, entries, None, True)
        vdat.addEntries(entries, None, False, False)
        Categorize(vdat.rootCategory, descriptor)
        return descriptor

    def OnDropFile(self, filenames, item):
        return None

    def OnBeginDrag(self, event):
        index = event.GetIndex()
        rows = self.listItems.list_datas
        if not isinstance(self.listItemsCat, list) or not 0 <= index < len(rows):
            return
        if rows[index].__class__ == StandardModel:
            # Must run inside this mouse event: wxOSX starts the drag from the current NSEvent.
            dragged = treeDnD.DropData()
            dragged.setObject(index)
            composite = wx.DataObjectComposite()
            composite.Add(dragged)
            source = wx.DropSource(self)
            source.SetData(composite)
            source.DoDragDrop(wx.Drag_AllowMove)

    # -- startup

    def StartStartup(self):
        if self._startup_started:
            return
        self._startup_started = True
        self.startupPanel.StartPulse()
        self.startupPanel.SetStatus(startupPreparingWorkspace, '')
        if not self.PreLoadDatas():
            self._startup_waiting_for_configuration = True
            self.startupPanel.StopPulse()
            self.startupPanel.SetStatus(startupPaused, startupOpenConfiguration)
            return
        if _env_true('SC4PIM_SKIP_LOAD'):
            self._set_core_ready()
            self._finish_startup()
            return
        self.LoadDatas()

    def PreLoadDatas(self):
        """Find the folders, asking with the configuration dialog when needed. False: cancelled."""
        global _preload_config_result
        if _preload_config_result is not None:
            return _preload_config_result
        logger.debug('Preloading startup configuration')
        self.pathToScan = []
        self.gameFolders = existing_unique_paths([sc4_install_folder_from_registry()] + common_sc4_install_folders())
        self.maxisFolder = self.gameFolders[0] if self.gameFolders else ''
        self.maxisPluginsFolder = os.path.join(self.maxisFolder, 'Plugins') if self.maxisFolder else ''
        self.mydocs = wx.StandardPaths.Get().GetDocumentsDir()
        default_root = _default_plugins_root()
        try:
            self.rootFolder = os.path.normpath(config.load_user_plugins_root(default_root))
        except Exception:
            logger.exception('Could not read local configuration')
            self.rootFolder = os.path.normpath(default_root)
        try:
            folders = config.load_folders()
        except Exception:
            logger.exception('Could not read startup configuration')
            folders = []
        show_dialog = config.should_show_file_configuration()
        if folders and self.rootFolder and not show_dialog:
            self.pathToScan = folders
            _preload_config_result = True
            logger.debug('Using saved startup configuration')
        else:
            logger.debug('Showing configuration dialog')
            dlg = ConfigureDialog(parent=self)
            _preload_config_result = dlg.ShowModal() == wx.ID_OK
            if _preload_config_result:
                dlg.OnSave(self)
            dlg.Destroy()
            logger.debug('Startup configuration %s', 'accepted' if _preload_config_result else 'cancelled')
        _exit_after('preload:ok' if _preload_config_result else 'preload:cancel')
        return _preload_config_result

    def LoadDatas(self):
        """Start loading on a background thread."""
        logger.debug('Loading application data')
        self.configureMenuItem.Enable(False)
        safe_mode = _env_true('SC4PIM_SAFE_MODE')
        if safe_mode:
            logger.debug('Safe mode enabled')
        self.virtualDAT.maxis_folder = self.maxisFolder or None
        try:
            self.pathToScan = config.load_folders()
        except Exception:
            logger.exception('Could not load plugin scan folders from config.toml')
            self.pathToScan = []
        logger.debug('Configured plugin scan folders: %d', len(self.pathToScan))
        # ('file', name, is_standard) or ('folder', name, recurse), in load order
        jobs = [('file', str(asset_path('dbpf', 'cohorts.dat')), True)]
        for path, recurse in self.pathToScan:
            if path == self.maxisFolder:
                logger.debug('Queuing Maxis install data from %s', self.maxisFolder)
                jobs += [('file', os.path.join(self.maxisFolder, name), False)
                         for name in (*MAXIS_LOAD_ARCHIVES, maxis_locale_file())]
            else:
                if os.path.normcase(os.path.normpath(path)) == os.path.normcase(os.path.normpath(self.rootFolder)):
                    recurse = False
                jobs.append(('folder', path, recurse))
        self.scanJobs = jobs  # Copy T21 reads the load order from it
        logger.debug('Starting data load in main window')
        panel = self.startupPanel
        panel.SetStatus(loadingDialogMsg, '')
        start = time.time()
        logger.debug('Starting background loader thread')
        threading.Thread(target=self._load_worker, args=(panel, jobs, start, safe_mode), name='sc4-loader-main',
                         daemon=True).start()

    def _load_worker(self, dlg, jobs, start, safe_mode):
        try:
            files = []  # (file name, is standard)
            for kind, name, option in jobs:
                if kind == 'file':
                    if os.path.exists(name):
                        files.append((name, option))
                    else:
                        logger.debug('Skipping missing file %s', name)
                    continue
                dlg.SetStatus(startupScanningFolder % name, startupBuildingFileList)
                try:
                    files.extend((f, False) for f in self.virtualDAT.gather_container_files(name, option))
                except Exception:
                    logger.warning('Could not scan folder %s', name, exc_info=True)

            def progress(done, total, file_name):
                if done % 15 == 0 or done == total:
                    dlg.SetStatus(startupLoadingPlugins % (done, total), os.path.basename(file_name),
                                  progress=(done, total))

            self.virtualDAT.load_files_parallel(files, progress_cb=progress)
        except Exception:
            logger.exception('Background loader thread failed')
        finally:
            wx.CallAfter(self._load_finalize, dlg, start, safe_mode)

    def _load_finalize(self, dlg, start, safe_mode):
        self._startup_steps = self._load_finalize_steps(dlg, start, safe_mode)
        self._advance_startup()

    def _advance_startup(self):
        """Run startup batches for one time slice, then yield back to wx."""
        if not self:
            return
        deadline = time.perf_counter() + _STARTUP_TIMESLICE_SECONDS
        while True:
            try:
                next(self._startup_steps)
            except StopIteration:
                self._startup_steps = self._startup_timer = None
                if not getattr(self, '_background_preview_active', False):
                    self._finish_startup()
                return
            except Exception:
                logger.exception('Data finalization failed')
                self._startup_steps = self._startup_timer = None
                self.startupPanel.StopPulse()
                self.startupPanel.SetStatus(startupFailed, startupLogDetails)
                self.configureMenuItem.Enable(True)
                return
            if time.perf_counter() >= deadline:
                break
        # Windows starves paint and timer events behind CallAfter; a Yield on each slice would be too costly.
        app = wx.GetApp()
        if app is not None:
            now = time.perf_counter()
            if now - getattr(self, '_last_ui_yield', 0.0) >= 0.08:
                self._last_ui_yield = now
                app.Yield(True)
        if not self:
            return
        self._startup_timer = None
        wx.CallAfter(self._advance_startup)

    def _load_finalize_steps(self, dlg, start, safe_mode):
        def enabled(name):
            return not safe_mode and not _env_true(name)

        vdat = self.virtualDAT
        dlg.SetStatus(startupFinalizing, '')
        logger.debug('Finalizing loaded data')
        if not _env_true('SC4PIM_SKIP_FINALIZE'):
            yield from vdat.FinalizeIncremental(dlg)
        else:
            logger.debug('Skipping data finalization')
        logger.debug('Loading texture image lists')
        if enabled('SC4PIM_SKIP_TEXTURE_IMAGES'):
            self.texLoader = ImageListLoaderTexture(vdat)
            self.texLoader.Start()
        else:
            logger.debug('Skipping texture image loading')
        path_entries = getattr(vdat, 'sc4path_entries', None) or []
        missing_paths = getattr(vdat, 'missing_sc4path_pictures', None) or []
        if path_entries:
            vdat.sc4path_metadata = {}  # parsed on demand: thousands of entries are slow
            logger.debug('Deferred SC4Path metadata for %d entries (%d need thumbs)',
                         len(path_entries), len(missing_paths))
        logger.debug('Loading prop image list')
        if enabled('SC4PIM_SKIP_PROP_IMAGES'):
            self.propLoader = ImageListLoaderProps(vdat)
            self.propLoader.Start()
        else:
            logger.debug('Skipping prop image loading')
        tree = self.tree
        tree.RefreshCounts()
        tree.ApplyExpandedKeys(self._saved_tree_expanded)
        tree.EnsureVisible(tree.standard_models_item)
        if not _env_true('SC4PIM_SKIP_TREE_SELECT'):
            tree.SelectItem(tree.standard_models_item)
        else:
            logger.debug('Skipping initial tree selection')
        tree.EnsureVisible(tree.root)
        if enabled('SC4PIM_SKIP_REFRESH_TIMER'):
            self.t2 = wx.CallLater(500, self.RefreshEvent)
        skip_previews = safe_mode or _env_true('SC4PIM_SKIP_MISSING_PICS')
        missing_models = vdat.missing_pictures or []
        missing_atcs = getattr(vdat, 'missing_atc_pictures', None) or []
        background = bool(not skip_previews and (missing_models or missing_atcs or missing_paths))
        logger.debug('Core workspace ready in %.3fs', time.time() - start)
        self._set_core_ready(background_work=background)
        yield
        if background and missing_models:
            yield from self._render_model_previews(dlg, missing_models)
        if background and (missing_atcs or missing_paths):
            self._background_preview_active = True
            threading.Thread(target=self._run_background_preview_caches,
                             args=(dlg, start, missing_atcs, missing_paths), name='sc4-preview-cache',
                             daemon=True).start()
            return
        self._log_load_complete(start)

    def _render_model_previews(self, dlg, models):
        """Model thumbnails need GL, so they are drawn on the GUI thread in slices."""
        logger.debug('Generating %d missing model pictures', len(models))
        builder = ImageDBBuilder(self.startupPreview)
        self.startupPreview.AttachPreview(builder, startupModelThumbnails)
        try:
            total = len(models)
            dlg.SetStatus(startupGeneratingModelPreviews, startupModelProgress % (0, total))
            dlg.SetProgress(0, total)
            last_update = 0.0
            slice_start = time.perf_counter()
            ahead = 4
            for model in models[:ahead]:
                builder.Prefetch(model)
            for index, model in enumerate(models, 1):
                if index - 1 + ahead < total:
                    builder.Prefetch(models[index - 1 + ahead])
                now = time.perf_counter()
                present = now - last_update >= 0.08 or index == total
                if present:
                    last_update = now
                    dlg.SetStatus(startupGeneratingModelPreviews, startupModelProgress % (index, total),
                                  progress=(index, total))
                try:
                    builder.Draw(model, present=present, async_save=True)
                except Exception:
                    logger.exception('Could not generate thumbnail for model %s', model[0])
                dlg.Increment()
                if time.perf_counter() - slice_start >= 0.05:
                    yield
                    slice_start = time.perf_counter()
        finally:
            builder.flush_saves()
            self.startupPreview.ClearPreview(destroy_embedded=True)

    def _log_load_complete(self, start):
        logger.debug('LoadDatas completed in %.3fs with %d entries, %d standard models, %d textures',
                     time.time() - start, len(self.virtualDAT.allEntries), len(self.virtualDAT.standardModels),
                     len(self.virtualDAT.allTextures))

    def _show_atc_preview(self, file_path, iid):
        if not self or not os.path.exists(file_path):
            return
        bitmap = wx.Bitmap(file_path, wx.BITMAP_TYPE_JPEG)
        if bitmap.IsOk():
            self.startupPreview.ShowBitmapPreview('0x%08X' % iid, bitmap)

    def _show_path_preview(self, preview, item, width, height, rgb_bytes):
        if not self:
            return
        bitmap = wx.Bitmap.FromBuffer(width, height, rgb_bytes)
        if bitmap.IsOk():
            preview.Show(item, bitmap)

    def _update_sc4path_metadata(self, batch):
        if self:
            self.virtualDAT.sc4path_metadata.update(batch)

    def _cleanup_path_preview(self, preview):
        if self:
            preview.Destroy()
            self.startupPreview.ClearPreview()

    def _finish_background_previews(self, start):
        self._background_preview_active = False
        if self:
            self._log_load_complete(start)
            self._finish_startup()

    def _render_in_pool(self, dlg, jobs, texts, prefix, submit, finished, present):
        """Run submit(job) = (function, *args) on a thread pool with a bounded queue, reporting progress.
        *finished* gets each (job, future); *present* runs at most every 80 ms."""
        status, detail = texts
        total = len(jobs)
        dlg.SetStatus(status, detail % (0, total))
        dlg.SetProgress(0, total)
        workers = min(8, os.cpu_count() or 4)
        completed, last_update = 0, 0.0
        with ThreadPoolExecutor(max_workers=workers, thread_name_prefix=prefix) as pool:
            queue = iter(jobs)
            pending = {pool.submit(*submit(job)): job for job in itertools.islice(queue, workers * 4)}
            while pending and self:
                done, _ = wait(pending, timeout=0.05, return_when=FIRST_COMPLETED)
                for future in done:
                    job = pending.pop(future)
                    completed += 1
                    finished(job, future)
                    dlg.Increment()
                    for following in itertools.islice(queue, 1):
                        pending[pool.submit(*submit(following))] = following
                now = time.perf_counter()
                if done and (now - last_update >= 0.08 or completed == total):
                    last_update = now
                    present()
                    dlg.SetStatus(status, detail % (completed, total))
                    dlg.SetProgress(completed, total)

    def _run_background_preview_caches(self, dlg, start, missing_atcs, missing_path_items):
        """ATC and SC4Path thumbnails, off the GUI thread."""
        try:
            if missing_atcs and self:
                self._render_atc_previews(dlg, missing_atcs)
            if missing_path_items and self:
                self._render_path_previews(dlg, missing_path_items)
        except Exception:
            logger.exception('Background preview cache generation failed')
        finally:
            wx.CallAfter(self._finish_background_previews, start)

    def _render_atc_previews(self, dlg, missing):
        logger.debug('Generating %d missing ATC thumbnails', len(missing))
        latest = []

        def finished(job, future):
            try:
                future.result()
                latest[:] = [job]
            except Exception:
                logger.exception("Could not generate ATC thumbnail for 0x%08X-0x%08X", job[1].tgi[1], job[1].tgi[2])

        def present():
            if latest:
                file_name, atc = latest.pop()
                wx.CallAfter(self._show_atc_preview, file_name, atc.tgi[2])

        self._render_in_pool(dlg, missing, (startupGeneratingAnimatedPropPreviews, startupPropProgress),
                             'sc4-atc-thumb',
                             lambda job: (generate_atc_thumbnail, self.virtualDAT, job[1], job[0]), finished, present)

    def _render_path_previews(self, dlg, missing):
        from .paths import sc4path_thumb_dir
        from .SC4PathPicker import SC4PathImageBuilder
        from .SC4PathThumbs import populate_sc4path_cache_worker

        sc4path_thumb_dir().mkdir(parents=True, exist_ok=True)
        holder, ready = [], threading.Event()

        def create_preview():
            if self:
                holder.append(SC4PathImageBuilder(self.startupPreview))
            ready.set()

        wx.CallAfter(create_preview)
        ready.wait(timeout=5.0)
        preview = holder[0] if holder else None
        metadata, latest = {}, []

        def finished(job, future):
            item = job[1]
            try:
                metadata[item.iid], image = future.result()
                if image is not None:
                    latest[:] = [(item, image)]
            except Exception:
                logger.exception("Could not render SC4Path 0x%08X", item.iid)

        def flush():
            if metadata:
                wx.CallAfter(self._update_sc4path_metadata, dict(metadata))
                metadata.clear()

        def present():
            flush()
            if latest and preview is not None:
                item, image = latest.pop()
                wx.CallAfter(self._show_path_preview, preview, item, image.width, image.height, image.tobytes())

        try:
            self._render_in_pool(dlg, missing, (startupGeneratingPathPreviews, startupPathProgress),
                                 'sc4-path-thumb', lambda job: (populate_sc4path_cache_worker, job[1], job[0]),
                                 finished, present)
            flush()
        finally:
            if preview is not None:
                wx.CallAfter(self._cleanup_path_preview, preview)

    def _set_submenu_tools_enabled(self, enabled):
        for item in (self.submenuTreeMenuItem, self.newSubmenuMenuItem, self.exemplarBatchMenuItem,
                     self.patchSubmenuMenuItem, self.t21ConflictInspectorMenuItem, self.t21NewMenuItem):
            item.Enable(enabled)

    def _set_core_ready(self, background_work=False):
        self.splitter.Enable(True)
        self.configureMenuItem.Enable(True)
        self._set_submenu_tools_enabled(True)
        self.startupPanel.SetReady(background_work=background_work)
        if not background_work:
            self._show_main_viewer()

    def _finish_startup(self):
        self.startupPanel.StopPulse()
        self.startupPreview.ClearPreview(destroy_embedded=True)
        self._show_main_viewer()
        self.splitter.Enable(True)
        loader = getattr(self, 'texLoader', None)
        if loader is not None and not loader.done:
            # Keep the bar while the Lot Editor texture lists still load.
            loader.on_progress = self._show_texture_progress
            loader.on_done = self._hide_startup_panel
            self._show_texture_progress(loader.added, loader.total)
        else:
            self._hide_startup_panel()
        _exit_after('loaddatas:done')

    def _show_texture_progress(self, added, total):
        if self:
            self.startupPanel.SetStatus(startupLoadingTextures, startupTextureProgress % (added, total),
                                        progress=(added, total))

    def _hide_startup_panel(self):
        if self:
            self.startupPanel.Hide()
            self.Layout()

    def _show_main_viewer(self):
        if self.startupPreview.IsShown():
            self.startupPreview.Hide()
            self.glCanvas.Show()
            self.leftPanel.Layout()

    # -- model preview

    def RefreshEvent(self):
        if not hasattr(self, 'viewer') or not hasattr(self.viewer, 's3d_mesh'):
            return
        if self.currentModel is None:
            self.t2.Restart(500)
            return
        if self.currentModel.__class__ == ATC:
            self.currentModel.draw(self.viewer, self.staticFileName,
                                   self.cbZoom.GetClientData(self.cbZoom.GetSelection()),
                                   self.cbRotation.GetClientData(self.cbRotation.GetSelection()))
        else:
            _draw_model(self, self.currentModel)
        self.t2.Restart(100)

    def EvtComboBoxState(self, evt):
        model = self.currentModel
        if model:
            # Another state can have fewer frames.
            for attr, value in (('currentFrame', 0), ('_lastFrameTime', None)):
                if hasattr(model, attr):
                    setattr(model, attr, value)
        self.EvtComboBoxZoom(evt)

    def EvtComboBoxRotation(self, evt):
        self.EvtComboBoxZoom(evt)

    def EvtComboBoxZoom(self, evt):
        if self.currentModel:
            _draw_model(self, self.currentModel)
        else:
            self._apply_night_mode(self._resolve_state()[1])

    def SetModelStateChoices(self, choices, exemplar=None):
        self.cbStateChoice.Clear()
        self._currentPreviewExemplar = exemplar
        for label, value in choices or [(viewerModel, 0)]:
            self.cbStateChoice.Append(label, value)
        self._currentNightState = night_state_for(exemplar)  # the state shown under night lighting
        self.cbStateChoice.Append(viewerNight, 'night')
        self.cbStateChoice.SetSelection(0)

    def _resolve_state(self):
        """(state index, night mode) of the state choice."""
        selection = self.cbStateChoice.GetSelection()
        if selection < 0:
            return 0, False
        try:
            raw = self.cbStateChoice.GetClientData(selection)
        except Exception:
            return 0, False
        if raw == 'night':
            return int(getattr(self, '_currentNightState', 0) or 0), True
        try:
            return int(raw), False
        except (TypeError, ValueError):
            return 0, False

    def _apply_night_mode(self, night):
        viewer = getattr(self, 'viewer', None)
        holder = getattr(viewer, 's3d_textures_holder', None)
        if holder is None:
            return
        try:
            changed = bool(holder.SetNightMode(night))
            set_night_mode = getattr(viewer, 'set_night_mode', None)
            if callable(set_night_mode):
                changed = bool(set_night_mode(night)) or changed
            set_prelit = getattr(viewer, 'set_prelit', None)
            if callable(set_prelit):
                prelit = model_is_prelit(getattr(self, '_currentPreviewExemplar', None))
                changed = bool(set_prelit(prelit)) or changed
        except Exception:
            logger.exception('Failed to set night-light mode on model viewer')
            return
        if changed:  # drawing an unchanged mesh would not repaint
            try:
                viewer.refresh(False)
            except Exception:
                pass

    # -- tree and item list

    def RefreshItemsList(self):
        if self.backupCat is not None:
            self.FillItemsList(self.tree.virtual_dat.categories[self.backupCat])

    def _resource_name_col_width(self):
        return max(int(self._mw_settings.get('ColName', 240)), 240)

    def _show_list_rows(self, datas, same_list):
        """The scroll position stays when the list shows the same category again."""
        top = self.listItems.GetTopItem() if same_list else 0
        self.listItems.SetData(datas)
        if 0 < top < self.listItems.GetItemCount():
            self.listItems.ScrollList(0, top * self.listItems.GetItemRect(0).height)

    def _set_list_columns(self, columns, rebuild):
        """*columns*: (label, width or None) each."""
        if not rebuild:
            return
        self.listItems.ClearAll()
        for col, (label, width) in enumerate(columns):
            self.listItems.InsertColumn(col, label)
            if width is not None:
                self.listItems.SetColumnWidth(col, width)

    def FillItemsList(self, cat):
        items = self.listItems
        same_list = cat is self.listItemsCat
        self.backupCat = cat.ID
        self.listItemsCat = cat
        t21 = cat.ID == T21_CATEGORY_ID
        if t21:
            if not self.t21ScopeChoice.IsShown():
                self.t21ScopeChoice.Show()
                self.t21ScopeChoice.GetParent().Layout()
            # Few columns: Windows draws every visible cell on each scroll step of about 15,000 rows.
            layout = (('name', itemColumName, self._resource_name_col_width()), ('tile_id', LEXT21ColTileId, 110),
                      ('zones', LEXT21ColZones, 160), ('wealth', LEXT21ColWealth, 95),
                      ('status', LEXT21ColStatus, 125), ('file', itemColumFilename, int(self._mw_settings['ColFile'])))
        else:
            self._hide_t21_scope()
            layout = (('name', itemColumName, self._resource_name_col_width()),
                      ('tgi', itemColumTGI, int(self._mw_settings['ColTGI'])),
                      ('file', itemColumFilename, int(self._mw_settings['ColFile'])),
                      ('date', itemColumDate, None))
        keys = [key for key, _label, _width in layout]
        labels = [label for _key, label, _width in layout]
        items.fill_last_column = not t21
        # The same columns keep the widths that the user set.
        rebuild = items.columns != keys or items.GetColumnCount() != len(keys)
        if not rebuild and not t21:
            items.DeleteAllItems()
        self._set_list_columns([(label, width) for _key, label, width in layout], rebuild)
        items.columns = keys
        items.SetColumnLabels(labels, keep_filters=same_list)
        items.SetThumbnailProvider(None)
        if t21:
            self.OnT21ScopeChange(None)
        else:
            cat.descriptors.sort(key=lambda d: d.entry.dateUpdated, reverse=True)
        self._show_list_rows(cat.descriptors, same_list)

    def OnT21ScopeChange(self, _event):
        self.listItems.scope_filter = T21_SCOPES[max(self.t21ScopeChoice.GetSelection(), 0)][1]
        if _event is not None:
            self.listItems._refilter()

    def _hide_t21_scope(self):
        if self.t21ScopeChoice.IsShown():
            self.t21ScopeChoice.Hide()
            self.t21ScopeChoice.GetParent().Layout()
        self.listItems.scope_filter = None

    def FillItemsListModel(self, what):
        items = self.listItems
        same_list = what is self.listItemsCat
        self.backupCat = None
        self._hide_t21_scope()
        items.fill_last_column = True
        self.listItemsCat = what
        rebuild = items.GetColumnCount() != 2
        if not rebuild:
            items.DeleteAllItems()
        self._set_list_columns(((itemColumName, None), (itemColumFilename, None)), rebuild)
        items.SetColumnWidth(0, self._resource_name_col_width())
        items.columns = ['name', 'file']
        items.SetColumnLabels([itemColumName, itemColumFilename], keep_filters=same_list)
        # Only BAT models have thumbnails in the image DB.
        items.SetThumbnailProvider(self._model_thumb_path if what is self.virtualDAT.standardModels else None)
        self._show_list_rows(what, same_list)

    def _update_list_count(self):
        shown, total = len(self.listItems.list_datas), len(self.listItems.all_datas)
        self.listCount.SetLabel(listCountAll % total if shown == total else listFilterCount % (shown, total))
        sizer = self.listCount.GetContainingSizer()
        if sizer is not None:
            sizer.Layout()

    def OnListColResize(self, event):
        event.Skip()
        wx.CallAfter(self._capture_list_col_widths)

    def _capture_list_col_widths(self):
        self._mw_settings.update(list_width_settings(self.listItems))

    def OnListSearch(self, event):
        self.listItems.SetFilter(self.listSearch.GetValue())

    def OnListSearchCancel(self, event):
        self.listSearch.SetValue('')
        self.listItems.SetFocus()

    @staticmethod
    def _model_thumb_path(data):
        model = getattr(data, 'sc4Model', None)
        if model is None:
            return None
        try:
            return image_db_path('%s-%s.jpg' % (hex2str(model.GID), hex2str(model.IID)))
        except Exception:
            return None

    def FillPropList(self, descriptor, bAdd):
        exemplar = descriptor.exemplar
        self.SetModelStateChoices(model_state_choices(exemplar.GetProp(RKT4)), exemplar=exemplar)
        self.nb.AddNewDesc(descriptor, self.virtualDAT, bAdd)

    def OnItemListSelected(self, event):
        if self.splitter.IsEnabled():
            self._show_main_viewer()  # the user comes before the startup preview
        index = event.GetIndex()
        _free_preview_mesh(self)
        rows = self.listItems.list_datas  # the list may be filtered
        if not 0 <= index < len(rows) or self.listItemsCat is None:
            return
        row = rows[index]
        kind = self.listItemsCat.__class__.__name__
        if kind == 'list':
            self.SetModelStateChoices([])
            model = row.sc4Model
            zoom = self.cbZoom.GetClientData(self.cbZoom.GetSelection())
            rot = self.cbRotation.GetClientData(self.cbRotation.GetSelection())
            self.viewer = model.__class__.viewer
            self.viewer.init_gl()
            self.viewer.s3d_mesh = None
            self.viewer.refresh(False)
            self.staticFileName.SetLabel(row.fileName)
            model.draw(self.viewer, self.staticFileName, zoom, rot)
            self.currentModel = model
        elif kind == 'DictWrapper':
            self.FillPropList(row, not wx.GetKeyState(wx.WXK_CONTROL))

    def OnItemListActivated(self, event):
        self.OnItemListSelected(event)
        index = event.GetIndex()
        if 0 <= index < len(self.listItems.list_datas):
            row = self.listItems.list_datas[index]
            if isinstance(row, T21Desc):
                self.nb.open_t21_editor(row, self.virtualDAT)

    def OnTreeSearch(self, event):
        self.tree.FindCategory(self.treeSearch.GetValue(), after_selection=False)

    def OnTreeSearchNext(self, event):
        self.tree.FindCategory(self.treeSearch.GetValue(), after_selection=True)

    def OnTreeSearchCancel(self, event):
        self.treeSearch.SetValue('')
        self.tree.SetFocus()

    def OnTreeCollapseAll(self, event):
        self.tree.CollapseAll()
        self.tree.Expand(self.tree.root)

    def OnSelChanged(self, event):
        logger.debug('Tree selection changed: %s', event)
        try:
            data = event.GetEventObject().GetItemData(event.GetItem())
        except Exception:
            data = None
        if data is not None:
            if data is not self._current_list_node:
                self.listSearch.ChangeValue('')
                self.listItems.filter_text = ''
            self._current_list_node = data
        if data:
            kind = data.__class__.__name__
            if kind == 'list':
                self.FillItemsListModel(data)
            elif kind == 'DictWrapper':
                self.FillItemsList(data)
            else:
                return
            _free_preview_mesh(self)
        else:
            self.listItemsCat = None
            self.listItems.SetData([])
            _free_preview_mesh(self)
            self.currentModel = None


class App(wx.App):

    def OnInit(self):
        appearance = {'light': wx.App.Appearance.Light, 'dark': wx.App.Appearance.Dark}.get(
            UITheme.appearance_mode(), wx.App.Appearance.System)
        result = self.SetAppearance(appearance)
        if result != wx.App.AppearanceResult.Ok:
            logger.warning("Unable to enable the system application appearance: %s", result)
        frame = MainFrame()
        self.SetTopWindow(frame)
        frame.Show()
        wx.CallAfter(frame.StartStartup)
        return True

    def OnExceptionInMainLoop(self):
        logger.exception('Unhandled exception in wx main loop')
        return True


def _enable_faulthandler():
    global _faulthandler_file
    if not _env_true('SC4PIM_FAULTHANDLER'):
        return
    try:
        _faulthandler_file = open(ensure_user_data_dir() / 'faulthandler.log', 'w')
    except OSError:
        _faulthandler_file = None
    target = {} if _faulthandler_file is None else {'file': _faulthandler_file}
    faulthandler.enable(all_threads=True, **target)
    faulthandler.dump_traceback_later(60, repeat=True, **target)


def _enable_high_dpi():
    """Windows otherwise bitmap-stretches the window on high-DPI screens. Call before any window exists."""
    if not sys.platform.startswith('win'):
        return
    import ctypes

    # Per-Monitor v2 (Windows 10 1703+).
    try:
        if ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4)):
            return
    except (AttributeError, OSError):
        pass
    # Per-Monitor (Windows 8.1+).
    try:
        if ctypes.windll.shcore.SetProcessDpiAwareness(2) == 0:
            return
    except (AttributeError, OSError):
        pass
    # System DPI (Vista+).
    try:
        ctypes.windll.user32.SetProcessDPIAware()
    except (AttributeError, OSError):
        pass


def main() -> None:
    configure_logging()
    logger.info('SC4PIM-X %s starting', get_version())
    if is_user_override('new_properties.xml'):
        logger.info('new_properties.xml: custom override loaded from %s (DisplayName: %s)',
                    user_data_path('new_properties.xml'), override_label('new_properties.xml') or '<not set>')
    else:
        logger.info('new_properties.xml: bundled default')
    _enable_high_dpi()
    _enable_faulthandler()
    for size, large in ((64, False), (128, True)):
        folder = image_db_dir(large=large)
        folder.mkdir(parents=True, exist_ok=True)
        blank = Image.new('RGB', (size, size), 8355711)
        for name in ('0xbadb57f1-0x00000000.jpg', '0x00000000-0x00000000.jpg'):
            blank.save(folder / name)
    App().MainLoop()


if __name__ == "__main__":
    main()
