"""The 2D and 3D lot editor window."""
import calendar
import functools
import logging
import math
import os
import time
import weakref

import numpy
import wx
from OpenGL.GL import (GL_ALWAYS, GL_BLEND, GL_CLAMP_TO_EDGE, GL_COLOR_BUFFER_BIT, GL_CULL_FACE,
                       GL_DEPTH_BUFFER_BIT, GL_DEPTH_TEST, GL_EQUAL, GL_FALSE, GL_FRAMEBUFFER, GL_KEEP, GL_LEQUAL,
                       GL_LINES, GL_MULTISAMPLE, GL_NEAREST, GL_ONE, GL_ONE_MINUS_SRC_ALPHA, GL_POLYGON_OFFSET_FILL,
                       GL_REPEAT, GL_REPLACE, GL_SRC_ALPHA, GL_SRC_COLOR, GL_STENCIL_BUFFER_BIT, GL_STENCIL_TEST,
                       GL_TRIANGLES, GL_TRUE, GL_VIEWPORT, GL_ZERO, glBindFramebuffer, glBlendFunc, glClear,
                       glClearColor, glClearDepth, glClearStencil, glColorMask, glDeleteTextures, glDepthFunc,
                       glDepthMask, glDisable, glEnable, glGetIntegerv, glPolygonOffset, glStencilFunc, glStencilMask,
                       glStencilOp, glViewport)
from PIL import Image

from . import FSHConverter, SC4IconMakerDlg, SC4Matrix, UITheme, treeDnD
from .ATCReader import ATC
from .config import load_lot_editor, save_lot_editor
from .LotData import *  # noqa: F401,F403
from .LotDialogs import (FULL_SCREEN_QUAD, ComputeStagePurposeWealth, ImageDBBuilder, LEInspectorPanel,  # noqa: F401
                         LotCreatorDlg, LotIconPreviewDlg)
from .LotTextures import PREVIEW_ZOOM, load_lot_texture, zoom_images
from .NetworkTileResolver import load_sc4path_info
from .paths import background_path
from .S3DShaders import (DAY_PRESET, MAX_S3D_INSTANCES, NIGHT_PRESET, SC4LightingProgram, SC4ShadowProgram,
                         approximate_model_light)
from .S3DTexturesHolder import S3DTexturesHolder
from .SC4CityContext import (EDGE_XMAX, EDGE_XMIN, EDGE_ZMAX, EDGE_ZMIN, build_context_ambient_mesh,
                             build_context_mesh, context_seed, generate_city_context, infer_context_levels,
                             infer_context_style, light_context_vertices, road_edges_from_flags, scene_stats,
                             season_for_month)
from .SC4Constants import EXEMPLAR_TYPE, RKT0, RKT4, RKT4XM
from .SC4DataFunctions import TEXTURE_FLAG_MIRROR, ToCoord, ToUnsigned, model_is_prelit, night_state_for, \
    texture_coords_for_flag
from .SC4DatTools import hex2str
from .SC4LETools import (EFFECT_CATEGORY_ID, FLORA_CATEGORY_ID, PROP_CATEGORY_ID, BaseProxy, FamilyProxy,
                         IsEffectDesc, LEAssetBrowserPanel, OverlayProxy, PropProxy)
from .SC4LightingProfiles import lighting_profile, lighting_profiles
from .SC4OpenGL import MyCanvasBase
from .SC4PropTiming import clamp_date, is_night, prop_temporal_state, timer_hides_prop, timer_state_index
from .SC4Renderer import RenderTarget, TransformStack, create_texture_2d
from .SC4Resources import ResourceViewer, SC4Model, SC4Model1MeshPerZoom, SC4ModelMesh, model_viewer
from .SC4T21Data import FLIP_ANY, FLIP_FLIPPED_ONLY, allowed_rotations, t21_problems
from .SC4T21Editor import T21EditorMixin
from .SC4T21Labels import flip_label, problem_text, rotations_text
from .SC4TransitLotTools import draw_sc4path_overlay_2d, draw_sc4path_overlay_3d, draw_transit_overlay
from .SC4VirtualDat import VirtualDat
from .TablerIcons import icon_bundle, icon_button
from .TransitData import (DEFAULT_TRANSIT_SETTINGS, TRANSIT_OBJECT_TYPE, cached_transit, ensure_transit_values,
                          format_hex32, is_transit_object, make_transit_values, mask_label, network_label,
                          quad_for_values, remove_cached_transit, tile_quad, transit_path_status)
from .translation import *  # noqa: F401,F403

logger = logging.getLogger(__name__)

MODE_PROP_ONLY, MODE_BASETEX_ONLY, MODE_OVERTEX_ONLY, MODE_BUILDING_ONLY = 1, 2, 4, 8
MODE_TE_ONLY, MODE_FLORA_ONLY, MODE_CONSTRAINT_ONLY = 16, 32, 64
MODE_DISPLAY_FULL = 127
MODE_DISPLAY_LE = (MODE_PROP_ONLY | MODE_BASETEX_ONLY | MODE_OVERTEX_ONLY | MODE_BUILDING_ONLY | MODE_FLORA_ONLY)
MODE_DISPLAY_TE = MODE_BASETEX_ONLY | MODE_OVERTEX_ONLY | MODE_TE_ONLY
MODE_DISPLAY_CONSTRAINT = MODE_BASETEX_ONLY | MODE_OVERTEX_ONLY | MODE_CONSTRAINT_ONLY
MODE_EDIT_PAN, MODE_EDIT_BASETEX, MODE_EDIT_OVERTEX, MODE_EDIT_PROP, MODE_EDIT_BUILDING = 0, 1, 2, 4, 8
MODE_EDIT_FLORA, MODE_EDIT_TRANSIT, MODE_EDIT_CONSTRAINT, MODE_EDIT_CONSTRAINT_LAND = 16, 32, 64, 128
CONSTRAINT_EDIT_MODES = (MODE_EDIT_CONSTRAINT, MODE_EDIT_CONSTRAINT_LAND)
TEXTURE_MODES = (MODE_EDIT_BASETEX, MODE_EDIT_OVERTEX)
ALIGN_MODES = (MODE_EDIT_PROP, MODE_EDIT_FLORA)
LE_TOOLBAR_ICON_SIZE = 22
LE_TOOLBAR_BUTTON_SIZE = (36, 32)
# Shortcuts of the lot-only tools: building, base texture, overlay texture, transit, water, land and mirror.
T21_BLOCKED_KEYS = frozenset(map(ord, "btvewlm"))
WHITE = (1.0, 1.0, 1.0, 1.0)
BUILDING_CATEGORY_ID = 210746197
MARKER_TEXTURE = 1802442183
ROAD_TEXTURE = 641146880


def _mode_label(mode):
    return {MODE_EDIT_PAN: LEXPAN, MODE_EDIT_PROP: LEXProps, MODE_EDIT_BUILDING: LEXBuilding,
            MODE_EDIT_BASETEX: LEXBaseTexture, MODE_EDIT_OVERTEX: LEXOverlayTexture, MODE_EDIT_FLORA: LEXFlora,
            MODE_EDIT_TRANSIT: LEXTransit, MODE_EDIT_CONSTRAINT: LEXConstraintWater,
            MODE_EDIT_CONSTRAINT_LAND: LEXConstraintLand}.get(mode, "")


def QuadInQuad(qIn, qOut):
    minx, maxx = sorted((qOut[0], qOut[2]))
    miny, maxy = sorted((qOut[1], qOut[3]))
    return qIn[0] > minx and qIn[2] < maxx and qIn[1] > miny and qIn[3] < maxy


def _inside(box, x, y):
    return box[0] <= x <= box[2] and box[1] <= y <= box[3]


def _atc_anchor_depth(mvp, x, y, z):
    """Clip-space depth that orders transparent ATC billboards."""
    return float((mvp @ (x, y, z, 1.0))[2])


@functools.lru_cache(maxsize=64)
def _rotate_shadow_dir_y(dx, dy, dz, local_yaw):
    """A world shadow direction in the frame of a caster turned by local_yaw degrees."""
    angle = math.radians(-float(local_yaw))
    c, s = math.cos(angle), math.sin(angle)
    return (round(c * dx + s * dz, 6), round(dy, 6), round(-s * dx + c * dz, 6))


@functools.lru_cache(maxsize=32)
def _cached_rotate_y3(degrees):
    """Shared 3x3 matrix: do not mutate."""
    return SC4Matrix.rotate_y(float(degrees))[0:3, 0:3]


def _blend(source=GL_SRC_ALPHA, target=GL_ONE_MINUS_SRC_ALPHA):
    glEnable(GL_BLEND)
    glBlendFunc(source, target)


def _tile_sampler(renderer):
    return renderer.samplers.get(GL_NEAREST, GL_NEAREST, GL_REPEAT, GL_REPEAT)


def _tile_points(editor, x, y, three_d=False):
    x, y = x * 16 - editor.lotSizeXOffset, y * 16 - editor.lotSizeYOffset
    corners = ((x, y + 16), (x, y), (x + 16, y), (x + 16, y + 16))
    return tuple((a, 0, b) if three_d else (a, b, 0) for a, b in corners)


def _marker_geometry(markers, offset_x, offset_y):
    """(quads, UVs, outline segments, crosses of missing models) of (flag, box..., missing) markers."""
    quads, uvs, outline, crosses = [], [], [], []
    for flag, minx, miny, maxx, maxy, missing in markers:
        minx, maxx, miny, maxy = minx + offset_x, maxx + offset_x, miny + offset_y, maxy + offset_y
        a, b, c, d = (minx, miny), (maxx, miny), (maxx, maxy), (minx, maxy)
        quads.append(((minx, maxy, 0), (minx, miny, 0), (maxx, miny, 0), (maxx, maxy, 0)))
        uvs.append(texture_coords_for_flag(flag))
        outline += (a, b, b, c, c, d, d, a)
        if missing:
            crosses += (a, c, d, b)
    return quads, uvs, outline, crosses


def _translated_mvps(cache, base_key, positions):
    """The MVP of each model at *positions*, from the frame's shared matrices."""
    coords = numpy.asarray(positions, dtype=numpy.float32)
    mvps = numpy.broadcast_to(cache[base_key], (len(coords), 4, 4)).copy()
    mvps[:, :, 3] = coords @ cache["scene_mvp_t"] + cache["scene_mvp_c3"]
    return mvps


def _draw_instances(editor, mesh, program, lighting_state, mvps, normals, **kwargs):
    for start in range(0, len(mvps), MAX_S3D_INSTANCES):
        part = slice(start, start + MAX_S3D_INSTANCES)
        mesh.draw_instanced(editor.s3DTexturesHolder, program, lighting_state, mvps[part],
                            None if normals is None else normals[part],
                            frame_time=getattr(editor, "_animation_frame_time", None), keep_bound=True, **kwargs)


def _detail_visible(editor):
    return editor.zoom3D >= {"low": 3, "medium": 2, "high": 1}.get(editor.contextDetail, 2)


def _replace_row(records, object_id, row):
    for record in records:
        if record[11] == object_id:
            record[:13] = row
            return


def _sync_cached_row(editor, row, object_id):
    """Copy an edited building, prop or flora row into the render lists."""
    if row[0] == 0:
        editor.building[:-1] = row[:]
    elif row[0] in (1, 4):
        _replace_row(editor.floras if row[0] == 4 else editor.props, object_id, row)


def _raise_texture(editor, object_id):
    """Move a texture record to the top of its layer and return it."""
    for records in (editor.texBases, editor.texOverlays):
        for record in records:
            if record[4] == object_id:
                records.remove(record)
                records.append(record)
                return record


def _remove_record(records, column, object_id, viewers=None):
    for index, record in enumerate(records):
        if record[column] == object_id:
            del records[index]
            if viewers is not None:
                del viewers[index]
            return True
    return False


def _forget_object(editor, row):
    """Drop a deleted lot object from the render lists."""
    kind, object_id = row[0], row[11]
    if kind == 1:
        _remove_record(editor.props, 11, object_id, editor.propViewers)
        _remove_record(editor.effects, 11, object_id)
    elif kind == 4:
        _remove_record(editor.floras, 11, object_id, editor.floraViewers)
    elif kind == 2:
        _remove_record(editor.texBases, 4, object_id) or _remove_record(editor.texOverlays, 4, object_id)
    elif kind == TRANSIT_OBJECT_TYPE:
        remove_cached_transit(editor.te, object_id)
    elif kind in (5, 6):
        _remove_record(editor.waters if kind == 5 else editor.lands, 4, object_id)


def _selected_pairs(editor):
    """(object ID, screen box, stored row) of the selection."""
    for object_id, box in zip(editor.selected, editor.quadSelected):
        row = find_row(editor.exemplar, object_id)
        if row is not None:
            yield object_id, box, row


def _turn_selection(editor, order, rot_func, center=None):
    for object_id, box, stored in _selected_pairs(editor):
        shown = editor._shown_row(stored)  # turn the row as it is on screen
        if turn_row(shown, order, rot_func, center):
            box[:] = box_of(shown)
        flag = shown[2]
        editor._store_shown_row(stored, shown)
        kind = stored[0]
        if kind == 2:
            record = _raise_texture(editor, object_id)
            if record:
                record[2] = flag
        elif kind == TRANSIT_OBJECT_TYPE:
            editor._update_cached_transit(ensure_transit_values(stored))
        elif kind in (5, 6):
            for record in editor.waters if kind == 5 else editor.lands:
                if record[4] == object_id:
                    record[2] = flag
                    break
        else:
            _sync_cached_row(editor, stored, object_id)


def _rotate_selection_key(editor, event, order, rot_func, group_func):
    """Home/End: turn each object, with Shift the selection as a group."""
    if editor.selected and not editor._begin_edit():
        return
    if hasattr(event, "ShiftDown") and event.ShiftDown():
        if editor.modeEdit in ALIGN_MODES:
            editor.GroupRotate(order, group_func)
            editor.UpdatePIM()
    else:
        editor.Rotate(order, rot_func)
        editor.glCanvas2D.Refresh(False)
        editor.UpdatePIM()
    editor.UpdateSelectionInspector()


def _align_edge(editor, ids, edge):
    if editor.modeEdit in ALIGN_MODES and editor.quadSelected:
        editor.Align(ids, editor.ComputeBBox()[edge])


def _align_middle(editor, axis):
    if editor.modeEdit not in ALIGN_MODES or not editor.quadSelected:
        return
    if wx.GetKeyState(wx.WXK_SHIFT):  # to the middle of the largest object
        box = max(editor.quadSelected, key=lambda q: q[axis + 2] - q[axis])
    else:
        box = editor.ComputeBBox()
    editor.Align([3 + 2 * axis, 6 + axis, 8 + axis], (box[axis] + box[axis + 2]) / 2, anchor_avg=True)


def _enter_mode(editor, mode, late_inspect=False, keep_new_ids=False):
    if editor.modeEdit != mode:
        editor.selected, editor.quadSelected = [], []
        if not keep_new_ids:
            editor.newIds = []
        if not late_inspect:
            editor.UpdateSelectionInspector()
    editor.modeEdit = mode
    editor.SetCursor(wx.Cursor(wx.CURSOR_ARROW))
    editor.sb.SetStatusText(_mode_label(mode), 3)
    if late_inspect:
        editor.UpdateSelectionInspector()
    editor._sync_mode_buttons()
    editor._sync_catalog_filter_to_mode()


def _by_scope(editor, event, action, *args):
    """Run action(pane, *args) for the hovered pane with Shift held, else for both."""
    for pane in (editor._activePane,) if editor._event_shift_scoped(event) else ("2d", "3d"):
        action(pane, *args)


def _set_zoom(editor, zoom, event):
    editor.SetZoom(zoom, editor._activePane if editor._event_shift_scoped(event) else None)


def _plop_tile(editor, px, py):
    tile_x, tile_y = px / 16.0, py / 16.0
    if getattr(editor, "bGrid", False) and getattr(editor, "gridSize", 0) > 0:
        step = editor.gridSize / 16.0
        tile_x, tile_y = round(tile_x / step) * step, round(tile_y / step) * step
    return tile_x, tile_y


def _plop(editor, tile_x, tile_y):
    editor.PlaceAsset(editor._plop_asset.proxy, tile_x, tile_y,
                      orientation=editor._plop_orientation, mirror=editor._plop_mirror)


def _lot_point(editor, x, y):
    """Lot coordinates in metres of a window point; needs the 2D matrices."""
    px, py, _ = editor.UnProject(x, y)
    return px + editor.lotSizeXOffset, py + editor.lotSizeYOffset


def _place_tile_object(editor, tile_x, tile_y, make_row):
    if not hasattr(editor, "exemplar"):
        return
    size = editor.exemplar.GetProp(LOT_SIZE_PROP)
    if not (0 <= tile_x < size[0] and 0 <= tile_y < size[1]):
        return
    object_id, prop_id = next_ids(editor.exemplar)
    if prop_id >= ROW_IDS.stop or not editor._begin_edit():
        return
    row = make_row(object_id)
    editor.PreCacheObject(row[:])
    add_row(editor.exemplar, editor.virtualDAT.properties, prop_id, row)
    editor.selected, editor.quadSelected = [object_id], [tile_quad(tile_x, tile_y)]
    editor.UpdatePIM()
    editor.UpdateSelectionInspector()
    editor.on_draw()


def _set_2d_view(editor):
    """Set the matrices and viewport of the 2D pane; False when it is hidden."""
    canvas = editor.glCanvas2D
    editor.size = canvas.GetClientSize()
    rect = editor._pane_rect("2d", editor.size[0])
    if rect is None:
        return False
    s, w = rect
    h = editor.size[1]
    scale = canvas.GetContentScaleFactor()
    scaling = LotEditorWin.zoomScale[editor.zoom2D] * editor.viewScale2D
    half_w, half_h = w * 20.0 / 400.0, h * 20.0 / 400.0
    model = SC4Matrix.scale(scaling, -scaling, scaling)
    model = model @ SC4Matrix.translate(-editor.posx, -editor.posy, -editor.posz)
    model = model @ SC4Matrix.rotate_z(-editor.rotation2D * 90.0)
    editor._render_context = TransformStack(
        SC4Matrix.ortho(-half_w, half_w, -half_h, half_h, 40000, -40000), model)
    editor._render_viewport = (int(s * scale), 0, int(w * scale), int(h * scale))
    return True


def _visible_objects(editor):
    """(row, viewer) of the props and flora that the 3D view shows."""
    for kind in (1, 4):
        if editor._lot_objects_visible("3d", kind):
            if kind == 1:
                yield from zip(editor.props, editor.propViewers)
            else:
                yield from zip(editor.floras, editor.floraViewers)


def _anchor(row, half_x, half_y):
    return (ToCoord(row[3]) - half_x, ToCoord(row[4]), ToCoord(row[5]) - half_y)


def _menu_item(menu, label, handler, *help_text, append="Append"):
    item_id = wx.NewIdRef()
    item = getattr(menu, append)(item_id, label, *help_text)
    menu.Bind(wx.EVT_MENU, handler, id=item_id)
    return item


def _popup(editor, menu, event):
    target = event.GetEventObject() if event is not None else None
    (target if hasattr(target, "PopupMenu") else editor).PopupMenu(menu)
    menu.Destroy()


def _ask_number(editor, prompt, field, title, value, low, high):
    dialog = wx.NumberEntryDialog(editor, prompt, field, title, value, low, high)
    try:
        return dialog.GetValue() if dialog.ShowModal() == wx.ID_OK else None
    finally:
        dialog.Destroy()


def _refresh_context(editor, draw):
    editor._update_context_buttons()
    editor._invalidate_pane_cache()
    draw()


def _context_style_choices():
    return ((STYLE_URBAN, LEXContextStyleUrban), (STYLE_SUBURBAN, LEXContextStyleSuburban),
            (STYLE_INDUSTRIAL, LEXContextStyleIndustrial), (STYLE_CIVIC, LEXContextStyleCivic),
            (STYLE_RURAL, LEXContextStyleRural), (STYLE_MIXED, LEXContextStyleMixed))


def _show_play_button(editor, playing):
    icon = "player-pause" if playing else "player-play"
    editor.previewPlayButton.SetBitmap(icon_bundle(icon, LE_TOOLBAR_ICON_SIZE))
    editor.previewPlayButton.SetToolTip(LEXTemporalPause if playing else LEXTemporalPlay)


def _use_lighting_profile(editor, profile_id):
    profile = editor.lightingProfile = lighting_profile(profile_id)
    editor.lightingProfileId = profile.profile_id
    editor.nightBegin, editor.nightEnd = profile.night_begin_hour, profile.night_end_hour


def _building_values(editor, prop_id):
    for desc in editor._contextBuildingDescriptors:
        values = desc.exemplar.GetProp(prop_id)
        if values:
            yield values


def _viewer_status_lines(editor, viewer):
    states = getattr(viewer, "stateCount", len(getattr(viewer, "viewingData", None) or [])) or 1
    return editor._temporal_status_lines(getattr(viewer, "lighting_exemplar", None), states)


def _outline_boxes(editor, boxes, color):
    x, y = -editor.lotSizeXOffset, -editor.lotSizeYOffset
    rgba = tuple(color) if len(color) == 4 else (*color, 1.0)
    _blend()
    for box in boxes:
        editor.glCanvas2D.renderer.primitives.rect(box[0] + x, box[1] + y, box[2] + x, box[3] + y,
                                                 editor._render_context.mvp, color=rgba, filled=False)
    glDisable(GL_BLEND)


def _overlay_rgba(editor, key):
    return (*editor.overlayColors[key], editor.overlayOpacities[key])


def _draw_snap_grid(editor):
    renderer = editor.glCanvas2D.renderer
    primitives = renderer.primitives
    editor._ensure_static_cache_cleaner(renderer)
    signature = (id(editor.snapGrids), len(editor.snapGrids), editor.lotSizeXOffset, editor.lotSizeYOffset)
    cached = getattr(editor, "_snap_grid_cache", None)
    if cached is None or cached[0] != signature:
        if cached is not None:
            primitives.release_static_batch(cached[1])
        offset = numpy.array((-editor.lotSizeXOffset, -editor.lotSizeYOffset), dtype=numpy.float32)
        cached = editor._snap_grid_cache = (signature,
                                          primitives.create_static_line_batch(editor.snapGrids + offset))
    if cached[1] is not None:
        _blend()
        primitives.draw_static_batches(GL_LINES, ((0, cached[1]),), editor._render_context.mvp,
                                       tint=_overlay_rgba(editor, LAYER_SNAP_GRID), texture_mode=0)
        glDisable(GL_BLEND)


def _reset_scene(editor):
    editor.texBases, editor.texOverlays, editor.building = [], [], None
    editor.buildingViewer, editor._contextBuildingDescriptors = [], []
    editor.lotFamiliesPropID, editor.lotPropDescs, editor.lotEffectDescs, editor.lotFloraDescs = [], [], [], []
    editor.props, editor.effects, editor.propViewers = [], [], []
    editor.floras, editor.floraViewers = [], []
    editor.waters, editor.lands, editor.te = [], [], []


def _step_history(editor, source, target):
    if source:
        target.append(editor._capture_lot_snapshot())
        editor._apply_lot_snapshot(source.pop())
        editor._update_undo_buttons()


def _shown_selection(editor):
    return [editor._shown_row(row) for _, _, row in _selected_pairs(editor)]


def _edit_t21_properties(editor):
    from .T21PropertiesDlg import T21PropertiesDialog

    read_only = editor._t21_is_read_only()
    reason, can_copy = editor._t21_read_only_reason() if read_only else ("", False)
    dialog = T21PropertiesDialog(editor, editor.exemplar, editor.virtualDAT, read_only=read_only,
                                 read_only_reason=reason, can_copy=can_copy)
    before = editor._capture_lot_snapshot()
    try:
        result = dialog.ShowModal()
        if dialog.copy_requested:
            wx.CallAfter(editor._on_t21_make_copy, None)
            return
        if result != wx.ID_OK or not dialog.apply_to_exemplar():
            return
    finally:
        dialog.Destroy()
    editor._push_undo(before)
    editor._t21_config_changed()


def _find_desc(editor, category_id, iid):
    category = editor.virtualDAT.categories.get(category_id)
    descriptors = category.descriptors if category is not None else ()
    return next((d for d in descriptors if d.exemplar.entry.tgi[2] == iid), None)


def _load_viewer(editor, desc, label, lighting_kind=None):
    viewer = model_viewer(desc.exemplar, editor.virtualDAT)
    if viewer is not None:
        viewer.night_state = night_state_for(desc.exemplar)
        viewer.lighting_exemplar = desc.exemplar
        if lighting_kind:
            viewer.lighting_kind = lighting_kind
        try:
            viewer.PreLoad(editor.virtualDAT, editor.s3DTexturesHolder)
        except Exception:
            logger.exception("Can't load %s model rkType=%s rktData=%s", label, hex2str(viewer.rkType),
                             "-".join(hex2str(v) for v in viewer.rktData))
    return viewer


def _load_object_model(editor, prop_id, categories, in_lot, flora):
    family = prop_id in editor.virtualDAT.categories
    desc = editor._selected_family_desc(prop_id) if family else None
    if family:
        if desc is None:
            return (None, "not found")
        name = editor.virtualDAT.categories[prop_id].Name
        if in_lot and prop_id not in editor.lotFamiliesPropID:
            editor.lotFamiliesPropID.append(prop_id)
    else:
        desc = next((d for d in (_find_desc(editor, c, prop_id) for c in categories) if d is not None), None)
        if desc is None:
            return (None, "not found")
        name = desc.name
    if in_lot:
        if flora:
            target = editor.lotFloraDescs
        else:
            target = editor.lotEffectDescs if IsEffectDesc(desc) else editor.lotPropDescs
        if desc not in target:
            target.append(desc)
    return (_load_viewer(editor, desc, "flora" if flora else "prop", "flora" if flora else None), name)


def _save_and_redraw(editor):
    editor.SaveEditorState()
    editor._invalidate_pane_cache()
    editor._request_draw()


def _build_command_bar(editor, panel):
    bar = wx.Panel(panel, -1)
    bar.SetBackgroundColour(wx.SystemSettings.GetColour(wx.SYS_COLOUR_BTNFACE))
    row = wx.BoxSizer(wx.HORIZONTAL)
    editor.lotContextLabel = wx.StaticText(bar, -1, LEXNoLotLoaded, style=wx.ST_ELLIPSIZE_END)
    editor.lotContextLabel.SetMinSize((80, -1))
    editor.lotContextLabel.SetFont(wx.Font(10, wx.FONTFAMILY_DEFAULT, wx.FONTSTYLE_NORMAL, wx.FONTWEIGHT_BOLD))
    row.Add(editor.lotContextLabel, 1, wx.ALIGN_CENTER_VERTICAL | wx.LEFT | wx.RIGHT, 10)

    def add(widget, gap=2):
        row.Add(widget, 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, gap)
        return widget

    def button(icon, tooltip, handler, hint=None, gap=2, colour=None):
        return add(editor._make_toolbar_button(bar, icon, tooltip, handler, hint, colour=colour), gap)

    def toggle(icon, tooltip, handler, colour=None, gap=2):
        widget = wx.BitmapToggleButton(bar, -1, icon_bundle(icon, LE_TOOLBAR_ICON_SIZE, colour=colour),
                                       size=LE_TOOLBAR_BUTTON_SIZE)
        widget.SetToolTip(tooltip)
        widget.Bind(wx.EVT_TOGGLEBUTTON, handler)
        return add(widget, gap)

    def mode(value, icon, handler, hint, *colours):
        colour = editor._toolbar_icon_colour(*colours) if colours else None
        editor.modeButtons[value] = toggle(icon, "%s  [%s]" % (_mode_label(value), hint), handler, colour)

    def separator():
        editor._add_toolbar_separator(bar, row)

    editor.modeButtons = {}
    mode(MODE_EDIT_BUILDING, "building-community", editor.OnModeBuilding, "B")
    mode(MODE_EDIT_PROP, "cube", editor.OnModeProp, "P", "#2563EB", "#60A5FA")
    mode(MODE_EDIT_FLORA, "trees", editor.OnModeFlora, "F", "#16A34A", "#4ADE80")
    separator()
    mode(MODE_EDIT_BASETEX, "texture", editor.OnModeBaseTex, "T", "#D97706", "#FBBF24")
    mode(MODE_EDIT_OVERTEX, "layers-intersect", editor.OnModeOverTex, "V", "#EA580C", "#FB923C")
    separator()
    mode(MODE_EDIT_TRANSIT, "route", editor.OnModeTransit, "E", "#7C3AED", "#A78BFA")
    mode(MODE_EDIT_CONSTRAINT, "droplet", editor.OnModeConstraintWater, "W", "#0284C7", "#38BDF8")
    mode(MODE_EDIT_CONSTRAINT_LAND, "mountain", editor.OnModeConstraintLand, "L", "#92400E", "#D97706")
    separator()
    button("copy", LEXToolbarDuplicate, editor.OnDuplicate, "D")
    button("trash", LEXToolbarDelete, editor.OnDelete, "Del",
           colour=editor._toolbar_icon_colour("#DC2626", "#F87171"))
    editor.snapButton = toggle("grid-dots", "%s\n%s  [S]" % (LEXToolbarSnap, LEXToolbarSnapHint),
                             editor.OnSnapButton, gap=4)

    def held(icon, handler, tooltip):
        widget, holder = editor._make_context_button(bar, icon, tooltip, handler)
        add(holder)
        return widget

    editor.alignButtons = [
        held("layout-align-" + icon, handler, "\n".join((label, LEXToolbarAlignHint) + extra))
        for icon, handler, label, extra in (
            ("left", editor.OnAlignLeft, LEXToolbarAlignLeft, ()),
            ("right", editor.OnAlignRight, LEXToolbarAlignRight, ()),
            ("center", editor.OnAlignCenterH, LEXToolbarAlignCenterH, (LEXToolbarAlignCenterShiftHint,)),
            ("top", editor.OnAlignTop, LEXToolbarAlignTop, ()),
            ("bottom", editor.OnAlignBottom, LEXToolbarAlignBottom, ()),
            ("middle", editor.OnAlignCenterV, LEXToolbarAlignCenterV, (LEXToolbarAlignCenterShiftHint,)))]
    editor.rotateButtons = [
        held("rotate-2", editor.OnRotateLeft, "%s  [Home]" % LEXToolbarRotateLeft),
        held("rotate-clockwise-2", editor.OnRotateRight, "%s  [End]" % LEXToolbarRotateRight)]
    editor.mirrorButton = held("flip-horizontal", editor.OnMirror, "%s  [M]" % LEXToolbarMirror)
    separator()
    mode(MODE_EDIT_PAN, "hand-move", editor.OnModePan, "H")
    button("cube-3d-sphere", LEXToolbarView, editor.OnCycleViewMode, "A")
    button("zoom-out", LEXToolbarZoomOut, editor.OnUnzoom, "-")
    button("zoom-in", LEXToolbarZoomIn, editor.OnZoom, "+")
    button("focus-centered", LEXToolbarFitView, editor.OnFitView, "C")
    separator()
    editor.iconBtn = button("photo", LEXIconPreviewTitle, editor.OnPreviewIcon)
    button("ruler-2", lotPropertiesButtonTooltip, editor.OnLotProperties)
    button("layers-selected", "%s\n%s" % (LEXToolbarLayers, LEXToolbarLayersHint), editor.OnLayersMenu)
    editor.contextMenuBtn, editor.contextMenuHolder = editor._make_context_button(
        bar, "pin", "%s\n%s" % (LEXContextMenu, LEXContextMenuHint), editor.OnCityContextMenu)
    add(editor.contextMenuHolder, 4)
    editor._update_context_buttons()
    editor.undoButton = button("arrow-back-up", LEXToolbarUndo, editor.OnUndo, "Ctrl+Z")
    editor.redoButton = button("arrow-forward-up", LEXToolbarRedo, editor.OnRedo, "Ctrl+Y", gap=4)
    editor.undoButton.Disable()
    editor.redoButton.Disable()
    button("device-floppy", LEXToolbarSave, editor.OnSaveLot, gap=4,
           colour=editor._toolbar_icon_colour("#2563EB", "#60A5FA"))
    outer = wx.BoxSizer(wx.VERTICAL)
    outer.Add(row, 0, wx.EXPAND | wx.TOP | wx.BOTTOM, 4)
    bar.SetSizer(outer)
    return bar


class _StaticCacheCleaner:
    """Releases an editor's static GL batches together with the renderer."""

    def __init__(self, owner):
        self._owner = weakref.ref(owner)

    def release_gl(self):
        owner = self._owner()
        if owner is not None:
            owner._release_tile_batch_cache()


class LEDropTarget(wx.DropTarget):
    """Assets dragged from the catalog onto the 2D view."""

    def __init__(self, glCanvas2D):
        wx.DropTarget.__init__(self)
        self.data = treeDnD.DropData()
        self.comp = wx.DataObjectComposite()
        self.comp.Add(self.data)
        self.SetDataObject(self.comp)
        self.glCanvas2D = glCanvas2D
        self.frame = glCanvas2D.displayer

    def _drop_point(self, x, y):
        self.glCanvas2D.SetCurrent()
        self.frame.SetMatForUnproj()
        px, py, _ = self.frame.UnProject(x, y)
        return (px, py), self.frame._exemplar_lot_size()

    def OnEnter(self, x, y, d):
        return d

    def OnLeave(self):
        pass

    def OnDrop(self, x, y):
        return True

    def OnDragOver(self, x, y, d):
        (px, py), (lot_x, lot_y) = self._drop_point(x, y)
        reach = T21_PROP_REACH * 16 if self.frame.is_t21 else 0
        return d if abs(px) <= lot_x * 8 + reach and abs(py) <= lot_y * 8 + reach else wx.DragNone

    def OnData(self, x, y, d):
        if self.GetData():
            data = self.data.getObject()
            (px, py), (lot_x, lot_y) = self._drop_point(x, y)
            self.frame.PlaceAsset(data, px / 16.0 + lot_x / 2.0, py / 16.0 + lot_y / 2.0)
        return d


class CustomStatusBar(wx.StatusBar):

    def __init__(self, parent):
        wx.StatusBar.__init__(self, parent, -1)
        self.SetFieldsCount(6)
        self.SetStatusWidths([95, 110, 80, -2, 95, -4])
        for index, text in enumerate((LEXSBDisplayMode, LEXSBDisplayMode0, LEXSBEditMode, LEXSBEditMode0,
                                      LEXSBUnderMouse, "")):
            self.SetStatusText(text, index)


class LotEditorWin(T21EditorMixin, wx.Frame):
    # A paint event can arrive before the scene is built.
    currentBuilding = 0
    buildingViewer = []
    zoomScale = [1.0 / 16.0, 1.0 / 8.0, 1.0 / 4.0, 1.0 / 2.0, 1, 2, 4, 8]
    zoomScale3D = [1 / 32.0, 1.0 / 16.0, 1.0 / 8.0, 1.0 / 4.0, 1.0 / 2.0, 1, 2, 4]
    ATC_PREVIEW_SIZE_BOOST = 1.3  # keeps the small pixel-art animations readable beside S3D props

    # Playback advances by elapsed real time, so a slow lot drops frames instead of slowing the clock.
    PLAYBACK_INTERVAL_MS = 25
    PLAYBACK_TIME_MIN_PER_SEC = 200.0
    PLAYBACK_BOTH_MIN_PER_SEC = 2400.0
    PLAYBACK_DAYS_PER_SEC = 40.0
    PLAYBACK_MAX_FRAME_SECONDS = 0.25
    STATE_SAVE_DEBOUNCE_MS = 500
    LOOP_MODE_TIME, LOOP_MODE_DATE, LOOP_MODE_BOTH = 0, 1, 2
    CONTEXT_AMBIENT_INTERVAL_MS = 33
    FPS_INTERVAL_MS = 16

    # From the Maxis shadow settings exemplar 6534284A-A9189CF0-00000001.
    SHADOW_COLOR = (0.08, 0.06, 0.23)
    SHADOW_STRENGTH = 0.4
    SHADOW_SUN_AZIMUTH = 67.5
    SHADOW_SUN_PITCH = 45.0
    SHADOW_AZIMUTH_OFFSET = 45.0  # makes shadows lie about horizontal on screen, as in the game
    SHADOW_PROJECTOR_YAW = -90.0  # the game's quarter turn of a model before it projects the shadow
    # Strong enough that the decal beats float rounding against the coplanar lot base in every view.
    SHADOW_DEPTH_BIAS_FACTOR = -2.0
    SHADOW_DEPTH_BIAS_UNITS = -8.0

    _MODE_TO_CATALOG_KIND = {MODE_EDIT_PROP: "props", MODE_EDIT_BASETEX: "base_textures",
                             MODE_EDIT_OVERTEX: "overlay_textures", MODE_EDIT_FLORA: "flora"}
    _SHORTCUTS = {
        ord("a"): "OnCycleViewMode", wx.WXK_PAGEUP: "OnRotateViewRight", wx.WXK_PAGEDOWN: "OnRotateViewLeft",
        wx.WXK_END: "OnRotateRight", wx.WXK_HOME: "OnRotateLeft", ord("p"): "OnModeProp", ord("+"): "OnZoom",
        ord("="): "OnZoom", wx.WXK_NUMPAD_ADD: "OnZoom", ord("-"): "OnUnzoom", ord("_"): "OnUnzoom",
        wx.WXK_NUMPAD_SUBTRACT: "OnUnzoom", ord("h"): "OnModePan", ord("b"): "OnModeBuilding",
        ord("t"): "OnModeBaseTex", ord("v"): "OnModeOverTex", ord("f"): "OnModeFlora", ord("e"): "OnModeTransit",
        ord("w"): "OnModeConstraintWater", ord("l"): "OnModeConstraintLand", ord("n"): "OnCycleFamily",
        ord("g"): "OnCycleDisplayMode", ord("m"): "OnMirror", ord("d"): "OnDuplicate", ord("s"): "OnToggleSnap",
        ord("c"): "OnFitView", 4: "OnDuplicate", wx.WXK_DELETE: "OnDelete", wx.WXK_BACK: "OnDelete",
        1: "OnSelectAll", 6: "OnFocusAssetSearch", wx.WXK_LEFT: "OnKeyMove", wx.WXK_UP: "OnKeyMove",
        wx.WXK_RIGHT: "OnKeyMove", wx.WXK_DOWN: "OnKeyMove", 19: "OnSaveLot", 26: "OnUndo", 25: "OnRedo",
        **{ord("1") + i: "OnSetZoom%d" % (i + 1) for i in range(8)},
        **{wx.WXK_NUMPAD1 + i: "OnSetZoom%d" % (i + 1) for i in range(8)}}
    # Ctrl+R/B/L/T align to that side as seen; the value is the side's place in the clockwise order.
    _ALIGN_KEYS = {18: 0, 2: 1, 12: 2, 20: 3}

    @staticmethod
    def atc_world_scale(zoom):
        """Metres per sprite pixel: ATC art is drawn at 1 << zoom pixels per metre."""
        return LotEditorWin.ATC_PREVIEW_SIZE_BOOST / (1 << zoom)

    def __init__(self, parent, ID, title, size):
        wx.Frame.__init__(self, parent, ID, title, size=size, style=wx.DEFAULT_FRAME_STYLE)
        UITheme.apply_app_icon(self)
        self.descPage = parent
        self.dragQuad = self._plop_asset = self.LETools = None
        self.dragSelect = False
        self.newIds, self.selected, self.quadSelected, self.highlighted = [], [], [], []
        self._plop_orientation, self._plop_mirror = 2, False
        self.sb = CustomStatusBar(self)
        self.SetStatusBar(self.sb)
        panel = wx.Panel(self, -1)
        self.lotOverTextures, self.lotBaseTextures, self.lotFamiliesPropID = [], [], []
        self.lotPropDescs, self.lotEffectDescs, self.lotFloraDescs = [], [], []
        self.familyVariations, self._family_members_cache = {}, {}
        self.modeDisplay, self.modeEdit = MODE_DISPLAY_FULL, MODE_EDIT_PAN
        self.transitDefaults = dict(DEFAULT_TRANSIT_SETTINGS)
        canvas = self.glCanvas2D = MyCanvasBase(panel, size=(800, 400))
        canvas.SetWindowStyle(canvas.GetWindowStyleFlag() | wx.WANTS_CHARS)
        canvas.displayer = self
        canvas.SetDropTarget(LEDropTarget(canvas))
        self.s3DTexturesHolder = S3DTexturesHolder(canvas)
        self.s3d_shader_program = self.s3d_shadow_program = None
        self.SetCursor(wx.Cursor(wx.CURSOR_HAND))
        self.zoom2D = self.zoom3D = 3
        self.viewScale2D = self.viewScale3D = 1.0  # on top of the zoom level, for Fit view
        self.rotation2D = self.rotation3D = 0
        self._activePane = "3d"
        self.panel = 3  # 1: 3D, 2: 2D, 3: both
        self._contextNonce = None
        self._init_t21_state()
        self._build_workbench(panel)
        self.posx, self.posy, self.posz = 0, 0, 10
        self.Bind(wx.EVT_CLOSE, self.OnCloseWindow)
        self.Bind(wx.EVT_CHAR_HOOK, self._OnCharHook)
        for event, handler in ((wx.EVT_CHAR, self._OnChar), (wx.EVT_MOTION, self.OnMouseMotion),
                               (wx.EVT_LEFT_DOWN, self.OnMouseDown), (wx.EVT_LEFT_DCLICK, self._on_t21_dclick),
                               (wx.EVT_LEFT_UP, self.OnMouseUp), (wx.EVT_MOUSEWHEEL, self.OnMouseWheel)):
            canvas.Bind(event, handler)
        self.snapSize, self.currentSnapSize = 0, 4
        self._context_cache_key = self._context_scene = self._context_mesh = None
        self._context_tint_key = self._context_tinted = self._context_ambient_mesh = None
        self._context_generation_ms = 0.0
        self._contextBuildingDescriptors = []
        self._icon_render = self._drag_undo_pending = self._drag_blocked = False
        self._texDragTile = None
        self._undo_stack, self._redo_stack = [], []
        self._sc4path_cache = {}
        self._temporal_cache, self._temporal_cache_key = {}, None
        self._lighting_state_cache, self._lighting_state_cache_key = {}, None
        self._prelit_cache = {}
        self._pane_cache_target = self._pane_cache_pane = self._pane_cache_key = None

    # workbench

    def _make_toolbar_button(self, parent, icon, tooltip, handler, hint=None, size=LE_TOOLBAR_BUTTON_SIZE, colour=None):
        tip = tooltip if hint is None else "%s  [%s]" % (tooltip, hint)
        button = icon_button(parent, icon, tip, LE_TOOLBAR_ICON_SIZE, size, colour=colour)
        button.Bind(wx.EVT_BUTTON, handler)
        return button

    @staticmethod
    def _toolbar_icon_colour(light_hex, dark_hex):
        return dark_hex if UITheme.is_dark() else light_hex

    @staticmethod
    def _add_toolbar_separator(parent, sizer):
        line = wx.StaticLine(parent, -1, style=wx.LI_VERTICAL, size=(-1, 22))
        sizer.Add(line, 0, wx.ALIGN_CENTER_VERTICAL | wx.LEFT | wx.RIGHT, 6)

    def _make_context_button(self, parent, icon, tooltip, handler):
        """(button, holder): the holder shows the tooltip while the button is disabled."""
        holder = wx.Panel(parent, -1)
        button = self._make_toolbar_button(holder, icon, tooltip, handler)
        holder.SetToolTip(tooltip)
        sizer = wx.BoxSizer(wx.VERTICAL)
        sizer.Add(button, 0)
        holder.SetSizerAndFit(sizer)
        return button, holder

    def _build_workbench(self, panel):
        settings = load_lot_editor()
        for name, value in read_editor_settings(settings).items():
            setattr(self, name, value)
        self._fps_last_frame = self._fps_smoothed = None
        self.lightingProfiles = lighting_profiles()
        _use_lighting_profile(self, settings.get("LightingProfile", "maxis"))
        self._apply_preview_night_mode()
        self._layer_menu_ids = {}
        root = wx.BoxSizer(wx.VERTICAL)
        root.Add(_build_command_bar(self, panel), 0, wx.EXPAND)
        self.t21ReadOnlyBar = self._build_t21_read_only_bar(panel)
        self.t21Bar = self._build_t21_bar(panel)
        for bar in (self.t21ReadOnlyBar, self.t21Bar):
            bar.Hide()
            root.Add(bar, 0, wx.EXPAND)
        style = wx.CLIP_CHILDREN | wx.SP_LIVE_UPDATE | wx.SP_3D
        self.mainSplitter = wx.SplitterWindow(panel, -1, style=style)
        self.rightSplitter = wx.SplitterWindow(self.mainSplitter, -1, style=style)
        self.assetBrowser = LEAssetBrowserPanel(self.mainSplitter, self)
        view = self.viewportPanel = wx.Panel(self.rightSplitter, -1)
        self.glCanvas2D.Reparent(view)
        sizer = wx.BoxSizer(wx.VERTICAL)
        self.temporalBar = self._build_temporal_bar(view)
        sizer.Add(self.temporalBar, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.TOP, 6)
        sizer.Add(wx.StaticLine(view, -1, style=wx.LI_HORIZONTAL), 0, wx.EXPAND | wx.LEFT | wx.RIGHT, 6)
        self.paneActionBar = self._build_pane_action_bar(view)
        sizer.Add(self.paneActionBar, 0, wx.EXPAND | wx.LEFT | wx.RIGHT, 6)
        sizer.Add(self.glCanvas2D, 1, wx.EXPAND | wx.ALL, 6)
        view.SetSizer(sizer)
        self.inspector = LEInspectorPanel(self.rightSplitter, self)
        self.t21Panel = self._build_t21_panel(self.inspector)
        self.t21Panel.Hide()
        self.inspector.GetSizer().Insert(0, self.t21Panel, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.TOP, 6)
        self.rightSplitter.SetMinimumPaneSize(220)
        self.mainSplitter.SetMinimumPaneSize(260)
        self._apply_workbench_layout(browser_width=int(settings.get("BrowserWidth", 330)),
                                     inspector_width=int(settings.get("InspectorWidth", 280)))
        root.Add(self.mainSplitter, 1, wx.EXPAND)
        panel.SetSizer(root)
        self._sync_mode_buttons()
        self._sync_pane_action_bar()
        self.Maximize(True)

    def _apply_workbench_layout(self, browser_width=None, inspector_width=None):
        """[Catalog | Viewport | Inspector], mirrored when the catalog is on the right."""
        right = self.catalogOnRight
        if browser_width is None:
            browser_width = 330
            if self.mainSplitter.IsSplit():
                sash = self.mainSplitter.GetSashPosition()
                browser_width = max(260, sash if right else self.mainSplitter.GetClientSize()[0] - sash)
        if inspector_width is None:
            inspector_width = 280
            if self.rightSplitter.IsSplit():
                sash = self.rightSplitter.GetSashPosition()
                inspector_width = max(220, self.rightSplitter.GetClientSize()[0] - sash if right else sash)
        for splitter in (self.mainSplitter, self.rightSplitter):
            if splitter.IsSplit():
                splitter.Unsplit()
        if right:
            self.rightSplitter.SplitVertically(self.inspector, self.viewportPanel, inspector_width)
            self.mainSplitter.SplitVertically(self.rightSplitter, self.assetBrowser, -browser_width)
        else:
            self.rightSplitter.SplitVertically(self.viewportPanel, self.inspector, -inspector_width)
            self.mainSplitter.SplitVertically(self.assetBrowser, self.rightSplitter, browser_width)
        self.rightSplitter.SetSashGravity(0.0 if right else 1.0)
        self.mainSplitter.SetSashGravity(1.0 if right else 0.0)
        for widget in (self.assetBrowser, self.viewportPanel, self.inspector, self.rightSplitter):
            widget.Show(True)
        self.mainSplitter.Layout()

    def _pane_rect(self, pane, total_width):
        """(x, width) of the '2d' or '3d' pane in client pixels, or None when hidden."""
        if self.panel == 3:
            if pane not in ("2d", "3d"):
                return None
            half = total_width // 2
            left = (pane == "2d") == bool(getattr(self, "swap2D3D", False))
            return (0 if left else half, half)
        return (0, total_width) if pane == {1: "3d", 2: "2d"}.get(self.panel) else None

    def _pane_at_x(self, x, total_width):
        if self.panel in (1, 2):
            return "3d" if self.panel == 1 else "2d"
        swapped = bool(getattr(self, "swap2D3D", False))
        return "2d" if (x < total_width // 2) == swapped else "3d"

    def _build_temporal_bar(self, parent):
        bar = wx.Panel(parent, -1)
        bar.SetBackgroundColour(wx.SystemSettings.GetColour(wx.SYS_COLOUR_BTNFACE))
        row = wx.BoxSizer(wx.HORIZONTAL)

        def add(widget, gap, proportion=0):
            row.Add(widget, proportion, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, gap)
            return widget

        def label(text, gap=4):
            add(wx.StaticText(bar, -1, text), gap)

        row.AddSpacer(8)
        label(LEXTemporalPreview, 8)
        label(LEXLightingProfile)
        self._lightingProfileIds = [p.profile_id for p in self.lightingProfiles]
        self.lightingProfileCtrl = add(wx.Choice(bar, -1, choices=[p.display_name for p in self.lightingProfiles]), 10)
        self.lightingProfileCtrl.SetSelection(self._lightingProfileIds.index(self.lightingProfileId))
        label(LEXTemporalDayField)
        self.previewDayCtrl = add(
            wx.SpinCtrl(bar, -1, min=1, max=31, initial=self.previewDate.day, size=(56, -1)), 8)
        label(LEXTemporalMonthField)
        self.previewMonthCtrl = add(wx.Choice(bar, -1, choices=[
            LEXMonthJan, LEXMonthFeb, LEXMonthMar, LEXMonthApr, LEXMonthMay, LEXMonthJun, LEXMonthJul,
            LEXMonthAug, LEXMonthSep, LEXMonthOct, LEXMonthNov, LEXMonthDec]), 10)
        self.previewMonthCtrl.SetSelection(self.previewDate.month - 1)
        self.previewTimeSlider = add(wx.Slider(bar, -1, self.previewMinutes, 0, 1439, size=(100, -1)), 6, 1)
        self.previewPlayButton = add(icon_button(
            bar, "player-play", LEXTemporalPlay, LE_TOOLBAR_ICON_SIZE, LE_TOOLBAR_BUTTON_SIZE), 4)
        self.previewLoopModeCtrl = add(wx.Choice(bar, -1, choices=[LEXLoopTime, LEXLoopDate, LEXLoopTimeDate]), 6)
        self.previewLoopModeCtrl.SetSelection(0)
        self.previewLoopModeCtrl.SetToolTip(LEXTemporalLoop)
        self.previewTimeLabel = add(wx.StaticText(bar, -1, ""), 12)
        self.previewTimeLabel.SetMinSize((88, -1))
        self.showInactiveCheck = add(wx.CheckBox(bar, -1, LEXTemporalShowInactive), 8)
        self.showInactiveCheck.SetValue(self.showInactiveProps)
        outer = wx.BoxSizer(wx.VERTICAL)
        outer.Add(row, 0, wx.EXPAND | wx.TOP | wx.BOTTOM, 4)
        bar.SetSizer(outer)
        self._updatingTemporalControls = False
        for widget, event in ((self.previewMonthCtrl, wx.EVT_CHOICE), (self.previewDayCtrl, wx.EVT_SPINCTRL),
                              (self.previewDayCtrl, wx.EVT_TEXT), (self.previewTimeSlider, wx.EVT_SLIDER),
                              (self.showInactiveCheck, wx.EVT_CHECKBOX)):
            widget.Bind(event, self.OnTemporalChange)
        self.lightingProfileCtrl.Bind(wx.EVT_CHOICE, self.OnLightingProfileChange)
        self.previewPlayButton.Bind(wx.EVT_BUTTON, self.OnTogglePlayback)

        def timer(handler):
            new = wx.Timer(self)
            self.Bind(wx.EVT_TIMER, handler, new)
            return new

        self.previewPlayTimer = timer(self.OnPlaybackTick)
        self.contextAmbientTimer = timer(self.OnContextAmbientTick)
        self._update_context_ambient_timer()
        self.fpsTimer = timer(self.OnFpsTick)
        self._update_fps_timer()
        self._stateSaveTimer = timer(self._on_state_save_timer)  # coalesces writes while a slider is dragged
        self._update_temporal_controls()
        return bar

    def _build_pane_action_bar(self, parent):
        """Rotate, zoom and fit of each pane, with the pane swaps between them."""
        bar = wx.Panel(parent, -1)
        bar.SetBackgroundColour(wx.SystemSettings.GetColour(wx.SYS_COLOUR_BTNFACE))

        def panel_with_row():
            panel = wx.Panel(bar, -1)
            panel.SetBackgroundColour(bar.GetBackgroundColour())
            row = wx.BoxSizer(wx.HORIZONTAL)
            panel.SetSizer(row)
            return panel, row

        self._paneClusterPanels, self._paneClusterItems = {}, {}
        for pane, label in (("3d", LEXPaneCluster3D), ("2d", LEXPaneCluster2D)):
            cluster, row = panel_with_row()
            self._paneClusterPanels[pane] = cluster
            items = self._paneClusterItems[pane] = [wx.StaticText(cluster, -1, label)]
            row.Add(items[0], 0, wx.ALIGN_CENTER_VERTICAL | wx.LEFT | wx.RIGHT, 6)
            for icon, tooltip, method, args, hint in (
                    ("rotate-2", LEXPaneRotateLeft, self._rotate_pane, (-1,), "Shift+PgDn"),
                    ("rotate-clockwise-2", LEXPaneRotateRight, self._rotate_pane, (1,), "Shift+PgUp"),
                    ("zoom-out", LEXPaneZoomOut, self._zoom_pane, (-1,), "Shift+-"),
                    ("zoom-in", LEXPaneZoomIn, self._zoom_pane, (1,), "Shift++"),
                    ("focus-centered", LEXPaneFitView, self._fit_pane, (), "Shift+C")):
                button = self._make_toolbar_button(
                    cluster, icon, tooltip, lambda _e, m=method, a=(pane, *args): m(*a), hint)
                row.Add(button, 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 2)
                items.append(button)
        center, row = panel_with_row()
        self._paneCenterPanel = center
        self.swapPanesBtn = self._make_toolbar_button(center, "flip-horizontal", LEXPaneSwap2D3D, self.OnSwap2D3D)
        self.catalogSideBtn = self._make_toolbar_button(
            center, "layout-align-left" if self.catalogOnRight else "layout-align-right", LEXPaneCatalogSide,
            self.OnToggleCatalogSide)
        row.Add(self.swapPanesBtn, 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 2)
        row.Add(self.catalogSideBtn, 0, wx.ALIGN_CENTER_VERTICAL)
        self._paneBarSizer = wx.BoxSizer(wx.HORIZONTAL)
        outer = wx.BoxSizer(wx.VERTICAL)
        outer.Add(self._paneBarSizer, 0, wx.EXPAND | wx.TOP | wx.BOTTOM, 4)
        bar.SetSizer(outer)
        return bar

    def OnSwap2D3D(self, event=None):
        self.swap2D3D = not self.swap2D3D
        self._pane_cache_key = None
        self._sync_pane_action_bar()
        self.glCanvas2D.Refresh(False)

    def OnToggleCatalogSide(self, event=None):
        self.catalogOnRight = not self.catalogOnRight
        if getattr(self, "catalogSideBtn", None) is not None:
            icon = "layout-align-left" if self.catalogOnRight else "layout-align-right"
            self.catalogSideBtn.SetBitmap(icon_bundle(icon, LE_TOOLBAR_ICON_SIZE))
        self._apply_workbench_layout()
        self._pane_cache_key = None
        self.glCanvas2D.Refresh(False)

    def _update_context_buttons(self):
        if getattr(self, "contextMenuBtn", None) is None:
            return
        loaded = hasattr(self, "exemplar")
        self.contextMenuBtn.Enable(loaded)
        if not loaded:
            return
        styles = dict(_context_style_choices())
        levels = {"off": LEXContextOff, "low": LEXContextLow, "medium": LEXContextMedium, "high": LEXContextHigh}
        automatic = "%s → %%s" % LEXContextAutomatic
        style = self._infer_context_style() if self.contextStyle == "auto" else self.contextStyle
        style_text = styles.get(style, LEXContextStyleMixed)
        if self.contextStyle == "auto":
            style_text = automatic % style_text
        density = self._infer_context_levels()[0] if self.contextDensity == "auto" else self.contextDensity
        density_text = levels.get(density, LEXContextMedium)
        if self.contextDensity == "auto":
            density_text = automatic % density_text
        tooltip = "%s\n%s" % (LEXContextMenuHint, LEXContextStatus % (
            style_text, density_text, levels.get(self.contextTraffic, LEXContextMedium)))
        self.contextMenuBtn.SetToolTip(tooltip)
        if getattr(self, "contextMenuHolder", None) is not None:
            self.contextMenuHolder.SetToolTip(tooltip)

    def _sync_pane_action_bar(self):
        visible = {1: ("3d",), 2: ("2d",)}.get(self.panel, ("3d", "2d"))
        first, second = ("2d", "3d") if self.swap2D3D else ("3d", "2d")
        row = self._paneBarSizer
        row.Clear(False)
        for pane in (first, second):
            self._paneClusterPanels[pane].Show(pane in visible)
        self.swapPanesBtn.Enable(self.panel == 3)
        row.Add(self._paneClusterPanels[first], 0, wx.ALIGN_CENTER_VERTICAL)
        row.AddStretchSpacer(1)
        row.Add(self._paneCenterPanel, 0, wx.ALIGN_CENTER_VERTICAL | wx.LEFT | wx.RIGHT, 4)
        row.AddStretchSpacer(1)
        row.Add(self._paneClusterPanels[second], 0, wx.ALIGN_CENTER_VERTICAL)
        self.paneActionBar.Layout()

    # timers and preview clock

    def _update_fps_timer(self):
        timer = getattr(self, "fpsTimer", None)
        if timer is None:
            return
        active = bool(getattr(self, "showFps", False)) and hasattr(self, "exemplar")
        if active and not timer.IsRunning():
            timer.Start(self.FPS_INTERVAL_MS)
        elif not active and timer.IsRunning():
            timer.Stop()

    def OnFpsTick(self, event=None):
        if getattr(self, "showFps", False) and hasattr(self, "exemplar") and self.IsShownOnScreen():
            self._request_draw()

    def _update_context_ambient_timer(self):
        timer = getattr(self, "contextAmbientTimer", None)
        if timer is None:
            return
        active = (hasattr(self, "exemplar") and self._is_layer_visible("3d", LAYER_CITY_CONTEXT)
                  and (self.contextTraffic != "off" or self.contextPedestrians != "off"))
        if active and not timer.IsRunning():
            timer.Start(self.CONTEXT_AMBIENT_INTERVAL_MS)
        elif not active and timer.IsRunning():
            timer.Stop()

    def OnContextAmbientTick(self, event=None):
        if hasattr(self, "exemplar") and self._is_layer_visible("3d", LAYER_CITY_CONTEXT) and self.IsShownOnScreen():
            self._request_draw(ambient=True)

    def OnTogglePlayback(self, event=None):
        if self.previewPlayTimer.IsRunning():
            self._stop_playback()
            return
        _show_play_button(self, True)
        self._playback_last_time = time.perf_counter()
        self._playback_min_accum = self._playback_day_accum = 0.0
        self.previewPlayTimer.Start(self.PLAYBACK_INTERVAL_MS)

    def _stop_playback(self):
        was_running = self.previewPlayTimer.IsRunning()
        if was_running:
            self.previewPlayTimer.Stop()
        _show_play_button(self, False)
        if was_running:  # playback frames do not save
            self.SaveEditorState()

    def OnPlaybackTick(self, event=None):
        now = time.perf_counter()
        elapsed = min(max(now - self._playback_last_time, 0.0), self.PLAYBACK_MAX_FRAME_SECONDS)
        self._playback_last_time = now
        mode = self.previewLoopModeCtrl.GetSelection()
        if mode == self.LOOP_MODE_DATE:
            self._playback_day_accum += elapsed * self.PLAYBACK_DAYS_PER_SEC
            days = int(self._playback_day_accum)
            if days:
                self._playback_day_accum -= days
                self._advance_date(days)
            return
        both = mode == self.LOOP_MODE_BOTH
        self._playback_min_accum += elapsed * (self.PLAYBACK_BOTH_MIN_PER_SEC if both
                                               else self.PLAYBACK_TIME_MIN_PER_SEC)
        step = int(self._playback_min_accum)
        if step <= 0:
            return
        self._playback_min_accum -= step
        days, self.previewMinutes = divmod(self.previewMinutes + step, 1440)
        self.previewTimeSlider.SetValue(self.previewMinutes)
        if both and days:
            self._advance_date(days)
        else:
            self._apply_temporal_state(persist=False, full_inspector=False)

    def _advance_date(self, days=1):
        month, day = advance_date(self.previewDate.month, self.previewDate.day, days)
        self._updatingTemporalControls = True
        try:
            self.previewMonthCtrl.SetSelection(month - 1)
            self.previewDayCtrl.SetRange(1, calendar.monthrange(1, month)[1])
            self.previewDayCtrl.SetValue(day)
            self.previewDate = clamp_date(month, day)
        finally:
            self._updatingTemporalControls = False
        playing = self.previewPlayTimer.IsRunning()
        self._apply_temporal_state(persist=not playing, full_inspector=not playing)

    def _update_temporal_controls(self):
        if not hasattr(self, "previewTimeLabel"):
            return
        phase = LEXTemporalNight if self.nightMode else LEXTemporalDay
        self.previewTimeLabel.SetLabel("%02d:%02d  %s" % (*divmod(self.previewMinutes, 60), phase))
        self.previewDayCtrl.SetRange(1, self._days_in_preview_month())

    def _days_in_preview_month(self):
        return calendar.monthrange(self.previewDate.year, self.previewDate.month)[1]

    def OnTemporalChange(self, event=None):
        if getattr(self, "_updatingTemporalControls", False):
            return
        self._updatingTemporalControls = True
        try:
            day = self.previewDayCtrl.GetValue()
            self.previewDate = clamp_date(self.previewMonthCtrl.GetSelection() + 1, day)
            if day != self.previewDate.day:
                self.previewDayCtrl.SetValue(self.previewDate.day)
            self.previewMinutes = self.previewTimeSlider.GetValue()
            self.showInactiveProps = self.showInactiveCheck.GetValue()
            self._apply_temporal_state(persist=True, full_inspector=True)
        finally:
            self._updatingTemporalControls = False

    def _apply_temporal_state(self, persist=True, full_inspector=True):
        """Show the preview date and time; playback skips the save and the inspector."""
        self._apply_preview_night_mode()
        if hasattr(self, "exemplar"):
            self._rebuild_city_context()  # the season is part of its cache key
        self._update_temporal_controls()
        if persist:
            self._schedule_state_save()
        if full_inspector or self.selected:
            self.UpdateSelectionInspector()
        self._request_draw()

    def _schedule_state_save(self):
        timer = getattr(self, "_stateSaveTimer", None)
        if timer is None:
            self.SaveEditorState()
        else:
            timer.StartOnce(self.STATE_SAVE_DEBOUNCE_MS)

    def _on_state_save_timer(self, event):
        self.SaveEditorState()

    def OnLightingProfileChange(self, event=None):
        selection = self.lightingProfileCtrl.GetSelection()
        if not 0 <= selection < len(self._lightingProfileIds):
            return
        _use_lighting_profile(self, self._lightingProfileIds[selection])
        self._apply_preview_night_mode()
        self._update_temporal_controls()
        self.SaveEditorState()
        self._request_draw()

    def _apply_preview_night_mode(self):
        self.clockNightMode = is_night(self.previewMinutes, self.nightBegin, self.nightEnd)
        profile = getattr(self, "lightingProfile", None)
        self.nightMode = (self.clockNightMode if profile is None
                          else profile.is_graphical_night(self.previewMinutes, self.previewDate.month))
        if getattr(self, "s3DTexturesHolder", None) is not None:
            self.s3DTexturesHolder.SetNightMode(self.nightMode)

    # settings and layers

    def _editor_state(self):
        state = {}
        if hasattr(self, "assetBrowser"):
            state.update(self.assetBrowser.GetState())
        on_right = getattr(self, "catalogOnRight", False)
        if hasattr(self, "mainSplitter"):
            sash = self.mainSplitter.GetSashPosition()
            width = self.mainSplitter.GetClientSize()[0]
            state["BrowserWidth"] = max(260, int(width - sash if on_right else sash))
        if hasattr(self, "rightSplitter"):
            sash = self.rightSplitter.GetSashPosition()
            width = self.rightSplitter.GetClientSize()[0]
            state["InspectorWidth"] = max(220, int(sash if on_right else width - sash))
        state.update(editor_state(self))
        return state

    def SaveEditorState(self):
        try:
            save_lot_editor(self._editor_state())
        except Exception:
            logger.exception("Failed to save LotEditor state")

    def _default_visible_layers(self, view=None):
        return default_layers(view)

    def _load_visible_layers(self, settings, view):
        return load_layers(settings, view)

    def _is_layer_visible(self, view, key):
        layers = getattr(self, "visibleLayers3D" if view == "3d" else "visibleLayers2D", None)
        return bool((default_layers() if layers is None else layers).get(key, True))

    def _sc4paths_visible(self, view):
        return bool(self.modeDisplay & MODE_TE_ONLY) and self._is_layer_visible(view, LAYER_SC4PATHS)

    def _lot_objects_visible(self, view, kind):
        """Whether props (kind 1) or flora (kind 4) show; the display mode applies in 2D only."""
        mode, layer = (MODE_FLORA_ONLY, LAYER_FLORA) if kind == 4 else (MODE_PROP_ONLY, LAYER_PROPS)
        return (view == "3d" or bool(self.modeDisplay & mode)) and self._is_layer_visible(view, layer)

    # lot information

    def _exemplar_lot_size(self):
        """In tiles; a T21 is 1x1."""
        if self.is_t21:
            return (1, 1)
        if hasattr(self, "exemplar"):
            size = self.exemplar.GetProp(LOT_SIZE_PROP)
            if size is not None and len(size) >= 2:
                return (int(size[0]), int(size[1]))
        return (int(getattr(self, "lotSizeX", 1) or 1), int(getattr(self, "lotSizeY", 1) or 1))

    def _update_lot_context(self):
        label = self.lotContextLabel
        if not hasattr(self, "exemplar"):
            label.SetLabel(LEXNoLotLoaded)
            return
        if self.is_t21 and self._t21_cfg is not None:
            text = self._t21_context_text()
            label.SetLabel(text)
            label.SetToolTip(text)
            return
        label.SetToolTip(None)
        iid = hex2str(self.exemplar.entry.tgi[2])
        try:
            name = self.exemplar.GetProp(32)[0]
        except Exception:
            name = None
        try:
            size = "%dx%d" % self._exemplar_lot_size()
        except Exception:
            size = "?x?"
        label.SetLabel("%s   %s   %s" % (name or iid, iid, size))

    # city context

    def _context_category_membership(self, root_ids):
        categories = getattr(getattr(self, "virtualDAT", None), "categories", {})
        buildings = getattr(self, "_contextBuildingDescriptors", ())
        return any(desc in getattr(categories.get(root), "descriptors", ())
                   for root in root_ids for desc in buildings)

    def _infer_context_style(self):
        return infer_context_style(
            self.exemplar.GetProp(0x88EDC796) or (),
            [values[0] for values in _building_values(self, 0x27812833)],
            park=self._context_category_membership((0x8C8FBC47,)),
            civic=self._context_category_membership((0x2C8FBC37, 0xCCB23662, 0x2CB2368C, 0x6CB236A7)))

    def _infer_context_levels(self):
        return infer_context_levels([values[0] for values in _building_values(self, 0x27812837)],
                                    list(_building_values(self, 0x27812810)))

    def _context_inputs(self):
        lot = self.exemplar.GetProp(LOT_SIZE_PROP) or (self.lotSizeX, self.lotSizeY)
        width, depth = int(lot[0]), int(lot[1])
        flags = self.exemplar.GetProp(0x4A4A88F0)
        edges = road_edges_from_flags(flags[0] if flags else None)
        style = self._infer_context_style()
        if self.contextStyle != "auto":
            style = self.contextStyle
        season = season_for_month(getattr(getattr(self, "previewDate", None), "month", 7))
        if self.contextSeason != "auto":
            season = self.contextSeason
        density, height = self._infer_context_levels()
        if self.contextDensity != "auto":
            density = self.contextDensity
        if self.contextHeight != "auto":
            height = self.contextHeight
        tgi = tuple(self.exemplar.entry.tgi)
        key = (tgi, width, depth, tuple(sorted(edges)), style, season, density, height, self.contextDetail,
               self.contextVerticalScale, self._contextNonce)
        return key, width, depth, edges, style, season, density, height, context_seed(tgi, self._contextNonce)

    def _rebuild_city_context(self):
        """Regenerate the neighbourhood only when its inputs changed."""
        if not hasattr(self, "exemplar"):
            return
        try:
            key, width, depth, edges, style, season, density, height, seed = self._context_inputs()
            if key == self._context_cache_key and self._context_mesh is not None:
                return
            started = time.perf_counter()
            scene = generate_city_context(width, depth, edges, style, seed, season, density=density, height=height,
                                          detail=self.contextDetail, vertical_scale=self.contextVerticalScale)
            mesh = build_context_mesh(scene)
        except Exception:
            logger.exception("Failed to generate city context")
            self._context_cache_key = self._context_scene = self._context_mesh = None
            return
        elapsed = self._context_generation_ms = (time.perf_counter() - started) * 1000.0
        self._context_cache_key, self._context_scene, self._context_mesh = key, scene, mesh
        self._context_tint_key = self._context_tinted = self._context_ambient_mesh = None
        self._invalidate_pane_cache()
        logger.debug("City context generated in %.1f ms: %s, vertices=%d, batches=%d", elapsed, scene_stats(scene),
                     mesh.vertex_count, 1 + bool(len(mesh.detail_vertices)))

    def _tinted_context_vertices(self):
        """(base, detail) vertices lit for the current light; cached."""
        state = self._lot_lighting_state(None)
        profile = getattr(self, "lightingProfile", None)
        values = (state.get(name) for name in (
            "use_environment_map", "environment_color", "global_color", "ambient_color", "sun_dir", "sun_color",
            "sky_dir", "sky_color", "terrain_shadow_amount"))
        key = (id(profile),) + tuple(
            tuple(round(float(c), 4) for c in value) if isinstance(value, (tuple, list)) else value
            for value in values)
        if key != self._context_tint_key:
            mesh = self._context_mesh
            self._context_tinted = tuple(
                light_context_vertices(vertices, normals, state, profile)
                for vertices, normals in ((mesh.vertices, mesh.normals), (mesh.detail_vertices, mesh.detail_normals)))
            self._context_tint_key = key
        return self._context_tinted

    def _context_fade(self, shadow=False):
        """Fade argument of the primitive renderer: (mode, centre, radii, opacity, style) or None."""
        mode = getattr(self, "contextVisibilityMode", "lens")
        if mode not in ("ghost", "lens"):
            return None
        coverage = max(0.0, min(1.0, float(getattr(self, "contextFadeOpacity", 0.20))))
        style = {"smooth": 0, "fine": 1, "ordered": 2, "cutaway": 3}.get(
            getattr(self, "contextFadeStyle", "smooth"), 0)
        if shadow and style == 0:
            style = 3  # blending cannot affect the colour-masked stencil pass
        if mode == "ghost":
            return 2, (0.0, 0.0), (0.0, 0.0), coverage, style
        canvas = self.glCanvas2D
        width, height = canvas.GetClientSize()
        x, y = float(getattr(canvas, "mouseX", -1)), float(getattr(canvas, "mouseY", -1))
        rect = LotEditorWin._pane_rect(self, "3d", width)
        if rect is None or not (rect[0] <= x < rect[0] + rect[1] and 0.0 <= y < height):
            return None
        scale = float(canvas.GetContentScaleFactor())
        radius = float(getattr(self, "contextLensRadius", 140)) * scale
        return 1, (x * scale, (height - y) * scale), (radius * 0.70, radius), coverage, style

    @staticmethod
    def _draw_context_vertices(renderer, vertices, mvp, fade):
        smooth = fade is not None and fade[4] == 0
        if smooth and fade[0] == 1:
            # Opaque outside the lens, with no context depth inside it, so the lot shows through without an edge.
            glDisable(GL_BLEND)
            glDepthMask(GL_TRUE)
            renderer.draw_interleaved(GL_TRIANGLES, vertices, mvp, fade=(4, fade[1], fade[2], 1.0, 0))
        if smooth:
            _blend()
            glDepthMask(GL_FALSE)
        else:
            glDisable(GL_BLEND)
            glDepthMask(GL_TRUE)
        renderer.draw_interleaved(GL_TRIANGLES, vertices, mvp, fade=fade)
        glDepthMask(GL_TRUE)
        glDisable(GL_BLEND)

    def DrawCityContext(self):
        if self._icon_render or self._context_mesh is None or not self._is_layer_visible("3d", LAYER_CITY_CONTEXT):
            return
        glEnable(GL_DEPTH_TEST)
        glDisable(GL_CULL_FACE)
        glDepthMask(GL_TRUE)
        vertices, detail = self._tinted_context_vertices()
        renderer = self.glCanvas2D.renderer.primitives
        fade = self._context_fade()
        batches = [vertices]
        if _detail_visible(self):
            batches.append(detail)
            if self.nightMode:
                batches.append(self._context_mesh.night_vertices)
        for batch in batches:
            self._draw_context_vertices(renderer, batch, self._render_context.mvp, fade)

    def DrawCityContextAmbient(self):
        """Moving traffic and pedestrians."""
        self._context_ambient_mesh = None  # else the shadow pass casts actors that are no longer drawn
        if (self._icon_render or self._context_scene is None
                or not self._is_layer_visible("3d", LAYER_CITY_CONTEXT)
                or (self.contextTraffic == "off" and self.contextPedestrians == "off")
                or not _detail_visible(self)):
            return
        now = getattr(self, "_animation_frame_time", time.monotonic())
        lighting = self._lot_lighting_state(None)
        profile = getattr(self, "lightingProfile", None)
        key = (id(self._context_scene), int(now * 30.0), self.contextTraffic, self.contextPedestrians, id(lighting),
               id(profile))
        cached = getattr(self, "_context_ambient_cache", None)
        if cached is not None and cached[0] == key:
            _, ambient, lit = cached
        else:
            ambient = build_context_ambient_mesh(self._context_scene, now, self.contextTraffic,
                                                 self.contextPedestrians)
            lit = (light_context_vertices(ambient.vertices, ambient.normals, lighting, profile)
                   if len(ambient.vertices) else None)
            self._context_ambient_cache = (key, ambient, lit)
        if not len(ambient.vertices):
            return
        self._context_ambient_mesh = ambient
        glEnable(GL_DEPTH_TEST)
        glDepthMask(GL_TRUE)
        fade = self._context_fade()
        renderer = self.glCanvas2D.renderer.primitives
        self._draw_context_vertices(renderer, lit, self._render_context.mvp, fade)
        if self.nightMode and len(ambient.emissive_vertices):
            self._draw_context_vertices(renderer, ambient.emissive_vertices, self._render_context.mvp, fade)

    def DrawCityContextShadows(self, flatten):
        if self._icon_render or self._context_mesh is None or not self._is_layer_visible("3d", LAYER_CITY_CONTEXT):
            return
        glDisable(GL_CULL_FACE)
        mvp = self._render_context.projection @ self._render_context.model @ flatten
        casters = [self._context_mesh.shadow_vertices]
        if _detail_visible(self):  # only what is drawn casts
            casters.append(self._context_mesh.detail_shadow_vertices)
            ambient = getattr(self, "_context_ambient_mesh", None)
            if ambient is not None and len(ambient.shadow_vertices):
                casters.append(ambient.shadow_vertices)
        fade = self._context_fade(shadow=True)
        for vertices in casters:
            self.glCanvas2D.renderer.primitives.draw_interleaved(GL_TRIANGLES, vertices, mvp, fade=fade)

    def _road_edge_records(self):
        flags = self.exemplar.GetProp(0x4A4A88F0)
        size = self.exemplar.GetProp(LOT_SIZE_PROP)
        if not size:
            return []
        edges = road_edges_from_flags(flags[0] if flags else None)
        width, depth = size[0], size[1]
        records = []
        for edge, cells, turn in ((EDGE_ZMAX, [(x, depth) for x in range(width)], 1),
                                  (EDGE_ZMIN, [(x, -1) for x in range(width)], 1),
                                  (EDGE_XMIN, [(-1, z) for z in range(depth)], 0),
                                  (EDGE_XMAX, [(width, z) for z in range(depth)], 0)):
            if edge in edges:
                records.extend((x, z, turn, ROAD_TEXTURE) for x, z in cells)
        return records

    # inspector

    def RefreshAssetBrowser(self):
        if hasattr(self, "assetBrowser"):
            self.assetBrowser.RefreshAssets()

    def UpdateAssetInspector(self, item):
        hex_id = getattr(item, "hex_id", "") or ""
        lines = [LEXInspectorAsset, "", "%s: %s" % (LEXInspectorType, item.type_label)]
        if item.label and item.label != hex_id:
            lines.append("%s: %s" % (LEXInspectorName, item.label))
        if hex_id:
            lines.append("%s: 0x%s" % (LEXInspectorID, hex_id))
        size = getattr(item, "occupant_size", None)
        if size:
            lines.append("%s: %.1f x %.1f x %.1f m" % (LEXInspectorSize, size[0], size[1], size[2]))
        source = getattr(item, "source", None)
        states = getattr(source, "stateCount", len(getattr(source, "viewingData", None) or [])) or 1
        lines += self._temporal_status_lines(getattr(source, "exemplar", None), states)
        try:
            source = item.source
            name = getattr(source, "fileName", None)
            if name is None and hasattr(source, "exemplar"):
                name = source.exemplar.entry.fileName
            if name:
                lines.append("%s: %s" % (LEXInspectorFile, os.path.split(name)[1]))
        except Exception:
            pass
        self.inspector.SetText("\n".join(lines))
        self.inspector.HideFields()
        self.inspector.HideTransit()
        self.inspector.HideFamilyVariations()

    def _temporal_state_for_exemplar(self, exemplar):
        # A frame asks several times per prop, and each answer scans the properties.
        key = (self.previewDate, self.previewMinutes)
        if self._temporal_cache_key != key:
            self._temporal_cache_key = key
            self._temporal_cache.clear()
        state = self._temporal_cache.get(id(exemplar))
        if state is None:
            state = prop_temporal_state(exemplar, self.previewDate, self.previewMinutes)
            self._temporal_cache[id(exemplar)] = state
        return state

    def _temporal_status_lines(self, exemplar, state_count=1):
        if exemplar is None:
            return []
        state = self._temporal_state_for_exemplar(exemplar)
        lines = []
        if state.has_time_rule or state.has_date_rule:
            if state.active:
                lines.append(LEXTemporalVisible)
            else:
                # A two-state prop swaps its model instead of hiding.
                by_time, by_date = ((LEXTemporalAltTime, LEXTemporalAltDate) if state_count >= 2
                                    else (LEXTemporalInactiveTime, LEXTemporalInactiveDate))
                if not state.time_active:
                    lines.append(by_time)
                if not state.date_active:
                    lines.append(by_date)
        if state.random_chance is not None and state.random_chance < 100:
            lines.append("%s: %d%%. %s." % (LEXTooltipSpawnChance, state.random_chance,
                                            LEXTemporalRandomNotSimulated))
        return lines

    def _viewer_for_lot_values(self, values):
        if not values or values[0] not in (1, 4):
            return None
        records, viewers = ((self.props, self.propViewers) if values[0] == 1
                            else (self.floras, self.floraViewers))
        return next((viewer for record, viewer in zip(records, viewers)
                     if len(record) > 11 and record[11] == values[11]), None)

    def _viewer_is_temporally_active(self, viewer):
        if self.showInactiveProps or viewer is None:
            return True
        exemplar = getattr(viewer, "lighting_exemplar", None)
        if exemplar is None:
            return True
        states = getattr(viewer, "stateCount", len(getattr(viewer, "viewingData", None) or []))
        return states >= 2 or not timer_hides_prop(self._temporal_state_for_exemplar(exemplar), states)

    def _lot_config_for_selection(self, selected_id):
        return find_row(self.exemplar, selected_id) if hasattr(self, "exemplar") else None

    def _lot_config_type_label(self, values):
        kind = values[0]
        if kind in (1, 4) and self._family_members(values[12]):
            return LEXAssetTypeFamily
        if kind == 1:
            return LEXAssetTypeEffect if self._is_effect_ref(values[12]) else LEXAssetTypeProp
        if kind == 2:
            overlay = any(t[4] == values[11] and t[3] == values[12] for t in getattr(self, "texOverlays", []))
            return LEXAssetTypeOverlayTexture if overlay else LEXAssetTypeBaseTexture
        return {0: LEXBuilding, 4: LEXAssetTypeFlora, 5: LEXConstraintWater, 6: LEXConstraintLand,
                7: LEXAssetTypeTransit}.get(kind, LEXInspectorSelection)

    def _is_effect_ref(self, prop_id):
        category = self.virtualDAT.categories.get(EFFECT_CATEGORY_ID)
        return category is not None and any(
            desc.exemplar.entry.tgi[2] == prop_id and IsEffectDesc(desc) for desc in category.descriptors)

    def _lot_summary_text(self):
        """Inspector text without a selection."""
        if not hasattr(self, "exemplar"):
            return LEXInspectorPrompt

        def count(label, name):
            return "%s: %d" % (label, len(getattr(self, name, [])))

        if self.is_t21 and self._t21_cfg is not None:
            cfg = self._t21_cfg
            warnings = [LEXT21SummaryError % problem_text(p) for p in t21_problems(cfg)]
            descs = self._summary_prop_descs  # FindPropFromID scans, and this runs on each click
            for model in dict.fromkeys(row[12] for row in getattr(self, "props", ())):
                if model not in descs:
                    descs[model] = self.virtualDAT.FindPropFromID(model) if hasattr(self, "virtualDAT") else None
                desc = descs[model]
                exemplar = getattr(desc, "exemplar", None)
                if exemplar is None:
                    continue
                if len(allowed_rotations(cfg.rotations)) > 1 and exemplar.GetProp(RKT0) is not None:
                    warnings.append(LEXT21SummaryWarning % (LEXT21Rkt0Warning, desc.name))
                if (cfg.flips in (FLIP_ANY, FLIP_FLIPPED_ONLY) and exemplar.GetProp(RKT4) is not None
                        and exemplar.GetProp(RKT4XM) is None):
                    warnings.append(LEXT21SummaryWarning % (LEXT21Rkt4FlipWarning, desc.name))
            lines = [LEXT21SummaryTitle, "",
                     LEXT21SummaryTiles % ", ".join("0x%08X" % t for t in cfg.tile_ids),
                     LEXT21SummaryPattern % (cfg.pattern_size, cfg.pattern_size,
                                             ", ".join("0x%02X" % b for b in cfg.pattern)),
                     LEXT21SummaryRules % (rotations_text(cfg.rotations), flip_label(cfg.flips)),
                     count(LEXAssetTypeProp, "props"), count(LEXAssetTypeFlora, "floras")]
            if warnings:
                lines += ["", *warnings]
            return "\n".join(lines + ["", LEXInspectorNoSelection])
        lines = [LEXInspectorLotSummary, ""]
        try:
            size = self.exemplar.GetProp(LOT_SIZE_PROP)
            lines.append("%s: %dx%d" % (LEXInspectorLotSize, size[0], size[1]))
        except Exception:
            pass
        effects = len(getattr(self, "effects", []))
        lines += ["%s: %d" % (LEXAssetTypeProp, max(0, len(getattr(self, "props", [])) - effects)),
                  "%s: %d" % (LEXAssetTypeEffect, effects), count(LEXAssetTypeFlora, "floras"),
                  count(LEXAssetTypeBaseTexture, "texBases"), count(LEXAssetTypeOverlayTexture, "texOverlays"),
                  count(LEXAssetTypeTransit, "te"), "", LEXInspectorNoSelection]
        return "\n".join(lines)

    def _family_members(self, family_id):
        if not hasattr(self, "virtualDAT") or family_id not in self.virtualDAT.categories:
            return []
        descriptors = self.virtualDAT.categories[family_id].descriptors
        cached = self._family_members_cache.get(family_id)
        if cached is not None and cached[0] == len(descriptors):
            return cached[1]
        members = []
        for desc in descriptors:
            try:
                if desc.exemplar.entry.tgi[0] == EXEMPLAR_TYPE and desc.exemplar.GetProp(16)[0] in (15, 30):
                    members.append(desc)
            except Exception:
                pass
        members.sort(key=lambda desc: desc.name.upper())
        self._family_members_cache[family_id] = (len(descriptors), members)
        return members

    def _selected_family_desc(self, family_id):
        members = self._family_members(family_id)
        if not members:
            return None
        chosen = self.familyVariations.get(family_id)
        return next((d for d in members if d.exemplar.entry.tgi == chosen), members[0])

    def SetFamilyVariation(self, desc):
        values = self._lot_config_for_selection(self.selected[0]) if len(self.selected) == 1 else None
        if values is None or values[0] not in (1, 4):
            return
        family_id = values[12]
        self.familyVariations[family_id] = desc.exemplar.entry.tgi
        # Viewers are cached by family ID.
        self._propViewerByModel.pop(family_id, None)
        self._floraViewerByModel.pop(family_id, None)
        self._rebuild_scene()
        self.UpdateSelectionInspector()
        self.on_draw()

    def UpdateSelectionInspector(self):
        self._update_edit_buttons()
        if not hasattr(self, "inspector"):
            return
        inspector = self.inspector
        if not self.selected:
            inspector.SetText(self._lot_summary_text())
            if self.modeEdit == MODE_EDIT_TRANSIT:
                inspector.ShowTransit([], self.transitDefaults)
            else:
                inspector.HideFields()
                inspector.HideTransit()
                inspector.HideFamilyVariations()
            return
        rows = [row for row in map(self._lot_config_for_selection, self.selected) if row is not None]
        lines = [LEXInspectorSelection, "", "%s: %d" % (LEXInspectorSelectionCount, len(self.selected))]
        if rows and all(map(is_transit_object, rows)):
            values = ensure_transit_values(rows[0][:])
            lines += ["%s: %s" % pair for pair in (
                (LEXInspectorType, LEXAssetTypeTransit), (LEXTransitNetworkType, network_label(values[12])),
                (LEXTransitDirectionMask, mask_label(values[14])), (LEXTransitRep14, format_hex32(values[13])),
                (LEXTransitRep16, format_hex32(values[15])))]
            if len(rows) == 1:
                for data in getattr(self, "te", []):
                    if len(data) > 5 and data[5] == values[11]:
                        status = transit_path_status(data)
                        if status:
                            lines.append("%s: %s" % (LEXLayerSC4Paths, status))
                        info = data[8] if len(data) > 8 else None
                        path_file = info.get("path_file") if info else None
                        if path_file is not None and path_file.warnings:
                            lines.append("%s: %s" % (LEXInspectorWarnings, path_file.warnings[0]))
                        break
                lines += ["%s: %s" % (LEXInspectorID, hex2str(values[11])),
                          "%s: %.2f, %.2f" % (LEXInspectorPosition, ToCoord(values[3]), ToCoord(values[5])),
                          "%s: %s" % (LEXInspectorRotation, values[2] & 15)]
            inspector.SetText("\n".join(lines))
            inspector.ShowTransit(rows, self.transitDefaults)
            return
        editable, members, family_id, member_tgi = False, [], None, None
        values = self._lot_config_for_selection(self.selected[0]) if len(self.selected) == 1 else None
        if values is not None:
            values = self._shown_row(values)
            x, y, height = ToCoord(values[3]), ToCoord(values[5]), ToCoord(values[4])
            lines += ["%s: %s" % (LEXInspectorType, self._lot_config_type_label(values)),
                      "%s: %s" % (LEXInspectorID, hex2str(values[11]))]
            if len(values) > 12:  # constraint tiles have no reference
                lines.append("%s: %s" % (LEXInspectorName, hex2str(values[12])))
                if values[0] in (1, 4):
                    members = self._family_members(values[12])
                    if members:
                        family_id = values[12]
                        desc = self._selected_family_desc(family_id)
                        if desc is not None:
                            member_tgi = desc.exemplar.entry.tgi
                            lines.append("Variation: %s" % desc.name)
            lines += _viewer_status_lines(self, self._viewer_for_lot_values(values))
            lines += ["%s: %.2f, %.2f" % (LEXInspectorPosition, x, y),
                      "%s: %.2f, %.2f - %.2f, %.2f" % (LEXInspectorBounds, *box_of(values)),
                      "%s: %.2f" % (LEXInspectorHeight, height),
                      "%s: %s" % (LEXInspectorRotation, values[2])]
            if values[0] in (0, 1, 4):
                editable = True
                inspector.ShowFields(x, y, height, values[2] & 15)
        inspector.SetText("\n".join(lines))
        if not editable:
            inspector.HideFields()
        inspector.HideTransit()
        if members:
            inspector.ShowFamilyVariations(family_id, members, member_tgi)
        else:
            inspector.HideFamilyVariations()

    def ApplyInspectorEdit(self, px, py, height):
        """Position and height in metres for the single selection."""
        if len(self.selected) != 1 or not self.quadSelected:
            return
        object_id = self.selected[0]
        row = find_row(self.exemplar, object_id)
        if row is None or row[0] not in (0, 1, 4) or not self._begin_edit():
            return
        shown = self._shown_row(row)  # the fields show the row as on screen
        dx, dy = px - ToCoord(shown[3]), py - ToCoord(shown[5])
        shown[3], shown[4], shown[5] = fixed(px), fixed(height), fixed(py)
        for index, delta in zip((6, 7, 8, 9), (dx, dy, dx, dy)):
            shown[index] = fixed(ToCoord(shown[index]) + delta)
        self._store_shown_row(row, shown)
        _sync_cached_row(self, row, object_id)
        self.quadSelected[0][:] = box_of(shown)
        self.UpdatePIM()
        self.UpdateSelectionInspector()
        self.on_draw()

    def SetSelectionRotation(self, rotation):
        """Face the single selection 0=S, 1=W, 2=N, 3=E."""
        if len(self.selected) != 1:
            return
        values = self._lot_config_for_selection(self.selected[0])
        if values is None or values[0] not in (0, 1, 4):
            return
        steps = ((self._shown_row(values)[2] & 15) - rotation) % 4
        if steps == 0 or not self._begin_edit():
            return
        for _ in range(steps):
            self.Rotate([3, 0, 1, 2], RotCW)
        self.UpdatePIM()
        self.UpdateSelectionInspector()
        self.on_draw()

    def ApplyTransitInspectorEdit(self, settings):
        """Set the defaults for new transit objects and edit the selected ones."""
        self.transitDefaults.update(settings)
        rows = [row for row in map(self._lot_config_for_selection, self.selected)
                if row is not None and is_transit_object(row)]
        if not rows or not self._begin_edit():
            return
        for values in rows:
            ensure_transit_values(values)
            values[2] = (int(values[2]) & ~0xF) | (int(settings["rotation"]) & 0xF)
            values[12:16] = [int(settings[k]) for k in ("network", "rep14", "direction_mask", "rep16")]
            self._update_cached_transit(values)
        self.UpdatePIM()
        self.UpdateSelectionInspector()
        self.on_draw()

    # placement

    def PlaceTransitNode(self, tile_x, tile_y):
        _place_tile_object(self, tile_x, tile_y, lambda object_id: make_transit_values(
            object_id, tile_x, tile_y, self.transitDefaults))

    def PlaceConstraint(self, tile_x, tile_y, obj_type):
        """A water (5) or land (6) constraint tile."""
        def make(object_id):
            row = [obj_type, 0, 2, 0, 0, 0, 0, 0, 0, 0, 0, object_id]
            set_box(row, tile_quad(tile_x, tile_y))
            return row
        _place_tile_object(self, tile_x, tile_y, make)

    def StartPlopMode(self, item):
        if item is None or getattr(item, "proxy", None) is None:
            return
        self._plop_asset = item
        self.selected, self.quadSelected = [], []
        self.SetCursor(wx.Cursor(wx.CURSOR_CROSS))
        self._update_plop_status()
        self._update_edit_buttons()
        self.glCanvas2D.Refresh(False)

    def CancelPlopMode(self):
        if self._plop_asset is None:
            return
        self._plop_asset = None
        self.SetCursor(wx.Cursor(wx.CURSOR_HAND if self.modeEdit == MODE_EDIT_PAN else wx.CURSOR_ARROW))
        if getattr(self, "assetBrowser", None) is not None:
            self.assetBrowser.SetPlopActive(False)
        self.sb.SetStatusText(_mode_label(self.modeEdit), 3)
        self._update_edit_buttons()
        self.glCanvas2D.Refresh(False)

    def _update_plop_status(self):
        if self._plop_asset is None:
            return
        facing = (LEXFacingSouth, LEXFacingWest, LEXFacingNorth, LEXFacingEast)[self._plop_orientation & 3]
        if self._plop_mirror:
            facing = "%s · M" % facing
        self.sb.SetStatusText(LEXPlopStatus % (self._plop_asset.label, facing), 3)

    def PlaceAsset(self, data, posX, posY, orientation=2, mirror=False):
        """Add an asset proxy to the lot at (posX, posY) in tiles."""
        object_id, prop_id = next_ids(self.exemplar)
        if data.__class__ in (BaseProxy, OverlayProxy):
            kind, model, width, depth = 2, data.what, 1, 1
            posX, posY = int(posX) + 0.5, int(posY) + 0.5
        elif data.__class__ == PropProxy:
            exemplar = VirtualDat.this.getEntry(*data.what[:3]).exemplar
            try:
                size = exemplar.GetProp(662775824)
                width, depth = size[0] / 16.0, size[2] / 16.0
            except Exception:
                width = depth = 0.5
            kind, model = 4 if exemplar.GetProp(16)[0] == 15 else 1, data.what[2]
        elif data.__class__ == FamilyProxy:
            kind, model, width, depth, found = 1, data.what, 0, 0, False
            for desc in VirtualDat.this.categories[data.what].descriptors:
                exemplar = desc.exemplar
                if exemplar.entry.tgi[0] == EXEMPLAR_TYPE and exemplar.GetProp(16)[0] in (15, 30):
                    size = exemplar.GetProp(662775824)
                    width, depth, found = max(width, size[0] / 16.0), max(depth, size[2] / 16.0), True
            if not found:
                return
        else:
            return
        rotation = int(orientation) & 3
        if kind != 2 and rotation in (1, 3):
            width, depth = depth, width
        flag = rotation | (TEXTURE_FLAG_MIRROR if mirror and kind == 2 else 0)
        x, y, xmin, ymin, xmax, ymax = (ToUnsigned(v * 1048576) for v in (
            posX, posY, posX - width / 2.0, posY - depth / 2.0, posX + width / 2.0, posY + depth / 2.0))
        row = self._shown_row([kind, 0, flag, x, 0, y, xmin, ymin, xmax, ymax, 0, object_id, model])
        if LotObjectExceedsBounds(row, *self._exemplar_lot_size(), self.is_t21) or not self._begin_edit():
            return
        self.PreCacheObject(row[:])  # first, so that an asset that fails to load does not stay in the lot
        add_row(self.exemplar, self.virtualDAT.properties, prop_id, row)
        self.UpdatePIM()
        self.RebuildVars()
        self.on_draw()

    def PlaceAssetCentered(self, proxy):
        if hasattr(self, "exemplar") and proxy is not None:
            self.PlaceAsset(proxy, self.lotSizeX / 2.0, self.lotSizeY / 2.0)

    # modes

    def _sync_catalog_filter_to_mode(self):
        kind = self._MODE_TO_CATALOG_KIND.get(self.modeEdit)
        if kind and getattr(self, "assetBrowser", None) is not None:
            self.assetBrowser.SetKindFilter(kind)

    def _sync_mode_buttons(self):
        for mode, button in getattr(self, "modeButtons", {}).items():
            button.SetValue(mode == self.modeEdit)
        self._update_edit_buttons()

    def _update_edit_buttons(self):
        if not hasattr(self, "alignButtons"):
            return
        selected = bool(self.selected)
        for button in self.alignButtons:
            button.Enable(selected and self.modeEdit in ALIGN_MODES)
        for button in self.rotateButtons:
            button.Enable(selected)
        if self.mirrorButton is not None:
            self.mirrorButton.Enable(selected and self.modeEdit in TEXTURE_MODES)

    def OnModePan(self, event):
        self.CancelPlopMode()
        self.modeEdit = MODE_EDIT_PAN
        self.SetCursor(wx.Cursor(wx.CURSOR_HAND))
        self.sb.SetStatusText(LEXPAN, 3)
        self._sync_mode_buttons()

    def OnModeProp(self, event):
        _enter_mode(self, MODE_EDIT_PROP)

    def OnModeBuilding(self, event):
        _enter_mode(self, MODE_EDIT_BUILDING)

    def OnModeBaseTex(self, event):
        _enter_mode(self, MODE_EDIT_BASETEX, keep_new_ids=True)

    def OnModeOverTex(self, event):
        _enter_mode(self, MODE_EDIT_OVERTEX)

    def OnModeFlora(self, event):
        _enter_mode(self, MODE_EDIT_FLORA)

    def OnModeTransit(self, event):
        _enter_mode(self, MODE_EDIT_TRANSIT, late_inspect=True)

    def OnModeConstraintWater(self, event):
        _enter_mode(self, MODE_EDIT_CONSTRAINT, late_inspect=True)

    def OnModeConstraintLand(self, event):
        _enter_mode(self, MODE_EDIT_CONSTRAINT_LAND, late_inspect=True)

    def OnCycleFamily(self, event):
        self.currentBuilding += 1
        if self.currentBuilding >= len(self.buildingViewer):
            self.currentBuilding = 0
        self.glCanvas2D.Refresh(False)

    def OnCycleDisplayMode(self, event):
        sequence = [MODE_DISPLAY_FULL, MODE_DISPLAY_LE, MODE_DISPLAY_TE, MODE_DISPLAY_CONSTRAINT]
        index = (sequence.index(self.modeDisplay) + 1) % 4
        self.modeDisplay = sequence[index]
        self.sb.SetStatusText(modeNamesMsg[index], 1)
        self.glCanvas2D.Refresh(False)

    def OnCycleViewMode(self, event):
        self.panel = 1 if self.panel == 3 else self.panel + 1
        if hasattr(self, "temporalBar"):
            self.temporalBar.Show(self.panel != 2)
            self.viewportPanel.Layout()
        self._update_active_pane()
        if hasattr(self, "paneActionBar"):
            self._sync_pane_action_bar()
        self.glCanvas2D.Refresh(False)

    # view

    def _update_active_pane(self):
        """The pane that Shift-scoped keys and the wheel act on."""
        if self.panel != 3:
            self._activePane = "3d" if self.panel == 1 else "2d"
        else:
            self._activePane = self._pane_at_x(self.glCanvas2D.mouseX, self.glCanvas2D.GetClientSize()[0])

    @staticmethod
    def _event_shift_scoped(event):
        """Button events have no ShiftDown and act on both panes."""
        return bool(event is not None and hasattr(event, "ShiftDown") and event.ShiftDown())

    def SetZoomPane(self, pane, zoom):
        if pane == "2d":
            self.zoom2D, self.viewScale2D = zoom, 1.0
        else:
            self.zoom3D, self.viewScale3D = zoom, 1.0
        self.glCanvas2D.Refresh(False)

    def SetZoom(self, zoom, pane=None):
        for name in ("2d", "3d") if pane is None else (pane,):
            self.SetZoomPane(name, zoom)

    def _zoom_pane(self, pane, delta):
        zoom = self.zoom2D if pane == "2d" else self.zoom3D
        self.SetZoomPane(pane, max(0, min(7, zoom + delta)))

    def OnZoom(self, event):
        _by_scope(self, event, self._zoom_pane, 1)

    def OnUnzoom(self, event):
        _by_scope(self, event, self._zoom_pane, -1)

    def _exact_fit_scale(self, pane):
        """World scale at which the whole lot fills the pane."""
        width, height = self.glCanvas2D.GetClientSize()
        if self.panel == 3:
            width //= 2
        if width <= 0 or height <= 0:
            if pane == "2d":
                return LotEditorWin.zoomScale[self.zoom2D]
            return LotEditorWin.zoomScale3D[self.zoom3D]
        half_x = getattr(self, "lotSizeXOver", 16) / 2.0 + 8
        half_y = getattr(self, "lotSizeYOver", 16) / 2.0 + 8
        return min((width / 20.0) / half_x, (height / 20.0) / half_y)

    def _fit_pane(self, pane):
        """Recentre and frame the lot; only the 2D pane uses the fractional scale."""
        exact = self._exact_fit_scale(pane)
        table = LotEditorWin.zoomScale if pane == "2d" else LotEditorWin.zoomScale3D
        zoom = max((i for i, scale in enumerate(table) if scale <= exact), default=0)
        if pane == "2d":
            self.posx, self.posy, self.posz = 0, 0, 10
            self.zoom2D, self.viewScale2D = zoom, exact / table[zoom]
        else:
            self.pos3Dx, self.pos3Dy, self.pos3Dz = 0, 0, -10
            self.zoom3D, self.viewScale3D = zoom, exact / table[zoom]
        self.glCanvas2D.Refresh(False)

    def OnFitView(self, event=None):
        _by_scope(self, event, self._fit_pane)

    def OnSetZoom1(self, event):
        _set_zoom(self, 0, event)

    def OnSetZoom2(self, event):
        _set_zoom(self, 1, event)

    def OnSetZoom3(self, event):
        _set_zoom(self, 2, event)

    def OnSetZoom4(self, event):
        _set_zoom(self, 3, event)

    def OnSetZoom5(self, event):
        _set_zoom(self, 4, event)

    def OnSetZoom6(self, event):
        _set_zoom(self, 5, event)

    def OnSetZoom7(self, event):
        _set_zoom(self, 6, event)

    def OnSetZoom8(self, event):
        _set_zoom(self, 7, event)

    def _rotate_pane(self, pane, delta):
        name = "rotation2D" if pane == "2d" else "rotation3D"
        setattr(self, name, (getattr(self, name) + delta) % 4)
        if self.is_t21:
            self._t21_user_view_rot[pane] = (self._t21_user_view_rot[pane] + delta) % 4
        self.glCanvas2D.Refresh(False)

    def OnRotateViewRight(self, event):
        _by_scope(self, event, self._rotate_pane, 1)

    def OnRotateViewLeft(self, event):
        _by_scope(self, event, self._rotate_pane, -1)

    # editing

    def Rotate(self, rotOrder, rotFunc):
        """Turn each selected object about its own position."""
        _turn_selection(self, rotOrder, rotFunc)

    def GroupRotate(self, rotOrder, rotFunc):
        """Turn the selection about the middle of its bounding box."""
        minx, miny, maxx, maxy = self.ComputeBBox()
        if minx is not None:
            _turn_selection(self, rotOrder, rotFunc, ((minx + maxx) / 2, (miny + maxy) / 2))

    def OnRotateRight(self, event):
        if self._plop_asset is not None and not self.selected:
            self._plop_orientation = (self._plop_orientation - 1) & 3
            self._update_plop_status()
            return
        _rotate_selection_key(self, event, [3, 0, 1, 2], RotCW, RotCCW)

    def OnRotateLeft(self, event):
        if self._plop_asset is not None and not self.selected:
            self._plop_orientation = (self._plop_orientation + 1) & 3
            self._update_plop_status()
            return
        _rotate_selection_key(self, event, [1, 2, 3, 0], RotCCW, RotCW)

    def OnMirror(self, event):
        if self._plop_asset is not None and not self.selected:
            self._plop_mirror = not self._plop_mirror
            self._update_plop_status()
            return
        if self.modeEdit in TEXTURE_MODES:
            if self.selected and not self._begin_edit():
                return
            for object_id, _, row in _selected_pairs(self):
                row[2] ^= TEXTURE_FLAG_MIRROR
                record = _raise_texture(self, object_id) if row[0] == 2 else None
                if record:
                    record[2] = row[2]
        self.UpdatePIM()

    def _capture_lot_snapshot(self):
        return take_snapshot(self.exemplar, getattr(self, "is_t21", False))

    def _begin_edit(self, quiet=False):
        """Record an undo step; False when the edit is not allowed."""
        if self._t21_edit_blocked(quiet):
            return False
        self._push_undo()
        return True

    def _start_drag_edit(self):
        """One undo step and at most one warning per drag."""
        if not self._drag_undo_pending:
            self._drag_undo_pending = True
            self._drag_blocked = not self._begin_edit()
        return not self._drag_blocked

    def _push_undo(self, snapshot=None):
        if not hasattr(self, "exemplar"):
            return
        self._undo_stack.append(snapshot if snapshot is not None else self._capture_lot_snapshot())
        if len(self._undo_stack) > self._undo_limit:
            self._undo_stack.pop(0)
        self._redo_stack = []
        self._update_undo_buttons()

    def _update_undo_buttons(self):
        if hasattr(self, "undoButton"):
            self.undoButton.Enable(bool(self._undo_stack))
            self.redoButton.Enable(bool(self._redo_stack))

    def _rebuild_scene(self):
        """Render lists from the current rows, keeping the loaded textures."""
        self.glCanvas2D.SetCurrent()
        self.currentBuilding = 0
        _reset_scene(self)
        for _, row in lot_rows(self.exemplar):
            self.PreCacheObject(row[:])
        self.lotBaseTextures = list(dict.fromkeys(t[3] + 3 for t in self.texBases))
        self.lotOverTextures = list(dict.fromkeys(t[3] + 3 for t in self.texOverlays))

    def _apply_lot_snapshot(self, snapshot):
        restore_snapshot(self.exemplar, self.virtualDAT.properties, snapshot)
        self.selected, self.quadSelected, self.newIds, self.highlighted = [], [], [], []
        self._rebuild_scene()
        if snapshot[1]:
            self._t21_config_changed()
        else:
            self.UpdatePIM()
        self.RebuildVars()
        self.UpdateSelectionInspector()
        self.on_draw()

    def OnUndo(self, event=None):
        _step_history(self, self._undo_stack, self._redo_stack)

    def OnRedo(self, event=None):
        _step_history(self, self._redo_stack, self._undo_stack)

    def OnDelete(self, event):
        if self.modeEdit == MODE_EDIT_BUILDING or not self._begin_edit():
            return
        doomed = []
        for object_id, _ in zip(self.selected, self.quadSelected):
            for prop_id, row in lot_rows(self.exemplar):
                if row[11] == object_id:
                    doomed.append(prop_id)
                    _forget_object(self, row)
                    break
        self.selected, self.quadSelected, self.newIds = [], [], []
        for prop_id in doomed:
            self.exemplar.RemoveProp(prop_id)
        self.exemplar.ReindexLotConfig()
        self.UpdatePIM()
        self.RebuildVars()
        self.UpdateSelectionInspector()

    def OnDuplicate(self, event):
        if self.modeEdit not in (*TEXTURE_MODES, MODE_EDIT_PROP, MODE_EDIT_FLORA, MODE_EDIT_TRANSIT):
            return
        if not self.quadSelected or self.newIds or not self._begin_edit():
            return
        copies = {row[11]: row[:] for _, row in lot_rows(self.exemplar) if row[11] in self.selected}
        object_id, prop_id = next_ids(self.exemplar)
        ids, boxes = [], []
        for source_id, box in zip(self.selected, self.quadSelected):
            row = copies[source_id]
            if row[0] == TRANSIT_OBJECT_TYPE:
                ensure_transit_values(row)
            row[11] = object_id
            self.PreCacheObject(row[:])
            add_row(self.exemplar, self.virtualDAT.properties, prop_id, row)
            self.newIds.append(prop_id)
            ids.append(object_id)
            boxes.append(box[:])
            object_id, prop_id = object_id + 1, prop_id + 1
        self.selected, self.quadSelected = ids, boxes
        self.UpdatePIM()
        self.RefreshAssetBrowser()
        self.UpdateSelectionInspector()

    def ComputeBBox(self):
        return union_box(_shown_selection(self))

    def Align(self, ids, val, anchor_avg=False):
        """Move columns *ids* of each selected row so that ids[1] (or the mean of ids[1:]) becomes val."""
        if not self._begin_edit():
            return
        for object_id, box, stored in _selected_pairs(self):
            row = self._shown_row(stored)
            own = ToCoord(row[ids[1]])
            if anchor_avg:
                own = (own + ToCoord(row[ids[2]])) / 2
            for index in ids:
                row[index] = fixed(ToCoord(row[index]) + val - own)
            box[:] = box_of(row)
            self._store_shown_row(stored, row)
            _replace_row(self.floras if row[0] == 4 else self.props, object_id, stored)

    def OnAlignLeft(self, event):
        _align_edge(self, [3, 6, 8], 0)

    def OnAlignRight(self, event):
        _align_edge(self, [3, 8, 6], 2)

    def OnAlignTop(self, event):
        _align_edge(self, [5, 7, 9], 1)

    def OnAlignBottom(self, event):
        _align_edge(self, [5, 9, 7], 3)

    def OnAlignCenterH(self, event):
        _align_middle(self, 0)

    def OnAlignCenterV(self, event):
        _align_middle(self, 1)

    # keyboard

    def _event_shortcut_key(self, event):
        key = event.GetKeyCode()
        if 65 <= key <= 90:
            return key - 64 if event.ControlDown() else key + 32
        return key

    def _shortcut_focus_allows_editor_keys(self):
        focus = wx.Window.FindFocus()
        if focus is None:
            return True
        if isinstance(focus, wx.SearchCtrl):
            return False
        return not isinstance(focus, wx.TextCtrl) or bool(focus.GetWindowStyleFlag() & wx.TE_READONLY)

    def _HandleShortcut(self, event):
        code = event.GetKeyCode()
        if code == wx.WXK_ESCAPE:
            if self._plop_asset is not None:
                self.CancelPlopMode()
            elif self.selected or self.quadSelected:
                self.selected, self.quadSelected = [], []
                self.UpdateSelectionInspector()
                self._request_draw()
            else:
                return False
            return True
        if event.ShiftDown():
            letter = chr(code).lower() if 0 <= code < 128 else ""
            if not event.ControlDown() and letter == "b":
                if not self.is_t21:
                    self.OnToggleCityContext(event)
                return True
            if not event.ControlDown() and letter == "s":
                self.OnSetSnap(event)
                self._request_draw()
                return True
            if event.ControlDown() and letter == "z":
                self.OnRedo(event)
                self._request_draw()
                return True
        key = self._event_shortcut_key(event)
        if self.is_t21 and key in T21_BLOCKED_KEYS:
            return True
        if key in self._ALIGN_KEYS:
            # Alignment works in the 2D object space.
            side = ("Right", "Bottom", "Left", "Top")[(self._ALIGN_KEYS[key] + self.rotation2D) % 4]
            name = "OnAlign" + side
        else:
            name = self._SHORTCUTS.get(key)
        if name is None:
            return False
        getattr(self, name)(event)
        self._request_draw()
        return True

    def OnFocusAssetSearch(self, event):
        search = getattr(getattr(self, "assetBrowser", None), "search", None)
        if search is not None and search.IsShownOnScreen():
            search.SetFocus()
            search.SelectAll()

    def OnSelectAll(self, event):
        mode = self.editMode
        kinds = {MODE_EDIT_BUILDING: 0, MODE_EDIT_PROP: 1, MODE_EDIT_FLORA: 4, MODE_EDIT_TRANSIT: 7,
                 MODE_EDIT_BASETEX: 2, MODE_EDIT_OVERTEX: 3}
        quads = {MODE_EDIT_CONSTRAINT: "waterQuads", MODE_EDIT_CONSTRAINT_LAND: "landQuads"}
        if mode in kinds:
            self.selected = [o for o in self.objects if getattr(o, "type", None) == kinds[mode]]
            self.quadSelected = []
        elif mode in quads:
            self.selected, self.quadSelected = [], list(getattr(self, quads[mode], []))
        self.UpdateSelectionInspector()

    def _OnCharHook(self, event):
        if not (self._shortcut_focus_allows_editor_keys() and self._HandleShortcut(event)):
            event.Skip()

    def _OnChar(self, event):
        if not self._HandleShortcut(event):
            event.Skip()

    # commands

    def CanUpdateIcon(self):
        """Whether this is a lot whose building icon can be saved."""
        try:
            if self.exemplar.GetProp(16)[0] != 16:
                return False
            desc = self.virtualDAT.FindBuildingFromLot(self.exemplar)
            return (desc.exemplar.entry.tgi[0] == EXEMPLAR_TYPE
                    and desc in self.virtualDAT.categories[3431971885].descriptors)
        except Exception:
            return False

    def OnUpdateIcon(self, event):
        if not self.CanUpdateIcon():
            return
        self.descPage.OnUpdateIcon(self.Save())
        self.UpdatePIM()
        self.RebuildVars()

    def OnPreviewIcon(self, event=None):
        icon = SC4IconMakerDlg.compose_lot_icon(self.Save())
        dialog = LotIconPreviewDlg(self, icon, self.CanUpdateIcon())
        dialog.ShowModal()
        dialog.Destroy()

    def OnLotProperties(self, event=None):
        if self.is_t21:
            _edit_t21_properties(self)
            return
        from .LotPropertiesDlg import LotPropertiesDialog  # imports this module

        dialog = LotPropertiesDialog(self, self.exemplar, self.virtualDAT)
        try:
            if dialog.ShowModal() != wx.ID_OK:
                return
            changes = dialog.get_changes()
            resized = dialog.size_changed
            touched = bool(changes) or resized or dialog.retaining_wall_touched
        finally:
            dialog.Destroy()
        if not touched:
            return
        for prop_id, values in changes.items():
            add_row(self.exemplar, self.virtualDAT.properties, prop_id, values)
        self.exemplar.modified = True
        if resized:
            self.Display(self.exemplar, self.virtualDAT)
            if self.snapSize != 0:
                self._rebuild_snap_grid()
        else:
            self.on_draw()
        self.descPage.listProperties.DeleteAllItems()
        self.descPage.FillTheList()
        self.descPage.bSave.Enable(True)

    # menus

    def _append_layer_menu(self, parent, view_key, title, layers):
        menu = wx.Menu()
        _menu_item(menu, LEXLayerAllOn, lambda _e: self.SetAllLayersVisible(view_key, True))
        _menu_item(menu, LEXLayerAllOff, lambda _e: self.SetAllLayersVisible(view_key, False))
        menu.AppendSeparator()
        lot_only = (LAYER_BUILDING, LAYER_BASE, LAYER_OVERLAY, LAYER_WATER, LAYER_LAND, LAYER_TRANSIT)
        for key, label in LAYER_SPECS:
            if (key == LAYER_CITY_CONTEXT or (key in LAYER_3D_ONLY and view_key != "3d")
                    or (self.is_t21 and key in lot_only)):
                continue
            item_id = wx.NewIdRef()
            menu.AppendCheckItem(item_id, label, "").Check(bool(layers.get(key, True)))
            self._layer_menu_ids[int(item_id)] = (view_key, key)
            menu.Bind(wx.EVT_MENU, self.OnToggleLayerVisibility, id=item_id)
        parent.AppendSubMenu(menu, title)

    def OnLayersMenu(self, event=None):
        menu = wx.Menu()
        self._layer_menu_ids = {}
        self._append_layer_menu(menu, "2d", LEXLayer2D, self.visibleLayers2D)
        self._append_layer_menu(menu, "3d", LEXLayer3D, self.visibleLayers3D)
        menu.AppendSeparator()
        colours = wx.Menu()
        _menu_item(colours, LEXOverlayColorResetAll, self.OnResetAllOverlayColors)
        colours.AppendSeparator()
        for key, label, _, _ in OVERLAY_COLOR_SPECS:
            layer = wx.Menu()
            _menu_item(layer, LEXOverlayColorChoose, lambda _e, k=key, n=label: self.OnChooseOverlayColor(k, n))
            _menu_item(layer, LEXOverlayOpacityChoose,
                       lambda _e, k=key, n=label: self.OnChooseOverlayOpacity(k, n))
            _menu_item(layer, LEXOverlayColorReset, lambda _e, k=key: self.OnResetOverlayStyle(k))
            colours.AppendSubMenu(layer, label)
        menu.AppendSubMenu(colours, LEXOverlayColors)
        menu.AppendSeparator()
        for label, handler, checked in (
                (LEXShadowLockView, self.OnToggleShadowLockView, getattr(self, "shadowLockToView", True)),
                (LEXShowFpsCounter, self.OnToggleFpsCounter, getattr(self, "showFps", False))):
            _menu_item(menu, label, handler, append="AppendCheckItem").Check(bool(checked))
        _popup(self, menu, event)

    def OnChooseOverlayColor(self, layer_key, label):
        data = wx.ColourData()
        data.SetChooseFull(True)
        data.SetColour(wx.Colour(*[round(c * 255) for c in self.overlayColors[layer_key]]))
        dialog = wx.ColourDialog(self, data)
        try:
            dialog.SetTitle(LEXOverlayColorTitle % label)
            if dialog.ShowModal() == wx.ID_OK:
                colour = dialog.GetColourData().GetColour()
                self.SetOverlayColor(layer_key, tuple(
                    c / 255.0 for c in (colour.Red(), colour.Green(), colour.Blue())))
        finally:
            dialog.Destroy()

    def OnChooseOverlayOpacity(self, layer_key, label):
        value = _ask_number(self, LEXOverlayOpacityPrompt % label, LEXOverlayOpacityField, LEXOverlayOpacityTitle,
                            round(self.overlayOpacities[layer_key] * 100), 0, 100)
        if value is not None:
            self.SetOverlayOpacity(layer_key, value / 100.0)

    def OnResetOverlayStyle(self, layer_key):
        self.overlayColors[layer_key] = OVERLAY_COLOR_DEFAULTS[layer_key]
        self.overlayOpacities[layer_key] = OVERLAY_OPACITY_DEFAULTS[layer_key]
        self._persist_overlay_color_change()

    OnResetOverlayColor = OnResetOverlayStyle

    def OnResetAllOverlayColors(self, event=None):
        self.overlayColors = dict(OVERLAY_COLOR_DEFAULTS)
        self.overlayOpacities = dict(OVERLAY_OPACITY_DEFAULTS)
        self._persist_overlay_color_change()

    def SetOverlayColor(self, layer_key, color):
        if layer_key in OVERLAY_COLOR_DEFAULTS:
            self.overlayColors[layer_key] = tuple(color)
            self._persist_overlay_color_change()

    def SetOverlayOpacity(self, layer_key, opacity):
        if layer_key in OVERLAY_OPACITY_DEFAULTS:
            self.overlayOpacities[layer_key] = max(0.0, min(1.0, float(opacity)))
            self._persist_overlay_color_change()

    def _persist_overlay_color_change(self):
        self.SaveEditorState()
        self._invalidate_pane_cache()  # a snapshot in the old colours would flash
        self.on_draw()

    def _append_context_choice(self, parent, title, attribute, choices, rebuild=False):
        menu = wx.Menu()
        current = str(getattr(self, attribute))
        for value, label in choices:
            _menu_item(menu, label, lambda _e, v=value: self._set_context_option(attribute, v, rebuild),
                       append="AppendRadioItem").Check(value == current)
        parent.AppendSubMenu(menu, title)

    def _set_context_option(self, attribute, value, rebuild=False):
        if getattr(self, attribute) == value:
            return
        setattr(self, attribute, value)
        if rebuild and hasattr(self, "exemplar"):
            self._rebuild_city_context()
        self._update_context_ambient_timer()
        self._update_context_buttons()
        self.SaveEditorState()
        self._invalidate_pane_cache()
        self._request_draw()

    def OnCityContextMenu(self, event=None):
        menu = wx.Menu()
        _menu_item(menu, LEXContextShow, self.OnToggleCityContext, LEXLayerCityContextHint,
                   append="AppendCheckItem").Check(self._is_layer_visible("3d", LAYER_CITY_CONTEXT))
        menu.AppendSeparator()
        choice = functools.partial(self._append_context_choice, menu)
        choice(LEXContextVisibility, "contextVisibilityMode", (
            ("normal", LEXContextVisibilityNormal), ("lens", LEXContextVisibilityLens),
            ("ghost", LEXContextVisibilityGhost)))
        choice(LEXContextFadeStyle, "contextFadeStyle", (
            ("smooth", LEXContextFadeStyleSmooth), ("fine", LEXContextFadeStyleFine),
            ("ordered", LEXContextFadeStyleOrdered), ("cutaway", LEXContextFadeStyleCutaway)))
        _menu_item(menu, LEXContextFadeOpacity, self.OnChooseContextFadeOpacity)
        _menu_item(menu, LEXContextLensRadius, self.OnChooseContextLensRadius).Enable(
            self.contextVisibilityMode == "lens")
        menu.AppendSeparator()
        levels = (("low", LEXContextLow), ("medium", LEXContextMedium), ("high", LEXContextHigh))
        auto = (("auto", LEXContextAutomatic),)
        activity = (("off", LEXContextOff),) + levels
        choice(LEXContextStyle, "contextStyle", auto + _context_style_choices(), rebuild=True)
        choice(LEXContextDensity, "contextDensity", auto + levels, rebuild=True)
        choice(LEXContextHeight, "contextHeight", auto + levels, rebuild=True)
        choice(LEXContextTraffic, "contextTraffic", activity)
        choice(LEXContextPedestrians, "contextPedestrians", activity)
        choice(LEXContextDetail, "contextDetail", levels, rebuild=True)
        choice(LEXContextSeason, "contextSeason", auto + (
            (SEASON_SPRING, LEXContextSeasonSpring), (SEASON_SUMMER, LEXContextSeasonSummer),
            (SEASON_AUTUMN, LEXContextSeasonAutumn), (SEASON_WINTER, LEXContextSeasonWinter)), rebuild=True)
        menu.AppendSeparator()
        _menu_item(menu, LEXContextRegenerate, self.OnRegenerateContext, LEXContextRegenerateHint)
        _menu_item(menu, LEXContextReset, self.OnResetContext, LEXContextResetHint).Enable(
            self._contextNonce is not None)
        _menu_item(menu, LEXContextResetSettings, self.OnResetContextSettings, LEXContextResetSettingsHint)
        _popup(self, menu, event)

    def OnChooseContextFadeOpacity(self, event=None):
        value = _ask_number(self, LEXContextFadeOpacityPrompt, LEXOverlayOpacityField, LEXContextVisibility,
                            round(self.contextFadeOpacity * 100), 0, 100)
        if value is not None:
            self.contextFadeOpacity = value / 100.0
            _save_and_redraw(self)

    def OnChooseContextLensRadius(self, event=None):
        value = _ask_number(self, LEXContextLensRadiusPrompt, LEXContextLensRadiusField, LEXContextVisibility,
                            self.contextLensRadius, 40, 400)
        if value is not None:
            self.contextLensRadius = value
            _save_and_redraw(self)

    def OnToggleLayerVisibility(self, event):
        view_key, layer_key = self._layer_menu_ids.get(event.GetId(), (None, None))
        if view_key is None:
            return
        layers = self.visibleLayers3D if view_key == "3d" else self.visibleLayers2D
        layers[layer_key] = not layers.get(layer_key, True)
        self.SaveEditorState()
        if view_key == "3d" and layer_key == LAYER_CITY_CONTEXT:
            self._update_context_ambient_timer()
        self.on_draw()

    def OnToggleShadowLockView(self, event):
        self.shadowLockToView = not getattr(self, "shadowLockToView", True)
        self.SaveEditorState()
        self.on_draw()

    def OnToggleFpsCounter(self, event):
        self.showFps = not getattr(self, "showFps", False)
        self._fps_last_frame = self._fps_smoothed = None
        self._update_fps_timer()
        self.SaveEditorState()
        self.on_draw()

    def SetAllLayersVisible(self, view_key, visible):
        layers = self.visibleLayers3D if view_key == "3d" else self.visibleLayers2D
        layers.update({key: bool(visible) for key in layers if key != LAYER_CITY_CONTEXT})
        self.SaveEditorState()
        if view_key == "3d":
            self._update_context_ambient_timer()
        self.on_draw()

    def OnToggleCityContext(self, event=None):
        self.visibleLayers3D[LAYER_CITY_CONTEXT] = not self._is_layer_visible("3d", LAYER_CITY_CONTEXT)
        self.SaveEditorState()
        self._update_context_ambient_timer()
        self.on_draw()

    def OnRegenerateContext(self, event=None):
        """A variation for this session only: the nonce is never saved."""
        if not hasattr(self, "exemplar"):
            return
        self._contextNonce = (self._contextNonce or 0) + 1
        self.visibleLayers3D[LAYER_CITY_CONTEXT] = True
        self._rebuild_city_context()
        _refresh_context(self, self.on_draw)

    def OnResetContext(self, event=None):
        if self._contextNonce is None:
            return
        self._contextNonce = None
        self._rebuild_city_context()
        _refresh_context(self, self.on_draw)

    def OnResetContextSettings(self, event=None):
        for name, (_, default, _, _) in CONTEXT_SETTINGS.items():
            setattr(self, name, default)
        self.contextFadeOpacity, self.contextLensRadius, self._contextNonce = 0.20, 140, None
        if hasattr(self, "exemplar"):
            self._rebuild_city_context()
        self._update_context_ambient_timer()
        self._update_context_buttons()
        self.SaveEditorState()
        self._invalidate_pane_cache()
        self._request_draw()

    # snapping

    def OnToggleSnap(self, event):
        if self.snapSize == 0:
            self.snapSize = self.currentSnapSize
            self._rebuild_snap_grid()
        else:
            self.snapSize = 0

    def _rebuild_snap_grid(self):
        points = snap_grid_points(self.lotSizeXOver, self.lotSizeYOver, self.snapSize)
        self.nbSnapLines = len(points)
        self.snapGrids = numpy.asarray(points, dtype=numpy.float32)
        if hasattr(self, "snapButton"):
            self.snapButton.SetValue(self.snapSize > 0)

    def OnSnapButton(self, event):
        (self.OnSetSnap if wx.GetKeyState(wx.WXK_CONTROL) else self.OnToggleSnap)(event)
        self.on_draw()

    def OnSetSnap(self, event):
        dialog = wx.TextEntryDialog(self, LEXSnapGripSize, "LE-X", "%.01f" % self.currentSnapSize)
        if dialog.ShowModal() == wx.ID_OK:
            try:
                value = float(dialog.GetValue())
                if value > 0:  # the grid loops need a positive step
                    self.currentSnapSize = value
                    self.snapSize = 0
                    self.OnToggleSnap(event)
            except ValueError:
                pass
        dialog.Destroy()

    # lifetime and loading

    def OnCloseWindow(self, event):
        self.SaveEditorState()
        if self.LETools:
            self.LETools.Save()
            self.LETools = None
        if hasattr(self, "t2"):
            self.t2.Stop()
        for name in ("previewPlayTimer", "contextAmbientTimer", "fpsTimer"):
            timer = getattr(self, name, None)
            if timer is not None and timer.IsRunning():
                timer.Stop()
        self.Free()
        event.Skip()
        return True

    def Free(self):
        if self.glCanvas2D is None:  # a second close
            return
        self.glCanvas2D.SetCurrent()
        for textures, _ in self.textures.values():
            for texture in textures:
                glDeleteTextures([int(texture)])
        self.s3DTexturesHolder.Free()
        self.glCanvas2D.displayer = None
        self.glCanvas2D = None

    def Img2OGL(self, im, bAlpha):
        return create_texture_2d(*im.size, im.tobytes("raw", "RGBA" if bAlpha else "RGB"),
                                 channels=4 if bAlpha else 3, srgb=getattr(self.glCanvas2D, "srgb", False))

    def Preload_TE_Tex(self):
        """Optional user textures for the transit overlay, keyed (network, 0)."""
        for index, name in {0: "Road", 1: "Train", 2: "ElevatedHighway", 3: "Street", 6: "Avenue", 8: "ElTrain",
                            9: "Monorail", 10: "OneWay", 12: "GroundHighway"}.items():
            try:
                image = Image.open(background_path("TE_%s.jpg" % name))
            except Exception:
                continue
            image = Image.merge("RGBA", image.split() + image.split()[:1])
            self.textures[index, 0] = [[self.Img2OGL(image, True)] * 5, True]

    def GetTextures(self, texID):
        """(is base, GL textures per zoom) of a lot texture."""
        texture = load_lot_texture(self.virtualDAT, texID)
        if texture is None:
            return (False, [])
        if texture.substitutes:
            logger.warning("Lot texture 0x%08X is missing zoom level(s) %s; using %s instead", texID,
                           ", ".join(str(z + 1) for z in texture.substitutes),
                           ", ".join(str(z + 1) for z in texture.substitutes.values()))
        textures = [self.Img2OGL(image, texture.is_overlay) for image in zoom_images(texture)]
        layer = self.lotOverTextures if texture.is_overlay else self.lotBaseTextures
        layer.append(texID + PREVIEW_ZOOM)
        return (not texture.is_overlay, textures)

    def GetTexturesLE(self, texGID, texIID):
        entry = self.virtualDAT.getEntry(0x7AB50E44, texGID, texIID)
        if entry is None:
            return (True, [])
        entry.read_file(None, True, True)
        _, _, rgb, alpha, size = FSHConverter.decodeFSH(entry.content)
        entry.content = entry.rawContent = None
        image = Image.merge("RGBA", Image.frombytes("RGB", size, rgb).split()
                            + (Image.frombytes("L", size, alpha),))
        return (True, [self.Img2OGL(image, True)] * 5)

    def LoadBuildingModel(self, buildingID):
        """Load the viewers of a building or building family; returns its name."""
        self.buildingViewer = []
        self.currentBuilding = 0
        categories = self.virtualDAT.categories
        if buildingID in categories:
            name = categories[buildingID].Name
            found = [d for d in categories[buildingID].descriptors
                     if d.exemplar.GetProp(16)[0] == 2 and d.exemplar.entry.tgi[0] == EXEMPLAR_TYPE]
        else:
            desc = _find_desc(self, BUILDING_CATEGORY_ID, buildingID)
            found = [] if desc is None else [desc]
            name = desc.name if found else None
        if not found:
            return "not found"
        self._contextBuildingDescriptors = list(found)
        for desc in found:
            self.buildingViewer.append(_load_viewer(self, desc, "building"))
        return name

    def _resolve_lot_desc(self, type_flag, propID, families_seen):
        """Descriptor of a prop (type 1) or flora (4) row, or None."""
        if propID in self.virtualDAT.categories:
            if not self._family_members(propID):
                return None
            if propID not in families_seen:
                families_seen.add(propID)
                self.lotFamiliesPropID.append(propID)
            return self._selected_family_desc(propID)
        categories = (PROP_CATEGORY_ID, EFFECT_CATEGORY_ID) if type_flag == 1 else (FLORA_CATEGORY_ID,)
        return next((d for d in (_find_desc(self, c, propID) for c in categories) if d is not None), None)

    def RebuildVars(self):
        """Refresh the asset lists of the lot after an edit."""
        self.lotFamiliesPropID, self.lotPropDescs, self.lotEffectDescs, self.lotFloraDescs = [], [], [], []
        bases, overlays = {t[3] for t in self.texBases}, {t[3] for t in self.texOverlays}
        self.lotBaseTextures = [t for t in self.lotBaseTextures if t - 3 in bases]
        self.lotOverTextures = [t for t in self.lotOverTextures if t - 3 in overlays]
        families_seen, memo, seen = set(), {}, set()
        rows = self.exemplar.GetPropRange(ROW_IDS.start, ROW_IDS.stop)
        for prop_id in ROW_IDS:
            values = rows.get(prop_id)
            if values is None:
                break
            kind = values[0]
            if kind not in (1, 4):
                continue
            key = (kind, values[12])
            if key not in memo:
                memo[key] = self._resolve_lot_desc(kind, values[12], families_seen)
            desc = memo[key]
            if desc is None:
                continue
            if kind == 4:
                target = self.lotFloraDescs
            else:
                target = self.lotEffectDescs if IsEffectDesc(desc) else self.lotPropDescs
            if (id(target), desc) not in seen:
                seen.add((id(target), desc))
                target.append(desc)
        if self.LETools:
            self.LETools.ReBuildLot()
        if not self.is_t21:
            self._rebuild_city_context()
        self.RefreshAssetBrowser()

    def LoadPropModel(self, propID, in_lot=True):
        """(viewer, name); with in_lot the model joins the asset list of the lot."""
        return _load_object_model(self, propID, (PROP_CATEGORY_ID, EFFECT_CATEGORY_ID), in_lot, False)

    def LoadFloraModel(self, propID, in_lot=True):
        return _load_object_model(self, propID, (FLORA_CATEGORY_ID,), in_lot, True)

    def _collect_effect_model_ids(self):
        category = self.virtualDAT.categories.get(EFFECT_CATEGORY_ID)
        descriptors = category.descriptors if category is not None else ()
        return {d.exemplar.entry.tgi[2] for d in descriptors if IsEffectDesc(d)}

    def PreCacheObject(self, values):
        """Add one row to the render lists; the row is kept and extended with the model name."""
        kind = values[0]
        if kind == 0:
            self.building = values
            values.append(self.LoadBuildingModel(values[12]))
        elif kind in (1, 4):
            cache, load, records, viewers = (
                (self._propViewerByModel, self.LoadPropModel, self.props, self.propViewers) if kind == 1
                else (self._floraViewerByModel, self.LoadFloraModel, self.floras, self.floraViewers))
            model = values[12]
            effect = kind == 1 and model in self._effectModelIds
            if model not in cache:
                cache[model] = load(model)
            viewer, name = cache[model]
            values.append(name)
            records.append(values)
            viewers.append(viewer)
            if effect:
                self.effects.append(values)
        elif kind == 2:
            texture_id = values[12]
            if texture_id not in self.textures:
                base, textures = self.GetTextures(texture_id)
                self.textures[texture_id] = [textures, base]
            record = [ToTileOrigin(values[3]), ToTileOrigin(values[5]), values[2], texture_id, values[11]]
            (self.texBases if self.textures[texture_id][1] else self.texOverlays).append(record)
        elif kind in (5, 6):
            record = [ToTileOrigin(values[3]), ToTileOrigin(values[5]), values[2], 8960, values[11]]
            (self.waters if kind == 5 else self.lands).append(record)
        elif kind == TRANSIT_OBJECT_TYPE:
            self.te.append(self._cached_transit_with_path(values))

    def PreCache(self):
        """Load everything the lot shows."""
        self.glCanvas2D.SetCurrent()
        # These are keyed by id(), which new exemplars can reuse.
        self._temporal_cache.clear()
        self._lighting_state_cache.clear()
        self._prelit_cache.clear()
        self._temporal_cache_key = self._lighting_state_cache_key = None
        self.LEAnimMissing = ResourceViewer(662775840, (698733036, 707025145, 743768064), self.virtualDAT, None)
        self.LEAnimMissing.PreLoad(self.virtualDAT, self.s3DTexturesHolder)
        self.textures = {}
        _reset_scene(self)
        self._sc4path_cache = {}
        self._propViewerByModel, self._floraViewerByModel, self._summary_prop_descs = {}, {}, {}
        self._effectModelIds = self._collect_effect_model_ids()
        base, textures = self.GetTextures(ROAD_TEXTURE)
        self.textures[ROAD_TEXTURE] = [textures, base]
        base, textures = self.GetTexturesLE(0xCB6B7BD9, MARKER_TEXTURE)
        self.textures[MARKER_TEXTURE] = [textures, base]
        self.lotOverTextures, self.lotBaseTextures = [], []
        self.Preload_TE_Tex()
        rows = self.exemplar.GetPropRange(ROW_IDS.start, ROW_IDS.stop)
        for prop_id in ROW_IDS:
            values = rows.get(prop_id)
            if values is None:
                break
            self.PreCacheObject(values[:])

    def _cached_transit_with_path(self, values):
        values = ensure_transit_values(values[:])
        data = cached_transit(values)
        data.append(self._resolve_sc4path_info(values[15]))
        return data

    def _update_cached_transit(self, values):
        replacement = self._cached_transit_with_path(values)
        for index, item in enumerate(self.te):
            if len(item) > 5 and item[5] == values[11]:
                self.te[index] = replacement
                return
        self.te.append(replacement)

    def _resolve_sc4path_info(self, iid):
        iid = int(iid) & 0xFFFFFFFF
        if iid == 0:
            return {"iid": 0, "path_file": None, "entry": None, "error": ""}
        info = self._sc4path_cache.get(iid)
        if info is None:
            info = self._sc4path_cache[iid] = load_sc4path_info(self.virtualDAT, iid)
        return info

    def _apply_t21_toolbar_visibility(self):
        lot_only = (MODE_EDIT_BUILDING, *TEXTURE_MODES, MODE_EDIT_TRANSIT, *CONSTRAINT_EDIT_MODES)
        lot = not self.is_t21
        for mode in lot_only:
            button = self.modeButtons.get(mode)
            if button is not None:
                button.Show(lot)
        for name in ("iconBtn", "contextMenuHolder"):
            if hasattr(self, name):
                getattr(self, name).Show(lot)
        if hasattr(self, "t21Bar"):
            self.t21Bar.Show(self.is_t21)
            self.t21Panel.Show(self.is_t21)
            if lot:
                self.t21ReadOnlyBar.Hide()
            self.inspector.Layout()
        if self.is_t21 and self.modeEdit in lot_only:
            self.modeEdit = MODE_EDIT_PROP
            if hasattr(self, "_sync_mode_buttons"):
                self._sync_mode_buttons()
        self.Layout()

    def Display(self, exemplar, virtualDAT, bForIcon=False):
        wx.BeginBusyCursor()
        try:
            self._contextNonce = None
            self._icon_render = bool(bForIcon)
            if exemplar is not getattr(self, "exemplar", None):
                self._undo_stack, self._redo_stack = [], []
                self._update_undo_buttons()
            self.exemplar = exemplar
            self.virtualDAT = virtualDAT
            self.is_t21 = bool(getattr(exemplar, "IsT21", None) and exemplar.IsT21())
            x, y = self._exemplar_lot_size()
            self.lotSizeX, self.lotSizeY = x, y
            self.lotSizeXOver, self.lotSizeYOver = x * 16, y * 16  # metres
            self.lotSizeXOffset, self.lotSizeYOffset = x * 8, y * 8
            self._apply_preview_night_mode()
            self._update_temporal_controls()
            self._release_t21_gl_textures()  # before PreCache drops the texture list
            self.PreCache()
            self._t21_display(exemplar, virtualDAT)
            if self.is_t21:
                self._context_cache_key = self._context_scene = self._context_mesh = None
            else:
                self._rebuild_city_context()
            self.posx, self.posy, self.posz = 0, 0, 10
            self.pos3Dx, self.pos3Dy, self.pos3Dz = 0, 0, -10
            self._update_lot_context()
            self._update_context_buttons()
            self._update_context_ambient_timer()
            if not bForIcon:
                self.RefreshAssetBrowser()
                self.UpdateSelectionInspector()
        finally:
            wx.EndBusyCursor()
        self.t2 = wx.CallLater(500, self.on_draw)

    # frames

    def init_gl(self):
        self.glCanvas2D.displayer = self
        self.glCanvas2D.SetCurrent()
        glClearColor(0.5, 0.5, 0.5, 0.0)
        glClearDepth(1.0)
        glClearStencil(0)
        glEnable(GL_MULTISAMPLE)
        glDisable(GL_CULL_FACE)

    def _request_draw(self, ambient=False):
        """Queue one paint; drawing inside input handlers would delay the next events."""
        if self.glCanvas2D:
            self.glCanvas2D.Refresh(False)

    def on_draw(self):
        canvas = self.glCanvas2D
        if not canvas:  # a late CallLater after the window closed
            return
        try:
            canvas.SetCurrent()
        except RuntimeError:
            return
        if os.environ.get("SC4PIM_GL_DEBUG") and getattr(self, "_gl_dbg_panel", None) != self.panel:
            self._gl_dbg_panel = self.panel
            logger.debug("lot on_draw: panel=%s ClientSize=%s ContentScaleFactor=%s", self.panel,
                         tuple(canvas.GetClientSize()), canvas.GetContentScaleFactor())
        if self.modeEdit == MODE_EDIT_PAN and self.panel in (1, 2, 3):
            if self._pane_at_x(getattr(canvas, "click_x", 0), canvas.GetClientSize()[0]) == "2d":
                self.posx -= canvas.dx * 0.25
                self.posy -= canvas.dy * 0.25
            else:
                self.pos3Dx -= canvas.dx * 0.25
                self.pos3Dy += canvas.dy * 0.25
        canvas.dx = canvas.dy = 0
        started = time.perf_counter() if getattr(self, "showFps", False) else None
        glClear(GL_COLOR_BUFFER_BIT | GL_DEPTH_BUFFER_BIT)
        # While the 2D pane is panned the unchanged 3D pane comes from a snapshot.
        if (self.panel == 3 and self.modeEdit == MODE_EDIT_PAN and canvas.HasCapture()
                and self._pane_at_x(canvas.click_x, canvas.GetClientSize()[0]) == "2d"):
            self._draw_pane_cached("3d", self.Draw3D)
            self.Draw2D()
        else:
            if self.panel in (2, 3):
                self.Draw2D()
            if self.panel in (1, 3):
                self.Draw3D()
        if started is not None:
            self._draw_fps_overlay((time.perf_counter() - started) * 1000.0)
        canvas.SwapBuffers()

    def _draw_fps_overlay(self, render_ms):
        """CPU time of this frame and the smoothed repaint rate."""
        canvas = self.glCanvas2D
        width, height = canvas.GetPhysicalSize()
        if width <= 0 or height <= 0:
            return
        now = time.perf_counter()
        last, self._fps_last_frame = self._fps_last_frame, now
        if last is not None and 0.0 < now - last < 1.0:
            fps = 1.0 / (now - last)
            old = self._fps_smoothed
            self._fps_smoothed = fps if old is None else old * 0.9 + fps * 0.1
        label = "%5.1f ms" % render_ms
        if self._fps_smoothed is not None:
            label = "%s | %3.0f fps" % (label, self._fps_smoothed)
        glViewport(0, 0, width, height)
        glDisable(GL_DEPTH_TEST)
        _blend()
        scale = 1.4 * canvas.GetContentScaleFactor()
        canvas.renderer.primitives.text(10, height - 14 - 12.0 * scale, label,
                                        SC4Matrix.ortho(0, width, 0, height, -1, 1), color=(1.0, 0.85, 0.2, 1.0),
                                        scale=scale)
        glDisable(GL_BLEND)

    def _invalidate_pane_cache(self):
        self._pane_cache_pane = self._pane_cache_key = None

    def _pane_cache_state_key(self, pane):
        flat = pane == "2d"
        layers = self.visibleLayers2D if flat else self.visibleLayers3D
        return (pane, self.zoom2D if flat else self.zoom3D, self.rotation2D if flat else self.rotation3D,
                self.viewScale2D if flat else self.viewScale3D, self.panel, self.nightMode, self.previewMinutes,
                self.previewDate, tuple(sorted(layers.items())), None if flat else self._context_cache_key,
                tuple(self.glCanvas2D.GetPhysicalSize()))

    def _draw_pane_cached(self, pane, draw_func):
        canvas = self.glCanvas2D
        width, height = canvas.GetPhysicalSize()
        if width <= 0 or height <= 0:
            return
        key = self._pane_cache_state_key(pane)
        target = self._pane_cache_target
        if target is not None and (target.width, target.height) != (width, height):
            target.release_gl()
            target = self._pane_cache_target = None
        if target is None or self._pane_cache_pane != pane or self._pane_cache_key != key:
            if target is None:
                try:
                    target = RenderTarget(width, height, srgb=getattr(canvas, "srgb", False))
                except RuntimeError:
                    draw_func()
                    return
                self._pane_cache_target = target
            with target.bound():
                glClear(GL_COLOR_BUFFER_BIT | GL_DEPTH_BUFFER_BIT)
                draw_func()
            target.resolve()
            glBindFramebuffer(GL_FRAMEBUFFER, 0)
            self._pane_cache_pane, self._pane_cache_key = pane, key
        rect = self._pane_rect(pane, self.size[0])
        if rect is None:
            return
        scale = canvas.GetContentScaleFactor()
        x0, x1 = int(rect[0] * scale), min(width, int((rect[0] + rect[1]) * scale))
        if x1 <= x0:
            return
        glViewport(x0, 0, x1 - x0, height)
        glDisable(GL_DEPTH_TEST)
        glDisable(GL_BLEND)
        u0, u1 = x0 / float(width), x1 / float(width)
        sampler = canvas.renderer.samplers.get(GL_NEAREST, GL_NEAREST, GL_CLAMP_TO_EDGE, GL_CLAMP_TO_EDGE)
        canvas.renderer.primitives.quad(FULL_SCREEN_QUAD, SC4Matrix.identity(),
                                        uvs=((u0, 0.0), (u1, 0.0), (u1, 1.0), (u0, 1.0)), texture=target.color,
                                        sampler=sampler)

    # 2D drawing

    def DrawQuad(self, x, y, flag, texID, bAlpha, bHighlighted=False, tint=WHITE):
        try:
            texture = self.textures[texID][0][min(self.zoom2D, 4)]
        except Exception:
            texture = None
        if bAlpha:
            _blend()
        else:
            glDisable(GL_BLEND)
        renderer = self.glCanvas2D.renderer
        points = _tile_points(self, x, y)
        if texture is not None:
            renderer.primitives.quad(points, self._render_context.mvp, color=tint,
                                     uvs=texture_coords_for_flag(flag), texture=texture,
                                     sampler=_tile_sampler(renderer))
        if bHighlighted:
            _blend(GL_ONE, GL_ONE)
            renderer.primitives.quad(points, self._render_context.mvp, color=(1, 0, 0, 1))
            glDisable(GL_BLEND)

    def DrawQuads(self, records, bAlpha, tint=WHITE):
        self._draw_tile_batches(records, bAlpha, tint, three_d=False)

    def DrawQuads3D(self, records, bAlpha):
        self._draw_tile_batches(records, bAlpha, (*self._lot_environment_light(), 1.0), three_d=True)

    def _ensure_static_cache_cleaner(self, renderer):
        if not getattr(self, "_static_cache_cleaner_registered", False):
            self._static_cache_cleaner_registered = True
            if hasattr(renderer, "register"):
                renderer.register(_StaticCacheCleaner(self))

    def _release_tile_batch_cache(self):
        primitives = getattr(getattr(self.glCanvas2D, "renderer", None), "primitives", None)
        tiles = getattr(self, "_tile_batch_cache", None) or {}
        markers = getattr(self, "_marker_batch_cache", None) or {}
        snap = getattr(self, "_snap_grid_cache", None)
        if primitives is not None:
            batches = [batch for _, group in tiles.values() for _, batch in group]
            batches += [batch for entry in markers.values() for batch in entry[1:3]]
            if snap is not None:
                batches.append(snap[1])
            for batch in batches:
                primitives.release_static_batch(batch)
        tiles.clear()
        markers.clear()
        self._snap_grid_cache = None

    def _tile_batch_signature(self, records, zoom, three_d, bAlpha):
        entries = []
        for record in records:
            try:
                entries.append((record[0], record[1], record[2], int(self.textures[record[3]][0][zoom])))
            except Exception:
                continue
        return (zoom, three_d, bAlpha, self.lotSizeXOffset, self.lotSizeYOffset, tuple(entries))

    def _draw_tile_batches(self, records, bAlpha, tint, three_d):
        """Draw (x, y, flag, texture ID) tiles from static buffers, rebuilt only on change."""
        if not records:
            return
        zoom = min(self.zoom3D if three_d else self.zoom2D, 4)
        renderer = self.glCanvas2D.renderer
        primitives = renderer.primitives
        cache = getattr(self, "_tile_batch_cache", None)
        if cache is None:
            cache = self._tile_batch_cache = {}
        self._ensure_static_cache_cleaner(renderer)
        layer = ("base" if records is getattr(self, "texBases", None)
                 else "overlay" if records is getattr(self, "texOverlays", None) else "other")
        slot = (layer, three_d, bAlpha)
        signature = self._tile_batch_signature(records, zoom, three_d, bAlpha)
        cached = cache.get(slot)
        if cached is None or cached[0] != signature:
            for _, batch in cached[1] if cached else ():
                primitives.release_static_batch(batch)
            # Tiles may be grouped by texture unless blended tiles share a cell, where order counts.
            cells = [(r[0], r[1]) for r in records]
            reorder = not bAlpha or len(cells) == len(set(cells))
            groups, by_texture = [], {}
            for record in records:
                x, y, flag, texture_id = record[:4]
                try:
                    texture = self.textures[texture_id][0][zoom]
                except Exception:
                    continue
                name = int(texture)
                group = by_texture.get(name) if reorder else (
                    groups[-1] if groups and int(groups[-1][0]) == name else None)
                if group is None:
                    group = by_texture[name] = (texture, [], [])
                    groups.append(group)
                group[1].append(_tile_points(self, x, y, three_d))
                group[2].append(texture_coords_for_flag(flag))
            batches = [(texture, primitives.create_static_quad_batch(quads, uvs)) for texture, quads, uvs in groups]
            cached = cache[slot] = (signature, [(t, b) for t, b in batches if b is not None])
        if bAlpha:
            _blend()
        else:
            glDisable(GL_BLEND)
        primitives.draw_static_batches(GL_TRIANGLES, cached[1], self._render_context.mvp, tint=tint,
                                       sampler=_tile_sampler(renderer), texture_mode=1)

    def DrawHighLight(self, minx, miny, maxx, maxy, color=(1, 0, 0)):
        _outline_boxes(self, [(minx, miny, maxx, maxy)], color)

    def DrawQuadsHighLight(self, quads, color=(1, 0, 0)):
        _outline_boxes(self, quads, color)

    def _DrawConstraintOutlines(self, constraints, color):
        if constraints:
            _outline_boxes(self, [tile_quad(t[0], t[1]) for t in constraints], color)

    def DrawQuadColor(self, flag, minx, miny, maxx, maxy, color, bMissing):
        """A tinted marker box with the arrow texture that shows its orientation."""
        x, y = -self.lotSizeXOffset, -self.lotSizeYOffset
        minx, maxx, miny, maxy = minx + x, maxx + x, miny + y, maxy + y
        renderer = self.glCanvas2D.renderer
        mvp = self._render_context.mvp
        _blend()
        renderer.primitives.rect(minx, miny, maxx, maxy, mvp, color=color)
        alpha = marker_detail_alpha(color[3])
        renderer.primitives.rect(minx, miny, maxx, maxy, mvp, color=(*color[:3], alpha), filled=False)
        try:
            texture = self.textures[MARKER_TEXTURE][0][0]
        except Exception:
            texture = None
        if texture is not None:
            points = ((minx, maxy, 0), (minx, miny, 0), (maxx, miny, 0), (maxx, maxy, 0))
            renderer.primitives.quad(points, mvp, color=(1.0, 1.0, 1.0, alpha), uvs=texture_coords_for_flag(flag),
                                     texture=texture, sampler=_tile_sampler(renderer))
        glDisable(GL_BLEND)
        if bMissing:
            self.missingLines.extend(((minx, miny), (maxx, maxy), (minx, maxy), (maxx, miny)))

    def DrawQuadColorBatch(self, markers, color, *, cache_slot=None):
        """DrawQuadColor for many (flag, minx, miny, maxx, maxy, missing) markers of one colour."""
        if not markers:
            return
        x, y = -self.lotSizeXOffset, -self.lotSizeYOffset
        renderer = self.glCanvas2D.renderer
        primitives = renderer.primitives
        mvp = self._render_context.mvp
        fill = outline_batch = None
        if cache_slot is None:
            quads, uvs, outline, crosses = _marker_geometry(markers, x, y)
        else:
            cache = getattr(self, "_marker_batch_cache", None)
            if cache is None:
                cache = self._marker_batch_cache = {}
            self._ensure_static_cache_cleaner(renderer)
            signature = (x, y, tuple(markers))
            cached = cache.get(cache_slot)
            if cached is None or cached[0] != signature:
                for batch in cached[1:3] if cached else ():
                    primitives.release_static_batch(batch)
                quads, uvs, outline, crosses = _marker_geometry(markers, x, y)
                cached = cache[cache_slot] = (signature, primitives.create_static_quad_batch(quads, uvs),
                                              primitives.create_static_line_batch(outline), crosses)
            _, fill, outline_batch, crosses = cached
        if crosses:
            self.missingLines.extend(crosses)
        _blend()
        alpha = marker_detail_alpha(color[3])
        edge, arrow = (*color[:3], alpha), (1.0, 1.0, 1.0, alpha)
        try:
            texture = self.textures[MARKER_TEXTURE][0][0]
        except Exception:
            texture = None
        sampler = None if texture is None else _tile_sampler(renderer)
        if fill is not None:
            primitives.draw_static_batches(GL_TRIANGLES, ((0, fill),), mvp, tint=color, texture_mode=0)
            if outline_batch is not None:
                primitives.draw_static_batches(GL_LINES, ((0, outline_batch),), mvp, tint=edge, texture_mode=0)
            if texture is not None:
                primitives.draw_static_batches(GL_TRIANGLES, ((texture, fill),), mvp, tint=arrow, sampler=sampler,
                                               texture_mode=1)
        else:
            primitives.quad_batch(quads, mvp, color=color)
            primitives.draw(GL_LINES, outline, mvp, color=edge)
            if texture is not None:
                primitives.quad_batch(quads, mvp, color=arrow, uv_quads=uvs, texture=texture, sampler=sampler)
        glDisable(GL_BLEND)

    def Draw2D(self):
        """Draw the 2D pane; what lies under the mouse or the drag box becomes self.highlighted."""
        self.missingLines = []
        glDisable(GL_DEPTH_TEST)
        glDisable(GL_BLEND)
        if not _set_2d_view(self):
            return
        glViewport(*self._render_viewport)
        rot2D = -self.rotation2D * 90.0
        scaling = LotEditorWin.zoomScale[self.zoom2D] * self.viewScale2D
        px, py = _lot_point(self, self.glCanvas2D.mouseX, self.glCanvas2D.mouseY)
        hovered = False
        self.highlighted, self.quadHighs = [], []

        def pick(object_id, box, status=None):
            nonlocal hovered
            if self.dragSelect:
                if QuadInQuad(box, self.dragQuad):
                    self.highlighted.append(object_id)
                    self.quadHighs.append(box)
            elif _inside(box, px, py):
                hovered = True
                if status is not None:
                    self.SetStatusText(status(), 5)
                self.highlighted, self.quadHighs = [object_id], [box]

        if self.is_t21:
            self._t21_draw_backdrop_2d()
        for mode, layer, edit, blended in ((MODE_BASETEX_ONLY, LAYER_BASE, MODE_EDIT_BASETEX, False),
                                           (MODE_OVERTEX_ONLY, LAYER_OVERLAY, MODE_EDIT_OVERTEX, True)):
            if self.modeDisplay & mode and self._is_layer_visible("2d", layer):
                records = self.texOverlays if blended else self.texBases
                if self.modeEdit == edit:
                    for t in records:
                        pick(t[4], tile_quad(t[0], t[1]), lambda: hex2str(t[3]))
                self.DrawQuads(records, blended)
        if self.modeDisplay & MODE_CONSTRAINT_ONLY:
            for records, layer, edit, label in (
                    (self.waters, LAYER_WATER, MODE_EDIT_CONSTRAINT, LEXConstraintWater),
                    (self.lands, LAYER_LAND, MODE_EDIT_CONSTRAINT_LAND, LEXConstraintLand)):
                if not self._is_layer_visible("2d", layer):
                    continue
                # The type that the current mode does not place is dimmed.
                dim = 0.35 if self.modeEdit in CONSTRAINT_EDIT_MODES and self.modeEdit != edit else 1.0
                tint = (*self.overlayColors[layer], dim * self.overlayOpacities[layer])
                if self.modeEdit in CONSTRAINT_EDIT_MODES:
                    for t in records:
                        pick(t[4], tile_quad(t[0], t[1]), lambda: label)
                self.DrawQuads([(t[0], t[1], t[2], MARKER_TEXTURE) for t in records], True, tint=tint)
                self._DrawConstraintOutlines(records, tint)
        editing_transit = self.modeEdit == MODE_EDIT_TRANSIT
        if self.modeDisplay & MODE_TE_ONLY and self._is_layer_visible("2d", LAYER_TRANSIT):
            def transit_status():
                text = "%s %s" % (network_label(data[3][0]), mask_label(data[4]))
                path = transit_path_status(data)
                return "%s - %s" % (text, path) if path and path != "No SC4Path ID" else text

            for data in self.te:
                if editing_transit:
                    pick(data[5], tile_quad(data[0], data[1]), transit_status)
                draw_transit_overlay(self, data, editing_transit, rot2D, scaling)
        if self._sc4paths_visible("2d"):
            for data in self.te:
                draw_sc4path_overlay_2d(self, data, editing_transit)
        if self._is_layer_visible("2d", LAYER_ROAD_EDGES):
            self.DrawQuads(self._road_edge_records(), True, tint=_overlay_rgba(self, LAYER_ROAD_EDGES))
        if self.snapSize != 0 and self._is_layer_visible("2d", LAYER_SNAP_GRID):
            _draw_snap_grid(self)

        def height_label(row):
            return (ToCoord(row[3]) - self.lotSizeXOffset, ToCoord(row[5]) - self.lotSizeYOffset,
                    "%.02f" % ToCoord(row[4]))

        building = self.building
        if self.modeDisplay & MODE_BUILDING_ONLY and self._is_layer_visible("2d", LAYER_BUILDING) and building:
            box = box_of(building)
            if self.modeEdit == MODE_EDIT_BUILDING:
                pick(building[11], box, lambda: hex2str(building[12]) + ":" + building[-1])
            alpha = marker_overlay_alpha(self.modeEdit, MODE_EDIT_BUILDING, self.overlayOpacities[LAYER_BUILDING])
            missing = self.buildingViewer == [] or self.buildingViewer[self.currentBuilding] is None
            self.DrawQuadColor(building[2], *box, (*self.overlayColors[LAYER_BUILDING], alpha), missing)
            if building[4] != 0 and building[11] in self.selected:
                self._draw_text(*height_label(building), rot2D)

        selected = set(self.selected)
        for kind, edit, layer, slot in ((1, MODE_EDIT_PROP, LAYER_PROPS, "props"),
                                        (4, MODE_EDIT_FLORA, LAYER_FLORA, "floras")):
            if not self._lot_objects_visible("2d", kind):
                continue
            markers, labels = [], []
            pairs = zip(self.props, self.propViewers) if kind == 1 else ((r, True) for r in self.floras)
            for row, viewer in pairs:
                shown = self._shown_row(row)
                box = box_of(shown)
                if self.modeEdit == edit:
                    pick(row[11], box, lambda: hex2str(row[12]) + ":" + row[-1]
                         + (" " + hex2str(row[11]) if kind == 1 else ""))
                markers.append((shown[2], *box, viewer is None))
                if row[4] != 0 and row[11] in selected:
                    labels.append(height_label(shown))
            alpha = marker_overlay_alpha(self.modeEdit, edit, self.overlayOpacities[layer])
            self.DrawQuadColorBatch(markers, (*self.overlayColors[layer], alpha), cache_slot=slot)
            for label in labels:
                self._draw_text(*label, rot2D)

        if self._is_layer_visible("2d", LAYER_SELECTION):
            self.DrawQuadsHighLight(self.quadHighs, _overlay_rgba(self, LAYER_SELECTION))
            self.DrawQuadsHighLight(self.quadSelected, (1, 1, 1))
            if self.dragQuad is not None:
                self.DrawHighLight(*self.dragQuad, (1, 1, 1))
        if self._is_layer_visible("2d", LAYER_MISSING):
            positions = numpy.asarray(self.missingLines, dtype=numpy.float32)
            if len(positions):
                _blend()
                self.glCanvas2D.renderer.primitives.draw(GL_LINES, positions, self._render_context.mvp,
                                                         color=_overlay_rgba(self, LAYER_MISSING))
                glDisable(GL_BLEND)
        if self._is_layer_visible("2d", LAYER_CARDINALS):
            self.DrawCardinalLabels(rot2D, scaling)
        if not hovered:
            self.SetStatusText("", 5)

    def DrawCardinalLabels(self, rot2D, scaling):
        x, y = self.lotSizeXOffset, self.lotSizeYOffset
        if not x or not y:
            return
        # A T21 tile shows turned against the city, so turn the labels back.
        turns = (self.rotation2D - self._t21_user_view_rot["2d"]) % 4 if self.is_t21 else 0
        for label, lx, ly in cardinal_label_points(x, y, 6.0, turns):
            self._draw_text(lx, ly, label, rot2D, color=_overlay_rgba(self, LAYER_CARDINALS), scale=0.3)

    def _draw_text(self, x, y, text, rot2D, color=WHITE, scale=0.18):
        _blend()
        self.glCanvas2D.renderer.primitives.text(x, y, text, self._render_context.mvp, color=color, scale=scale,
                                                 rotation=-rot2D, flip_y=True)  # the 2D view negates y
        glDisable(GL_BLEND)

    # 3D drawing

    def _ensure_s3d_shader_program(self):
        if self.s3d_shader_program is None:
            self.s3d_shader_program = self.glCanvas2D.renderer.register(SC4LightingProgram())
        return self.s3d_shader_program

    def _ensure_shadow_program(self):
        if self.s3d_shadow_program is None:
            self.s3d_shadow_program = self.glCanvas2D.renderer.register(SC4ShadowProgram())
        return self.s3d_shadow_program

    def _shadow_light_dir(self):
        """Lot-space sun direction, -y down; locked, the sun keeps its direction on screen."""
        length = 1.0 / max(math.tan(math.radians(self.SHADOW_SUN_PITCH)), 1.0e-3)
        azimuth = self.SHADOW_SUN_AZIMUTH + self.SHADOW_AZIMUTH_OFFSET
        if getattr(self, "shadowLockToView", True):
            azimuth -= self.rotation3D * 90.0  # the view steps only, not the fixed camera tilt
        azimuth = math.radians(azimuth)
        return (length * math.sin(azimuth), -1.0, length * math.cos(azimuth))

    def _shadow_flatten_matrix(self):
        """Projects geometry along the sun onto the ground plane."""
        dx, dy, dz = self._shadow_light_dir()
        if abs(dy) < 1.0e-4:
            dy = -1.0
        matrix = numpy.identity(4, dtype=numpy.float64)
        matrix[0, 1], matrix[1, 1], matrix[2, 1] = -dx / dy, 0.0, -dz / dy
        return matrix

    def _lot_lighting_state(self, exemplar, lighting_kind="model"):
        """Shared dict, read only: the shader skips uploads for the same object."""
        profile = getattr(self, "lightingProfile", None)
        key = (self.nightMode, id(profile), self.previewMinutes, self.previewDate.month)
        if self._lighting_state_cache_key != key:
            self._lighting_state_cache_key = key
            self._lighting_state_cache.clear()
        prelit = self._prelit_cache.get(id(exemplar))
        if prelit is None:
            prelit = self._prelit_cache[id(exemplar)] = bool(model_is_prelit(exemplar))
        state = self._lighting_state_cache.get((lighting_kind, prelit))
        if state is None:
            state = dict(NIGHT_PRESET if self.nightMode else DAY_PRESET)
            if profile is not None:
                state["global_color"] = profile.sample_global_light(self.previewMinutes, self.previewDate.month)
                state["terrain_shadow_amount"] = (profile.flora_shadow_amount if lighting_kind == "flora"
                                                  else profile.model_shadow_amount)
                environment = profile.sample_environment_color(state["terrain_normal"])
                state["use_environment_map"] = environment is not None
                if environment is not None:
                    state["environment_color"] = environment
            state["prelit"] = prelit
            self._lighting_state_cache[lighting_kind, prelit] = state
        return state

    def _lot_environment_light(self):
        state = dict(self._lot_lighting_state(None))
        profile = getattr(self, "lightingProfile", None)
        if profile is not None:
            state["terrain_shadow_amount"] = profile.terrain_shadow_amount
        return approximate_model_light(state)

    def _flush_model_batches(self, batches):
        if not batches:
            return
        program = self._ensure_s3d_shader_program()
        cache = getattr(self, "_frame_sc4model_cache", None)
        try:
            # Sorted by lighting dict so that its uniforms upload once.
            for (mesh, _), (lighting, mvps, normals, translated) in sorted(
                    batches.items(), key=lambda item: id(item[1][0])):
                if translated and cache is not None:
                    _draw_instances(self, mesh, program, lighting,
                                    _translated_mvps(cache, "main_base_mvp", translated), None)
                if mvps:
                    _draw_instances(self, mesh, program, lighting, mvps, normals)
        finally:
            program.unbind()
        batches.clear()

    def _flush_shadow_batches(self, batches):
        if not batches:
            return
        program = self._ensure_shadow_program()
        cache = getattr(self, "_frame_sc4model_cache", None)
        try:
            for (mesh, projection), (mvps, translated) in list(batches.items()):
                draw = functools.partial(_draw_instances, self, mesh, program, None, shadow=True,
                                         shadow_projection=projection)
                if translated and cache is not None:
                    draw(_translated_mvps(cache, "shadow_base_mvp", translated), None)
                if mvps:
                    draw(mvps, None)
        finally:
            program.unbind()
        batches.clear()

    def _submit_s3d_model(self, mesh, shader_program, lighting_state, batches, shadow=False,
                          shadow_projection=None, translated_pos=None, mirrored=False):
        """Queue a mesh for instanced drawing, or draw it now."""
        translated = translated_pos is not None
        if shadow and batches is not None:  # order is irrelevant in the stencil pass
            batch = batches.setdefault((mesh, shadow_projection), [[], []])
            batch[translated].append(translated_pos if translated else self._render_context.mvp)
            return
        if not shadow and batches is not None:
            batchable = getattr(mesh, "_le_batchable", None)
            if batchable is None:  # blended meshes depend on the order of drawing
                batchable = not any(m.get("flags", 0) & 16 for m in getattr(mesh, "matBlocks", ()))
                try:
                    mesh._le_batchable = batchable
                except Exception:
                    pass
            if batchable:
                batch = batches.setdefault((mesh, bool(lighting_state.get("prelit"))), [lighting_state, [], [], []])
                if translated:
                    batch[3].append(translated_pos)
                else:
                    batch[1].append(self._render_context.mvp)
                    batch[2].append(self._render_context.normal_matrix)
                return
            self._flush_model_batches(batches)
        normal = None
        if translated:
            base = "shadow_base_mvp" if shadow else "main_base_mvp"
            mvp = _translated_mvps(self._frame_sc4model_cache, base, [translated_pos])[0]
        else:
            mvp = self._render_context.mvp
            if not shadow:
                normal = self._render_context.normal_matrix
        extra = {"shadow": True, "shadow_projection": shadow_projection} if shadow else {"mirrored": mirrored}
        mesh.draw(self.s3DTexturesHolder, shader_program, lighting_state, mvp, normal,
                  frame_time=getattr(self, "_animation_frame_time", None), **extra)

    def DrawModel(self, rtk, resource, rot2D, rot, rotFlag, zoom, viewZoom=None, model_batches=None, shadow=False,
                  shadow_direction=None, shadow_origin_y=0.0, anchor=None, mirrored=False):
        """Draw the current occupant state of a resource viewer."""
        if resource is None or resource.viewingData == []:
            return
        if not (getattr(resource, "zoom_mask", 0x1F) >> min(zoom, 4)) & 1:
            return
        states = getattr(resource, "stateCount", len(resource.viewingData))
        state = 0
        exemplar = getattr(resource, "lighting_exemplar", None)
        if getattr(self, "nightMode", False):
            night = int(getattr(resource, "night_state", 0) or 0)
            if 0 < night < states:
                state = night
        if state == 0 and states >= 2:  # out of its schedule a two-state prop shows state 1
            state = timer_state_index(self._temporal_state_for_exemplar(exemplar), states)
        if shadow:
            program, lighting = self._ensure_shadow_program(), None
        else:
            program = self._ensure_s3d_shader_program()
            lighting = self._lot_lighting_state(exemplar, getattr(resource, "lighting_kind", "model"))
        # A state can have several models, each with its own offset.
        grouped = getattr(resource, "stateModels", None)
        members = grouped.get(state, ()) if grouped is not None else ((resource.viewingData[state], None),)
        for model, offset in members:
            self._draw_state_member(
                model, rtk if offset is None else tuple(map(ToCoord, offset[:3])), rot2D, rot, rotFlag, zoom,
                program, lighting, model_batches, shadow=shadow, shadow_direction=shadow_direction,
                shadow_origin_y=shadow_origin_y, anchor=anchor,
                full_geometry=getattr(resource, "full_geometry", False), mirrored=mirrored)

    def _draw_state_member(self, what, offset, rot2D, rot, rotFlag, zoom, shader_program, lighting_state,
                           model_batches, shadow=False, shadow_direction=None, shadow_origin_y=0.0, anchor=None,
                           full_geometry=False, mirrored=False):
        render = self._render_context

        def submit(mesh, yaw, height, translated_pos=None):
            projection = None
            if shadow:
                dx, dy, dz = shadow_direction or self._shadow_light_dir()
                projection = (_rotate_shadow_dir_y(float(dx), float(dy), float(dz), yaw),
                              round(-float(shadow_origin_y + height), 6))
            self._submit_s3d_model(mesh, shader_program, lighting_state, model_batches, shadow=shadow,
                                   shadow_projection=projection, mirrored=mirrored, translated_pos=translated_pos)

        if what.__class__ == SC4Model:  # one mesh per zoom and view
            x, y, z = offset
            x, z = ((-x, -z), (z, -x), (x, z), (-z, x))[rotFlag]
            locked = bool(getattr(self, "shadowLockToView", True))
            view_yaw = -rot2D if not shadow or locked else 0.0
            projector_yaw = view_yaw + self.SHADOW_PROJECTOR_YAW if shadow else view_yaw
            if not shadow:
                mesh_rotation = rot
            elif locked:
                mesh_rotation = (rot + 1) % 4
            else:
                mesh_rotation = (rot - int(round(rot2D / 90.0)) + 1) % 4
            if anchor is not None and getattr(self, "_frame_sc4model_cache", None) is not None:
                ax, ay, az = anchor
                submit(what.s3dMeshes[zoom][mesh_rotation], projector_yaw, y, (ax + x, ay + y, az + z))
                return
            with render.pushed():
                if anchor is not None:
                    render.translate(anchor[0] + x, anchor[1] + y, anchor[2] + z)
                else:
                    render.translate(x, y, z)
                render.rotate(view_yaw, 0, 1, 0)
                if shadow:
                    render.rotate(self.SHADOW_PROJECTOR_YAW, 0, 1, 0)
                submit(what.s3dMeshes[zoom][mesh_rotation], projector_yaw, y)
            return
        if anchor is not None:
            with render.pushed():
                render.translate(*anchor)
                self._draw_state_member(
                    what, offset, rot2D, rot, rotFlag, zoom, shader_program, lighting_state, model_batches,
                    shadow=shadow, shadow_direction=shadow_direction, shadow_origin_y=shadow_origin_y,
                    full_geometry=full_geometry, mirrored=mirrored)
            return
        if what.__class__ in (SC4ModelMesh, SC4Model1MeshPerZoom):
            mesh = what.mainMesh if what.__class__ == SC4ModelMesh else what.s3dMeshes[zoom]
            if full_geometry:  # turns with object and view; its offset does not
                yaw = FULL_GEOMETRY_YAW[rotFlag] + (self.SHADOW_PROJECTOR_YAW if shadow else 0)
                with render.pushed():
                    render.translate(-offset[0], offset[1], -offset[2])
                    render.rotate(yaw, 0, 1, 0)
                    submit(mesh, yaw, offset[1])
                return
            # The geometry is baked 2.5D for the north view, so it keeps that basis and only its position turns.
            turn = (180, -90, 0, 90)[rotFlag]
            basis = render.model[0:3, 0:3] @ _cached_rotate_y3(-rot2D)
            with render.pushed():
                render.rotate(-turn, 0, 1, 0)
                render.translate(offset[0], offset[1], offset[2])
                if not shadow:
                    yaw = -turn
                elif what.__class__ == SC4Model1MeshPerZoom:
                    yaw = -rot2D  # its animation planes spread round the anchor
                else:  # the ground silhouette billboards too
                    basis = basis @ _cached_rotate_y3(-turn) @ _cached_rotate_y3(self.SHADOW_PROJECTOR_YAW)
                    yaw = -turn + self.SHADOW_PROJECTOR_YAW - rot2D
                render.model[0:3, 0:3] = basis
                submit(mesh, yaw, offset[1])
        elif what.__class__ == ATC and not shadow:
            if model_batches is not None:
                self._flush_model_batches(model_batches)
            # A sprite is tested against depth but must not hide later sprites through its empty pixels.
            glEnable(GL_DEPTH_TEST)
            glDepthFunc(GL_LEQUAL)
            glDepthMask(GL_FALSE)
            try:
                if what.draw_le(zoom, (1, 0, 3, 2)[rot]):
                    billboard = render.model.copy()
                    scale = float(numpy.linalg.norm(render.model[0:3, 0])) * LotEditorWin.atc_world_scale(zoom)
                    billboard[0:3, 0:3] = numpy.diag((scale, scale, -scale))
                    what.DrawGL(self.s3DTexturesHolder, self.glCanvas2D.renderer, render.projection, billboard)
            finally:
                glDepthMask(GL_TRUE)
                glDisable(GL_BLEND)

    @staticmethod
    def _viewer_casts_shadow(viewer):
        return any(what.__class__ is not ATC for what in viewer.viewingData)

    def _draw_shadow_pass(self, rot2D, rotation, rotMapping, assetZoom, viewZoom, lotSizeXOver, lotSizeYOver):
        """Stencil the union of the projected casters, then darken it once."""
        if not getattr(self.glCanvas2D, "stencil_bits", 0):
            return
        profile = getattr(self, "lightingProfile", None)
        colour = profile.shadow_color if profile is not None else self.SHADOW_COLOR
        strength = profile.shadow_strength if profile is not None else self.SHADOW_STRENGTH
        flatten = self._shadow_flatten_matrix()
        direction = self._shadow_light_dir()
        batches = {}
        half_x, half_y = lotSizeXOver * 0.5, lotSizeYOver * 0.5

        def cast(record, viewer):
            row = self._shown_row(record)
            anchor = _anchor(row, half_x, half_y)
            self.DrawModel((0, 0, 0), viewer, rot2D, (rotation + rotMapping[row[2]]) % 4, row[2], assetZoom,
                           viewZoom, model_batches=batches, shadow=True, shadow_direction=direction,
                           shadow_origin_y=anchor[1], anchor=anchor)

        try:
            glStencilMask(0xFF)
            glClearStencil(0)
            glClear(GL_STENCIL_BUFFER_BIT)
            glEnable(GL_STENCIL_TEST)
            glStencilFunc(GL_ALWAYS, 1, 0xFF)
            glStencilOp(GL_KEEP, GL_KEEP, GL_REPLACE)
            glColorMask(GL_FALSE, GL_FALSE, GL_FALSE, GL_FALSE)
            glEnable(GL_DEPTH_TEST)
            glDepthFunc(GL_LEQUAL)
            glDepthMask(GL_FALSE)
            glDisable(GL_BLEND)
            glEnable(GL_POLYGON_OFFSET_FILL)
            glPolygonOffset(self.SHADOW_DEPTH_BIAS_FACTOR, self.SHADOW_DEPTH_BIAS_UNITS)
            self.DrawCityContextShadows(flatten)
            if self._is_layer_visible("3d", LAYER_BUILDING):
                try:
                    viewer = self.buildingViewer[self.currentBuilding]
                    if viewer is not None:
                        cast(self.building, viewer)
                except IndexError:
                    pass
            for record, viewer in _visible_objects(self):
                if (viewer is not None and viewer.viewingData != [] and self._viewer_is_temporally_active(viewer)
                        and self._viewer_casts_shadow(viewer)):
                    cast(record, viewer)
            self._flush_shadow_batches(batches)
            glColorMask(GL_TRUE, GL_TRUE, GL_TRUE, GL_TRUE)
            glDisable(GL_POLYGON_OFFSET_FILL)
            glStencilMask(0x00)
            glStencilFunc(GL_EQUAL, 1, 0xFF)
            glStencilOp(GL_KEEP, GL_KEEP, GL_KEEP)
            glDisable(GL_DEPTH_TEST)
            _blend(GL_ZERO, GL_SRC_COLOR)
            factor = tuple(1.0 + (float(c) - 1.0) * strength for c in colour)
            self.glCanvas2D.renderer.primitives.quad(FULL_SCREEN_QUAD, SC4Matrix.identity(), color=(*factor, 1.0))
        finally:
            glColorMask(GL_TRUE, GL_TRUE, GL_TRUE, GL_TRUE)
            glPolygonOffset(0.0, 0.0)
            glDisable(GL_POLYGON_OFFSET_FILL)
            glStencilMask(0xFF)
            glDisable(GL_STENCIL_TEST)
            glEnable(GL_DEPTH_TEST)
            glDepthFunc(GL_LEQUAL)
            glDepthMask(GL_TRUE)
            glDisable(GL_BLEND)

    def Draw3DBackdrop(self, valW, valH):
        glDisable(GL_DEPTH_TEST)
        glDisable(GL_BLEND)
        light = self._lot_environment_light()
        low = (0.15 * light[0], 0.17 * light[1], 0.20 * light[2], 1)
        high = (0.36 * light[0], 0.39 * light[1], 0.42 * light[2], 1)
        self.glCanvas2D.renderer.primitives.quad(
            ((-valW, -valH, 0), (valW, -valH, 0), (valW, valH, 0), (-valW, valH, 0)),
            self._render_context.projection, colors=(low, low, high, high))

    def Draw3D(self):
        self._animation_frame_time = time.monotonic()
        viewZoom = self.zoom3D
        assetZoom = min(viewZoom, 4)
        self.size = self.glCanvas2D.GetClientSize()
        scale = self.glCanvas2D.GetContentScaleFactor()
        rect = self._pane_rect("3d", self.size[0])
        if rect is None:
            return
        s, w = rect
        h = self.size[1]
        # Framed by the full canvas width: a split pane shows the same span of the world.
        valW = self.size[0] * 2.0 / 60.0
        valH = valW * h / w
        self._render_viewport = (int(s * scale), 0, int(w * scale), int(h * scale))
        glViewport(*self._render_viewport)
        self._render_context = TransformStack(SC4Matrix.ortho(-valW, valW, -valH, valH, 40000, -40000))
        if os.environ.get("SC4PIM_GL_DEBUG") and getattr(self, "_gl_dbg_3d", None) != self.panel:
            self._gl_dbg_3d = self.panel
            viewport = tuple(glGetIntegerv(GL_VIEWPORT))
            logger.debug("Draw3D: panel=%s w=%s h=%s scale=%s valW=%.3f valH=%.3f GL_VIEWPORT=%s px/unit_x=%.3f "
                         "px/unit_y=%.3f", self.panel, w, h, scale, valW, valH, viewport,
                         viewport[2] / (2 * valW) if valW else 0, viewport[3] / (2 * valH) if valH else 0)
        self.Draw3DBackdrop(valW, valH)
        rotation = self.rotation3D
        rot2D = rotation * 90.0
        self.rx, self.ry, self.rz = (30, 35, 40, 45, 45)[assetZoom], rot2D - 22.5, 0
        zoom = LotEditorWin.zoomScale3D[viewZoom]
        model = SC4Matrix.scale(zoom, zoom, -zoom)
        model = model @ SC4Matrix.translate(-self.pos3Dx, -self.pos3Dy, -self.pos3Dz)
        model = model @ SC4Matrix.rotate_x(self.rx)
        self._render_context.model = model @ SC4Matrix.rotate_y(self.ry)
        self.DrawCityContext()
        self.DrawCityContextAmbient()
        glEnable(GL_DEPTH_TEST)
        if self._is_layer_visible("3d", LAYER_BASE):
            self.DrawQuads3D(self.texBases, False)
        if self._is_layer_visible("3d", LAYER_OVERLAY):
            self.DrawQuads3D(self.texOverlays, True)
        if self._is_layer_visible("3d", LAYER_ROAD_EDGES):
            self.DrawQuads3D(self._road_edge_records(), True)
        glEnable(GL_DEPTH_TEST)
        rotMapping = (2, 1, 0, 3)
        half_x, half_y = self.lotSizeXOver * 0.5, self.lotSizeYOver * 0.5
        scene_mvp = self._render_context.mvp
        shared = numpy.ascontiguousarray(scene_mvp, dtype=numpy.float32)

        def turned(yaw):
            return numpy.ascontiguousarray(
                scene_mvp if yaw == 0.0 else scene_mvp @ SC4Matrix.rotate_y(yaw), dtype=numpy.float32)

        locked = bool(getattr(self, "shadowLockToView", True))
        # Models then only add their translation, instead of a matrix stack per instance.
        self._frame_sc4model_cache = {
            "scene_mvp_t": numpy.ascontiguousarray(shared[:, 0:3].T), "scene_mvp_c3": shared[:, 3],
            "main_base_mvp": turned(-rot2D),
            "shadow_base_mvp": turned((-rot2D if locked else 0.0) + self.SHADOW_PROJECTOR_YAW)}
        batches = {}

        def draw(row, viewer, sink, anchor=None):
            self.DrawModel((0, 0, 0), viewer, rot2D, (rotation + rotMapping[row[2]]) % 4, row[2], assetZoom,
                           viewZoom, sink, anchor=anchor)

        try:
            if self.is_t21:
                self._t21_draw_fsh_backdrop_3d()  # before the shadows, which darken it
            if self._is_layer_visible("3d", LAYER_SHADOWS):
                self._draw_shadow_pass(rot2D, rotation, rotMapping, assetZoom, viewZoom, self.lotSizeXOver,
                                       self.lotSizeYOver)
            if self.is_t21:
                self._t21_draw_s3d_backdrop_3d(rot2D, rotation, rotMapping, assetZoom, viewZoom, batches)
            if self._is_layer_visible("3d", LAYER_BUILDING):
                try:
                    viewer = self.buildingViewer[self.currentBuilding]
                    if viewer is not None:
                        draw(self.building, viewer, batches, _anchor(self.building, half_x, half_y))
                except IndexError:
                    pass
            sprites = []
            for record, viewer in _visible_objects(self):
                if not self._viewer_is_temporally_active(viewer):
                    continue
                if viewer is None:
                    viewer = self.LEAnimMissing
                if viewer.viewingData == []:
                    continue
                row = self._shown_row(record)
                anchor = _anchor(row, half_x, half_y)
                if viewer.viewingData[0].__class__ == ATC:
                    sprites.append((_atc_anchor_depth(scene_mvp, *anchor), anchor, row, viewer))
                else:
                    draw(row, viewer, batches, anchor)
            if self.is_t21:
                self._t21_submit_sim_props_3d(rot2D, rotation, rotMapping, assetZoom, viewZoom, half_x, half_y,
                                              (0, 0, 0), batches)
            self._flush_model_batches(batches)
            for _, anchor, row, viewer in sorted(sprites, key=lambda item: item[0], reverse=True):  # far first
                with self._render_context.pushed():
                    self._render_context.translate(*anchor)
                    draw(row, viewer, None)
        finally:
            self._frame_sc4model_cache = None
        if self._sc4paths_visible("3d"):
            glClear(GL_DEPTH_BUFFER_BIT)  # path lines stay readable over the models
            if self.is_t21:
                self._t21_draw_paths_3d()
            for data in self.te:
                draw_sc4path_overlay_3d(self, data, self.modeEdit == MODE_EDIT_TRANSIT)

    def Save(self):
        """44x44 image of the 3D view for the lot icon."""
        width, height = self.glCanvas2D.GetPhysicalSize()
        self.glCanvas2D.SetCurrent()
        previous = self._icon_render
        self._icon_render = True
        try:
            # A first pass registers the textures, which must finish loading before the capture.
            self.Draw3D()
            self.s3DTexturesHolder.flush_pending()
            target = RenderTarget(width, height, srgb=getattr(self.glCanvas2D, "srgb", False))
            try:
                with target.bound():
                    glClear(GL_COLOR_BUFFER_BIT | GL_DEPTH_BUFFER_BIT)
                    self.Draw3D()
                    x0, _, w, h = getattr(self, "_render_viewport",
                                          (0, 0, width // 2 if self.panel == 3 else width, height))
                    data = target.read_rgb(x0, 0, w, h)
            finally:
                target.release_gl()
        finally:
            self._icon_render = previous
        return Image.frombytes("RGB", (w, h), data).transpose(Image.FLIP_TOP_BOTTOM).resize((44, 44))

    # picking and mouse

    def SetMatForUnproj(self):
        _set_2d_view(self)

    def UnProject(self, x, y):
        """World coordinates under a logical window point; the 2D matrices must be set."""
        scale = self.glCanvas2D.GetContentScaleFactor()
        return self._render_context.unproject(x * scale, (self.size[1] - y) * scale, 0, self._render_viewport)

    def OnKeyMove(self, evt):
        if self.modeEdit not in (MODE_EDIT_PROP, MODE_EDIT_FLORA, MODE_EDIT_BUILDING):
            return
        if self.selected and not self._begin_edit():
            return
        key, rot = evt.GetKeyCode(), self.rotation2D
        steps = (-0.1, 0, 0.1, 0)
        dx = dy = dz = 0
        if key in (wx.WXK_UP, wx.WXK_DOWN) and evt.ControlDown():
            dz = 1 if key == wx.WXK_UP else -1
        elif wx.WXK_LEFT <= key <= wx.WXK_DOWN:
            turn = rot + key - wx.WXK_LEFT
            dx, dy = steps[turn % 4], steps[(turn + 3) % 4]
        if evt.ShiftDown():
            dx, dy, dz = dx * 10.0, dy * 10.0, dz * 10
        self.MoveByAmount(dx, dy, dz)
        self.OnMouseUp(None)

    def FindSnapingPos(self, boxes, snapSize):
        """(dx, dy) for a GroupBBox list."""
        return snap_offset((boxes[0], boxes[2]), boxes[3:7], snapSize)

    def GroupBBox(self):
        """[centre x, 0, centre y, minx, miny, maxx, maxy] of the selection, or None."""
        minx, miny, maxx, maxy = union_box(_shown_selection(self))
        return None if minx is None else [(minx + maxx) / 2, 0, (miny + maxy) / 2, minx, miny, maxx, maxy]

    def MoveByAmount(self, dx, dy, dz):
        """Move the selection by screen metres; dz raises in steps of 0.1 m."""
        lot_x, lot_y = self._exemplar_lot_size()
        snap_x = snap_y = 0
        if self.snapSize != 0 and self.modeEdit in (MODE_EDIT_BUILDING, *ALIGN_MODES):
            box = self.GroupBBox()
            if box is not None:
                for index, delta in ((0, dx), (2, dy), (3, dx), (4, dy), (5, dx), (6, dy)):
                    box[index] += delta
                snap_x, snap_y = self.FindSnapingPos(box, self.snapSize)
        for object_id, q in zip(self.selected, self.quadSelected):
            old_box = q[:]
            if self.modeEdit not in TEXTURE_MODES:
                q[:] = q[0] + dx, q[1] + dy, q[2] + dx, q[3] + dy
            stored = find_row(self.exemplar, object_id)
            if stored is None:
                continue
            row = self._shown_row(stored)
            old_row = row[:]
            if dz != 0:
                height = ToCoord(row[4]) + dz * 0.1
                if not self.is_t21:
                    height = max(0.0, height)
                row[4] = ToUnsigned(int(round(height * 65536)))
            for index, delta in ((3, dx), (5, dy), (6, dx), (7, dy), (8, dx), (9, dy)):
                row[index] = fixed(ToCoord(row[index]) + delta)
            kind = row[0]
            if kind in (0, 1, 4):
                if LotObjectExceedsBounds(row, lot_x, lot_y, self.is_t21 and kind != 0):
                    row[:], q[:] = old_row, old_box
                if kind == 0:
                    self.building[:-1] = row[:]
                else:
                    self._store_shown_row(stored, row)
                    _sync_cached_row(self, stored, object_id)
                if self.snapSize != 0:
                    x0, y0, x1, y1 = box_of(row)
                    q[:] = x0 + snap_x, y0 + snap_y, x1 + snap_x, y1 + snap_y
                    snapped = row[:]
                    set_box(snapped, q)
                    if kind == 0:
                        self.building[:-1] = snapped
                    else:
                        _replace_row(self.floras if kind == 4 else self.props, object_id, self._shown_row(snapped))
            elif kind == 2:
                center_on_tile(row)
                record = _raise_texture(self, object_id)
                if record:
                    record[0], record[1] = ToTileOrigin(row[3]), ToTileOrigin(row[5])
                    q[:] = tile_quad(record[0], record[1])
            elif kind == TRANSIT_OBJECT_TYPE:
                tile_x, tile_y = (math.floor(ToCoord(row[i]) / 16.0) for i in (3, 5))
                if 0 <= tile_x < lot_x and 0 <= tile_y < lot_y:
                    ensure_transit_values(row)
                    center_on_tile(row)
                    q[:] = quad_for_values(row)
                    self._update_cached_transit(row)
                else:
                    row[:], q[:] = old_row, old_box

    def OnMouseWheel(self, event):
        # The pane under the cursor, with Shift both.
        self.glCanvas2D.mouseX, self.glCanvas2D.mouseY = event.GetPosition()
        self._update_active_pane()
        delta = 1 if event.GetWheelRotation() > 0 else -1
        for pane in ("2d", "3d") if event.ShiftDown() else (self._activePane,):
            self._zoom_pane(pane, delta)

    def OnMouseMotion(self, evt):
        canvas = self.glCanvas2D
        if canvas is None:  # queued events after a close
            return
        canvas.on_mouse_motion(evt)
        self._update_active_pane()
        if evt.ControlDown() and not self.dragSelect:
            return
        if evt.Dragging() and evt.LeftIsDown():
            if (self._plop_asset is not None and self.modeEdit in TEXTURE_MODES
                    and self._pane_at_x(canvas.x, canvas.GetClientSize()[0]) == "2d"):
                # Paint textures while dragging, once per tile.
                self.SetMatForUnproj()
                tile_x, tile_y = _plop_tile(self, *_lot_point(self, canvas.x, canvas.y))
                tile = (int(math.floor(tile_x)), int(math.floor(tile_y)))
                painted = getattr(self, "_plop_painted_tiles", None)
                if painted is None:
                    painted = self._plop_painted_tiles = set()
                if tile not in painted:
                    painted.add(tile)
                    _plop(self, tile_x, tile_y)
                self._request_draw()
                return
            if self.modeEdit not in (*TEXTURE_MODES, MODE_EDIT_PROP, MODE_EDIT_FLORA, MODE_EDIT_BUILDING,
                                     MODE_EDIT_TRANSIT):
                return
            self.SetMatForUnproj()
            last_x, last_y, _ = self.UnProject(canvas.last_x, canvas.last_y)
            x, y, _ = self.UnProject(canvas.x, canvas.y)
            if self.dragSelect:
                self.dragQuad[2:] = x + self.lotSizeXOffset, y + self.lotSizeYOffset
            elif self.modeEdit in (*TEXTURE_MODES, MODE_EDIT_TRANSIT):
                # Whole tiles under the pointer, so that a slow drag still follows it.
                tile = (math.floor((x + self.lotSizeXOffset) / 16.0), math.floor((y + self.lotSizeYOffset) / 16.0))
                if self._texDragTile is None:
                    self._texDragTile = tile
                dx, dy = tile[0] - self._texDragTile[0], tile[1] - self._texDragTile[1]
                if dx or dy:
                    self._texDragTile = tile
                    if self._start_drag_edit():
                        self.MoveByAmount(dx * 16.0, dy * 16.0, 0)
            elif self._start_drag_edit():
                self.MoveByAmount(x - last_x, y - last_y, 0)
        self._request_draw()

    def OnMouseDown(self, evt):
        canvas = self.glCanvas2D
        canvas.on_mouse_down(evt)
        self._texDragTile = None
        self._drag_undo_pending = self._drag_blocked = False
        x, y = canvas.mouseX, canvas.mouseY
        self.SetMatForUnproj()
        px, py = _lot_point(self, x, y)
        if self._plop_asset is not None and self._pane_at_x(x, canvas.GetClientSize()[0]) == "2d":
            tile_x, tile_y = _plop_tile(self, px, py)
            _plop(self, tile_x, tile_y)
            self._plop_painted_tiles = {(int(math.floor(tile_x)), int(math.floor(tile_y)))}
            return
        if self.highlighted == [] and self.modeEdit in (MODE_EDIT_TRANSIT, *CONSTRAINT_EDIT_MODES):
            tile_x, tile_y = int(math.floor(px / 16.0)), int(math.floor(py / 16.0))
            size = self.exemplar.GetProp(LOT_SIZE_PROP)
            if 0 <= tile_x < size[0] and 0 <= tile_y < size[1]:
                if self.modeEdit == MODE_EDIT_TRANSIT:
                    self.PlaceTransitNode(tile_x, tile_y)
                else:
                    self.PlaceConstraint(tile_x, tile_y, 6 if self.modeEdit == MODE_EDIT_CONSTRAINT_LAND else 5)
                return
        if not evt.ControlDown():
            if any(_inside(q, px, py) for q in self.quadSelected):
                self.on_draw()
                return
            self.selected, self.quadSelected = [], []
        self.dragSelect = self.highlighted == []
        self.dragQuad = [px, py, px, py] if self.dragSelect else None
        if not self.dragSelect:
            toggled = None
            for object_id, box in zip(self.highlighted, self.quadHighs):
                if _inside(box, px, py):
                    if object_id in self.selected:
                        toggled = self.selected.index(object_id)
                    else:
                        self.selected.append(object_id)
                        self.quadSelected.append(box)
            if toggled is not None:
                self.selected = self.selected[:toggled] + self.selected[toggled + 1:]
                self.quadSelected = self.quadSelected[:toggled] + self.quadSelected[toggled + 1:]
        self.on_draw()
        self.UpdateSelectionInspector()

    def OnMouseUp(self, evt):
        """End a drag: take the box selection, or write the dragged boxes to the exemplar."""
        self.newIds = []
        self._drag_undo_pending = self._drag_blocked = False
        self._invalidate_pane_cache()
        self.glCanvas2D.on_mouse_up(evt)
        if self.dragSelect:
            self.dragSelect, self.dragQuad = False, None
            if not evt.ControlDown():
                self.selected, self.quadSelected = [], []
            for object_id, box in zip(self.highlighted, self.quadHighs):
                if object_id not in self.selected:
                    self.selected.append(object_id)
                    self.quadSelected.append(box)
            self.UpdateSelectionInspector()
        elif (self.modeEdit in (MODE_EDIT_BUILDING, MODE_EDIT_FLORA, MODE_EDIT_PROP)
                and not self._t21_edit_blocked(True)):
            for object_id, box, stored in _selected_pairs(self):
                shown = self._shown_row(stored)
                set_box(shown, box)
                self._store_shown_row(stored, shown)
                _sync_cached_row(self, stored, object_id)
        elif self.modeEdit in TEXTURE_MODES:
            for object_id, box in zip(self.selected, self.quadSelected):
                covered = []
                if self.modeEdit == MODE_EDIT_BASETEX:  # a base texture replaces the one it lands on
                    for t in list(self.texBases):
                        if t[4] != object_id and box == tile_quad(t[0], t[1]):
                            self.texBases.remove(t)
                            covered.append(t[4])
                doomed = []
                for prop_id, row in lot_rows(self.exemplar):
                    if row[11] in covered:
                        doomed.append(prop_id)
                    if row[11] == object_id:
                        set_box(row, box)
                for prop_id in doomed:
                    self.exemplar.RemoveProp(prop_id)
                self.exemplar.ReindexLotConfig()
            self.UpdatePIM()
        elif self.modeEdit == MODE_EDIT_TRANSIT:
            self.UpdatePIM()
        self.on_draw()
        self.UpdateSelectionInspector()

    # the property tab

    def _own_page(self):
        """The property tab of this exemplar, or None when the tab shows another item now."""
        page = getattr(self, "descPage", None)
        if page is None or getattr(page, "exemplar", None) is not self.exemplar:
            return None
        return page

    def OnSaveLot(self, event):
        page = self._own_page()
        if page is None:
            logger.warning("The tab of this editor shows another item; nothing saved")
            wx.MessageBox(LEXEditorTabGoneMsg, LEXEditorTabGoneTitle, wx.OK | wx.ICON_WARNING, self)
            return
        page.OnSaveTab(None)

    def UpdatePIM(self):
        page = self._own_page()
        if page is None:
            return
        page.listProperties.Freeze()
        page.listProperties.DeleteAllItems()
        page.FillTheList()
        page.listProperties.Thaw()
        page.MarkDirty()
