"""The T21 parts of the Lot Editor: the T21 toolbar and side panel, the neighbourhood simulation, and the
drawing of the network tile under the T21. LotEditorWin inherits T21EditorMixin."""

import dataclasses
import logging
import math
import os
from typing import Any, NamedTuple, Optional, Tuple

import wx
from OpenGL.GL import (
    GL_BLEND,
    GL_ONE_MINUS_SRC_ALPHA,
    GL_POLYGON_OFFSET_FILL,
    GL_SRC_ALPHA,
    glBlendFunc,
    glDeleteTextures,
    glDisable,
    glEnable,
    glPolygonOffset,
)

from . import UITheme
from .ATCReader import ATC
from .LotTextures import zoom_images
from .NetworkTileResolver import RAIL_TILE_EXEMPLAR_GROUP
from .SC4BaseGame import is_base_game_entry
from .SC4Constants import RKT1
from .SC4Data import ResourceViewer
from .SC4DataFunctions import LOT_CONFIG_PROPERTY_FIRST, LOT_CONFIG_PROPERTY_LAST, TEXTURE_FLAG_MIRROR, ToCoord
from .SC4NetworkRules import NET_INDEX, next_in_ring, piece_name, place_rule, rotated
from .SC4T21Data import (
    ALL_WEALTHS,
    ALL_ZONES,
    FLIP_FLIPPED_ONLY,
    ZONES,
    T21Desc,
    allowed_rotations,
    apply_t21_config,
    complement_pattern,
    edited_pattern_size,
    flip_lot_object_values,
    normalize_pattern_size,
    parse_t21_config,
    pattern_cell_active,
    pattern_size_prop_needed,
    pick_odds,
    replace_tile_id,
    t21_display_name,
    t21_problems,
    t21_view_rotation,
    view_rotation,
)
from .SC4T21Labels import layout_label, problem_text, status_label, wealth_label, why_not_text, zone_code
from .SC4T21Sim import (
    LAYOUTS,
    RAIL,
    build_world,
    cell_texture_flag,
    default_layout,
    under_texture_for,
    view_to_view,
)
from .SC4TransitLotTools import draw_sc4path_overlay_2d, draw_sc4path_overlay_3d
from .translation import *  # noqa: F401,F403

logger = logging.getLogger(__name__)

# A rail tile with one of these networks has the sidewalk of a road.
ROAD_NETS = {NET_INDEX["road"], NET_INDEX["highway"], NET_INDEX["street"]}

# Layout of the T21 toolbar and side panel, in pixels.
BUTTON_HEIGHT = 24
ROT_BUTTON_SIZE = (32, 24)
ORIGIN_SPIN_WIDTH = 52
SMALL_GAP = 2
GAP = 4
PANEL_GAP = 6
GROUP_GAP = 14
# Pattern sizes are 1 to 4, so every pattern repeats within 12 cells.
PATTERN_REPEAT = 12

# Colours (RGBA) of the 2D view.
ZONE_ALPHA = 0.35
# Under a ground texture with transparent parts, so that it is not drawn on black.
TILE_BACKING = (0.45, 0.50, 0.42, 1.0)
NEIGHBOUR_TINT = (0.92, 0.96, 1.0, 0.9)
NO_TEXTURE_CENTRE = (0.28, 0.30, 0.34, 1.0)
NO_TEXTURE_NEIGHBOUR = (0.20, 0.22, 0.25, 0.6)
# Tile borders. Blue: this T21 lands here. Green: another T21 does. Gray: no T21.
BORDER_THIS_T21 = (0.20, 0.78, 1.0, 0.95)
BORDER_OTHER_T21 = (0.25, 0.85, 0.45, 0.65)
BORDER_NO_T21 = (0.45, 0.48, 0.52, 0.45)
# Lot objects of the neighbouring tiles.
OBJECT_THIS_T21 = (0.25, 0.65, 1.0, 0.22)
OBJECT_OTHER_T21 = (0.95, 0.65, 0.15, 0.25)


class SimBase(NamedTuple):
    """The tile that a simulated world is built round, and where the edited tile is in that world."""

    tile: int
    rotation: int
    flipped: bool
    anchor: Optional[Tuple[int, int]]  # the piece cell of the tile, in the Puzzle piece layout
    offset: Tuple[int, int]  # the cell of the edited tile


class Neighbourhood(NamedTuple):
    """The simulated world of an editor, seen from one of its neighbouring cells."""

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
    """A tile of the 2D and 3D views: the edited tile at (0, 0), or a simulated neighbour."""

    tx: int  # the tile on screen, in the frame of the edited tile
    tz: int
    dx: int  # the cell in the simulated world
    dz: int
    view: int  # the view rotation of the tile
    rotation: int
    flipped: bool
    centre: bool
    tile: Optional[int]
    pick: Any  # the T21 that the game picks here, or None
    live: bool  # the pick is the edited T21
    flag: int  # the texture flag of the FSH
    key: Any  # GL texture key of the FSH, or None
    under: Any  # GL texture key of the sidewalk, or None
    model: Any  # S3D viewer of a model tile, or None
    props: Any  # (row, viewer) of the lot objects of another T21, or None

    @property
    def has_pick(self):
        return self.pick is not None


def mirrored_path_file(path_file):
    """*path_file* with each point of its paths and stops mirrored east-west, as on a flipped tile."""

    def mirror(point):
        return dataclasses.replace(point, x_east=-point.x_east)

    return dataclasses.replace(
        path_file,
        paths=tuple(dataclasses.replace(p, points=tuple(mirror(pt) for pt in p.points)) for p in path_file.paths),
        stops=tuple(dataclasses.replace(s, point=mirror(s.point)) for s in path_file.stops),
    )


def path_overlay_row(tile_id, path_info):
    """The row that the SC4Path overlay of SC4TransitLotTools draws, as cached_transit makes it for a transit
    object: on tile (0, 0), not turned and never selected, with the tile ID in the place of the SC4Path ID."""
    tile_x = tile_y = rotation = max_mask = min_mask = 0
    network = (0, 0)
    object_id = -1
    return [tile_x, tile_y, rotation, network, max_mask, object_id, min_mask, tile_id, path_info]


class T21EditorMixin:
    """T21 methods and state of LotEditorWin."""

    def _init_t21_state(self):
        self.is_t21 = False
        self._t21_cfg = None
        self._t21_tile_asset = None
        self._t21_tex_key = None
        self._t21_s3d_viewer = None
        self._t21_tile_rot = 0
        self._t21_tile_flip = False
        self._t21_variation = 0
        self._t21_show_paths = True
        self._t21_show_sidewalks = True
        self._t21_under_key = None
        self._t21_tex_keys = set()
        self._t21_sim = False
        self._t21_sim_layout = "single"
        self._t21_sim_sides = [(1, 1), (1, 1)]
        self._t21_sim_origin = [0, 0]
        self._t21_sim_seed = 0
        self._t21_sim_piece = None
        self._t21_sim_anchor = None  # (piece, piece cell) that the edited tile sits on
        # SimBase of the world of another editor, moved so that this tile is at (0, 0)
        self._t21_sim_base = None
        self._t21_tile_id = None
        self._t21_piece_labels = {}
        self._t21_piece_ids = []
        self._t21_sim_cells = []
        self._t21_sim_zones = []
        self._t21_sim_text = ""
        # True when the neighbourhood picks the texture variation of the tile, and the Variation choice is off.
        self._t21_sim_variation = False
        self._t21_view = 0
        self._t21_tile_viewers = {}
        # View rotation of each pane that the user chose, against the city
        self._t21_user_view_rot = {"2d": 0, "3d": 0}
        self._t21_path_memo = None
        self._t21_path_errors = set()
        self._t21_odds_label = ""
        self._t21_odds_tip = ""

    def _t21_display(self, exemplar, virtualDAT):
        """Set up the T21 state, the T21 toolbar and the side panel for the exemplar that Display shows."""
        if not self.is_t21:
            self._t21_cfg = None
            self._t21_tile_asset = None
            self._t21_tex_key = None
            self._t21_s3d_viewer = None
            self._t21_sim_cells = []
            self._apply_t21_toolbar_visibility()
            return
        self._t21_cfg = parse_t21_config(exemplar)
        # Pick first allowed rotation (0..3) and default flip state from 0xCC3E4755
        self._t21_tile_rot = next(iter(allowed_rotations(self._t21_cfg.rotations)), 0)
        self._t21_tile_flip = self._t21_cfg.flips == FLIP_FLIPPED_ONLY
        self._t21_tile_id = None
        self._t21_piece_labels = {}
        self._t21_select_tile(self._t21_tid())
        self._t21_user_view_rot = {"2d": 0, "3d": 0}
        self._t21_sync_camera()
        self._t21_tile_viewers = {}
        cfg, n = self._t21_cfg, normalize_pattern_size(self._t21_cfg.pattern_size)
        self._t21_sim_origin = next(
            ([x, z] for z in range(n) for x in range(n) if pattern_cell_active(cfg.pattern, n, x, z)), [0, 0]
        )
        # Prefer a zoned, wealthy neighbour: Maxis T21s list "None" first.
        zones, wealths = self._t21_cfg.zones, self._t21_cfg.wealths
        self._t21_sim_sides = [(next((z for z in zones if z), zones[0] if zones else 1),
                                next((w for w in wealths if w), wealths[0] if wealths else 1))] * 2
        self._load_t21_backdrop()
        self._apply_t21_toolbar_visibility()

    def _build_t21_bar(self, parent):
        """Toolbar of the T21 editor: the tile under preview, how to show it, and the T21 actions."""
        bar = wx.Panel(parent)
        sizer = wx.BoxSizer(wx.HORIZONTAL)
        ctr = wx.ALIGN_CENTER_VERTICAL | wx.RIGHT

        sizer.Add(wx.StaticText(bar, label=LEXT21BarTile), 0, ctr | wx.LEFT, GAP)
        self._t21_tile_choice = wx.Choice(bar)
        self._t21_tile_choice.SetToolTip(LEXT21BarTileTip)
        self._t21_tile_choice.Bind(wx.EVT_CHOICE, self._on_t21_tile_select)
        sizer.Add(self._t21_tile_choice, 0, ctr, GAP)
        self._t21_pick_btn = wx.Button(bar, label=LEXT21BarPick, size=(-1, BUTTON_HEIGHT))
        self._t21_pick_btn.SetToolTip(LEXT21BarPickTip)
        self._t21_pick_btn.Bind(wx.EVT_BUTTON, self._on_t21_pick_tile)
        sizer.Add(self._t21_pick_btn, 0, ctr, GROUP_GAP)

        sizer.Add(wx.StaticText(bar, label=LEXT21BarRot), 0, ctr, GAP)
        self._t21_rot_btns = []
        for r in range(4):
            btn = wx.ToggleButton(bar, label="R%d" % r, size=ROT_BUTTON_SIZE)
            btn.Bind(wx.EVT_TOGGLEBUTTON, lambda evt, rot=r: self._on_t21_rot_select(rot))
            self._t21_rot_btns.append(btn)
            sizer.Add(btn, 0, ctr, SMALL_GAP)
        font = self._t21_rot_btns[0].GetFont()
        self._t21_rot_fonts = (font, font.Strikethrough())
        self._t21_flip_cb = wx.CheckBox(bar, label=LEXT21BarFlip)
        self._t21_flip_cb.Bind(wx.EVT_CHECKBOX, self._on_t21_flip_toggle)
        sizer.Add(self._t21_flip_cb, 0, ctr | wx.LEFT, GROUP_GAP)

        sizer.Add(wx.StaticText(bar, label=LEXT21BarVar), 0, ctr, GAP)
        self._t21_var_choice = wx.Choice(bar)
        self._t21_var_choice.Bind(wx.EVT_CHOICE, self._on_t21_var_change)
        sizer.Add(self._t21_var_choice, 0, ctr, GROUP_GAP)

        self._t21_paths_cb = wx.CheckBox(bar, label=LEXT21BarPaths)
        self._t21_paths_cb.SetValue(True)
        self._t21_paths_cb.Bind(wx.EVT_CHECKBOX, self._on_t21_overlay_toggle)
        sizer.Add(self._t21_paths_cb, 0, ctr, GROUP_GAP)
        self._t21_sidewalks_cb = wx.CheckBox(bar, label=LEXT21BarSidewalks)
        self._t21_sidewalks_cb.SetValue(True)
        self._t21_sidewalks_cb.SetToolTip(LEXT21BarSidewalksTip)
        self._t21_sidewalks_cb.Bind(wx.EVT_CHECKBOX, self._on_t21_overlay_toggle)
        sizer.Add(self._t21_sidewalks_cb, 0, ctr, GROUP_GAP)

        self._t21_props_btn = wx.Button(bar, label=LEXT21BarProps, size=(-1, BUTTON_HEIGHT))
        self._t21_props_btn.Bind(wx.EVT_BUTTON, self.OnLotProperties)
        sizer.Add(self._t21_props_btn, 0, ctr, GAP)
        self._t21_conflicts_btn = wx.Button(bar, label=LEXT21BarConflicts % 0, size=(-1, BUTTON_HEIGHT))
        self._t21_conflicts_btn.Bind(wx.EVT_BUTTON, self._on_t21_conflicts_click)
        sizer.Add(self._t21_conflicts_btn, 0, ctr, GAP)
        self._t21_complement_btn = wx.Button(bar, label=LEXT21BarComplement, size=(-1, BUTTON_HEIGHT))
        self._t21_complement_btn.SetToolTip(LEXT21BarComplementTip)
        self._t21_complement_btn.Bind(wx.EVT_BUTTON, self._on_t21_complement)
        sizer.Add(self._t21_complement_btn, 0, ctr, GAP)

        bar.SetSizer(sizer)
        return bar

    def _build_t21_read_only_bar(self, parent):
        """The line above the T21 toolbar that tells why the T21 is read-only, with the action that makes a copy."""
        bar = wx.Panel(parent)
        bar.SetBackgroundColour(UITheme.read_only_note_colour())
        sizer = wx.BoxSizer(wx.HORIZONTAL)
        self._t21_read_only_lbl = wx.StaticText(bar, label="")
        sizer.Add(self._t21_read_only_lbl, 1, wx.ALIGN_CENTER_VERTICAL | wx.LEFT | wx.RIGHT, PANEL_GAP)
        self._t21_copy_btn = wx.Button(bar, label=LEXT21MakeCopy, size=(-1, BUTTON_HEIGHT))
        self._t21_copy_btn.SetToolTip(LEXT21MakeCopyTip)
        self._t21_copy_btn.Bind(wx.EVT_BUTTON, self._on_t21_make_copy)
        sizer.Add(self._t21_copy_btn, 0, wx.ALL, SMALL_GAP)
        bar.SetSizer(sizer)
        return bar

    def _sync_t21_read_only_bar(self):
        """Show the line for a read-only or a shadowed T21, and hide it for the others."""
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
        """(why this read-only T21 cannot change, whether an editable copy can be made of it)."""
        page = self._own_page()
        if getattr(page, "is_shadowed_copy", False):
            return LEXT21ShadowedReadOnlyBar, False
        return LEXT21ReadOnlyBaseBar, page is not None and hasattr(page, "copy_t21")

    def _t21_edit_blocked(self, quiet=False):
        """True when a lot object edit must not happen, because the T21 is read-only. Unless *quiet*, the
        computer beeps: the read-only line tells why."""
        if not (getattr(self, "is_t21", False) and getattr(self, "_t21_cfg", None) is not None
                and self._t21_is_read_only()):
            return False
        if not quiet:
            wx.Bell()
        return True

    def _on_t21_make_copy(self, _evt):
        """Copy the read-only T21 to a plugin file and edit the copy in this editor, in the same neighbourhood."""
        from .T21ManagerDlg import COPY_OVERRIDE, COPY_VARIANT

        page = self._own_page()
        if page is None or not hasattr(page, "copy_t21"):
            return
        hood = self._t21_neighbourhood_here() if self._t21_sim else None
        desc = page.copy_t21(page.descriptor, modes=(COPY_OVERRIDE, COPY_VARIANT), open_tab=False)
        if desc is not None:
            self._t21_show_desc(page, desc, hood)

    def _build_t21_panel(self, parent):
        """Side panel of the T21 editor: the neighbouring tiles and the placement pattern."""
        from .T21PropertiesDlg import PatternPanel

        panel = wx.Panel(parent)
        col = wx.BoxSizer(wx.VERTICAL)

        box = wx.StaticBoxSizer(wx.VERTICAL, panel, LEXT21PanelNeighbours)
        sb = box.GetStaticBox()
        self._t21_sim_cb = wx.CheckBox(sb, label=LEXT21BarSimulate)
        self._t21_sim_cb.SetToolTip(LEXT21SimulateTip)
        self._t21_sim_cb.Bind(wx.EVT_CHECKBOX, self._on_t21_sim_change)
        box.Add(self._t21_sim_cb, 0, wx.ALL, GAP)

        grid = wx.FlexGridSizer(0, 2, GAP, PANEL_GAP)
        grid.AddGrowableCol(1, 1)
        self._t21_sim_ctrls = []

        def row(label, item):
            grid.Add(wx.StaticText(sb, label=label), 0, wx.ALIGN_CENTER_VERTICAL)
            grid.Add(item, 1, wx.EXPAND)

        def track(ctrl, event, handler):
            ctrl.Bind(event, handler)
            self._t21_sim_ctrls.append(ctrl)
            return ctrl

        self._t21_layout_choice = track(wx.Choice(sb, choices=[layout_label(k) for k in LAYOUTS]), wx.EVT_CHOICE,
                                        self._on_t21_sim_change)
        row(LEXT21SimLayout, self._t21_layout_choice)
        self._t21_piece_choice = track(wx.Choice(sb), wx.EVT_CHOICE, self._on_t21_piece_select)
        self._t21_piece_choice.SetToolTip(LEXT21SimPieceTip)
        row(LEXT21SimPiece, self._t21_piece_choice)
        piece_btns = wx.BoxSizer(wx.HORIZONTAL)
        turn_btn = track(wx.Button(sb, label=LEXT21SimTurn, size=(-1, BUTTON_HEIGHT)), wx.EVT_BUTTON,
                         self._on_t21_sim_turn)
        piece_btns.Add(turn_btn, 0, wx.RIGHT, GAP)
        self._t21_ring_btn = track(wx.Button(sb, label=LEXT21SimRing, size=(-1, BUTTON_HEIGHT)), wx.EVT_BUTTON,
                                   self._on_t21_sim_ring)
        self._t21_ring_btn.SetToolTip(LEXT21SimRingTip)
        piece_btns.Add(self._t21_ring_btn, 0)
        row("", piece_btns)

        self._t21_side_ctrls = []
        for label in (LEXT21SimSideA, LEXT21SimSideB):
            zw = wx.BoxSizer(wx.HORIZONTAL)
            zc = track(wx.Choice(sb, choices=[zone_code(z) for z in ALL_ZONES]), wx.EVT_CHOICE,
                       self._on_t21_sim_change)
            wc = track(wx.Choice(sb, choices=[wealth_label(w) for w in ALL_WEALTHS]), wx.EVT_CHOICE,
                       self._on_t21_sim_change)
            zw.Add(zc, 1, wx.RIGHT, SMALL_GAP)
            zw.Add(wc, 0)
            row(label, zw)
            self._t21_side_ctrls.append((zc, wc))

        origin = wx.BoxSizer(wx.HORIZONTAL)
        self._t21_origin_spins = []
        for _ in range(2):
            sp = track(wx.SpinCtrl(sb, min=0, max=PATTERN_REPEAT - 1, initial=0, size=(ORIGIN_SPIN_WIDTH, -1)),
                       wx.EVT_SPINCTRL, self._on_t21_sim_change)
            sp.SetToolTip(LEXT21SimOriginTip)
            origin.Add(sp, 0, wx.RIGHT, SMALL_GAP)
            self._t21_origin_spins.append(sp)
        reroll = track(wx.Button(sb, label=LEXT21SimReroll, size=(-1, BUTTON_HEIGHT)), wx.EVT_BUTTON,
                       self._on_t21_sim_reroll)
        reroll.SetToolTip(LEXT21SimRerollTip)
        origin.Add(reroll, 0, wx.LEFT, GAP)
        row(LEXT21SimOrigin, origin)
        box.Add(grid, 0, wx.EXPAND | wx.ALL, GAP)
        # Wraps to the width of the panel: the reasons why the T21 is not placed are often long.
        self._t21_sim_lbl = wx.StaticText(sb, label="")
        box.Add(self._t21_sim_lbl, 0, wx.EXPAND | wx.ALL, GAP)
        sb.Bind(wx.EVT_SIZE, self._on_t21_sim_box_size)
        col.Add(box, 0, wx.EXPAND | wx.BOTTOM, PANEL_GAP)

        pat_box = wx.StaticBoxSizer(wx.VERTICAL, panel, LEXT21GroupPattern)
        sb = pat_box.GetStaticBox()
        self._t21_pattern_panel = PatternPanel(sb, on_change=self._on_t21_pattern_change)
        pat_box.Add(self._t21_pattern_panel, 0)
        sb.SetToolTip(LEXT21PatternGridHelp)
        col.Add(pat_box, 0, wx.EXPAND)

        panel.SetSizer(col)
        return panel

    def _release_t21_gl_textures(self):
        tex_ids = []
        for key in self._t21_tex_keys:
            if key in self.textures:
                tex_ids += [int(t) for t in self.textures.pop(key)[0] if t]
        self._t21_tex_keys = set()
        self._t21_tex_key = None
        if tex_ids and self.glCanvas2D is not None:
            try:
                self.glCanvas2D.SetCurrent()
                glDeleteTextures(tex_ids)
            except Exception:
                # The editor works on; only the GL memory of these textures stays in use.
                logger.warning("Cannot free %d T21 tile textures", len(tex_ids), exc_info=True)

    def _t21_fsh_key(self, tid, variation):
        """GL texture key of a network tile FSH, uploaded on first use."""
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
        """Read the T21 again and show it, after an edit in this editor or elsewhere."""
        if not self.is_t21 or not hasattr(self, "exemplar"):
            return
        self._t21_cfg = parse_t21_config(self.exemplar)
        self._load_t21_backdrop()
        self._update_lot_context()
        self.UpdateSelectionInspector()
        self._request_draw()

    def _load_t21_backdrop(self):
        """Resolve network tile FSH/S3D/SC4Path and sibling T21s for the current T21.
        The GL textures stay: their key has the tile and the variation, so only a new texture loads."""
        if not self.is_t21 or self._t21_cfg is None or not hasattr(self, "virtualDAT"):
            return
        resolver = self.virtualDAT.GetNetworkTileResolver()
        tid = self._t21_tid()
        asset = resolver.resolve(tid)
        self._t21_tile_asset = asset

        self._t21_tex_key = self._t21_fsh_key(tid, self._t21_variation) if asset.fsh_entries else None
        self._t21_s3d_viewer = self._t21_tile_viewer(tid)

        self._t21_sim_rebuild()
        self._t21_update_odds()
        self._sync_t21_bar()

    def _t21_update_odds(self):
        """Set the label of the Picked button. The odds do not depend on the rotation or the flip, so the editor
        finds them only when the T21, the tile or the other T21s change."""
        cfg = self._t21_cfg
        problems = t21_problems(cfg)
        if problems:
            self._t21_odds_label = LEXT21BarProblems % len(problems)
        else:
            tgi = tuple(self.exemplar.entry.tgi)
            peers = [d for d in self.virtualDAT.FindT21sByTileId(self._t21_tid()) if d.tgi != tgi]
            self._t21_odds_label = LEXT21BarConflicts % pick_odds(peers + [cfg])[-1]
        self._t21_odds_tip = "\n".join(problem_text(p) for p in problems)

    def _t21_tid(self):
        """The tile ID under preview: the one picked in the toolbar, else the first tile ID of the T21."""
        ids = self._t21_cfg.tile_ids if self._t21_cfg else ()
        return self._t21_tile_id if self._t21_tile_id in ids else (ids[0] if ids else 0)

    def _shown_row(self, values):
        """The lot object row as the editor shows it: mirrored on a flipped T21 tile, else *values* itself.
        The mirror is its own inverse, so the same call converts a shown row back to the T21 frame."""
        if self.is_t21 and self._t21_tile_flip:
            return flip_lot_object_values(values)
        return values

    def _store_shown_row(self, values, shown):
        """Write the shown row *shown* back to the stored row *values*, in the T21 frame."""
        if shown is not values:
            values[:] = self._shown_row(shown)

    def _t21_is_read_only(self):
        return is_base_game_entry(self.exemplar.entry, getattr(getattr(self, "virtualDAT", None), "maxis_folder", None))

    def _t21_tile_viewer(self, tid):
        """Preloaded S3D viewer of a network tile that is a 3D model, else None; cached."""
        if tid not in self._t21_tile_viewers:
            viewer = None
            asset = self.virtualDAT.GetNetworkTileResolver().resolve(tid)
            if asset.kind == "s3d" and asset.s3d_rkt is not None:
                try:
                    viewer = ResourceViewer(*asset.s3d_rkt, self.virtualDAT, None)
                    # the game turns a network model in 3D unless the tile uses RKT1, which faces the camera
                    viewer.full_geometry = asset.s3d_rkt[0] != RKT1
                    viewer.PreLoad(self.virtualDAT, self.s3DTexturesHolder)
                except Exception:
                    logger.debug("Failed preloading T21 S3D tile 0x%08X", tid, exc_info=True)
                    viewer = None
            self._t21_tile_viewers[tid] = viewer
        return self._t21_tile_viewers[tid]

    def _t21_desc_props(self, desc):
        """Prop and flora rows of another T21 with their viewers. Read on each call, so an override or an edit
        in another editor shows. The models stay out of the asset list of the lot."""
        props = []
        try:
            lcp_map = desc.exemplar.GetPropRange(LOT_CONFIG_PROPERTY_FIRST, LOT_CONFIG_PROPERTY_LAST + 1)
        except Exception:
            logger.warning("Cannot read the lot objects of T21 %s", desc.name, exc_info=True)
            lcp_map = {}
        for vals in lcp_map.values():
            if not vals or vals[0] not in (1, 4) or len(vals) < 13:
                continue
            v = list(vals)
            cache, load = (
                (self._propViewerByModel, self.LoadPropModel) if v[0] == 1 else (self._floraViewerByModel, self.LoadFloraModel)
            )
            if v[12] not in cache:
                cache[v[12]] = load(v[12], in_lot=False)
            props.append((v, cache[v[12]][0]))
        return props

    def _t21_rules(self):
        """(RUL0, RUL1, tile ID -> RUL0 pieces that lay it) of the loaded plugins."""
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
        self.rotation2D = t21_view_rotation(user["2d"], self._t21_tile_rot, self._t21_tile_flip)
        self.rotation3D = t21_view_rotation(user["3d"], self._t21_tile_rot, self._t21_tile_flip)

    def _t21_sim_rebuild(self):
        """Lay out the simulated world and resolve the T21 the game picks on each cell."""
        self._t21_sim_cells = []
        self._t21_under_key = None
        self._t21_sim_zones = []
        self._t21_sim_text = ""
        self._t21_sim_variation = False
        cfg = self._t21_cfg
        if not (self.is_t21 and self._t21_sim and cfg is not None):
            return
        tid = self._t21_tid()
        piece = ()
        if self._t21_sim_layout == "piece" and self._t21_sim_piece is None:
            found = self._t21_rules()[2].get(tid)
            if not found:
                self._t21_sim_text = LEXT21SimNoPieceFor % tid
                return
            self._t21_sim_piece = (found[0], 0)
        if self._t21_sim_layout == "piece" and self._t21_sim_piece is not None:
            piece = self._t21_piece_cells(*self._t21_sim_piece)
            if piece is None:
                self._t21_sim_text = LEXT21SimNoPiece % self._t21_sim_piece[0]
                return
        base = self._t21_world_base()
        world = build_world(self._t21_sim_layout, base.tile, base.rotation, base.flipped, *self._t21_sim_sides,
                            piece_cells=piece, anchor=base.anchor)
        if world is not None and self._t21_sim_base is not None:
            world.shift(-base.offset[0], -base.offset[1])
            if getattr(world.network.get((0, 0)), "tile_id", None) != tid:
                self._t21_sim_base = None
                return self._t21_sim_rebuild()
        elif world is not None and world.anchor is not None:
            self._t21_sim_anchor = (self._t21_sim_piece, world.anchor)
        if world is None:
            self._t21_sim_text = LEXT21SimNoTile % tid
            return
        centre = world.network[(0, 0)]
        if (centre.rotation, centre.flipped) != (self._t21_tile_rot, self._t21_tile_flip):
            self._t21_set_tile_state(centre.rotation, centre.flipped)
            self._t21_sync_camera()
        world.origin = tuple(self._t21_sim_origin)
        world.seed = self._t21_sim_seed
        res = world.resolve(self.virtualDAT, live=(self.exemplar.entry, cfg))
        here = res[(0, 0)]
        self._t21_sim_variation = True
        self._t21_under_key = self._t21_under_key_for(here, centre)
        if here.variation != self._t21_variation:
            self._t21_variation = here.variation
            asset = self._t21_tile_asset
            if asset is not None and asset.fsh_entries:
                self._t21_tex_key = self._t21_fsh_key(tid, self._t21_variation)

        v = self._t21_view = view_rotation(self._t21_tile_rot, self._t21_tile_flip)

        def tile_at(dx, dz, cv):
            pts = [view_to_view(x, z, cv, dx, dz, v) for x, z in ((0, 0), (16, 16))]
            return int(min(p[0] for p in pts) // 16), int(min(p[1] for p in pts) // 16)

        for (dx, dz), r in res.items():
            if (dx, dz) == (0, 0):
                continue
            c = world.network[(dx, dz)]
            cv = view_rotation(c.rotation, c.flipped)
            tx, tz = tile_at(dx, dz, cv)
            live = r.pick is cfg
            self._t21_sim_cells.append(TileView(
                tx=tx, tz=tz, dx=dx, dz=dz, view=cv, rotation=c.rotation, flipped=c.flipped, centre=False,
                tile=c.tile_id, pick=r.pick, live=live, flag=cell_texture_flag(cv, c.flipped, v),
                key=self._t21_fsh_key(c.tile_id, r.variation) if c.tile_id is not None else None,
                under=self._t21_under_key_for(r, c),
                model=self._t21_tile_viewer(c.tile_id) if c.tile_id is not None else None,
                props=None if live or r.pick is None else self._t21_desc_props(r.pick),
            ))
        for (dx, dz), (zone, _w) in world.zones.items():
            self._t21_sim_zones.append((*tile_at(dx, dz, v), ZONES[zone & 15].colour))

        ox, oz = world.origin
        if cfg.pattern_size == 0:
            verdict = LEXT21SimSizeZero
        elif cfg in here.candidates:
            verdict = LEXT21SimHere % len(here.candidates)
        else:
            reasons = cfg.why_not_at(ox, oz, here.zone, here.wealth, self._t21_tile_rot, self._t21_tile_flip)
            verdict = LEXT21SimNotHere % "; ".join([why_not_text(r) for r in reasons] or ["-"])
        placed = sum(1 for r in res.values() if r.pick is cfg)
        self._t21_sim_text = LEXT21SimSummary % (
            zone_code(here.zone), wealth_label(here.wealth), here.variation,
            verdict, LEXT21SimPlaced % (placed, len(res)),
        )

    def _t21_draw_cells(self):
        centre = TileView(
            tx=0, tz=0, dx=0, dz=0, view=self._t21_view, rotation=self._t21_tile_rot, flipped=self._t21_tile_flip,
            centre=True, tile=self._t21_tid(), pick=self._t21_cfg, live=True,
            flag=TEXTURE_FLAG_MIRROR if self._t21_tile_flip else 0, key=self._t21_tex_key, under=self._t21_under_key,
            model=self._t21_s3d_viewer, props=None,
        )
        return [centre] + self._t21_sim_cells

    def _t21_world_base(self):
        """The SimBase of the world on view: the adopted one, else this tile at (0, 0)."""
        if self._t21_sim_base is not None:
            return self._t21_sim_base
        anchor = self._t21_sim_anchor
        return SimBase(self._t21_tid(), self._t21_tile_rot, self._t21_tile_flip,
                       anchor[1] if anchor and anchor[0] == self._t21_sim_piece else None, (0, 0))

    def _t21_under_key_for(self, result, cell):
        """GL key of the sidewalk texture the game draws under the flat tile of *cell*, or None."""
        if cell.tile_id is None:
            return None
        asset = self.virtualDAT.GetNetworkTileResolver().resolve(cell.tile_id)
        if asset.kind != "fsh":
            return None
        if cell.nets:
            rail_only = RAIL in cell.nets and not set(cell.nets) & ROAD_NETS
        else:
            ex = asset.tile_exemplar_entry
            rail_only = ex is not None and ex.tgi[1] == RAIL_TILE_EXEMPLAR_GROUP
        tex = under_texture_for(result.zone, result.wealth, rail_only)
        return self._t21_fsh_key(tex, 0) if tex else None

    def _t21_sim_objects(self, c, view):
        """(row, viewer) of the lot objects of sim cell *c* that the layers of *view* show."""
        if c.live:
            objects = zip(list(self.props) + list(self.floras), list(self.propViewers) + list(self.floraViewers))
        else:
            objects = c.props or ()
        return [(rec, viewer) for rec, viewer in objects if self._lot_objects_visible(view, rec[0])]

    def _t21_sim_place(self, c, rec):
        """(row, x, z, orientation, bbox) of a lot object of sim cell *c*, in the edited tile's frame."""
        rv = flip_lot_object_values(rec) if c.flipped else rec
        v = self._t21_view
        x, z = view_to_view(ToCoord(rv[3]), ToCoord(rv[5]), c.view, c.dx, c.dz, v)
        a = view_to_view(ToCoord(rv[6]), ToCoord(rv[7]), c.view, c.dx, c.dz, v)
        b = view_to_view(ToCoord(rv[8]), ToCoord(rv[9]), c.view, c.dx, c.dz, v)
        box = (min(a[0], b[0]), min(a[1], b[1]), max(a[0], b[0]), max(a[1], b[1]))
        return rv, x, z, (rv[2] + c.view - v) & 3, box

    def _t21_variations(self):
        asset = self._t21_tile_asset
        return sorted(asset.available_variations) if asset is not None and asset.available_variations else [0]

    def _t21_piece_options(self):
        """(rule ID, label) of the RUL0 pieces that lay the tile under preview, and of the piece on view."""
        rul0, _rul1, index = self._t21_rules()
        ids = list(index.get(self._t21_tid(), ()))
        if self._t21_sim_piece is not None and self._t21_sim_piece[0] not in ids:
            ids.append(self._t21_sim_piece[0])
        out = []
        for rid in ids:
            if rid not in self._t21_piece_labels:
                rule = rul0.rules.get(rid) if rul0 else None
                name = piece_name(self.virtualDAT, rule) if rule else ""
                self._t21_piece_labels[rid] = "%s (0x%X)" % (name, rid) if name else "0x%X" % rid
            out.append((rid, self._t21_piece_labels[rid]))
        return out

    def _sync_t21_bar(self):
        if not self.is_t21 or self._t21_cfg is None:
            return
        cfg = self._t21_cfg
        tid = self._t21_tid()
        self._t21_tile_choice.Set(["0x%08X" % t for t in cfg.tile_ids])
        self._t21_tile_choice.SetSelection(cfg.tile_ids.index(tid) if tid in cfg.tile_ids else wx.NOT_FOUND)
        for r, btn in enumerate(self._t21_rot_btns):
            allowed = r in allowed_rotations(cfg.rotations)
            btn.SetValue(r == self._t21_tile_rot)
            btn.SetFont(self._t21_rot_fonts[0 if allowed else 1])
            btn.SetToolTip((LEXT21RotTip if allowed else LEXT21RotDisallowedTip) % r)
        self._t21_flip_cb.SetValue(bool(self._t21_tile_flip))
        variations = self._t21_variations()
        self._t21_var_choice.Set([str(v) for v in variations])
        asset = self._t21_tile_asset
        shown = asset.drawn_variation(self._t21_variation) if asset is not None else self._t21_variation
        self._t21_var_choice.SetSelection(variations.index(shown) if shown in variations else wx.NOT_FOUND)
        # The zone and the wealth of the neighbouring tiles select the variation, as in the game.
        self._t21_var_choice.Enable(not self._t21_sim_variation)
        self._t21_var_choice.SetToolTip(LEXT21BarVarSimTip if self._t21_sim_variation else LEXT21BarVarTip)
        self._t21_paths_cb.SetValue(bool(self._t21_show_paths))
        self._t21_sidewalks_cb.SetValue(bool(self._t21_show_sidewalks))
        # The zone and wealth of the neighbouring tiles select the sidewalk.
        self._t21_sidewalks_cb.Show(bool(self._t21_sim))
        self._t21_conflicts_btn.SetLabel(self._t21_odds_label)
        self._t21_conflicts_btn.SetToolTip(self._t21_odds_tip)
        self._t21_complement_btn.Show(complement_pattern(cfg) is not None and hasattr(self._own_page(), "copy_t21"))
        self.t21Bar.Layout()

        self._t21_sim_cb.SetValue(bool(self._t21_sim))
        for ctrl in self._t21_sim_ctrls:
            ctrl.Enable(bool(self._t21_sim))
        self._t21_layout_choice.SetSelection(LAYOUTS.index(self._t21_sim_layout))
        for (zc, wc), (zone, wealth) in zip(self._t21_side_ctrls, self._t21_sim_sides):
            zc.SetSelection(zone)
            wc.SetSelection(wealth)
        for sp, val in zip(self._t21_origin_spins, self._t21_sim_origin):
            sp.SetValue(val)
        pieces = self._t21_piece_options() if self._t21_sim else []
        self._t21_piece_ids = [rid for rid, _label in pieces]
        self._t21_piece_choice.Set([label for _rid, label in pieces])
        current = self._t21_sim_piece[0] if self._t21_sim_piece is not None else None
        self._t21_piece_choice.SetSelection(
            self._t21_piece_ids.index(current) if current in self._t21_piece_ids else wx.NOT_FOUND
        )
        rul0 = self._t21_rules()[0] if self._t21_sim and current is not None else None
        self._t21_ring_btn.Enable(bool(self._t21_sim and rul0 and next_in_ring(rul0, current) is not None))
        read_only = self._t21_is_read_only()
        self._t21_pick_btn.Enable(not read_only)
        self._t21_pattern_panel.load(cfg.pattern, cfg.pattern_size)
        self._t21_pattern_panel.Enable(not read_only)
        self._t21_show_sim_text()
        self._sync_t21_read_only_bar()
        self.t21Panel.Layout()

    def _t21_show_sim_text(self):
        """Show the result of the neighbourhood, wrapped to the width of its panel."""
        lbl = self._t21_sim_lbl
        lbl.SetLabel(self._t21_sim_text)
        width = lbl.GetParent().GetClientSize().width - 4 * GAP
        if width > 0:
            lbl.Wrap(width)

    def _on_t21_sim_box_size(self, evt):
        evt.Skip()
        if self.is_t21:
            self._t21_show_sim_text()

    def _t21_context_text(self):
        """The line above the toolbar: the name of the T21, its status and its file."""
        name = t21_display_name(self.exemplar, self.exemplar.entry)
        desc = getattr(self._own_page(), "descriptor", None)
        status = status_label(desc) if isinstance(desc, T21Desc) else ""
        file_name = os.path.basename(getattr(self.exemplar.entry, "fileName", "") or "")
        return LEXT21ContextLabel % (name, status, file_name)

    def _on_t21_rot_select(self, rot):
        self._t21_show_tile_state(int(rot) % 4, self._t21_tile_flip)

    def _on_t21_flip_toggle(self, evt):
        self._t21_show_tile_state(self._t21_tile_rot, self._t21_flip_cb.IsChecked())

    def _t21_show_tile_state(self, rot, flip):
        """Preview the tile in rotation *rot* and flip *flip*. A puzzle piece turns to put the tile in that state.
        When no turn of the piece does, the layout changes to a single tile."""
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
            # The boxes of the selection are on screen, and a flip mirrors the screen.
            self.quadSelected = [[16.0 - q[2], q[1], 16.0 - q[0], q[3]] for q in self.quadSelected]
        self._t21_tile_rot, self._t21_tile_flip = rot, bool(flip)

    def _t21_piece_turn_for(self, rot, flip):
        """(piece, anchor) of a turn of the piece on view that has a cell of the tile in *rot* and *flip*, or None."""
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
        if not 0 <= idx < len(ids) or ids[idx] == self._t21_tid():
            return
        self._t21_select_tile(ids[idx])
        self._load_t21_backdrop()
        self._update_lot_context()
        self._request_draw()

    def _t21_select_tile(self, tid):
        """Preview tile *tid* in its default layout, with the variation that suits the wealths of the T21."""
        self._t21_tile_id = tid
        self._t21_sim_base = None
        self._t21_sim_piece = None
        self._t21_sim_anchor = None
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
        self._t21_sim_layout = layout
        if turned_on and self._t21_sim_layout == "single" and self._t21_rules()[2].get(self._t21_tid()):
            self._t21_sim_layout = "piece"
        self._t21_sim_sides = [(max(0, zc.GetSelection()), max(0, wc.GetSelection())) for zc, wc in self._t21_side_ctrls]
        self._t21_sim_origin = [sp.GetValue() for sp in self._t21_origin_spins]
        self._t21_sim_refresh()

    def _on_t21_piece_select(self, _evt):
        idx = self._t21_piece_choice.GetSelection()
        if 0 <= idx < len(self._t21_piece_ids):
            self._t21_sim_base = None
            self._t21_sim_piece = (self._t21_piece_ids[idx], 0)
            self._t21_sim_layout = "piece"
            self._t21_sim_refresh()

    def _on_t21_sim_turn(self, _evt):
        if self._t21_sim_piece is not None:
            self._t21_sim_base = None
            self._t21_sim_piece = (self._t21_sim_piece[0], (self._t21_sim_piece[1] + 1) % 4)
            self._t21_sim_refresh()

    def _on_t21_sim_ring(self, _evt):
        rul0 = self._t21_rules()[0]
        nxt = next_in_ring(rul0, self._t21_sim_piece[0]) if rul0 and self._t21_sim_piece else None
        if nxt is not None:
            self._t21_sim_base = None
            self._t21_sim_piece = (nxt, 0)
            self._t21_sim_refresh()

    def _on_t21_sim_reroll(self, _evt):
        self._t21_sim_seed += 1
        self._t21_sim_refresh()

    def _t21_sim_refresh(self):
        self._t21_sim_rebuild()
        self._sync_t21_bar()
        self._update_lot_context()
        self._request_draw()

    def _on_t21_pick_tile(self, _evt):
        if self._t21_is_read_only():
            return
        from .T21ManagerDlg import pick_network_tile

        tid = self._t21_tid()
        new_tid = pick_network_tile(self, self.virtualDAT, tid)
        if new_tid is None or new_tid == tid:
            return
        cfg = dataclasses.replace(self._t21_cfg, tile_ids=replace_tile_id(self._t21_cfg.tile_ids, tid, new_tid))
        self._t21_select_tile(new_tid)
        self._t21_write_config(cfg)

    def _on_t21_pattern_change(self, pattern, size):
        cfg = self._t21_cfg
        size = edited_pattern_size(cfg, size)
        self._t21_write_config(dataclasses.replace(
            cfg, pattern=pattern, has_pattern_prop=True, pattern_size=size,
            has_pattern_size_prop=pattern_size_prop_needed(cfg, size),
        ))

    def _t21_write_config(self, cfg):
        """Write *cfg* to the T21 and show the result everywhere it appears. A read-only T21 does not change."""
        if self._t21_is_read_only():
            return
        self._push_undo()
        apply_t21_config(self.exemplar, cfg, self.virtualDAT.properties)
        self.exemplar.modified = True
        self._t21_config_changed()

    def _t21_config_changed(self):
        """Show the T21 after this editor changed it, also in its tab, the item list and the T21 index."""
        self.RefreshT21State()
        page = self._own_page()
        desc = getattr(page, "descriptor", None)
        if desc is None:
            return
        desc.name = t21_display_name(self.exemplar, self.exemplar.entry)
        if hasattr(self.virtualDAT, "RefreshT21Descriptor"):
            self.virtualDAT.RefreshT21Descriptor(desc, self.exemplar)
        page.parent.rename_tab(page, desc.name)
        self.UpdatePIM()

    def _on_t21_dclick(self, evt):
        """Open the T21 that the game picks on the double-clicked neighbouring tile."""
        evt.Skip()
        # A close frees the canvas, and queued events can still arrive. With an asset to place, the click placed it.
        if self.glCanvas2D is None or not (self.is_t21 and self._t21_sim) or self._plop_asset is not None:
            return
        x, y = evt.GetPosition()
        if self._pane_at_x(x, self.glCanvas2D.GetClientSize()[0]) != "2d":
            return
        self.SetMatForUnproj()
        px, py, _pz = self.UnProject(x, y)
        tx = int(math.floor((px + self.lotSizeXOffset) / 16.0))
        tz = int(math.floor((py + self.lotSizeYOffset) / 16.0))
        cell = next((c for c in self._t21_sim_cells if (c.tx, c.tz) == (tx, tz)), None)
        if cell is not None and cell.tile is not None:
            if evt.ControlDown():
                self._t21_open_neighbour(cell)
            else:
                self._t21_switch_to(cell)

    def _t21_ask_new_for_tile(self, cell):
        ask = wx.MessageBox(LEXT21NewForTileMsg % cell.tile, LEXT21EditorTitle, wx.YES_NO | wx.ICON_QUESTION, self)
        return ask == wx.YES

    def _t21_open_neighbour(self, cell):
        """Open the T21 of the neighbouring *cell* in a new tab and editor, in the same world."""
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
        """Show the T21 of the neighbouring *cell* in this editor and its tab, in the same world."""
        from .T21ManagerDlg import COPY_OVERRIDE

        if cell.live:
            return
        page = self._own_page()
        if page is None:
            return
        nb = page.parent
        hood = self._t21_neighbourhood(cell)
        tab = nb._find_tab(cell.pick) if cell.pick is not None else None
        if tab is not None and nb.GetPage(tab) is page:
            return self.t21_adopt_neighbourhood(hood)  # the same T21 on another cell
        # Two tabs on one exemplar would share its modified flag, so use the tab that is open.
        if tab is not None:
            return self._t21_open_neighbour(cell)
        if self.exemplar.modified:
            answer = wx.MessageBox(LEXT21SwitchUnsavedMsg % page.descriptor.name, LEXT21EditorTitle,
                                   wx.YES_NO | wx.CANCEL | wx.ICON_QUESTION, self)
            if answer == wx.CANCEL:
                return
            if answer == wx.YES:
                page.OnSaveTab(None)
                if self.exemplar.modified:
                    return
        desc = cell.pick
        if desc is None:
            desc = nb.parent.new_t21(cell.tile, open_tab=False) if self._t21_ask_new_for_tile(cell) else None
        elif is_base_game_entry(desc.entry, self.virtualDAT.maxis_folder):
            ask = wx.MessageBox(LEXT21OverrideForTileMsg % desc.name, LEXT21ReadOnlyBaseTitle,
                                wx.YES_NO | wx.ICON_QUESTION, self)
            if ask == wx.YES:
                desc = page.copy_t21(desc, modes=(COPY_OVERRIDE,), open_tab=False)
        if desc is None:
            return
        self._t21_show_desc(page, desc, hood)

    def _t21_show_desc(self, page, desc, hood=None):
        """Show *desc* in the tab *page* of this editor and in this editor, in the world *hood* if it is given."""
        nb = page.parent
        # ReplaceCurrentPage works on the current tab, and Change() closes the editor of the tab. Keep this one.
        nb.currentPage = nb.FindPage(page)
        nb.ChangeSelection(nb.currentPage)
        page.lotEditorWin = None
        nb.ReplaceCurrentPage(desc, self.virtualDAT)
        page.lotEditorWin = self
        nb.RestorePage(nb.currentPage)
        page.bSave.Enable(False)
        self.SetTitle(LEXT21EditorTitle + " - " + desc.name)
        self.Display(desc.exemplar, self.virtualDAT)
        if hood is not None:
            self.t21_adopt_neighbourhood(hood)

    def _t21_neighbourhood(self, cell):
        """The world on view, seen from its neighbouring *cell*."""
        base = self._t21_world_base()
        return Neighbourhood(
            layout=self._t21_sim_layout, piece=self._t21_sim_piece, sides=list(self._t21_sim_sides),
            seed=self._t21_sim_seed,
            origin=[(o + d) % PATTERN_REPEAT for o, d in zip(self._t21_sim_origin, (cell.dx, cell.dz))],
            base=base._replace(offset=(base.offset[0] + cell.dx, base.offset[1] + cell.dz)),
            tile=cell.tile, rotation=cell.rotation, flipped=cell.flipped,
        )

    def _t21_neighbourhood_here(self):
        """The world on view, seen from the edited tile: to show another T21 on this tile in the same world."""
        return Neighbourhood(
            layout=self._t21_sim_layout, piece=self._t21_sim_piece, sides=list(self._t21_sim_sides),
            seed=self._t21_sim_seed, origin=list(self._t21_sim_origin), base=self._t21_world_base(),
            tile=self._t21_tid(), rotation=self._t21_tile_rot, flipped=self._t21_tile_flip,
        )

    def t21_adopt_neighbourhood(self, hood):
        """Show the world *hood* from _t21_neighbourhood, of this editor or of another one."""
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
        self._update_lot_context()
        self._request_draw()

    def _on_t21_complement(self, _evt):
        from .T21ManagerDlg import COPY_COMPLEMENT

        page = self._own_page()
        if page is not None:
            page.copy_t21(page.descriptor, modes=(COPY_COMPLEMENT,))

    def _on_t21_conflicts_click(self, _evt):
        from .T21ManagerDlg import ConflictInspectorDlg

        tid = self._t21_tid() if self._t21_cfg else None
        desc_page = getattr(self, "descPage", None)
        dlg = ConflictInspectorDlg(
            self,
            self.virtualDAT,
            initial_tile_id=tid,
            on_open_t21=getattr(desc_page, "_open_t21_desc_from_inspector", None),
            on_copy=getattr(desc_page, "copy_t21", None),
        )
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
        """Overlay row of the SC4Path of the tile, mirrored on a flipped tile, or None. Kept until the path or the
        flip changes."""
        if not self._t21_show_paths or self._t21_tile_asset is None or self._t21_cfg is None:
            return None
        path_info = self._t21_tile_asset.sc4path_info
        if not path_info or path_info.get("path_file") is None:
            return None
        key = (self._t21_tid(), self._t21_tile_flip)
        memo = self._t21_path_memo
        if memo is None or memo[0] != key or memo[1] is not path_info:
            info = path_info
            if self._t21_tile_flip:
                info = dict(path_info, path_file=mirrored_path_file(path_info["path_file"]))
            memo = self._t21_path_memo = (key, path_info, path_overlay_row(key[0], info))
        return memo[2]

    def _t21_draw_backdrop_2d(self):
        """Draw the network tile(s) under the T21, simulated zones and props, and SC4Path lanes in 2D."""
        primitives = self.glCanvas2D.renderer.primitives
        mvp = self._render_context.mvp
        glEnable(GL_BLEND)
        glBlendFunc(GL_SRC_ALPHA, GL_ONE_MINUS_SRC_ALPHA)
        for tx, tz, colour in self._t21_sim_zones:
            ox = tx * 16 - self.lotSizeXOffset
            oy = tz * 16 - self.lotSizeYOffset
            primitives.quad(((ox, oy + 16, 0), (ox, oy, 0), (ox + 16, oy, 0), (ox + 16, oy + 16, 0)), mvp,
                            color=(*colour, ZONE_ALPHA))
        for c in self._t21_draw_cells():
            ox = c.tx * 16 - self.lotSizeXOffset
            oy = c.tz * 16 - self.lotSizeYOffset
            pts = ((ox, oy + 16, 0), (ox, oy, 0), (ox + 16, oy, 0), (ox + 16, oy + 16, 0))
            if c.key is not None:
                primitives.quad(pts, mvp, color=TILE_BACKING)
                if self._t21_show_sidewalks and c.under is not None:
                    self.DrawQuad(c.tx, c.tz, c.flag, c.under, False)
                self.DrawQuad(c.tx, c.tz, c.flag, c.key, True, False,
                              tint=(1.0, 1.0, 1.0, 1.0) if c.centre else NEIGHBOUR_TINT)
            else:
                primitives.quad(pts, mvp, color=NO_TEXTURE_CENTRE if c.centre else NO_TEXTURE_NEIGHBOUR)
            border = BORDER_THIS_T21 if c.live else (
                BORDER_OTHER_T21 if c.has_pick else BORDER_NO_T21
            )
            primitives.lines(((ox, oy, 0), (ox + 16, oy, 0), (ox + 16, oy + 16, 0), (ox, oy + 16, 0)), mvp,
                             color=border, loop=True)

        tex_data = self._t21_path_tex_data() if self._sc4paths_visible("2d") else None
        if tex_data is not None:
            self._t21_draw_path_overlay(draw_sc4path_overlay_2d, tex_data)

        glEnable(GL_BLEND)
        glBlendFunc(GL_SRC_ALPHA, GL_ONE_MINUS_SRC_ALPHA)
        for c in self._t21_sim_cells:
            colour = OBJECT_THIS_T21 if c.live else OBJECT_OTHER_T21
            for rec, _viewer in self._t21_sim_objects(c, "2d"):
                x0, y0, x1, y1 = self._t21_sim_place(c, rec)[4]
                x0, x1 = x0 - self.lotSizeXOffset, x1 - self.lotSizeXOffset
                y0, y1 = y0 - self.lotSizeYOffset, y1 - self.lotSizeYOffset
                primitives.quad(((x0, y1, 0), (x0, y0, 0), (x1, y0, 0), (x1, y1, 0)), mvp, color=colour)
        glDisable(GL_BLEND)

    def _t21_draw_fsh_backdrop_3d(self):
        """Draw T21 network FSH backdrop BEFORE shadows so prop shadows darken the road."""
        cells = [c for c in self._t21_draw_cells() if c.key is not None]
        if not cells:
            return
        glEnable(GL_POLYGON_OFFSET_FILL)
        # The sidewalk goes behind the tile, which has transparent edges.
        under = [[c.tx, c.tz, c.flag, c.under, 0] for c in cells if self._t21_show_sidewalks and c.under is not None]
        if under:
            glPolygonOffset(2.0, 2.0)
            self.DrawQuads3D(under, False)
        glPolygonOffset(1.0, 1.0)
        self.DrawQuads3D([[c.tx, c.tz, c.flag, c.key, 0] for c in cells], True)
        glDisable(GL_POLYGON_OFFSET_FILL)

    def _t21_draw_s3d_backdrop_3d(self, rot2D, rotation, rotMapping, assetZoom, viewZoom, model_batches):
        """Submit S3D network tile backdrop into model_batches."""
        render = self._render_context
        for c in self._t21_draw_cells():
            viewer = c.model
            if viewer is None or not viewer.viewingData:
                continue
            o = (c.view - self._t21_view) & 3
            anchor = (c.tx * 16.0, -0.02, c.tz * 16.0)
            flipped = c.flipped
            # Like the game, mirror a flipped tile on x after its turn: turn(o) then mirror = mirror then turn(-o).
            # A network model faces the other way from a lot object of the same turn: add a half turn.
            o = ((-o if flipped else o) + 2) & 3
            if not flipped:
                self.DrawModel(
                    (0, 0, 0), viewer, rot2D, (rotation + rotMapping[o]) % 4, o,
                    assetZoom, viewZoom, model_batches, anchor=anchor,
                )
                continue
            with render.pushed():
                render.translate(*anchor)
                render.scale(-1.0, 1.0, 1.0)
                self.DrawModel(
                    (0, 0, 0), viewer, rot2D, (rotation + rotMapping[o]) % 4, o,
                    assetZoom, viewZoom, None, mirrored=True,
                )

    def _t21_draw_paths_3d(self):
        """Draw T21 SC4Path overlay in the final depth-cleared 3D pass."""
        tex_data = self._t21_path_tex_data()
        if tex_data is not None:
            self._t21_draw_path_overlay(draw_sc4path_overlay_3d, tex_data)

    def _t21_draw_path_overlay(self, draw, tex_data):
        try:
            draw(self, tex_data, False)
        except Exception:
            # Each frame draws the paths: warn once for each tile, not for each frame.
            tid = tex_data[7]
            level = logging.DEBUG if tid in self._t21_path_errors else logging.WARNING
            self._t21_path_errors.add(tid)
            logger.log(level, "Cannot draw the SC4Path of tile 0x%08X", tid, exc_info=True)

    def _t21_submit_sim_props_3d(
        self, rot2D, rotation, rotMapping, assetZoom, viewZoom, half_x, half_y, zero_offset, model_batches
    ):
        """Submit the props of the T21s the simulator placed around the edited tile."""
        for c in self._t21_sim_cells:
            for rec, viewer in self._t21_sim_objects(c, "3d"):
                if viewer is None or not viewer.viewingData or viewer.viewingData[0].__class__ == ATC:
                    continue
                if c.live and not self._viewer_is_temporally_active(viewer):
                    continue
                rv, x, z, o, _box = self._t21_sim_place(c, rec)
                self.DrawModel(
                    zero_offset,
                    viewer,
                    rot2D,
                    (rotation + rotMapping[o]) % 4,
                    o,
                    assetZoom,
                    viewZoom,
                    model_batches,
                    anchor=(x - half_x, ToCoord(rv[4]), z - half_y),
                )
