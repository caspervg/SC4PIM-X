"""Dependencies dialog for SC4 building lots."""
from __future__ import annotations

import html
import threading
import webbrowser

import wx
import wx.html
import wx.lib.sized_controls as sc
from wx.lib.agw import ultimatelistctrl as ULC

from . import UITheme, catalog_db, config
from .DependencyCatalog import DependencyCatalogClient
from .DependencyRows import (
    DependencyCollector, DependencyRow, catalog_jobs, dependency_package_buckets, dependency_plain_text,
    download_catalog, filter_catalog_matches, found_catalog_status, identification_catalog_status,
    is_builtin_game_file, is_ignored_sound_iid, is_placeholder_ltext_key, is_tool_asset_file, lookup_catalog,
    match_search_values, minimize_catalog_packages, minimize_choices, minimize_override_sources,
    package_bucket_display_text, row_catalog_match_text, row_catalog_state_text, row_catalog_title,
    row_display_label, row_kind_text, run_catalog_lookups, sorted_buckets, sorted_rows)
from .TablerIcons import dialog_button_sizer, icon_bitmap, set_button_icon
from .translation import *

CATALOG_COL_WIDTH = 300

# (label, row predicate) in the order of the filter drop-down
_FILTERS = (
    (DepDlgFilterAll, lambda row: True),
    (DepDlgFilterMissing, lambda row: row.status == "missing"),
    (DepDlgFilterCatalog, lambda row: bool(row.catalog_matches)),
    (DepDlgFilterFound, lambda row: row.status == "found"),
    (DepDlgFilterOverridden, lambda row: len(row.candidates) > 1),
    (DepDlgFilterUnmatched, lambda row: row.catalog_status == "checked" and not row.catalog_matches
        and row.status != "ignored"),
    (DepDlgFilterIgnored, lambda row: row.status == "ignored"),
    (DepDlgFilterModels, lambda row: row.kind == "Model"),
    (DepDlgFilterTextures, lambda row: row.kind == "Texture"),
    (DepDlgFilterProps, lambda row: row.kind == "Prop"),
    (DepDlgFilterBuildings, lambda row: row.kind == "Building"),
)
# status: (icon, light colour, dark colour)
_STATUS_STYLE = {
    "found": ("circle-check", (0, 110, 0), (74, 222, 128)),
    "missing": ("alert-triangle", (170, 0, 0), (248, 113, 113)),
    "ignored": ("info-circle", (120, 120, 120), (160, 166, 174)),
}
_CATALOG_COLOURS = {
    "pending": ((80, 80, 160), (147, 165, 255)),
    "checked": ((110, 110, 110), (160, 166, 174)),
    "built_in": ((80, 120, 80), (134, 212, 152)),
    "unavailable": ((170, 0, 0), (248, 113, 113)),
    "disabled": ((170, 0, 0), (248, 113, 113)),
}


class DependencyResourcePanel(wx.html.HtmlWindow):
    """Source files and catalog package suggestions."""

    def __init__(self, parent):
        wx.html.HtmlWindow.__init__(self, parent, -1, style=wx.html.HW_SCROLLBAR_AUTO | wx.BORDER_THEME)
        self._files = []
        self._rows = []
        self._selected = None
        self._catalog_requested = False
        self.bMissing = False
        font = self.GetFont()
        try:
            self.SetStandardFonts(font.GetPointSize(), font.GetFaceName())
        except Exception:
            pass
        self.Render()

    def OnLinkClicked(self, link):
        href = link.GetHref()
        if href:
            webbrowser.open(href)

    def SetFiles(self, names):
        seen = {}
        for name in names:
            if name:
                seen.setdefault(name.lower(), name)
        self._files = list(seen.values())

    def Missing(self, _label):
        self.bMissing = True

    def SetSelected(self, row):
        if row is not self._selected:
            self._selected = row
            self.Render()

    def PlainText(self):
        return dependency_plain_text(self._files, self._rows, self._selected)

    def Render(self, rows=None, catalog_requested=None):
        if rows is not None:
            self._rows = rows
        if catalog_requested is not None:
            self._catalog_requested = catalog_requested
        esc = html.escape
        buckets = dependency_package_buckets(self._rows)
        out = []

        def paragraph(body):
            out.append('<p style="margin:0 0 4px 0">%s</p>' % body)

        def section(heading, items):
            paragraph("<b>%s</b>" % esc(heading))
            out.append('<ul style="margin:0 0 8px 18px">%s</ul>' % "".join("<li>%s</li>" % item for item in items))

        def package(bucket):
            name = bucket["package"] or bucket["title"]
            link = esc(name)
            if bucket["url"]:
                link = '<a href="%s">%s</a>' % (esc(bucket["url"], quote=True), link)
            return link + esc(package_bucket_display_text(bucket)[len(name):]).replace("\n", "<br>")

        row = self._selected
        if row is not None and len(row.candidates) > 1:
            section(DepDlgProvidersHeading % row_display_label(row),
                    ["<b>%s</b>" % esc(DepDlgProviderListed % name) if name == row.source else esc(name)
                     for name in row.candidates])
        if self._files:
            section(DepDlgFilesHeading, map(esc, sorted(self._files, key=str.lower)))
        if self.bMissing:
            colour = UITheme.as_html(UITheme.select((160, 0, 0), (248, 113, 113)))
            paragraph('<font color="%s">%s</font>' % (colour, esc(DepDlgSomeMissing)))
        if not self._catalog_requested:
            out.append("<p><i>%s</i></p>" % esc(DepDlgPackageLookupNotRun))
        if buckets:
            section(DepDlgPublishPackagesHeading, map(package, sorted_buckets(buckets)))
        elif self._catalog_requested and not self._files and not self.bMissing:
            out.append("<p><i>%s</i></p>" % esc(DepDlgNoReferencedFiles))
        background, text = (UITheme.as_html(wx.SystemSettings.GetColour(which))
                            for which in (wx.SYS_COLOUR_WINDOW, wx.SYS_COLOUR_WINDOWTEXT))
        link = UITheme.as_html(UITheme.select((0, 90, 180), (110, 175, 255)))
        self.SetPage('<html><body bgcolor="%s" text="%s" link="%s" style="margin:6px">%s</body></html>'
                     % (background, text, link, "".join(out)))


class DependenciesDlg(sc.SizedDialog, DependencyCollector):
    COL_STATUS, COL_NAME, COL_SOURCE, COL_PACKAGE = range(4)

    def __init__(self, parent, exemplar):
        sc.SizedDialog.__init__(self, parent, -1, title=DependenciesDlgTitleMsg,
                                style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER)
        UITheme.apply_app_icon(self)
        pane = self.GetContentsPane()
        pane.SetSizerType("vertical")
        self.exemplar = exemplar
        self.virtualDAT = getattr(parent, "virtual_dat", None) or getattr(parent, "virtualDAT")
        self.catalog_settings = config.load_dependency_catalog()
        self.catalog = DependencyCatalogClient(self.catalog_settings)
        self.rows = []
        self.rows_by_id = {}
        self._next_row_id = 1
        self._catalog_generation = 0
        self._alive = True
        self._render_scheduled = False
        self._catalog_requested = False
        self.selected_row_id = None
        self._visible_row_ids = []
        self._progress_dlg = None
        self._download_cancel = None
        self._download_blocking = False
        self._identify_after_download = True
        self.Bind(wx.EVT_WINDOW_DESTROY, self.OnDestroy)
        middle = wx.ALIGN_CENTER_VERTICAL

        filter_panel = wx.Panel(pane, -1)
        bar = wx.BoxSizer(wx.HORIZONTAL)
        bar.Add(wx.StaticText(filter_panel, -1, DepDlgShow), 0, middle | wx.RIGHT, 6)
        self.filterChoice = wx.Choice(filter_panel, -1, choices=[label for label, _ in _FILTERS])
        self.filterChoice.SetSelection(0)
        self.filterChoice.Bind(wx.EVT_CHOICE, self.OnFilterChanged)
        bar.Add(self.filterChoice, 0, middle | wx.RIGHT, 8)

        self.search = wx.SearchCtrl(filter_panel, -1, style=wx.TE_PROCESS_ENTER)
        self.search.SetDescriptiveText(DepDlgSearchHint)
        try:
            self.search.ShowCancelButton(True)
        except AttributeError:
            pass
        self.search.Bind(wx.EVT_TEXT, self.OnFilterChanged)
        try:
            self.search.Bind(wx.EVT_SEARCHCTRL_CANCEL_BTN, self.OnSearchCancel)
        except AttributeError:
            pass
        bar.Add(self.search, 1, middle | wx.RIGHT, 8)

        def button(label, icon, handler, border):
            control = wx.Button(filter_panel, -1, label)
            set_button_icon(control, icon)
            control.Bind(wx.EVT_BUTTON, handler)
            bar.Add(control, 0, middle | wx.RIGHT, border)
            return control

        self.identifyButton = button(DepDlgIdentifyPackages, "packages", self.OnIdentifyPackages, 6)
        self.updateCatalogButton = button(DepDlgUpdateCatalog, "rotate-clockwise-2", self.OnUpdateCatalog, 0)
        self.updateCatalogButton.Show(bool(self.catalog_settings.get("UseLocalDatabase", False)))
        filter_panel.SetSizer(bar)
        try:
            filter_panel.SetSizerProps(expand=True)
        except AttributeError:
            pass

        self.splitter = wx.SplitterWindow(pane, -1, style=wx.SP_LIVE_UPDATE | wx.SP_3DSASH)
        list_panel = wx.Panel(self.splitter, -1)
        self.list = ULC.UltimateListCtrl(
            list_panel, -1, size=(1080, 460),
            agwStyle=ULC.ULC_REPORT | ULC.ULC_HRULES | ULC.ULC_VRULES | ULC.ULC_SHOW_TOOLTIPS | ULC.ULC_SINGLE_SEL)
        # The package column stays collapsed until identification runs.
        for column, (label, width) in enumerate(((DepDlgColStatus, 90), (DepDlgColDependency, 360),
                                                 (DepDlgColLocalFile, 320), (DepDlgCatalogPackage, 0))):
            self.list.InsertColumn(column, label, width=width)
        self.list.SetMinSize((520, 320))
        self._status_images = wx.ImageList(16, 16, True)
        self._status_icon_indices = {
            status: self._status_images.Add(icon_bitmap(icon, 16, UITheme.as_html(UITheme.select(light, dark))))
            for status, (icon, light, dark) in _STATUS_STYLE.items()}
        self.list.SetImageList(self._status_images, wx.IMAGE_LIST_SMALL)
        self.list.Bind(wx.EVT_LIST_ITEM_SELECTED, self.OnRowSelected)
        sizer = wx.BoxSizer(wx.VERTICAL)
        sizer.Add(self.list, 1, wx.EXPAND)
        list_panel.SetSizer(sizer)

        details = wx.Panel(self.splitter, -1)
        sizer = wx.BoxSizer(wx.VERTICAL)
        self.lb = DependencyResourcePanel(details)
        sizer.Add(self.lb, 1, wx.EXPAND)
        self.copyButton = wx.Button(details, wx.ID_COPY, DepDlgCopyDetails)
        set_button_icon(self.copyButton, "copy")
        sizer.Add(self.copyButton, 0, wx.ALIGN_RIGHT | wx.TOP, 4)
        details.SetSizer(sizer)
        self.Bind(wx.EVT_BUTTON, self.OnCopyDetails, id=wx.ID_COPY)
        self.Bind(wx.EVT_MENU, self.OnCopyDetails, id=wx.ID_COPY)
        self.SetAcceleratorTable(wx.AcceleratorTable([(wx.ACCEL_CTRL, ord("C"), wx.ID_COPY)]))

        self.splitter.SplitVertically(list_panel, details, 1100)
        self.splitter.SetMinimumPaneSize(320)
        try:
            self.splitter.SetSashGravity(0.75)
        except AttributeError:
            pass
        self.splitter.SetMinSize((820, 400))
        try:
            self.splitter.SetSizerProps(expand=True, proportion=1)
        except AttributeError:
            pass

        self.BuildRows()
        self.RefreshSources()
        self.RenderRows()
        self.lb.SetSelected(self.rows_by_id.get(self.selected_row_id))
        self.lb.Render(self.rows, self._catalog_requested)

        self.SetButtonSizer(dialog_button_sizer(self))
        self.Fit()
        screen = wx.GetClientDisplayRect()
        self.SetMinSize((min(860, screen.width), min(520, screen.height)))
        self.SetSize((min(1440, screen.width - 40), min(740, screen.height - 40)))
        self.CentreOnParent()

    def RefreshSources(self):
        minimize_override_sources(self.rows)
        self.lb.SetFiles(row.source for row in self.rows if row.status == "found")

    def RowStatusText(self, row):
        return {"found": DepDlgLocalStateFound, "ignored": DepDlgLocalStateIgnored}.get(
            row.status, DepDlgLocalStateMissing)

    def RowSourceText(self, row):
        extra = len(row.candidates) - 1
        return DepDlgSourceAlternates % (row.source, extra) if extra > 0 else row.source

    def RowCatalogText(self, row):
        return row_catalog_title(row) or row_catalog_state_text(row)

    def RowLabel(self, row):
        return row_display_label(row)

    def RowMatchesFilter(self, row):
        selection = self.filterChoice.GetSelection()
        return _FILTERS[selection][1](row) if 0 <= selection < len(_FILTERS) else True

    def RowMatchesSearch(self, row):
        text = self.search.GetValue().strip().lower()
        if not text:
            return True
        values = [row_display_label(row), row_kind_text(row), row.key, row.source, row.referenced_by,
                  row_catalog_title(row), row_catalog_match_text(row), *row.candidates]
        for match in row.catalog_matches:
            values += match_search_values(match)
        return text in " ".join(filter(None, values)).lower()

    def RowStatusColour(self, row):
        return UITheme.select(*_STATUS_STYLE.get(row.status, _STATUS_STYLE["missing"])[1:])

    def RowCatalogColour(self, row):
        if row.catalog_matches:
            if row.status == "missing":
                return UITheme.select((160, 95, 0), (251, 191, 36))
            return UITheme.select((0, 100, 120), (56, 189, 248))
        return UITheme.select(*_CATALOG_COLOURS.get(row.catalog_status, ((90, 90, 90), (150, 156, 164))))

    def _SetCell(self, index, column, text, colour=None, image=None):
        info = ULC.UltimateListItem()
        info._itemId = index
        info._col = column
        info._mask = ULC.ULC_MASK_TEXT
        info._text = text or ""
        if colour is not None:
            info.SetTextColour(colour)
            info._mask |= ULC.ULC_MASK_FONTCOLOUR
        if image is not None:
            info.SetImage(image)
            info._mask |= ULC.ULC_MASK_IMAGE
        self.list.SetItem(info)

    def RenderRows(self):
        if not self._alive or not bool(self.list):
            return

        def shown(row):
            return self.RowMatchesFilter(row) and self.RowMatchesSearch(row)

        selected = None
        self.list.Freeze()
        try:
            self.list.DeleteAllItems()
            self._visible_row_ids = []
            pairs = sorted_rows(self.rows)
            # A parent stays listed while one of its children is.
            parents = {row.parent_id for row, is_child in pairs if is_child and shown(row)}
            for row, is_child in pairs:
                if not shown(row) and (is_child or row.id not in parents):
                    continue
                index = len(self._visible_row_ids)
                self.list.InsertStringItem(index, "")
                label = self.RowLabel(row)
                colour = self.RowStatusColour(row)
                self._SetCell(index, self.COL_STATUS, self.RowStatusText(row), colour,
                              self._status_icon_indices.get(row.status))
                self._SetCell(index, self.COL_NAME, "    " + label if is_child else label)
                self._SetCell(index, self.COL_SOURCE, self.RowSourceText(row),
                              colour if row.status != "found" else None)
                self._SetCell(index, self.COL_PACKAGE, self.RowCatalogText(row), self.RowCatalogColour(row))
                self._visible_row_ids.append(row.id)
                if row.id == self.selected_row_id:
                    selected = index
        finally:
            self.list.Thaw()
        if self.selected_row_id is None and self._visible_row_ids:
            self.selected_row_id = self._visible_row_ids[0]
            selected = 0
        if selected is not None:
            self.list.Select(selected)
        elif self.selected_row_id not in self._visible_row_ids:
            self.selected_row_id = None

    def OnFilterChanged(self, event):
        self.RenderRows()
        event.Skip()

    def OnSearchCancel(self, event):
        self.search.ChangeValue("")
        self.OnFilterChanged(event)

    def OnRowSelected(self, event):
        index = event.GetIndex()
        if 0 <= index < len(self._visible_row_ids):
            self.selected_row_id = self._visible_row_ids[index]
            self.lb.SetSelected(self.rows_by_id.get(self.selected_row_id))
        event.Skip()

    def OnCopyDetails(self, event):
        # Ctrl+C is dialog-wide, so hand it back to a focused text field.
        focus = self.FindFocus()
        if isinstance(focus, wx.TextCtrl) and focus.CanCopy():
            focus.Copy()
            return
        try:
            text = self.lb.SelectionToText().strip()
        except AttributeError:
            text = ""
        text = text or self.lb.PlainText()
        if not text or not wx.TheClipboard.Open():
            return
        try:
            wx.TheClipboard.SetData(wx.TextDataObject(text))
            wx.TheClipboard.Flush()
        finally:
            wx.TheClipboard.Close()

    def OnIdentifyPackages(self, event):
        catalog_db.promote_staged()
        reason = catalog_db.refresh_reason(self.catalog_settings)
        # A missing database is waited for; a stale one answers while the new one downloads.
        if reason != "missing" or not self.StartCatalogDownload(blocking=True):
            if reason == "stale":
                self.StartCatalogDownload(blocking=False)
            self.BeginIdentification()
        event.Skip()

    def OnUpdateCatalog(self, event):
        catalog_db.clear_download_failure()
        self.StartCatalogDownload(blocking=True, identify_after=False)
        event.Skip()

    def _set_identifying(self, running):
        self.identifyButton.SetLabel(DepDlgIdentifyPackagesRunning if running else DepDlgIdentifyPackages)
        set_button_icon(self.identifyButton, "loader-2" if running else "packages")
        self.identifyButton.Enable(not running)

    def BeginIdentification(self):
        self.list.SetColumnWidth(self.COL_PACKAGE, CATALOG_COL_WIDTH)
        self._catalog_requested = True
        self._catalog_generation += 1
        for row in self.rows:
            row.catalog_matches = []
            row.catalog_name = row.catalog_match_reason = ""
            row.catalog_status = identification_catalog_status(
                row, self.catalog.enabled, self.catalog.base_url, self.catalog.local_available)
        self._set_identifying(True)
        self.ScheduleRender()
        if not self.StartCatalogLookups():
            self._set_identifying(False)

    def StartCatalogDownload(self, blocking, identify_after=True):
        """False if a download already runs; a blocking one shows a cancellable progress dialog."""
        if self._download_cancel is not None:
            return False
        cancel = self._download_cancel = threading.Event()
        self._download_blocking = blocking
        self._identify_after_download = identify_after
        if blocking:
            self.updateCatalogButton.Enable(False)
            self.identifyButton.Enable(False)
            self._progress_dlg = wx.ProgressDialog(
                DepDlgCatalogDownloadTitle, DepDlgCatalogPreparing, maximum=100, parent=self,
                style=wx.PD_APP_MODAL | wx.PD_CAN_ABORT | wx.PD_AUTO_HIDE | wx.PD_ELAPSED_TIME
                | wx.PD_REMAINING_TIME)
        settings = dict(self.catalog_settings)

        def download():
            status = download_catalog(settings, cancel, lambda *progress: wx.CallAfter(
                self.OnCatalogDownloadProgress, *progress))
            wx.CallAfter(self.OnCatalogDownloadFinished, status)

        threading.Thread(target=download, name="catalog-db-download", daemon=True).start()
        return True

    def OnCatalogDownloadProgress(self, phase, done, total):
        if not self._alive or self._progress_dlg is None:
            return
        if phase == "download" and total:
            keep_going, _ = self._progress_dlg.Update(
                min(100, int(done * 100 / total)),
                DepDlgCatalogDownloading % (done / 1048576.0, total / 1048576.0))
        else:
            keep_going, _ = self._progress_dlg.Pulse(DepDlgCatalogPreparing)
        if not keep_going and self._download_cancel is not None:
            self._download_cancel.set()

    def OnCatalogDownloadFinished(self, status):
        blocking = self._download_blocking
        identify_after = self._identify_after_download
        self._download_cancel = None
        self._download_blocking = False
        if self._progress_dlg is not None:
            self._progress_dlg.Destroy()
            self._progress_dlg = None
        if not self._alive:
            return
        self.updateCatalogButton.Enable(True)
        self.identifyButton.Enable(True)
        if status in ("ok", "unchanged"):
            self.catalog.close()  # reopen on the new database
            self.catalog = DependencyCatalogClient(self.catalog_settings)
        if not blocking:
            return
        if status == "error":
            wx.MessageBox(DepDlgCatalogDownloadFailed, DepDlgCatalogDownloadTitle,
                          wx.OK | wx.ICON_WARNING, self)
        elif status == "unchanged" and not identify_after:
            wx.MessageBox(DepDlgCatalogUpToDate, DepDlgCatalogDownloadTitle,
                          wx.OK | wx.ICON_INFORMATION, self)
        if identify_after:
            self.BeginIdentification()

    def ScheduleRender(self):
        if not self._render_scheduled and self._alive:
            self._render_scheduled = True
            wx.CallLater(150, self.FlushRender)

    def FlushRender(self):
        if not self._alive:
            return
        self._render_scheduled = False
        self.RenderRows()
        self.lb.SetSelected(self.rows_by_id.get(self.selected_row_id))
        self.lb.Render(self.rows, self._catalog_requested)

    def StartCatalogLookups(self):
        jobs = catalog_jobs(self.rows)
        if not jobs:
            return False
        self._catalog_generation += 1
        generation = self._catalog_generation

        def post(results):
            wx.CallAfter(self.ApplyCatalogBatch, generation, results)

        threading.Thread(target=run_catalog_lookups,
                         args=(generation, jobs, dict(self.catalog_settings), post),
                         name="dependency-catalog", daemon=True).start()
        return True

    def ApplyCatalogBatch(self, generation, results):
        if not self._alive or generation != self._catalog_generation:
            return
        changed = False
        for result in results:
            changed = bool(self.ApplyCatalogResult(result)) or changed
        if not any(row.catalog_status == "pending" for row in self.rows):
            minimize_catalog_packages(self.rows)
            changed = True
            self._set_identifying(False)
        if changed:
            self.ScheduleRender()

    def ApplyCatalogResult(self, result):
        if not self._alive or result.generation != self._catalog_generation:
            return False
        row = self.rows_by_id.get(result.row_id)
        if row is None:
            return False
        if result.matches:
            row.catalog_status = "checked"
            row.catalog_matches = result.matches
            row.catalog_match_reason = result.match_reason
            name = str(result.matches[0].get("ExemplarName") or "").strip()
            if name:
                row.catalog_name = name
        else:
            row.catalog_status = {"ok": "checked", "error": "unavailable", "disabled": "disabled"}.get(
                result.status, row.catalog_status)
        return True

    def OnDestroy(self, event):
        if event.GetEventObject() is self:
            self._alive = False
            self._catalog_generation += 1
            if self._download_cancel is not None:
                self._download_cancel.set()
            self._progress_dlg = None
            self.catalog.close()
        event.Skip()
