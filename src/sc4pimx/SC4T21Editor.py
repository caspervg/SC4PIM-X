"""T21 parts of the Lot Editor, mixed into LotEditorWin."""

import dataclasses
import logging
import math
import os
from typing import Any, NamedTuple, Optional, Tuple

import wx
from OpenGL.GL import (GL_BLEND, GL_ONE_MINUS_SRC_ALPHA, GL_POLYGON_OFFSET_FILL, GL_SRC_ALPHA, glBlendFunc,
                       glDeleteTextures, glDisable, glEnable, glPolygonOffset)

from . import SC4T21Data as T
from . import UITheme
from .ATCReader import ATC
from .LotTextures import zoom_images
from .NetworkTileResolver import RAIL_TILE_EXEMPLAR_GROUP
from .SC4BaseGame import is_base_game_entry
from .SC4Constants import RKT1
from .SC4Data import ResourceViewer
from .SC4DataFunctions import LOT_CONFIG_PROPERTY_FIRST, LOT_CONFIG_PROPERTY_LAST, TEXTURE_FLAG_MIRROR, ToCoord
from .SC4NetworkRules import NET_INDEX, next_in_ring, piece_name, place_rule, rotated
from .SC4T21Labels import layout_label, problem_text, status_label, wealth_label, why_not_text, zone_code
from .SC4T21Sim import LAYOUTS, RAIL, build_world, cell_texture_flag, default_layout, under_texture_for, view_to_view
from .SC4TransitLotTools import draw_sc4path_overlay_2d, draw_sc4path_overlay_3d
from .T21ManagerDlg import control
from .translation import *  # noqa: F401,F403

logger = logging.getLogger(__name__)

# A rail tile with one of these networks has the sidewalk of a road.
ROAD_NETS = {NET_INDEX["road"], NET_INDEX["highway"], NET_INDEX["street"]}

# Pixels.
BUTTON_HEIGHT = 24
ROT_BUTTON_SIZE = (32, 24)
ORIGIN_SPIN_WIDTH = 52
SMALL_GAP = 2
GAP = 4
PANEL_GAP = 6
GROUP_GAP = 14
# Pattern sizes are 1 to 4, so every pattern repeats within 12 cells.
PATTERN_REPEAT = 12

# RGBA of the 2D view.
ZONE_ALPHA = 0.35
TILE_BACKING = (0.45, 0.50, 0.42, 1.0)  # keeps transparent parts of a ground texture off black
NEIGHBOUR_TINT = (0.92, 0.96, 1.0, 0.9)
NO_TEXTURE_CENTRE = (0.28, 0.30, 0.34, 1.0)
NO_TEXTURE_NEIGHBOUR = (0.20, 0.22, 0.25, 0.6)
# Tile borders: this T21 lands here, another T21 does, none does.
BORDER_THIS_T21 = (0.20, 0.78, 1.0, 0.95)
BORDER_OTHER_T21 = (0.25, 0.85, 0.45, 0.65)
BORDER_NO_T21 = (0.45, 0.48, 0.52, 0.45)
OBJECT_THIS_T21 = (0.25, 0.65, 1.0, 0.22)
OBJECT_OTHER_T21 = (0.95, 0.65, 0.15, 0.25)


class SimBase(NamedTuple):
    """The tile a simulated world is built round, and the cell of the edited tile in it."""

    tile: int
    rotation: int
    flipped: bool
    anchor: Optional[Tuple[int, int]]  # piece cell of the tile in the piece layout
    offset: Tuple[int, int]


class Neighbourhood(NamedTuple):
    """A simulated world seen from one of its cells."""

    layout: str
    piece: Optional[Tuple[int, int]]
    sides: list
    seed: int
    origin: list
    base: SimBase
    tile: int
    rotation: int
    flipped: bool


@dataclasses.dataclass
class TileView:
    """A tile of the 2D and 3D views."""

    tx: int  # tile on screen, relative to the edited one
    tz: int
    dx: int  # cell in the simulated world
    dz: int
    view: int  # view rotation of the tile
    rotation: int
    flipped: bool
    centre: bool
    tile: Optional[int]
    pick: Any  # T21 that the game picks here, or None
    live: bool  # the pick is the edited T21
    flag: int  # FSH texture flag
    key: Any  # GL texture key of the FSH, or None
    under: Any  # GL texture key of the sidewalk, or None
    model: Any  # S3D viewer of a model tile, or None
    props: Any  # (row, viewer) of the lot objects of another T21, or None

    @property
    def has_pick(self):
        return self.pick is not None


def mirrored_path_file(path_file):
    """path_file with all path and stop points mirrored east-west, as on a flipped tile."""
    def mirror(point):
        return dataclasses.replace(point, x_east=-point.x_east)

    return dataclasses.replace(
        path_file,
        paths=tuple(dataclasses.replace(p, points=tuple(map(mirror, p.points))) for p in path_file.paths),
        stops=tuple(dataclasses.replace(s, point=mirror(s.point)) for s in path_file.stops),
    )


def path_overlay_row(tile_id, path_info):
    """A row for the SC4Path overlay of SC4TransitLotTools: tile (0, 0), unturned, unselected, tile ID as path ID."""
    # tile x, tile z, rotation, network, max mask, object ID, min mask, path ID, info
    return [0, 0, 0, (0, 0), 0, -1, 0, tile_id, path_info]


class T21EditorMixin:
    def _init_t21_state(self):
        self.is_t21 = self._t21_tile_flip = self._t21_sim = False
        self._t21_cfg = self._t21_tile_asset = self._t21_tex_key = self._t21_s3d_viewer = None
        self._t21_under_key = self._t21_tile_id = self._t21_path_memo = self._t21_sim_piece = None
        self._t21_sim_anchor = None  # (piece, piece cell) under the edited tile
        self._t21_sim_base = None  # SimBase of a world taken over from another editor, this tile moved to (0, 0)
        self._t21_tile_rot = self._t21_variation = self._t21_sim_seed = self._t21_view = 0
        self._t21_show_paths = self._t21_show_sidewalks = True
        self._t21_tex_keys, self._t21_path_errors = set(), set()
        self._t21_sim_layout = "single"
        self._t21_sim_sides = [(1, 1), (1, 1)]  # (zone, wealth)
        self._t21_sim_origin = [0, 0]
        self._t21_piece_labels, self._t21_tile_viewers = {}, {}
        self._t21_piece_ids, self._t21_sim_cells, self._t21_sim_zones = [], [], []
        self._t21_sim_text = self._t21_odds_label = self._t21_odds_tip = ""
        self._t21_sim_variation = False  # the neighbourhood picks the texture variation
        self._t21_user_view_rot = {"2d": 0, "3d": 0}  # per pane, against the city

    def _t21_display(self, exemplar, virtualDAT):
        """Set up state, toolbar and side panel for the exemplar that Display shows."""
        if not self.is_t21:
            self._t21_cfg = self._t21_tile_asset = self._t21_tex_key = self._t21_s3d_viewer = None
            self._t21_sim_cells = []
            self._apply_t21_toolbar_visibility()
            return
        cfg = self._t21_cfg = T.parse_t21_config(exemplar)
        self._t21_tile_rot = next(iter(T.allowed_rotations(cfg.rotations)), 0)
        self._t21_tile_flip = cfg.flips == T.FLIP_FLIPPED_ONLY
        self._t21_tile_id = None
        self._t21_piece_labels = {}
        self._t21_select_tile(self._t21_tid())
        self._t21_user_view_rot = {"2d": 0, "3d": 0}
        self._t21_sync_camera()
        self._t21_tile_viewers = {}
        n = T.normalize_pattern_size(cfg.pattern_size)
        self._t21_sim_origin = next(
            ([x, z] for z in range(n) for x in range(n) if T.pattern_cell_active(cfg.pattern, n, x, z)), [0, 0])
        # A zoned, wealthy neighbour: Maxis T21s list "None" first.
        self._t21_sim_sides = [tuple(next((v for v in values if v), values[0] if values else 1)
                                     for values in (cfg.zones, cfg.wealths))] * 2
        self._load_t21_backdrop()
        self._apply_t21_toolbar_visibility()

    def _build_t21_bar(self, parent):
        bar = wx.Panel(parent)
        sizer = wx.BoxSizer(wx.HORIZONTAL)
        flags = wx.ALIGN_CENTER_VERTICAL | wx.RIGHT

        def add(cls, event=None, handler=None, tip=None, gap=GAP, extra=0, **kwargs):
            widget = control(cls, bar, event, handler, tip, **kwargs)
            sizer.Add(widget, 0, flags | extra, gap)
            return widget

        def button(label, handler, tip=None, gap=GAP):
            return add(wx.Button, wx.EVT_BUTTON, handler, tip, gap, label=label, size=(-1, BUTTON_HEIGHT))

        def checkbox(label, handler, tip=None, gap=GROUP_GAP, extra=0):
            return add(wx.CheckBox, wx.EVT_CHECKBOX, handler, tip, gap, extra, label=label)

        add(wx.StaticText, extra=wx.LEFT, label=LEXT21BarTile)
        self._t21_tile_choice = add(wx.Choice, wx.EVT_CHOICE, self._on_t21_tile_select, LEXT21BarTileTip)
        self._t21_pick_btn = button(LEXT21BarPick, self._on_t21_pick_tile, LEXT21BarPickTip, GROUP_GAP)
        add(wx.StaticText, label=LEXT21BarRot)
        self._t21_rot_btns = [
            add(wx.ToggleButton, wx.EVT_TOGGLEBUTTON, lambda _e, rot=r: self._on_t21_rot_select(rot), gap=SMALL_GAP,
                label="R%d" % r, size=ROT_BUTTON_SIZE) for r in range(4)]
        font = self._t21_rot_btns[0].GetFont()
        self._t21_rot_fonts = (font, font.Strikethrough())  # allowed, disallowed
        self._t21_flip_cb = checkbox(LEXT21BarFlip, self._on_t21_flip_toggle, extra=wx.LEFT)
        add(wx.StaticText, label=LEXT21BarVar)
        self._t21_var_choice = add(wx.Choice, wx.EVT_CHOICE, self._on_t21_var_change, gap=GROUP_GAP)
        self._t21_paths_cb = checkbox(LEXT21BarPaths, self._on_t21_overlay_toggle)
        self._t21_paths_cb.SetValue(True)
        self._t21_sidewalks_cb = checkbox(LEXT21BarSidewalks, self._on_t21_overlay_toggle, LEXT21BarSidewalksTip)
        self._t21_sidewalks_cb.SetValue(True)
        self._t21_props_btn = button(LEXT21BarProps, self.OnLotProperties)
        self._t21_conflicts_btn = button(LEXT21BarConflicts % 0, self._on_t21_conflicts_click)
        self._t21_complement_btn = button(LEXT21BarComplement, self._on_t21_complement, LEXT21BarComplementTip)
        bar.SetSizer(sizer)
        return bar

    def _build_t21_read_only_bar(self, parent):
        bar = wx.Panel(parent)
        bar.SetBackgroundColour(UITheme.read_only_note_colour())
        sizer = wx.BoxSizer(wx.HORIZONTAL)
        self._t21_read_only_lbl = wx.StaticText(bar, label="")
        sizer.Add(self._t21_read_only_lbl, 1, wx.ALIGN_CENTER_VERTICAL | wx.LEFT | wx.RIGHT, PANEL_GAP)
        self._t21_copy_btn = control(wx.Button, bar, wx.EVT_BUTTON, self._on_t21_make_copy, LEXT21MakeCopyTip,
                                     label=LEXT21MakeCopy, size=(-1, BUTTON_HEIGHT))
        sizer.Add(self._t21_copy_btn, 0, wx.ALL, SMALL_GAP)
        bar.SetSizer(sizer)
        return bar

    def _sync_t21_read_only_bar(self):
        bar = getattr(self, "t21ReadOnlyBar", None)
        if bar is None:
            return
        is_t21 = self.is_t21 and self._t21_cfg is not None
        read_only = is_t21 and self._t21_is_read_only()
        show = read_only or (is_t21 and bool(getattr(self._own_page(), "is_shadowed_copy", False)))
        if show:
            text, can_copy = self._t21_read_only_reason() if read_only else (LEXT21ShadowedBar, False)
            self._t21_read_only_lbl.SetLabel(text)
            self._t21_copy_btn.Show(can_copy)
            bar.Layout()
        if bar.IsShown() != show:
            bar.Show(show)
            bar.GetParent().Layout()

    def _t21_read_only_reason(self):
        """(why this read-only T21 cannot change, whether an editable copy can be made)."""
        page = self._own_page()
        if getattr(page, "is_shadowed_copy", False):
            return LEXT21ShadowedReadOnlyBar, False
        return LEXT21ReadOnlyBaseBar, page is not None and hasattr(page, "copy_t21")

    def _t21_edit_blocked(self, quiet=False):
        """True when a lot object edit must not happen on a read-only T21; beeps unless quiet."""
        if not (getattr(self, "is_t21", False) and getattr(self, "_t21_cfg", None) is not None
                and self._t21_is_read_only()):
            return False
        if not quiet:
            wx.Bell()
        return True

    def _on_t21_make_copy(self, _evt):
        page = self._own_page()
        if page is None or not hasattr(page, "copy_t21"):
            return
        hood = self._t21_neighbourhood_here() if self._t21_sim else None
        desc = page.copy_t21(page.descriptor, modes=(T.COPY_OVERRIDE, T.COPY_VARIANT), open_tab=False)
        if desc is not None:
            self._t21_show_desc(page, desc, hood)

    def _build_t21_panel(self, parent):
        """Side panel: the neighbouring tiles and the placement pattern."""
        from .T21PropertiesDlg import PatternPanel

        panel = wx.Panel(parent)
        column = wx.BoxSizer(wx.VERTICAL)
        box = wx.StaticBoxSizer(wx.VERTICAL, panel, LEXT21PanelNeighbours)
        sb = box.GetStaticBox()
        self._t21_sim_cb = control(wx.CheckBox, sb, wx.EVT_CHECKBOX, self._on_t21_sim_change, LEXT21SimulateTip,
                                   label=LEXT21BarSimulate)
        box.Add(self._t21_sim_cb, 0, wx.ALL, GAP)

        grid = wx.FlexGridSizer(0, 2, GAP, PANEL_GAP)
        grid.AddGrowableCol(1, 1)
        self._t21_sim_ctrls = []  # enabled only while simulating

        def row(label, item):
            grid.Add(wx.StaticText(sb, label=label), 0, wx.ALIGN_CENTER_VERTICAL)
            grid.Add(item, 1, wx.EXPAND)

        def track(cls, event, handler, tip=None, **kwargs):
            self._t21_sim_ctrls.append(control(cls, sb, event, handler, tip, **kwargs))
            return self._t21_sim_ctrls[-1]

        def button(label, handler, tip=None):
            return track(wx.Button, wx.EVT_BUTTON, handler, tip, label=label, size=(-1, BUTTON_HEIGHT))

        def choice(handler, choices=(), tip=None):
            return track(wx.Choice, wx.EVT_CHOICE, handler, tip, choices=list(choices))

        self._t21_layout_choice = choice(self._on_t21_sim_change, [layout_label(k) for k in LAYOUTS])
        row(LEXT21SimLayout, self._t21_layout_choice)
        self._t21_piece_choice = choice(self._on_t21_piece_select, tip=LEXT21SimPieceTip)
        row(LEXT21SimPiece, self._t21_piece_choice)
        buttons = wx.BoxSizer(wx.HORIZONTAL)
        buttons.Add(button(LEXT21SimTurn, self._on_t21_sim_turn), 0, wx.RIGHT, GAP)
        self._t21_ring_btn = button(LEXT21SimRing, self._on_t21_sim_ring, LEXT21SimRingTip)
        buttons.Add(self._t21_ring_btn)
        row("", buttons)

        self._t21_side_ctrls = []
        for label in (LEXT21SimSideA, LEXT21SimSideB):
            sides = wx.BoxSizer(wx.HORIZONTAL)
            zone = choice(self._on_t21_sim_change, [zone_code(z) for z in T.ALL_ZONES])
            wealth = choice(self._on_t21_sim_change, [wealth_label(w) for w in T.ALL_WEALTHS])
            sides.Add(zone, 1, wx.RIGHT, SMALL_GAP)
            sides.Add(wealth)
            row(label, sides)
            self._t21_side_ctrls.append((zone, wealth))

        origin = wx.BoxSizer(wx.HORIZONTAL)
        self._t21_origin_spins = [
            track(wx.SpinCtrl, wx.EVT_SPINCTRL, self._on_t21_sim_change, LEXT21SimOriginTip, min=0,
                  max=PATTERN_REPEAT - 1, initial=0, size=(ORIGIN_SPIN_WIDTH, -1)) for _ in range(2)]
        for spin in self._t21_origin_spins:
            origin.Add(spin, 0, wx.RIGHT, SMALL_GAP)
        origin.Add(button(LEXT21SimReroll, self._on_t21_sim_reroll, LEXT21SimRerollTip), 0, wx.LEFT, GAP)
        row(LEXT21SimOrigin, origin)
        box.Add(grid, 0, wx.EXPAND | wx.ALL, GAP)
        self._t21_sim_lbl = wx.StaticText(sb, label="")
        box.Add(self._t21_sim_lbl, 0, wx.EXPAND | wx.ALL, GAP)
        sb.Bind(wx.EVT_SIZE, self._on_t21_sim_box_size)
        column.Add(box, 0, wx.EXPAND | wx.BOTTOM, PANEL_GAP)

        box = wx.StaticBoxSizer(wx.VERTICAL, panel, LEXT21GroupPattern)
        sb = box.GetStaticBox()
        self._t21_pattern_panel = PatternPanel(sb, on_change=self._on_t21_pattern_change)
        box.Add(self._t21_pattern_panel)
        sb.SetToolTip(LEXT21PatternGridHelp)
        column.Add(box, 0, wx.EXPAND)
        panel.SetSizer(column)
        return panel

    def _release_t21_gl_textures(self):
        ids = [int(t) for key in self._t21_tex_keys if key in self.textures for t in self.textures.pop(key)[0] if t]
        self._t21_tex_keys = set()
        self._t21_tex_key = None
        if ids and self.glCanvas2D is not None:
            try:
                self.glCanvas2D.SetCurrent()
                glDeleteTextures(ids)
            except Exception:
                # Only the GL memory stays in use.
                logger.warning("Cannot free %d T21 tile textures", len(ids), exc_info=True)

    def _t21_resolve(self, tid):
        return self.virtualDAT.GetNetworkTileResolver().resolve(tid)

    def _t21_fsh_key(self, tid, variation):
        """GL texture key of a network tile FSH, uploaded on first use; None without a texture."""
        key = ("t21_fsh", tid, variation)
        if key not in self._t21_tex_keys:
            self._t21_tex_keys.add(key)
            try:
                texture = self.virtualDAT.GetNetworkTileResolver().load_texture(tid, variation=variation)
            except Exception:
                logger.debug("No FSH for network tile 0x%08X", tid, exc_info=True)
                texture = None
            if texture is not None:
                self.glCanvas2D.SetCurrent()
                self.textures[key] = [[self.Img2OGL(im, texture.is_overlay) for im in zoom_images(texture)], True]
        return key if key in self.textures else None

    def RefreshT21State(self):
        if not self.is_t21 or not hasattr(self, "exemplar"):
            return
        self._t21_cfg = T.parse_t21_config(self.exemplar)
        self._load_t21_backdrop()
        self._update_lot_context()
        self.UpdateSelectionInspector()
        self._request_draw()

    def _t21_redraw(self):
        self._update_lot_context()
        self._request_draw()

    def _load_t21_backdrop(self):
        """Resolve the network tile and the sibling T21s. Loaded textures are reused."""
        if not self.is_t21 or self._t21_cfg is None or not hasattr(self, "virtualDAT"):
            return
        tid = self._t21_tid()
        asset = self._t21_tile_asset = self._t21_resolve(tid)
        self._t21_tex_key = self._t21_fsh_key(tid, self._t21_variation) if asset.fsh_entries else None
        self._t21_s3d_viewer = self._t21_tile_viewer(tid)
        self._t21_sim_rebuild()
        self._t21_update_odds()
        self._sync_t21_bar()

    def _t21_update_odds(self):
        """Label of the Picked button; rotation and flip do not change it."""
        cfg = self._t21_cfg
        problems = T.t21_problems(cfg)
        if problems:
            self._t21_odds_label = LEXT21BarProblems % len(problems)
        else:
            tgi = tuple(self.exemplar.entry.tgi)
            peers = [d for d in self.virtualDAT.FindT21sByTileId(self._t21_tid()) if d.tgi != tgi]
            self._t21_odds_label = LEXT21BarConflicts % T.pick_odds(peers + [cfg])[-1]
        self._t21_odds_tip = "\n".join(problem_text(p) for p in problems)

    def _t21_tid(self):
        """The tile under preview: the chosen one, else the first of the T21."""
        ids = self._t21_cfg.tile_ids if self._t21_cfg else ()
        return self._t21_tile_id if self._t21_tile_id in ids else (ids[0] if ids else 0)

    def _shown_row(self, values):
        """A lot object row mirrored on a flipped tile; its own inverse."""
        if self.is_t21 and self._t21_tile_flip:
            return T.flip_lot_object_values(values)
        return values

    def _store_shown_row(self, values, shown):
        if shown is not values:
            values[:] = self._shown_row(shown)

    def _t21_is_read_only(self):
        return is_base_game_entry(self.exemplar.entry, getattr(getattr(self, "virtualDAT", None), "maxis_folder", None))

    def _t21_tile_viewer(self, tid):
        """Preloaded S3D viewer of a model tile, else None; cached."""
        if tid not in self._t21_tile_viewers:
            viewer = None
            asset = self._t21_resolve(tid)
            if asset.kind == "s3d" and asset.s3d_rkt is not None:
                try:
                    viewer = ResourceViewer(*asset.s3d_rkt, self.virtualDAT, None)
                    # The game turns a network model in 3D unless the tile uses RKT1, which faces the camera.
                    viewer.full_geometry = asset.s3d_rkt[0] != RKT1
                    viewer.PreLoad(self.virtualDAT, self.s3DTexturesHolder)
                except Exception:
                    logger.debug("Failed preloading T21 S3D tile 0x%08X", tid, exc_info=True)
                    viewer = None
            self._t21_tile_viewers[tid] = viewer
        return self._t21_tile_viewers[tid]

    def _t21_desc_props(self, desc):
        """(row, viewer) of the props and flora of another T21, read each time so that edits show."""
        try:
            rows = desc.exemplar.GetPropRange(LOT_CONFIG_PROPERTY_FIRST, LOT_CONFIG_PROPERTY_LAST + 1)
        except Exception:
            logger.warning("Cannot read the lot objects of T21 %s", desc.name, exc_info=True)
            rows = {}
        props = []
        for values in rows.values():
            if not values or values[0] not in (1, 4) or len(values) < 13:
                continue
            row = list(values)
            cache, load = ((self._propViewerByModel, self.LoadPropModel) if row[0] == 1
                           else (self._floraViewerByModel, self.LoadFloraModel))
            if row[12] not in cache:
                cache[row[12]] = load(row[12], in_lot=False)
            props.append((row, cache[row[12]][0]))
        return props

    def _t21_rules(self):
        """(RUL0, RUL1, tile ID -> RUL0 pieces that lay it)."""
        if not self.virtualDAT.HasNetworkRules():
            with wx.BusyCursor():
                return self.virtualDAT.GetNetworkRules()
        return self.virtualDAT.GetNetworkRules()

    def _t21_piece_cells(self, rule_id, turns):
        rul0, rul1, _index = self._t21_rules()
        rule = rul0.rules.get(rule_id) if rul0 else None
        return None if rule is None else place_rule(rotated(rule, turns), 0, 0, rul1)

    def _t21_sync_camera(self):
        user = self._t21_user_view_rot
        self.rotation2D = T.t21_view_rotation(user["2d"], self._t21_tile_rot, self._t21_tile_flip)
        self.rotation3D = T.t21_view_rotation(user["3d"], self._t21_tile_rot, self._t21_tile_flip)

    def _t21_sim_rebuild(self):
        """Lay out the simulated world and find the T21 that the game picks on each cell."""
        self._t21_sim_cells, self._t21_sim_zones = [], []
        self._t21_under_key = None
        self._t21_sim_text = ""
        self._t21_sim_variation = False
        cfg = self._t21_cfg
        if not (self.is_t21 and self._t21_sim and cfg is not None):
            return
        tid = self._t21_tid()
        piece = ()
        if self._t21_sim_layout == "piece":
            if self._t21_sim_piece is None:
                found = self._t21_rules()[2].get(tid)
                if not found:
                    self._t21_sim_text = LEXT21SimNoPieceFor % tid
                    return
                self._t21_sim_piece = (found[0], 0)
            piece = self._t21_piece_cells(*self._t21_sim_piece)
            if piece is None:
                self._t21_sim_text = LEXT21SimNoPiece % self._t21_sim_piece[0]
                return
        base = self._t21_world_base()
        world = build_world(self._t21_sim_layout, base.tile, base.rotation, base.flipped, *self._t21_sim_sides,
                            piece_cells=piece, anchor=base.anchor)
        if world is None:
            self._t21_sim_text = LEXT21SimNoTile % tid
            return
        if self._t21_sim_base is not None:
            world.shift(-base.offset[0], -base.offset[1])
            if getattr(world.network.get((0, 0)), "tile_id", None) != tid:
                self._t21_sim_base = None
                return self._t21_sim_rebuild()
        elif world.anchor is not None:
            self._t21_sim_anchor = (self._t21_sim_piece, world.anchor)
        centre = world.network[(0, 0)]
        if (centre.rotation, centre.flipped) != (self._t21_tile_rot, self._t21_tile_flip):
            self._t21_set_tile_state(centre.rotation, centre.flipped)
            self._t21_sync_camera()
        world.origin = tuple(self._t21_sim_origin)
        world.seed = self._t21_sim_seed
        results = world.resolve(self.virtualDAT, live=(self.exemplar.entry, cfg))
        here = results[(0, 0)]
        self._t21_sim_variation = True
        self._t21_under_key = self._t21_under_key_for(here, centre)
        if here.variation != self._t21_variation:
            self._t21_variation = here.variation
            asset = self._t21_tile_asset
            if asset is not None and asset.fsh_entries:
                self._t21_tex_key = self._t21_fsh_key(tid, self._t21_variation)

        view = self._t21_view = T.view_rotation(self._t21_tile_rot, self._t21_tile_flip)

        def tile_at(dx, dz, cell_view):
            points = [view_to_view(p, p, cell_view, dx, dz, view) for p in (0, 16)]
            return tuple(int(min(axis) // 16) for axis in zip(*points))

        for (dx, dz), result in results.items():
            if (dx, dz) == (0, 0):
                continue
            c = world.network[(dx, dz)]
            cell_view = T.view_rotation(c.rotation, c.flipped)
            tx, tz = tile_at(dx, dz, cell_view)
            live = result.pick is cfg
            has_tile = c.tile_id is not None
            self._t21_sim_cells.append(TileView(
                tx=tx, tz=tz, dx=dx, dz=dz, view=cell_view, rotation=c.rotation, flipped=c.flipped, centre=False,
                tile=c.tile_id, pick=result.pick, live=live, flag=cell_texture_flag(cell_view, c.flipped, view),
                key=self._t21_fsh_key(c.tile_id, result.variation) if has_tile else None,
                under=self._t21_under_key_for(result, c),
                model=self._t21_tile_viewer(c.tile_id) if has_tile else None,
                props=None if live or result.pick is None else self._t21_desc_props(result.pick),
            ))
        self._t21_sim_zones = [(*tile_at(dx, dz, view), T.ZONES[zone & 15].colour)
                               for (dx, dz), (zone, _wealth) in world.zones.items()]

        if cfg.pattern_size == 0:
            verdict = LEXT21SimSizeZero
        elif cfg in here.candidates:
            verdict = LEXT21SimHere % len(here.candidates)
        else:
            reasons = cfg.why_not_at(*world.origin, here.zone, here.wealth, self._t21_tile_rot, self._t21_tile_flip)
            verdict = LEXT21SimNotHere % "; ".join([why_not_text(r) for r in reasons] or ["-"])
        placed = sum(r.pick is cfg for r in results.values())
        self._t21_sim_text = LEXT21SimSummary % (zone_code(here.zone), wealth_label(here.wealth), here.variation,
                                                 verdict, LEXT21SimPlaced % (placed, len(results)))

    def _t21_draw_cells(self):
        centre = TileView(
            tx=0, tz=0, dx=0, dz=0, view=self._t21_view, rotation=self._t21_tile_rot, flipped=self._t21_tile_flip,
            centre=True, tile=self._t21_tid(), pick=self._t21_cfg, live=True,
            flag=TEXTURE_FLAG_MIRROR if self._t21_tile_flip else 0, key=self._t21_tex_key, under=self._t21_under_key,
            model=self._t21_s3d_viewer, props=None)
        return [centre] + self._t21_sim_cells

    def _t21_world_base(self):
        """SimBase of the world on view: the taken-over one, else this tile at (0, 0)."""
        if self._t21_sim_base is not None:
            return self._t21_sim_base
        anchor = self._t21_sim_anchor
        return SimBase(self._t21_tid(), self._t21_tile_rot, self._t21_tile_flip,
                       anchor[1] if anchor and anchor[0] == self._t21_sim_piece else None, (0, 0))

    def _t21_under_key_for(self, result, cell):
        """GL key of the sidewalk under the flat tile of the cell, or None."""
        if cell.tile_id is None:
            return None
        asset = self._t21_resolve(cell.tile_id)
        if asset.kind != "fsh":
            return None
        if cell.nets:
            rail_only = RAIL in cell.nets and not set(cell.nets) & ROAD_NETS
        else:
            entry = asset.tile_exemplar_entry
            rail_only = entry is not None and entry.tgi[1] == RAIL_TILE_EXEMPLAR_GROUP
        texture = under_texture_for(result.zone, result.wealth, rail_only)
        return self._t21_fsh_key(texture, 0) if texture else None

    def _t21_sim_objects(self, c, view):
        """(row, viewer) of the lot objects of sim cell c that the layers of the view show."""
        if c.live:
            objects = zip(list(self.props) + list(self.floras), list(self.propViewers) + list(self.floraViewers))
        else:
            objects = c.props or ()
        return [(row, viewer) for row, viewer in objects if self._lot_objects_visible(view, row[0])]

    def _t21_sim_place(self, c, rec):
        """(row, x, z, orientation, bbox) of a lot object of sim cell c, in the frame of the edited tile."""
        row = T.flip_lot_object_values(rec) if c.flipped else rec
        view = self._t21_view

        def place(i, j):
            return view_to_view(ToCoord(row[i]), ToCoord(row[j]), c.view, c.dx, c.dz, view)

        x, z = place(3, 5)
        xs, zs = zip(place(6, 7), place(8, 9))
        return row, x, z, (row[2] + c.view - view) & 3, (min(xs), min(zs), max(xs), max(zs))

    def _t21_variations(self):
        asset = self._t21_tile_asset
        return sorted(asset.available_variations) if asset is not None and asset.available_variations else [0]

    def _t21_piece_options(self):
        """(rule ID, label) of the RUL0 pieces that lay the tile, and of the piece on view."""
        rul0, _rul1, index = self._t21_rules()
        ids = list(index.get(self._t21_tid(), ()))
        if self._t21_sim_piece is not None and self._t21_sim_piece[0] not in ids:
            ids.append(self._t21_sim_piece[0])
        for rule_id in ids:
            if rule_id not in self._t21_piece_labels:
                rule = rul0.rules.get(rule_id) if rul0 else None
                name = piece_name(self.virtualDAT, rule) if rule else ""
                self._t21_piece_labels[rule_id] = "%s (0x%X)" % (name, rule_id) if name else "0x%X" % rule_id
        return [(rule_id, self._t21_piece_labels[rule_id]) for rule_id in ids]

    def _sync_t21_bar(self):
        if not self.is_t21 or self._t21_cfg is None:
            return
        cfg = self._t21_cfg
        tid = self._t21_tid()
        sim = bool(self._t21_sim)
        self._t21_tile_choice.Set(["0x%08X" % t for t in cfg.tile_ids])
        self._t21_tile_choice.SetSelection(cfg.tile_ids.index(tid) if tid in cfg.tile_ids else wx.NOT_FOUND)
        for r, button in enumerate(self._t21_rot_btns):
            allowed = r in T.allowed_rotations(cfg.rotations)
            button.SetValue(r == self._t21_tile_rot)
            button.SetFont(self._t21_rot_fonts[0 if allowed else 1])
            button.SetToolTip((LEXT21RotTip if allowed else LEXT21RotDisallowedTip) % r)
        self._t21_flip_cb.SetValue(bool(self._t21_tile_flip))
        variations = self._t21_variations()
        self._t21_var_choice.Set([str(v) for v in variations])
        asset = self._t21_tile_asset
        shown = asset.drawn_variation(self._t21_variation) if asset is not None else self._t21_variation
        self._t21_var_choice.SetSelection(variations.index(shown) if shown in variations else wx.NOT_FOUND)
        self._t21_var_choice.Enable(not self._t21_sim_variation)
        self._t21_var_choice.SetToolTip(LEXT21BarVarSimTip if self._t21_sim_variation else LEXT21BarVarTip)
        self._t21_paths_cb.SetValue(bool(self._t21_show_paths))
        self._t21_sidewalks_cb.SetValue(bool(self._t21_show_sidewalks))
        self._t21_sidewalks_cb.Show(sim)  # the neighbours select the sidewalk
        self._t21_conflicts_btn.SetLabel(self._t21_odds_label)
        self._t21_conflicts_btn.SetToolTip(self._t21_odds_tip)
        self._t21_complement_btn.Show(T.complement_pattern(cfg) is not None and hasattr(self._own_page(), "copy_t21"))
        self.t21Bar.Layout()

        self._t21_sim_cb.SetValue(sim)
        for ctrl in self._t21_sim_ctrls:
            ctrl.Enable(sim)
        self._t21_layout_choice.SetSelection(LAYOUTS.index(self._t21_sim_layout))
        for (zone_ctrl, wealth_ctrl), (zone, wealth) in zip(self._t21_side_ctrls, self._t21_sim_sides):
            zone_ctrl.SetSelection(zone)
            wealth_ctrl.SetSelection(wealth)
        for spin, value in zip(self._t21_origin_spins, self._t21_sim_origin):
            spin.SetValue(value)
        pieces = self._t21_piece_options() if sim else []
        self._t21_piece_ids = [rule_id for rule_id, _label in pieces]
        self._t21_piece_choice.Set([label for _rule_id, label in pieces])
        current = self._t21_sim_piece[0] if self._t21_sim_piece is not None else None
        self._t21_piece_choice.SetSelection(
            self._t21_piece_ids.index(current) if current in self._t21_piece_ids else wx.NOT_FOUND)
        rul0 = self._t21_rules()[0] if sim and current is not None else None
        self._t21_ring_btn.Enable(bool(sim and rul0 and next_in_ring(rul0, current) is not None))
        read_only = self._t21_is_read_only()
        self._t21_pick_btn.Enable(not read_only)
        self._t21_pattern_panel.load(cfg.pattern, cfg.pattern_size)
        self._t21_pattern_panel.Enable(not read_only)
        self._t21_show_sim_text()
        self._sync_t21_read_only_bar()
        self.t21Panel.Layout()

    def _t21_show_sim_text(self):
        label = self._t21_sim_lbl
        label.SetLabel(self._t21_sim_text)
        width = label.GetParent().GetClientSize().width - 4 * GAP
        if width > 0:
            label.Wrap(width)

    def _on_t21_sim_box_size(self, evt):
        evt.Skip()
        if self.is_t21:
            self._t21_show_sim_text()

    def _t21_context_text(self):
        """Line above the toolbar: name, status and file."""
        name = T.t21_display_name(self.exemplar, self.exemplar.entry)
        desc = getattr(self._own_page(), "descriptor", None)
        status = status_label(desc) if isinstance(desc, T.T21Desc) else ""
        file_name = os.path.basename(getattr(self.exemplar.entry, "fileName", "") or "")
        return LEXT21ContextLabel % (name, status, file_name)

    def _on_t21_rot_select(self, rot):
        self._t21_show_tile_state(int(rot) % 4, self._t21_tile_flip)

    def _on_t21_flip_toggle(self, evt):
        self._t21_show_tile_state(self._t21_tile_rot, self._t21_flip_cb.IsChecked())

    def _t21_show_tile_state(self, rot, flip):
        """A puzzle piece turns to give the tile this state; if no turn does, the layout becomes a single tile."""
        if (rot, bool(flip)) == (self._t21_tile_rot, self._t21_tile_flip):
            self._sync_t21_bar()  # a toggle button changed its own state
            return
        self._t21_sim_base = None
        self._t21_set_tile_state(rot, flip)
        if self._t21_sim and self._t21_sim_layout == "piece":
            placed = self._t21_piece_turn_for(rot, bool(flip))
            if placed is None:
                self._t21_sim_layout = "single"
            else:
                self._t21_sim_piece, self._t21_sim_anchor = placed
        self._t21_sync_camera()
        self._t21_sim_refresh()

    def _t21_set_tile_state(self, rot, flip):
        if bool(flip) != self._t21_tile_flip:
            # Selection boxes are in screen space, which a flip mirrors.
            self.quadSelected = [[16.0 - q[2], q[1], 16.0 - q[0], q[3]] for q in self.quadSelected]
        self._t21_tile_rot, self._t21_tile_flip = rot, bool(flip)

    def _t21_piece_turn_for(self, rot, flip):
        """(piece, anchor) of a turn of the piece with a cell of the tile in this state, or None."""
        if self._t21_sim_piece is None:
            return None
        rule_id, turns = self._t21_sim_piece
        tid = self._t21_tid()
        for t in range(4):
            piece = (rule_id, (turns + t) % 4)
            for c in self._t21_piece_cells(*piece) or ():
                if c.tile_id == tid and (c.rotation, c.flipped) == (rot, flip):
                    return piece, (piece, (c.x, c.z))
        return None

    def _on_t21_var_change(self, evt):
        variations = self._t21_variations()
        idx = self._t21_var_choice.GetSelection()
        self._t21_variation = variations[idx] if 0 <= idx < len(variations) else 0
        self._load_t21_backdrop()
        self._request_draw()

    def _on_t21_tile_select(self, _evt):
        idx = self._t21_tile_choice.GetSelection()
        ids = self._t21_cfg.tile_ids
        if 0 <= idx < len(ids) and ids[idx] != self._t21_tid():
            self._t21_select_tile(ids[idx])
            self._load_t21_backdrop()
            self._t21_redraw()

    def _t21_select_tile(self, tid):
        """Preview a tile in its default layout, with the variation that suits the wealths of the T21."""
        self._t21_tile_id = tid
        self._t21_sim_base = self._t21_sim_piece = self._t21_sim_anchor = None
        self._t21_sim_layout = default_layout(tid)
        resolver = self.virtualDAT.GetNetworkTileResolver()
        self._t21_variation = resolver.suggest_variation_for_t21(resolver.resolve(tid), self._t21_cfg.wealths)

    def _on_t21_overlay_toggle(self, _evt):
        self._t21_show_paths = self._t21_paths_cb.IsChecked()
        self._t21_show_sidewalks = self._t21_sidewalks_cb.IsChecked()
        self._request_draw()

    def _on_t21_sim_change(self, _evt):
        turned_on = self._t21_sim_cb.IsChecked() and not self._t21_sim
        self._t21_sim = self._t21_sim_cb.IsChecked()
        layout = LAYOUTS[max(0, self._t21_layout_choice.GetSelection())]
        if layout != self._t21_sim_layout:
            self._t21_sim_base = None
        if turned_on and layout == "single" and self._t21_rules()[2].get(self._t21_tid()):
            layout = "piece"
        self._t21_sim_layout = layout
        self._t21_sim_sides = [tuple(max(0, c.GetSelection()) for c in pair) for pair in self._t21_side_ctrls]
        self._t21_sim_origin = [spin.GetValue() for spin in self._t21_origin_spins]
        self._t21_sim_refresh()

    def _t21_show_piece(self, rule_id, turns):
        self._t21_sim_base = None
        self._t21_sim_piece = (rule_id, turns)
        self._t21_sim_refresh()

    def _on_t21_piece_select(self, _evt):
        idx = self._t21_piece_choice.GetSelection()
        if 0 <= idx < len(self._t21_piece_ids):
            self._t21_sim_layout = "piece"
            self._t21_show_piece(self._t21_piece_ids[idx], 0)

    def _on_t21_sim_turn(self, _evt):
        if self._t21_sim_piece is not None:
            rule_id, turns = self._t21_sim_piece
            self._t21_show_piece(rule_id, (turns + 1) % 4)

    def _on_t21_sim_ring(self, _evt):
        rul0 = self._t21_rules()[0]
        following = next_in_ring(rul0, self._t21_sim_piece[0]) if rul0 and self._t21_sim_piece else None
        if following is not None:
            self._t21_show_piece(following, 0)

    def _on_t21_sim_reroll(self, _evt):
        self._t21_sim_seed += 1
        self._t21_sim_refresh()

    def _t21_sim_refresh(self):
        self._t21_sim_rebuild()
        self._sync_t21_bar()
        self._t21_redraw()

    def _on_t21_pick_tile(self, _evt):
        if self._t21_is_read_only():
            return
        from .T21ManagerDlg import pick_network_tile

        tid = self._t21_tid()
        new_tid = pick_network_tile(self, self.virtualDAT, tid)
        if new_tid is None or new_tid == tid:
            return
        cfg = dataclasses.replace(self._t21_cfg, tile_ids=T.replace_tile_id(self._t21_cfg.tile_ids, tid, new_tid))
        self._t21_select_tile(new_tid)
        self._t21_write_config(cfg)

    def _on_t21_pattern_change(self, pattern, size):
        cfg = self._t21_cfg
        size = T.edited_pattern_size(cfg, size)
        self._t21_write_config(dataclasses.replace(
            cfg, pattern=pattern, has_pattern_prop=True, pattern_size=size,
            has_pattern_size_prop=T.pattern_size_prop_needed(cfg, size)))

    def _t21_write_config(self, cfg):
        if self._t21_is_read_only():
            return
        self._push_undo()
        T.apply_t21_config(self.exemplar, cfg, self.virtualDAT.properties)
        self.exemplar.modified = True
        self._t21_config_changed()

    def _t21_config_changed(self):
        """Show an edit here, in the tab, in the item list and in the T21 index."""
        self.RefreshT21State()
        page = self._own_page()
        desc = getattr(page, "descriptor", None)
        if desc is None:
            return
        desc.name = T.t21_display_name(self.exemplar, self.exemplar.entry)
        if hasattr(self.virtualDAT, "RefreshT21Descriptor"):
            self.virtualDAT.RefreshT21Descriptor(desc, self.exemplar)
        page.parent.rename_tab(page, desc.name)
        self.UpdatePIM()

    def _on_t21_dclick(self, evt):
        """Show the T21 of the double-clicked neighbour; with Ctrl, in a new tab."""
        evt.Skip()
        # Events can arrive after a close freed the canvas. With an asset to place, the click placed it.
        if self.glCanvas2D is None or not (self.is_t21 and self._t21_sim) or self._plop_asset is not None:
            return
        x, y = evt.GetPosition()
        if self._pane_at_x(x, self.glCanvas2D.GetClientSize()[0]) != "2d":
            return
        self.SetMatForUnproj()
        px, py, _pz = self.UnProject(x, y)
        at = (int(math.floor((px + self.lotSizeXOffset) / 16.0)), int(math.floor((py + self.lotSizeYOffset) / 16.0)))
        cell = next((c for c in self._t21_sim_cells if (c.tx, c.tz) == at), None)
        if cell is not None and cell.tile is not None:
            if evt.ControlDown():
                self._t21_open_neighbour(cell)
            else:
                self._t21_switch_to(cell)

    def _t21_ask(self, message, title, buttons=wx.YES_NO):
        return wx.MessageBox(message, title, buttons | wx.ICON_QUESTION, self)

    def _t21_ask_new_for_tile(self, cell):
        return self._t21_ask(LEXT21NewForTileMsg % cell.tile, LEXT21EditorTitle) == wx.YES

    def _t21_open_neighbour(self, cell):
        """Open the T21 of a neighbouring cell in a new tab, in the same world."""
        if cell.live:
            return
        hood = self._t21_neighbourhood(cell)
        page = self.descPage
        if cell.pick is not None:
            editor = page._open_t21_desc_from_inspector(cell.pick)
        else:
            editor = page.parent.parent.new_t21(cell.tile) if self._t21_ask_new_for_tile(cell) else None
        if editor is not None:
            editor.t21_adopt_neighbourhood(hood)

    def _t21_switch_to(self, cell):
        """Show the T21 of a neighbouring cell in this editor and tab, in the same world."""
        if cell.live:
            return
        page = self._own_page()
        if page is None:
            return
        notebook = page.parent
        hood = self._t21_neighbourhood(cell)
        tab = notebook._find_tab(cell.pick) if cell.pick is not None else None
        if tab is not None:
            if notebook.GetPage(tab) is page:
                return self.t21_adopt_neighbourhood(hood)  # the same T21 on another cell
            # Two tabs on one exemplar would share its modified flag.
            return self._t21_open_neighbour(cell)
        if self.exemplar.modified:
            answer = self._t21_ask(LEXT21SwitchUnsavedMsg % page.descriptor.name, LEXT21EditorTitle,
                                   wx.YES_NO | wx.CANCEL)
            if answer == wx.CANCEL:
                return
            if answer == wx.YES:
                page.OnSaveTab(None)
                if self.exemplar.modified:
                    return
        desc = cell.pick
        if desc is None:
            desc = notebook.parent.new_t21(cell.tile, open_tab=False) if self._t21_ask_new_for_tile(cell) else None
        elif is_base_game_entry(desc.entry, self.virtualDAT.maxis_folder):
            if self._t21_ask(LEXT21OverrideForTileMsg % desc.name, LEXT21ReadOnlyBaseTitle) == wx.YES:
                desc = page.copy_t21(desc, modes=(T.COPY_OVERRIDE,), open_tab=False)
        if desc is not None:
            self._t21_show_desc(page, desc, hood)

    def _t21_show_desc(self, page, desc, hood=None):
        """Replace the T21 of this editor and of its tab."""
        notebook = page.parent
        # ReplaceCurrentPage works on the current tab, and Change() closes the editor of the tab; keep this one.
        notebook.currentPage = notebook.FindPage(page)
        notebook.ChangeSelection(notebook.currentPage)
        page.lotEditorWin = None
        notebook.ReplaceCurrentPage(desc, self.virtualDAT)
        page.lotEditorWin = self
        notebook.RestorePage(notebook.currentPage)
        page.bSave.Enable(False)
        self.SetTitle(LEXT21EditorTitle + " - " + desc.name)
        self.Display(desc.exemplar, self.virtualDAT)
        if hood is not None:
            self.t21_adopt_neighbourhood(hood)

    def _t21_neighbourhood(self, cell):
        """The world on view, seen from a neighbouring cell."""
        base = self._t21_world_base()
        return self._t21_neighbourhood_here()._replace(
            origin=[(o + d) % PATTERN_REPEAT for o, d in zip(self._t21_sim_origin, (cell.dx, cell.dz))],
            base=base._replace(offset=(base.offset[0] + cell.dx, base.offset[1] + cell.dz)),
            tile=cell.tile, rotation=cell.rotation, flipped=cell.flipped)

    def _t21_neighbourhood_here(self):
        return Neighbourhood(
            layout=self._t21_sim_layout, piece=self._t21_sim_piece, sides=list(self._t21_sim_sides),
            seed=self._t21_sim_seed, origin=list(self._t21_sim_origin), base=self._t21_world_base(),
            tile=self._t21_tid(), rotation=self._t21_tile_rot, flipped=self._t21_tile_flip)

    def t21_adopt_neighbourhood(self, hood):
        self._t21_sim = True
        self._t21_sim_layout = hood.layout
        self._t21_sim_piece = hood.piece
        self._t21_sim_sides = list(hood.sides)
        self._t21_sim_seed = hood.seed
        self._t21_sim_origin = list(hood.origin)
        self._t21_sim_base = hood.base
        self._t21_tile_id = hood.tile
        self._t21_set_tile_state(hood.rotation, hood.flipped)
        self._t21_sync_camera()
        self._load_t21_backdrop()
        self._t21_redraw()

    def _on_t21_complement(self, _evt):
        page = self._own_page()
        if page is not None:
            page.copy_t21(page.descriptor, modes=(T.COPY_COMPLEMENT,))

    def _on_t21_conflicts_click(self, _evt):
        from .T21ManagerDlg import ConflictInspectorDlg

        page = getattr(self, "descPage", None)
        dlg = ConflictInspectorDlg(
            self, self.virtualDAT, initial_tile_id=self._t21_tid() if self._t21_cfg else None,
            on_open_t21=getattr(page, "_open_t21_desc_from_inspector", None), on_copy=getattr(page, "copy_t21", None))
        try:
            dlg.ShowModal()
        finally:
            dlg.Destroy()
        if self.is_t21:
            self._t21_sim_rebuild()
            self._t21_update_odds()
            self._sync_t21_bar()
            self._request_draw()

    def _t21_path_tex_data(self):
        """Overlay row of the SC4Path of the tile, mirrored on a flipped tile, or None; memoised."""
        if not self._t21_show_paths or self._t21_tile_asset is None or self._t21_cfg is None:
            return None
        info = self._t21_tile_asset.sc4path_info
        if not info or info.get("path_file") is None:
            return None
        key = (self._t21_tid(), self._t21_tile_flip)
        memo = self._t21_path_memo
        if memo is None or memo[0] != key or memo[1] is not info:
            shown = info
            if self._t21_tile_flip:
                shown = dict(info, path_file=mirrored_path_file(info["path_file"]))
            memo = self._t21_path_memo = (key, info, path_overlay_row(key[0], shown))
        return memo[2]

    def _t21_draw_backdrop_2d(self):
        """Network tiles, simulated zones, borders, SC4Path lanes and lot objects of the neighbours."""
        primitives = self.glCanvas2D.renderer.primitives
        mvp = self._render_context.mvp

        def quad(x0, y0, x1, y1, color):
            primitives.quad(((x0, y1, 0), (x0, y0, 0), (x1, y0, 0), (x1, y1, 0)), mvp, color=color)

        def corner(tx, tz):
            return tx * 16 - self.lotSizeXOffset, tz * 16 - self.lotSizeYOffset

        def blend():
            glEnable(GL_BLEND)
            glBlendFunc(GL_SRC_ALPHA, GL_ONE_MINUS_SRC_ALPHA)

        blend()
        for tx, tz, colour in self._t21_sim_zones:
            x, y = corner(tx, tz)
            quad(x, y, x + 16, y + 16, (*colour, ZONE_ALPHA))
        for c in self._t21_draw_cells():
            x, y = corner(c.tx, c.tz)
            if c.key is not None:
                quad(x, y, x + 16, y + 16, TILE_BACKING)
                if self._t21_show_sidewalks and c.under is not None:
                    self.DrawQuad(c.tx, c.tz, c.flag, c.under, False)
                self.DrawQuad(c.tx, c.tz, c.flag, c.key, True, False,
                              tint=(1.0, 1.0, 1.0, 1.0) if c.centre else NEIGHBOUR_TINT)
            else:
                quad(x, y, x + 16, y + 16, NO_TEXTURE_CENTRE if c.centre else NO_TEXTURE_NEIGHBOUR)
            border = BORDER_THIS_T21 if c.live else BORDER_OTHER_T21 if c.has_pick else BORDER_NO_T21
            primitives.lines(((x, y, 0), (x + 16, y, 0), (x + 16, y + 16, 0), (x, y + 16, 0)), mvp, color=border,
                             loop=True)

        tex_data = self._t21_path_tex_data() if self._sc4paths_visible("2d") else None
        if tex_data is not None:
            self._t21_draw_path_overlay(draw_sc4path_overlay_2d, tex_data)

        blend()
        for c in self._t21_sim_cells:
            colour = OBJECT_THIS_T21 if c.live else OBJECT_OTHER_T21
            for rec, _viewer in self._t21_sim_objects(c, "2d"):
                x0, y0, x1, y1 = self._t21_sim_place(c, rec)[4]
                quad(x0 - self.lotSizeXOffset, y0 - self.lotSizeYOffset,
                     x1 - self.lotSizeXOffset, y1 - self.lotSizeYOffset, colour)
        glDisable(GL_BLEND)

    def _t21_draw_fsh_backdrop_3d(self):
        """Drawn before the shadows, so that prop shadows darken the road."""
        cells = [c for c in self._t21_draw_cells() if c.key is not None]
        if not cells:
            return
        glEnable(GL_POLYGON_OFFSET_FILL)
        # The sidewalk lies behind the tile, which has transparent edges.
        under = [[c.tx, c.tz, c.flag, c.under, 0] for c in cells if self._t21_show_sidewalks and c.under is not None]
        if under:
            glPolygonOffset(2.0, 2.0)
            self.DrawQuads3D(under, False)
        glPolygonOffset(1.0, 1.0)
        self.DrawQuads3D([[c.tx, c.tz, c.flag, c.key, 0] for c in cells], True)
        glDisable(GL_POLYGON_OFFSET_FILL)

    def _t21_draw_s3d_backdrop_3d(self, rot2D, rotation, rotMapping, assetZoom, viewZoom, model_batches):
        render = self._render_context
        for c in self._t21_draw_cells():
            viewer = c.model
            if viewer is None or not viewer.viewingData:
                continue
            turn = (c.view - self._t21_view) & 3
            anchor = (c.tx * 16.0, -0.02, c.tz * 16.0)
            # The game mirrors a flipped tile on x after its turn, so turn the other way. A network model also
            # faces half a turn away from a lot object of the same turn.
            turn = ((-turn if c.flipped else turn) + 2) & 3
            args = ((0, 0, 0), viewer, rot2D, (rotation + rotMapping[turn]) % 4, turn, assetZoom, viewZoom)
            if not c.flipped:
                self.DrawModel(*args, model_batches, anchor=anchor)
                continue
            with render.pushed():
                render.translate(*anchor)
                render.scale(-1.0, 1.0, 1.0)
                self.DrawModel(*args, None, mirrored=True)

    def _t21_draw_paths_3d(self):
        tex_data = self._t21_path_tex_data()
        if tex_data is not None:
            self._t21_draw_path_overlay(draw_sc4path_overlay_3d, tex_data)

    def _t21_draw_path_overlay(self, draw, tex_data):
        try:
            draw(self, tex_data, False)
        except Exception:
            # Drawn each frame: warn only once per tile.
            tid = tex_data[7]
            level = logging.DEBUG if tid in self._t21_path_errors else logging.WARNING
            self._t21_path_errors.add(tid)
            logger.log(level, "Cannot draw the SC4Path of tile 0x%08X", tid, exc_info=True)

    def _t21_submit_sim_props_3d(self, rot2D, rotation, rotMapping, assetZoom, viewZoom, half_x, half_y, zero_offset,
                                 model_batches):
        for c in self._t21_sim_cells:
            for rec, viewer in self._t21_sim_objects(c, "3d"):
                if viewer is None or not viewer.viewingData or viewer.viewingData[0].__class__ == ATC:
                    continue
                if c.live and not self._viewer_is_temporally_active(viewer):
                    continue
                row, x, z, turn, _box = self._t21_sim_place(c, rec)
                self.DrawModel(zero_offset, viewer, rot2D, (rotation + rotMapping[turn]) % 4, turn, assetZoom,
                               viewZoom, model_batches, anchor=(x - half_x, ToCoord(row[4]), z - half_y))
