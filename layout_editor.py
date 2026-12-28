"""Self-drawn layout overlay: adjustable-width layout, real icon slider, appearance editing, and system input method bridging."""
import math
import os
import time
import traceback

import bpy
import blf
import gpu
from bpy.app.translations import pgettext_iface as iface_
from bpy.props import StringProperty
from gpu_extras.batch import batch_for_shader

from . import runtime, storage
from .assets.icons_data import (
    ATLAS_CELL, ATLAS_COLUMNS, ATLAS_FILE, ATLAS_INDEX, ATLAS_NAMES, ATLAS_ROWS,
)


# Palette is designed in sRGB; GPU and BLF expect linear values.
def _color(hex_value, alpha=1.0):
    hex_value = hex_value.lstrip('#')
    channels = []
    for i in (0, 2, 4):
        value = int(hex_value[i:i + 2], 16) / 255.0
        channels.append(value / 12.92 if value <= 0.04045 else ((value + 0.055) / 1.055) ** 2.4)
    return (*channels, alpha)


PALETTE = {
    'card': _color('#191c25', 0.988),
    'card_border': _color('#3a4256'),
    'title': _color('#f0f3fa'),
    'subtitle': _color('#9ba8c2'),
    'accent': _color('#5aa7e0'),
    'accent_light': _color('#a5d7ff'),
    'divider': _color('#2d3547'),
    'close_bg': _color('#272e3e'),
    'close_border': _color('#4b5872'),
    'close_hover_bg': _color('#315b80'),
    'close_hover_border': _color('#82c3f2'),
    'btn_bg': _color('#292e3c'),
    'btn_border': _color('#3d465a'),
    'btn_hover_bg': _color('#353e53'),
    'btn_hover_border': _color('#6e8bb3'),
    'btn_enabled_bg': _color('#294660'),
    'btn_enabled_border': _color('#4b84ae'),
    'btn_enabled_hover_bg': _color('#315d80'),
    'btn_enabled_hover_border': _color('#82c4ef'),
    'btn_text': _color('#e9edf6'),
    'grip': _color('#7f8ca5'),
    'grip_hover': _color('#b7c7dd'),
    'placeholder_fill': _color('#5aa7e0', 0.13),
    'placeholder_border': _color('#5aa7e0', 0.9),
    'placeholder_text': _color('#a5d7ff', 0.82),
    'ghost_fill': _color('#397db3'),
    'ghost_border': _color('#b1dcff'),
    'ghost_text': _color('#ffffff'),
    'ghost_grip': _color('#d9efff'),
    'section_title': _color('#9fc2e2'),
    'footer': _color('#8d9ab3'),
    'footer_strong': _color('#b9d9f3'),
    'menu_bg': _color('#202535'),
    'menu_border': _color('#4b5a74'),
    'menu_text': _color('#edf1fa'),
    'menu_hover': _color('#355f86'),
    'menu_marker_rename': _color('#7cc0f2'),
    'menu_marker_icon': _color('#f0b36a'),
    'message_title': _color('#c2ccdd'),
    'message_text': _color('#8795af'),
    'input_bg': _color('#11151d'),
    'input_border': _color('#4f6f90'),
    'input_focus': _color('#72b8ee'),
    'selection': _color('#315d86'),
    'placeholder': _color('#697891'),
    'tile_hover': _color('#303b51'),
    'tile_selected_fill': _color('#294660'),
    'tile_selected_border': _color('#6bb7ef'),
    'button_primary_fill': _color('#2f6d9d'),
    'button_primary_border': _color('#72b8ee'),
    'button_primary_hover': _color('#3a80b6'),
    'button_danger_text': _color('#f0c5a4'),
    'error': _color('#ff9b8f'),
    'slider_track': _color('#131b29'),
    'slider_border': _color('#526780'),
    'slider_fill': _color('#3a79ab'),
    'slider_thumb': _color('#6fb7eb'),
    'slider_thumb_hover': _color('#b5e0ff'),
    'slider_thumb_active': _color('#e1f3ff'),
    'slider_groove': _color('#214563'),
}

ICON_GRID_COLUMNS = 8
TEXT_LIMIT = storage.MAX_ALIAS
EDITOR_MIN_WIDTH = 300.0
EDITOR_DEFAULT_WIDTH = 420.0


def _ui_scale(context):
    try:
        return max(0.75, min(2.5, float(context.preferences.system.ui_scale)))
    except Exception:
        return 1.0


def _clamp(value, low, high):
    return max(low, min(high, value))


def _shown(item):
    alias = (getattr(item, "alias", "") or "").strip()
    return alias if alias else iface_(item.title)


def _editable(item):
    return _shown(item)


def _alias_draft(item, draft):
    text = (draft or "").strip()
    title = (getattr(item, "title", "") or "").strip()
    return "" if not text or text == title or text == iface_(title) else text


def _icon_index(name):
    return ATLAS_INDEX.get(name, ATLAS_INDEX[storage.DEFAULT_ICON])


def _visible_items(engine, props, surface, context=None, tree_type=None):
    return engine.available_items(props, surface, context, tree_type)


def _build_sections(items):
    ordinary = [item for item in items if not item.pinned]
    pinned = [item for item in items if item.pinned]
    sections = []
    if ordinary:
        sections.append({'key': '__all__', 'title': '', 'names': [item.key for item in ordinary]})
    if pinned:
        sections.append({'key': '__pinned__', 'title': iface_("Favorites"), 'names': [item.key for item in pinned]})
    return sections


_RECT_SHADER_SOURCE = """
struct PMRects {
    vec4 color;
    vec2 viewport;
    vec2 half_size;
    vec2 center;
    float radius;
    float feather;
};
"""

_RECT_VERTEX_SOURCE = """
void main()
{
    local_pos = pos * (uniforms.half_size + vec2(uniforms.feather));
    vec2 point = uniforms.center + local_pos;
    vec2 ndc = vec2(
        point.x / uniforms.viewport.x * 2.0 - 1.0,
        1.0 - point.y / uniforms.viewport.y * 2.0
    );
    gl_Position = vec4(ndc, 0.0, 1.0);
}
"""

_RECT_FRAGMENT_SOURCE = """
void main()
{
    float radius = clamp(uniforms.radius, 0.0, min(uniforms.half_size.x, uniforms.half_size.y));
    vec2 q = abs(local_pos) - uniforms.half_size + vec2(radius);
    float dist = min(max(q.x, q.y), 0.0) + length(max(q, vec2(0.0))) - radius;
    float feather = max(uniforms.feather, 0.0001);
    float coverage = clamp(0.5 - dist / feather, 0.0, 1.0);
    if (coverage <= 0.0) {
        discard;
    }
    float alpha = uniforms.color.a * coverage;
    fragColor = vec4(uniforms.color.rgb, alpha);
}
"""

_RECT_QUAD = [(-1.0, 1.0), (1.0, 1.0), (1.0, -1.0), (-1.0, 1.0), (1.0, -1.0), (-1.0, -1.0)]


def _create_rect_shader():
    info = gpu.types.GPUShaderCreateInfo()
    info.vertex_in(0, 'VEC2', 'pos')
    interface = gpu.types.GPUStageInterfaceInfo('PanelManagerRect')
    interface.smooth('VEC2', 'local_pos')
    info.vertex_out(interface)
    info.fragment_out(0, 'VEC4', 'fragColor')
    info.typedef_source(_RECT_SHADER_SOURCE)
    info.uniform_buf(0, 'PMRects', 'uniforms')
    info.vertex_source(_RECT_VERTEX_SOURCE)
    info.fragment_source(_RECT_FRAGMENT_SOURCE)
    return gpu.shader.create_from_info(info)


_ICON_SHADER_SOURCE = """
struct PMIconUniforms {
    vec4 color;
    vec4 uv_rect;
    vec2 viewport;
    vec2 half_size;
    vec2 center;
};
"""

_ICON_VERTEX_SOURCE = """
void main()
{
    vec2 local_pos = pos * uniforms.half_size;
    vec2 point = uniforms.center + local_pos;
    vec2 ndc = vec2(
        point.x / uniforms.viewport.x * 2.0 - 1.0,
        1.0 - point.y / uniforms.viewport.y * 2.0
    );
    gl_Position = vec4(ndc, 0.0, 1.0);
    tex_coord = mix(uniforms.uv_rect.xy, uniforms.uv_rect.zw, pos * 0.5 + 0.5);
}
"""

_ICON_FRAGMENT_SOURCE = """
void main()
{
    vec4 texel = texture(uTexture, tex_coord);
    if (texel.a <= 0.002) {
        discard;
    }
    fragColor = vec4(texel.rgb * uniforms.color.rgb, texel.a * uniforms.color.a);
}
"""


def _create_icon_shader():
    info = gpu.types.GPUShaderCreateInfo()
    info.vertex_in(0, 'VEC2', 'pos')
    interface = gpu.types.GPUStageInterfaceInfo('PanelManagerIcon')
    interface.smooth('VEC2', 'tex_coord')
    info.vertex_out(interface)
    info.fragment_out(0, 'VEC4', 'fragColor')
    info.typedef_source(_ICON_SHADER_SOURCE)
    info.uniform_buf(0, 'PMIconUniforms', 'uniforms')
    info.sampler(0, 'FLOAT_2D', 'uTexture')
    info.vertex_source(_ICON_VERTEX_SOURCE)
    info.fragment_source(_ICON_FRAGMENT_SOURCE)
    return gpu.shader.create_from_info(info)


_ACTIVE = None
IME_PROPERTY = "pm3_ime_name"
_IME_SYNC = False


def _sanitize_ime_text(value):
    cleaned = "".join(char if char == ' ' or char.isprintable() else ' ' for char in (value or ""))
    return cleaned[:TEXT_LIMIT]


def _on_ime_text(window_manager, context):
    if _IME_SYNC:
        return
    operator = _ACTIVE
    dialog = getattr(operator, 'dialog', None)
    state = dialog.get('ime') if isinstance(dialog, dict) else None
    if not state:
        return
    raw = getattr(window_manager, IME_PROPERTY, "") or ""
    if raw == state['live']:
        return
    state['live'] = raw
    state['changed'] = True
    state['reverted'] = raw == state['baseline']
    text = raw if state['reverted'] else _sanitize_ime_text(raw)
    dialog['draft'] = text
    dialog['cursor'] = len(text)
    dialog['anchor'] = len(text)
    dialog['_text_scroll'] = 0.0
    try:
        operator.region.tag_redraw()
    except Exception:
        pass


class PM3_PT_ime_input(bpy.types.Panel):
    bl_idname = "PM3_PT_ime_input"
    bl_label = "Enter Add-on Name"
    bl_space_type = 'TOPBAR'
    bl_region_type = 'HEADER'

    def draw(self, context):
        layout = self.layout
        if not _ACTIVE or not (_ACTIVE.dialog or {}).get('ime'):
            return
        layout.label(text=iface_("Enter a name (supports Chinese and other system input methods)"))
        row = layout.row()
        row.activate_init = True
        row.prop(context.window_manager, IME_PROPERTY, text="")


class PM3_OT_edit_layout(bpy.types.Operator):
    """Open the self-drawn layout editor overlay; drag to reorder, right-click to edit the name and icon."""

    bl_idname = "panel_manager_v3.edit_layout"
    bl_label = "Arrange"
    bl_description = "Drag buttons to reorder the launcher; right-click a button to rename it or change its icon."
    bl_options = {'INTERNAL'}

    start_mode: StringProperty(default="layout", options={'SKIP_SAVE'})
    target: StringProperty(default="", options={'SKIP_SAVE'})

    def _set_cursor(self, cursor):
        window = getattr(self, '_window', None)
        if window is None or getattr(self, '_cursor', None) == cursor:
            return
        try:
            window.cursor_set(cursor)
            self._cursor = cursor
        except Exception:
            pass

    def _current_tree_type(self, context=None):
        if getattr(self, '_surface', '') != 'NODE_EDITOR':
            return ''
        try:
            tree = str(getattr(getattr(self, '_space', None), 'tree_type', '') or '')
        except Exception:
            tree = ''
        if tree in storage.NODE_TREE_TYPES:
            return tree
        tree = runtime._context_tree_type(context) if context is not None else ''
        return tree if tree in storage.NODE_TREE_TYPES else ''

    def _rebuild_geometry(self, context=None):
        context = context or bpy.context
        region = self.region
        props = runtime.engine.props(context) or runtime.engine.props()
        if props is None:
            return
        scale = _ui_scale(bpy.context)
        self._scale_factor = scale
        width = float(region.width)
        height = float(region.height)
        tree_type = self._current_tree_type(context)
        if tree_type != getattr(self, '_tree_type', ''):
            self._tree_type = tree_type
            self._scroll = 0.0
            self._cancel_drag(context)
            self.menu = None
            self.menu_hover = None
            self.hover = None
            self.hover_close = False
            self.hover_resize = False
            self._resize_drag = None
            self._last_click = None
            if getattr(self, 'dialog', None) is not None:
                self._close_dialog(context)
        sections = _build_sections(_visible_items(runtime.engine, props, self._surface, context, tree_type))
        margin = 8.0 * scale
        sidebar_w = 0.0
        sidebar = getattr(self, '_ui_region', None)
        if sidebar is not None and getattr(sidebar, 'width', 0) > 0:
            sidebar_w = min(width, float(sidebar.width))
        safe_right = max(2.0 * margin + 1.0, width - sidebar_w)
        max_card_w = max(1.0, safe_right - 2.0 * margin)
        min_card_w = min(max_card_w, EDITOR_MIN_WIDTH * scale)
        if getattr(self, '_card_width', None) is None:
            self._card_width = EDITOR_DEFAULT_WIDTH * scale
        self._card_width = _clamp(float(self._card_width), min_card_w, max_card_w)
        card_w = self._card_width
        card_top = margin + 56.0 * scale
        card_x = safe_right - margin - card_w
        pad_x = 10.0 * scale
        gap = 6.0 * scale
        btn_h = 34.0 * scale
        header_h = 68.0 * scale
        body_pad_top = 12.0 * scale
        body_pad_bottom = 12.0 * scale
        footer_h = 54.0 * scale
        radius = 10.0 * scale
        grid_x = card_x + pad_x
        grid_w = max(1.0, card_w - 2.0 * pad_x)
        requested_columns = max(1, min(storage.MAX_COLUMNS, int(props.columns)))
        fitting_columns = max(1, int((grid_w + gap) / (72.0 * scale + gap)))
        columns = min(requested_columns, fitting_columns)
        btn_w = (grid_w - gap * (columns - 1)) / columns

        slots = []
        layouts = []
        cursor = 0.0
        show_labels = any(sec['title'] for sec in sections)
        for sec_index, section in enumerate(sections):
            if sec_index > 0:
                cursor += 12.0 * scale
            has_heading = bool(show_labels and section['title'])
            heading_top = cursor if has_heading else None
            if has_heading:
                cursor += 24.0 * scale
            grid_top = cursor
            names = section['names']
            for index, name in enumerate(names):
                row = index // columns
                col = index % columns
                slots.append({
                    'name': name,
                    'sec': sec_index,
                    'idx': index,
                    'x': grid_x + col * (btn_w + gap),
                    'top': grid_top + row * (btn_h + gap),
                    'w': btn_w,
                    'h': btn_h,
                })
            rows = int(math.ceil(len(names) / float(columns))) if names else 0
            grid_height = rows * btn_h + max(0, rows - 1) * gap
            cursor = grid_top + grid_height
            layouts.append({
                'key': section['key'],
                'title': section['title'],
                'names': list(names),
                'heading_top': heading_top,
                'grid_top': grid_top,
                'end': cursor,
            })

        empty = len(sections) == 0
        content_height = 150.0 * scale if empty else cursor
        max_card_h = max(header_h + footer_h + 20.0 * scale, height - card_top - margin)
        full_h = header_h + body_pad_top + content_height + body_pad_bottom + footer_h
        if empty:
            card_h = min(full_h, max_card_h)
            viewport_h = max(1.0, card_h - header_h - footer_h - body_pad_top - body_pad_bottom)
            max_scroll = 0.0
        elif full_h <= max_card_h:
            card_h = full_h
            viewport_h = content_height
            max_scroll = 0.0
        else:
            card_h = max_card_h
            viewport_h = max(1.0, card_h - header_h - footer_h - body_pad_top - body_pad_bottom)
            max_scroll = max(0.0, content_height - viewport_h)

        self._scroll = _clamp(getattr(self, '_scroll', 0.0), 0.0, max_scroll)
        body_top = card_top + header_h + body_pad_top
        edge_out = min(margin, 8.0 * scale)
        edge_in = 5.0 * scale
        resize_hit = {'x': card_x - edge_out, 'top': card_top, 'w': edge_out + edge_in, 'h': card_h}
        self.geom = {
            'scale': scale,
            'width': width,
            'height': height,
            'safe_right': safe_right,
            'margin': margin,
            'columns': columns,
            'gap': gap,
            'btn_h': btn_h,
            'btn_w': btn_w,
            'grid_x': grid_x,
            'grid_w': grid_w,
            'header_h': header_h,
            'footer_h': footer_h,
            'body_top': body_top,
            'body_bottom': body_top + viewport_h,
            'viewport_h': viewport_h,
            'content_h': content_height,
            'max_scroll': max_scroll,
            'empty': empty,
            'show_labels': show_labels,
            'sections': layouts,
            'slots': slots,
            'card': {'x': card_x, 'top': card_top, 'w': card_w, 'h': card_h, 'r': radius},
            'close': {
                'x': card_x + card_w - 14.0 * scale - 46.0 * scale,
                'top': card_top + 18.0 * scale,
                'w': 46.0 * scale,
                'h': 28.0 * scale,
                'r': 7.0 * scale,
            },
            'footer_top': card_top + card_h - footer_h,
            'min_width': min_card_w,
            'max_width': max_card_w,
            'tree_type': tree_type,
            'resize_hit': resize_hit,
            'can_resize': max_card_w > min_card_w + 0.5,
        }

    def _draw_rrect(self, x, top, width, height, radius, color):
        if width <= 0.0 or height <= 0.0 or self._shader is None:
            return
        half_w = width * 0.5
        half_h = height * 0.5
        feather = 1.0
        data = [
            float(color[0]), float(color[1]), float(color[2]), float(color[3]),
            float(self.region.width), float(self.region.height),
            half_w, half_h,
            x + half_w, top + half_h,
            _clamp(radius, 0.0, min(half_w, half_h)), feather,
        ]
        # BLF changes the blend state after drawing text, so it must be reset for every rectangle.
        gpu.state.blend_set('ALPHA')
        self._shader.bind()
        self._rect_ubo.update(gpu.types.Buffer('FLOAT', [12], data))
        self._shader.uniform_block('uniforms', self._rect_ubo)
        self._rect_batch.draw(self._shader)

    def _draw_bordered(self, x, top, width, height, radius, fill, border, border_width):
        if border_width > 0.0:
            self._draw_rrect(x, top, width, height, radius, border)
            inset = border_width
            self._draw_rrect(x + inset, top + inset, max(0.0, width - 2.0 * inset), max(0.0, height - 2.0 * inset), max(0.0, radius - inset), fill)
        else:
            self._draw_rrect(x, top, width, height, radius, fill)

    def _ensure_icon_resources(self):
        if getattr(self, '_icon_shader', None) is not None:
            return
        atlas_path = os.path.join(os.path.dirname(__file__), 'assets', ATLAS_FILE)
        self._icon_image = bpy.data.images.load(atlas_path, check_existing=False)
        self._icon_texture = gpu.texture.from_image(self._icon_image)
        self._icon_shader = _create_icon_shader()
        self._icon_batch = batch_for_shader(self._icon_shader, 'TRIS', {'pos': _RECT_QUAD})
        self._icon_ubo = gpu.types.GPUUniformBuf(gpu.types.Buffer('FLOAT', [16], [0.0] * 16))

    def _draw_icon(self, name, x, top, size, color=(1.0, 1.0, 1.0, 1.0)):
        if size <= 0.0 or getattr(self, '_icon_shader', None) is None:
            return
        index = _icon_index(name)
        col = index % ATLAS_COLUMNS
        row = index // ATLAS_COLUMNS
        atlas_w = float(ATLAS_COLUMNS * ATLAS_CELL)
        atlas_h = float(ATLAS_ROWS * ATLAS_CELL)
        inset = 0.35
        u0 = (col * ATLAS_CELL + inset) / atlas_w
        u1 = ((col + 1) * ATLAS_CELL - inset) / atlas_w
        v_top = 1.0 - (row * ATLAS_CELL + inset) / atlas_h
        v_bottom = 1.0 - ((row + 1) * ATLAS_CELL - inset) / atlas_h
        half = size * 0.5
        data = [
            float(color[0]), float(color[1]), float(color[2]), float(color[3]),
            u0, v_bottom, u1, v_top,
            float(self.region.width), float(self.region.height),
            half, half,
            x + half, top + half,
        ]
        gpu.state.blend_set('ALPHA')
        self._icon_shader.bind()
        self._icon_ubo.update(gpu.types.Buffer('FLOAT', [16], data + [0.0, 0.0]))
        self._icon_shader.uniform_block('uniforms', self._icon_ubo)
        self._icon_shader.uniform_sampler('uTexture', self._icon_texture)
        self._icon_batch.draw(self._icon_shader)

    def _draw_text(self, text, x, baseline_top, size, color):
        if not text:
            return
        blf.size(0, size)
        blf.color(0, color[0], color[1], color[2], color[3])
        blf.position(0, x, float(self.region.height) - baseline_top, 0.0)
        blf.draw(0, text)

    def _draw_centered_text(self, text, x, center_top, size, color):
        self._draw_text(text, x, center_top + size * 0.41, size, color)

    def _fit_text(self, text, max_width, size):
        blf.size(0, size)
        if max_width <= 0.0:
            return ""
        if blf.dimensions(0, text)[0] <= max_width:
            return text
        cut = list(text)
        while cut:
            cut.pop()
            candidate = ''.join(cut).rstrip() + '…'
            if blf.dimensions(0, candidate)[0] <= max_width:
                return candidate
        return '…' if blf.dimensions(0, '…')[0] <= max_width else ""

    def _draw_face(self, x, top, width, height, label, fill, border, text_color, grip_color, scale, icon_name=None):
        radius = 6.0 * scale
        self._draw_bordered(x, top, width, height, radius, fill, border, 1.0 * scale)
        if icon_name:
            icon_size = 20.0 * scale
            self._draw_icon(icon_name, x + 7.0 * scale, top + (height - icon_size) * 0.5, icon_size)
            font_size = 13.0 * scale
            text_x = x + 31.0 * scale
            max_width = width - 31.0 * scale - 6.0 * scale
        else:
            dot = 2.3 * scale
            for col_i in (0, 1):
                for row_i in (-1, 0, 1):
                    dx = x + 10.0 * scale + col_i * 3.6 * scale
                    dy = top + height * 0.5 + row_i * 4.0 * scale - dot * 0.5
                    self._draw_rrect(dx, dy, dot, dot, dot * 0.5, grip_color)
            font_size = 13.0 * scale
            text_x = x + 21.0 * scale
            max_width = width - 21.0 * scale - 8.0 * scale
        text = self._fit_text(label, max_width, font_size)
        self._draw_centered_text(text, text_x, top + height * 0.5, font_size, text_color)

    def _draw_placeholder(self, x, top, width, height, label, scale):
        self._draw_bordered(x, top, width, height, 6.0 * scale, PALETTE['placeholder_fill'], PALETTE['placeholder_border'], 1.3 * scale)
        font_size = 12.5 * scale
        text = self._fit_text(label, width - 16.0 * scale, font_size)
        text_w = blf.dimensions(0, text)[0] if text else 0.0
        self._draw_centered_text(text, x + (width - text_w) * 0.5, top + height * 0.5, font_size, PALETTE['placeholder_text'])

    def _menu_geometry(self):
        menu = self.menu
        scale = self._scale_factor
        width = float(self.region.width)
        height = float(self.region.height)
        safe_right = self.geom.get('safe_right', width)
        menu_w = 142.0 * scale
        item_h = 32.0 * scale
        pad = 5.0 * scale
        menu_h = item_h * len(menu['items']) + pad * 2.0
        x = _clamp(menu['x'] + 4.0 * scale, 4.0 * scale, max(4.0 * scale, safe_right - menu_w - 4.0 * scale))
        top = _clamp(menu['y'] + 4.0 * scale, 4.0 * scale, max(4.0 * scale, height - menu_h - 4.0 * scale))
        return {'x': x, 'top': top, 'w': menu_w, 'h': menu_h, 'item_h': item_h, 'pad': pad}

    def _slot_abs_top(self, slot):
        return self.geom['body_top'] + slot['top'] - self._scroll

    def _visible_slot(self, slot):
        top = self._slot_abs_top(slot)
        geom = self.geom
        if top < geom['body_top'] - 0.5 or top + slot['h'] > geom['body_bottom'] + 0.5:
            return None
        return top

    def _hit_slot(self, px, py_top):
        for slot in self.geom['slots']:
            top = self._visible_slot(slot)
            if top is None:
                continue
            if slot['x'] <= px <= slot['x'] + slot['w'] and top <= py_top <= top + slot['h']:
                return slot
        return None

    def _inside_card(self, px, py_top):
        card = self.geom['card']
        return card['x'] <= px <= card['x'] + card['w'] and card['top'] <= py_top <= card['top'] + card['h']

    def _hit_close(self, px, py_top):
        close = self.geom['close']
        return close['x'] <= px <= close['x'] + close['w'] and close['top'] <= py_top <= close['top'] + close['h']

    def _hit_resize(self, px, py_top):
        geom = self.geom
        if not geom.get('can_resize'):
            return False
        rect = geom['resize_hit']
        return rect['x'] <= px <= rect['x'] + rect['w'] and rect['top'] <= py_top <= rect['top'] + rect['h']

    def _hit_menu_item(self, px, py_top):
        if not self.menu:
            return None
        geo = self._menu_geometry()
        if not (geo['x'] <= px <= geo['x'] + geo['w'] and geo['top'] <= py_top <= geo['top'] + geo['h']):
            return None
        rel_y = py_top - geo['top'] - geo['pad']
        index = int(rel_y // geo['item_h'])
        if 0 <= index < len(self.menu['items']):
            return index
        return None

    def _rebuild_dialog_geometry(self, props, scale):
        dialog = self.dialog
        if not dialog or dialog['kind'] == 'inline':
            self.dialog_geom = None
            return
        kind = dialog['kind']
        width = float(self.region.width)
        height = float(self.region.height)
        margin = 8.0 * scale
        geom = self.geom
        card_x = geom['card']['x']
        card_top = geom['card']['top']
        card_w = geom['card']['w']
        pad_x = 10.0 * scale
        inner_x = card_x + pad_x
        inner_w = max(1.0, card_w - 2.0 * pad_x)
        header_h = 68.0 * scale
        footer_h = 54.0 * scale
        body_pad_top = 10.0 * scale
        body_pad_bottom = 10.0 * scale
        close = {
            'x': card_x + card_w - 14.0 * scale - 46.0 * scale,
            'top': card_top + 18.0 * scale,
            'w': 46.0 * scale,
            'h': 28.0 * scale,
            'r': 7.0 * scale,
        }
        gap = 4.0 * scale
        cols = max(ICON_GRID_COLUMNS, min(32, int((inner_w + gap) / (46.0 * scale + gap))))
        tile_w = (inner_w - gap * (cols - 1)) / cols
        tile_h = tile_w
        max_card_h = height - card_top - margin
        body_top = card_top + header_h + body_pad_top
        nav_h = 38.0 * scale
        nav_gap = 10.0 * scale
        if kind == 'picker':
            top_offset = 0.0
            max_rows = 10
            fixed_h = header_h + body_pad_top + nav_gap + nav_h + body_pad_bottom + footer_h
        else:
            top_offset = 122.0 * scale
            max_rows = 8
            fixed_h = header_h + body_pad_top + top_offset + nav_gap + nav_h + body_pad_bottom + footer_h
        available_grid = max_card_h - fixed_h
        fitting_rows = int(math.floor((available_grid + gap) / (tile_h + gap))) if available_grid > 0.0 else 1
        rows = max(1, min(max_rows, fitting_rows))
        grid_x = inner_x
        grid_top = body_top + top_offset
        grid_h = rows * tile_h + max(0, rows - 1) * gap
        nav_top = grid_top + grid_h + nav_gap
        content_bottom = nav_top + nav_h
        card_h = content_bottom + body_pad_bottom + footer_h - card_top
        footer_top = card_top + card_h - footer_h
        visible_count = cols * rows
        total = len(ATLAS_NAMES)
        max_start = max(0, total - visible_count)
        offset = int(_clamp(int(dialog.get('offset', 0)), 0, max_start))
        dialog['offset'] = offset
        start = offset
        end = min(total, start + visible_count)

        def tiles():
            result = []
            for slot in range(end - start):
                row = slot // cols
                col = slot % cols
                result.append({
                    'index': start + slot,
                    'name': ATLAS_NAMES[start + slot],
                    'x': grid_x + col * (tile_w + gap),
                    'top': grid_top + row * (tile_h + gap),
                    'w': tile_w,
                    'h': tile_h,
                })
            return result

        track_h = 6.0 * scale
        track = {'x': inner_x, 'top': nav_top + 24.0 * scale, 'w': inner_w, 'h': track_h, 'r': track_h * 0.5}
        thumb_w = 32.0 * scale
        thumb_h = 16.0 * scale
        thumb = None
        if max_start > 0:
            travel = max(0.0, track['w'] - thumb_w)
            thumb = {
                'x': track['x'] + travel * (float(offset) / max_start),
                'top': track['top'] + (track_h - thumb_h) * 0.5,
                'w': thumb_w,
                'h': thumb_h,
                'r': thumb_h * 0.5,
            }
        slider_hit = {'x': inner_x - 3.0 * scale, 'top': nav_top + 14.0 * scale, 'w': inner_w + 6.0 * scale, 'h': 24.0 * scale}
        self.dialog_geom = {
            'kind': kind,
            'scale': scale,
            'width': width,
            'height': height,
            'card': {'x': card_x, 'top': card_top, 'w': card_w, 'h': card_h, 'r': 10.0 * scale},
            'close': close,
            'header_h': header_h,
            'footer_h': footer_h,
            'footer_top': footer_top,
            'body_top': body_top,
            'inner_x': inner_x,
            'inner_w': inner_w,
            'cols': cols,
            'rows': rows,
            'gap': gap,
            'tile_w': tile_w,
            'tile_h': tile_h,
            'grid_top': grid_top,
            'grid_h': grid_h,
            'nav_top': nav_top,
            'nav_h': nav_h,
            'track': track,
            'thumb': thumb,
            'slider_hit': slider_hit,
            'visible_count': visible_count,
            'max_start': max_start,
            'offset': offset,
            'start': start,
            'end': end,
            'total': total,
            'tiles': tiles(),
        }
        if kind == 'appearance':
            self.dialog_geom['field'] = {'x': inner_x, 'top': grid_top - 62.0 * scale, 'w': inner_w, 'h': 32.0 * scale, 'r': 6.0 * scale}
            self.dialog_geom['face'] = {'x': inner_x, 'top': body_top, 'w': inner_w, 'h': 34.0 * scale}
            button_gap = 6.0 * scale
            button_w = (inner_w - 2.0 * button_gap) / 3.0
            button_top = footer_top + 12.0 * scale
            self.dialog_geom['buttons'] = {
                'reset': {'x': inner_x, 'top': button_top, 'w': button_w, 'h': 30.0 * scale, 'r': 6.0 * scale},
                'cancel': {'x': inner_x + button_w + button_gap, 'top': button_top, 'w': button_w, 'h': 30.0 * scale, 'r': 6.0 * scale},
                'save': {'x': inner_x + 2.0 * (button_w + button_gap), 'top': button_top, 'w': button_w, 'h': 30.0 * scale, 'r': 6.0 * scale},
            }

    def _draw(self):
        try:
            context = bpy.context
            if (getattr(context, "window", None) is None or getattr(context, "area", None) is None
                    or context.window.as_pointer() != getattr(self, "_window_ptr", 0)
                    or context.area.as_pointer() != getattr(self, "_area_ptr", 0)):
                return
            self._rebuild_geometry(context)
            geom = self.geom
            scale = self._scale_factor
            palette = PALETTE
            props = runtime.engine.props(context) or runtime.engine.props()
            if props is None:
                return
            if self._shader is None:
                self._shader = _create_rect_shader()
                self._rect_batch = batch_for_shader(self._shader, 'TRIS', {'pos': _RECT_QUAD})
                self._rect_ubo = gpu.types.GPUUniformBuf(gpu.types.Buffer('FLOAT', [12], [0.0] * 12))
            self._ensure_icon_resources()
            gpu.state.blend_set('ALPHA')
            self._rebuild_dialog_geometry(props, scale)
            dialog = getattr(self, 'dialog', None)
            if dialog and dialog['kind'] in {'appearance', 'picker'}:
                self._draw_dialog(props, scale)
                gpu.state.blend_set('NONE')
                return

            region_w = float(self.region.width)
            card = geom['card']
            self._draw_rrect(card['x'] - 2.0 * scale, card['top'] + 5.0 * scale, card['w'] + 4.0 * scale, card['h'] + 3.0 * scale, card['r'] + 3.0 * scale, _color('#000000', 0.12))
            self._draw_rrect(card['x'] - 1.0 * scale, card['top'] + 2.5 * scale, card['w'] + 2.0 * scale, card['h'] + 2.0 * scale, card['r'] + 1.5 * scale, _color('#000000', 0.2))
            self._draw_bordered(card['x'], card['top'], card['w'], card['h'], card['r'], palette['card'], palette['card_border'], 1.0 * scale)

            title_x = card['x'] + 25.0 * scale
            self._draw_rrect(card['x'] + 14.0 * scale, card['top'] + 16.0 * scale, 3.5 * scale, 24.0 * scale, 1.75 * scale, palette['accent'])
            self._draw_centered_text(iface_("Layout Editor"), title_x, card['top'] + 28.0 * scale, 17.0 * scale, palette['title'])

            close = geom['close']
            close_hover = bool(getattr(self, 'hover_close', False)) and not self.drag and not self.menu and not self.dialog
            self._draw_bordered(
                close['x'], close['top'], close['w'], close['h'], close['r'],
                palette['close_hover_bg'] if close_hover else palette['close_bg'],
                palette['close_hover_border'] if close_hover else palette['close_border'],
                1.0 * scale,
            )
            close_font = 12.5 * scale
            blf.size(0, close_font)
            close_label = iface_("Done")
            close_w = blf.dimensions(0, close_label)[0]
            self._draw_centered_text(close_label, close['x'] + (close['w'] - close_w) * 0.5, close['top'] + close['h'] * 0.5, close_font, palette['title'] if not close_hover else _color('#ffffff'))

            sections = geom['sections']
            subtitle = iface_("Drag left border to resize · Right-click to edit name & icon")
            sub_size = 11.5 * scale
            subtitle = self._fit_text(subtitle, close['x'] - title_x - 10.0 * scale, sub_size)
            self._draw_centered_text(subtitle, title_x, card['top'] + 47.5 * scale, sub_size, palette['subtitle'])

            divider_y = card['top'] + geom['header_h']
            self._draw_rrect(card['x'] + 12.0 * scale, divider_y, card['w'] - 24.0 * scale, 1.0 * scale, 0.0, palette['divider'])

            by_name = {item.key: item for item in props.owners}
            body_top = geom['body_top']
            body_bottom = geom['body_bottom']
            scale_f = scale
            drag = self.drag if self.drag and self.drag.get('active') else None
            preview_names = None
            if drag:
                try:
                    names = geom['sections'][drag['sec']]['names']
                    remaining = [name for name in names if name != drag['name']]
                    insert_at = int(_clamp(drag.get('insert', drag['orig']), 0, len(names) - 1))
                    preview_names = remaining[:insert_at] + [drag['name']] + remaining[insert_at:]
                except Exception:
                    preview_names = None

            if geom['empty']:
                body_mid = body_top + min(geom['viewport_h'], geom['content_h']) * 0.5
                empty_title = iface_("No Launcher Buttons to Arrange")
                empty_hint = iface_("Enable the launcher, or show add-ons in it from Settings.")
                title_size = 15.0 * scale
                hint_size = 11.5 * scale
                blf.size(0, title_size)
                title_w = blf.dimensions(0, empty_title)[0]
                self._draw_centered_text(empty_title, card['x'] + (card['w'] - title_w) * 0.5, body_mid - 10.0 * scale, title_size, palette['message_title'])
                hint = self._fit_text(empty_hint, card['w'] - 32.0 * scale, hint_size)
                hint_w = blf.dimensions(0, hint)[0]
                self._draw_centered_text(hint, card['x'] + (card['w'] - hint_w) * 0.5, body_mid + 12.0 * scale, hint_size, palette['message_text'])
            else:
                if geom['show_labels']:
                    for sec in sections:
                        heading_top = sec.get('heading_top')
                        if heading_top is None:
                            continue
                        abs_top = body_top + heading_top - self._scroll
                        if abs_top < body_top - 0.5 or abs_top + 24.0 * scale > body_bottom + 0.5:
                            continue
                        self._draw_rrect(geom['grid_x'] + 2.0 * scale, abs_top + 9.5 * scale, 5.0 * scale, 5.0 * scale, 2.5 * scale, palette['accent'])
                        label_size = 11.5 * scale
                        title = self._fit_text(sec['title'], geom['grid_w'] - 14.0 * scale, label_size)
                        self._draw_centered_text(title, geom['grid_x'] + 12.0 * scale, abs_top + 12.0 * scale, label_size, palette['section_title'])

                hover_key = self.hover if not drag and not self.menu and not self.dialog else None
                for slot in geom['slots']:
                    top = self._visible_slot(slot)
                    if top is None:
                        continue
                    slot_key = (slot['sec'], slot['idx'])
                    category = by_name.get(slot['name'])
                    if drag and preview_names is not None and slot['sec'] == drag['sec']:
                        insert_at = int(_clamp(drag.get('insert', drag['orig']), 0, len(preview_names) - 1))
                        if slot['idx'] == insert_at:
                            dragged_cat = by_name.get(drag['name'])
                            drag_label = _shown(dragged_cat) if dragged_cat else drag['name']
                            self._draw_placeholder(slot['x'], top, slot['w'], slot['h'], drag_label, scale_f)
                            continue
                        category = by_name.get(preview_names[slot['idx']])
                    if category is None:
                        continue
                    label = _shown(category)
                    hovered = hover_key == slot_key
                    if hovered:
                        fill = palette['btn_enabled_hover_bg']
                        border = palette['btn_enabled_hover_border']
                        grip = palette['grip_hover']
                    else:
                        fill = palette['btn_enabled_bg']
                        border = palette['btn_enabled_border']
                        grip = palette['grip']
                    self._draw_face(slot['x'], top, slot['w'], slot['h'], label, fill, border, palette['btn_text'], grip, scale_f, category.icon)

                if drag:
                    try:
                        d = self.drag
                        cursor_x, cursor_y = d['cursor']
                        ghost_x = cursor_x - d['off_x']
                        ghost_top = cursor_y - d['off_y']
                        src_slot = geom['slots'][d['src_slot_index']]
                        self._draw_rrect(ghost_x + 1.0 * scale, ghost_top + 4.0 * scale, src_slot['w'], src_slot['h'], 6.0 * scale, _color('#000000', 0.32))
                        dragged_cat = by_name.get(d['name'])
                        drag_label = _shown(dragged_cat) if dragged_cat else d['name']
                        dragged_icon = dragged_cat.icon if dragged_cat else storage.DEFAULT_ICON
                        self._draw_face(ghost_x, ghost_top, src_slot['w'], src_slot['h'], drag_label, palette['ghost_fill'], palette['ghost_border'], palette['ghost_text'], palette['ghost_grip'], scale_f, dragged_icon)
                    except Exception:
                        pass

            footer_top = geom['footer_top']
            self._draw_rrect(card['x'] + 12.0 * scale, footer_top, card['w'] - 24.0 * scale, 1.0 * scale, 0.0, palette['divider'])
            hint_size = 11.0 * scale
            if drag:
                dragged_cat = by_name.get(drag['name'])
                drag_label = _shown(dragged_cat) if dragged_cat else drag['name']
                line1 = self._fit_text(iface_("Dragging: {}").format(drag_label), card['w'] - 28.0 * scale, hint_size)
                line2 = iface_("Release to save the position · Esc cancels this drag")
                color1 = palette['footer_strong']
            elif self.dialog and self.dialog['kind'] == 'inline':
                target_item = by_name.get(self.dialog['target'])
                edit_label = _shown(target_item) if target_item is not None else ''
                line1 = self._fit_text(iface_("Editing: {}").format(edit_label), card['w'] - 28.0 * scale, hint_size)
                if self.dialog.get('ime'):
                    line2 = iface_("System input method active · Enter to confirm · Esc to cancel")
                else:
                    line2 = iface_("Click the name or press F2 to reopen the system input method · Esc to cancel")
                color1 = palette['footer_strong']
            else:
                line1 = iface_("Click to select · Drag to reorder · Double-click a name to rename")
                line2 = iface_("Double-click an icon to change it · Right-click to edit · Drag left border to resize")
                color1 = palette['footer']
            blf.size(0, hint_size)
            w1 = blf.dimensions(0, line1)[0]
            w2 = blf.dimensions(0, line2)[0]
            self._draw_centered_text(line1, card['x'] + (card['w'] - w1) * 0.5, footer_top + 18.0 * scale, hint_size, color1)
            self._draw_centered_text(line2, card['x'] + (card['w'] - w2) * 0.5, footer_top + 36.0 * scale, hint_size, palette['footer'])

            if self.menu:
                self._draw_menu(scale)
            if self.dialog and self.dialog['kind'] == 'inline':
                self._draw_inline(scale)

            gpu.state.blend_set('NONE')
        except Exception:
            try:
                gpu.state.blend_set('NONE')
            except Exception:
                pass
            bpy.app.driver_namespace['panel_manager_v3_layout_error'] = traceback.format_exc()
            traceback.print_exc()

    def _draw_menu(self, scale):
        palette = PALETTE
        geo = self._menu_geometry()
        x, top, width, height = geo['x'], geo['top'], geo['w'], geo['h']
        self._draw_rrect(x - 1.0 * scale, top + 3.0 * scale, width + 2.0 * scale, height + 1.0 * scale, 9.0 * scale, _color('#000000', 0.35))
        self._draw_bordered(x, top, width, height, 8.0 * scale, palette['menu_bg'], palette['menu_border'], 1.0 * scale)
        font_size = 13.0 * scale
        for index, item in enumerate(self.menu['items']):
            action, label = item
            item_top = top + geo['pad'] + index * geo['item_h']
            hovered = self.menu_hover == index
            if hovered:
                self._draw_rrect(x + 4.0 * scale, item_top + 1.0 * scale, width - 8.0 * scale, geo['item_h'] - 2.0 * scale, 5.0 * scale, palette['menu_hover'])
            marker = palette['menu_marker_rename'] if action == 'rename' else palette['menu_marker_icon']
            dot = 5.0 * scale
            self._draw_rrect(x + 13.0 * scale, item_top + geo['item_h'] * 0.5 - dot * 0.5, dot, dot, dot * 0.5, marker)
            self._draw_centered_text(label, x + 26.0 * scale, item_top + geo['item_h'] * 0.5, font_size, palette['menu_text'])

    def _draw_push_button(self, rect, label, scale, fill, border, text_color, border_width=1.0):
        self._draw_bordered(rect['x'], rect['top'], rect['w'], rect['h'], rect['r'], fill, border, border_width * scale)
        font_size = 12.5 * scale
        blf.size(0, font_size)
        text_w = blf.dimensions(0, label)[0]
        self._draw_centered_text(label, rect['x'] + (rect['w'] - text_w) * 0.5, rect['top'] + rect['h'] * 0.5, font_size, text_color)

    def _draw_text_field(self, dialog, rect, scale, placeholder_text):
        palette = PALETTE
        x, top, width, height = rect['x'], rect['top'], rect['w'], rect['h']
        editing = bool(dialog.get('ime'))
        border = palette['input_focus'] if editing else palette['input_border']
        self._draw_bordered(x, top, width, height, rect.get('r', 6.0 * scale),
                            palette['input_bg'], border, (1.4 if editing else 1.0) * scale)
        text = dialog['draft']
        cursor = int(_clamp(dialog['cursor'], 0, len(text)))
        anchor = dialog.get('anchor')
        font_size = 13.0 * scale
        pad = 8.0 * scale
        text_x = x + pad
        avail = max(1.0, width - 2.0 * pad)
        blf.size(0, font_size)
        prefix = [0.0]
        for char in text:
            prefix.append(prefix[-1] + blf.dimensions(0, char)[0])
        offset = float(dialog.get('_text_scroll', 0.0))
        max_offset = max(0.0, prefix[-1] - avail)
        offset = _clamp(offset, 0.0, max_offset)
        caret_px = prefix[cursor]
        if caret_px - offset > avail:
            offset = caret_px - avail
        if caret_px - offset < 0.0:
            offset = caret_px
        start = 0
        end = 0
        if text:
            start = 0
            while start < len(text) and prefix[start + 1] - offset <= 0.01:
                start += 1
            end = start
            while end < len(text) and prefix[end + 1] - offset <= avail + 0.01:
                end += 1
        dialog['_text_scroll'] = offset
        dialog['render'] = {'text_x': text_x, 'offset': offset, 'start': start, 'end': end, 'avail': avail}
        center_y = top + height * 0.5
        if not text:
            clipped = self._fit_text(placeholder_text, avail, font_size)
            self._draw_centered_text(clipped, text_x, center_y, font_size, palette['placeholder'])
        else:
            if editing and anchor is not None and anchor != cursor:
                lo, hi = min(anchor, cursor), max(anchor, cursor)
                va = max(start, lo)
                vb = min(end, hi)
                if vb > va:
                    hx1 = text_x + prefix[va] - offset
                    hx2 = text_x + prefix[vb] - offset
                    self._draw_rrect(hx1 - 1.0 * scale, top + (height - font_size - 6.0 * scale) * 0.5,
                                     max(1.0, hx2 - hx1 + 2.0 * scale), font_size + 6.0 * scale, 3.0 * scale, palette['selection'])
            if start < end:
                if editing and anchor is not None and anchor != cursor:
                    lo, hi = min(anchor, cursor), max(anchor, cursor)
                    cuts = sorted({start, end, max(start, min(end, lo)), max(start, min(end, hi))})
                    for a, b in zip(cuts, cuts[1:]):
                        if b > a:
                            color = _color('#ffffff') if lo <= a and b <= hi else palette['btn_text']
                            self._draw_centered_text(text[a:b], text_x + prefix[a] - offset, center_y, font_size, color)
                else:
                    self._draw_centered_text(text[start:end], text_x + prefix[start] - offset, center_y, font_size, palette['btn_text'])
        if editing:
            caret_x = text_x + prefix[cursor] - offset
            caret_h = font_size + 4.0 * scale
            self._draw_rrect(caret_x, center_y - caret_h * 0.5, max(1.0, 1.35 * scale), caret_h, 0.6 * scale, palette['input_focus'])

    def _draw_inline(self, scale):
        dialog = self.dialog
        slot = next((item for item in self.geom['slots'] if item['name'] == dialog['target']), None)
        if slot is None:
            return
        top = self._slot_abs_top(slot)
        if top < self.geom['body_top'] - 0.5 or top + slot['h'] > self.geom['body_bottom'] + 0.5:
            return
        rect = {'x': slot['x'], 'top': top, 'w': slot['w'], 'h': slot['h'], 'r': 6.0 * scale}
        self._draw_text_field(dialog, rect, scale, iface_("Enter a name…"))

    def _draw_icon_tiles(self):
        palette = PALETTE
        dg = self.dialog_geom
        dialog = self.dialog
        scale = dg['scale']
        hover = dialog.get('hover_tile')
        chosen = dialog.get('icon', '')
        for tile in dg['tiles']:
            index = tile['index']
            selected = tile['name'] == chosen
            hovered = hover == index and not selected
            if selected:
                fill, border, width = palette['tile_selected_fill'], palette['tile_selected_border'], 1.5 * scale
            elif hovered:
                fill, border, width = palette['tile_hover'], palette['btn_hover_border'], 1.0 * scale
            else:
                fill, border, width = _color('#202635', 0.72), _color('#2c374b'), 1.0 * scale
            self._draw_bordered(tile['x'], tile['top'], tile['w'], tile['h'], 6.0 * scale, fill, border, width)
            icon_size = min(tile['w'], tile['h']) * 0.64
            self._draw_icon(tile['name'], tile['x'] + (tile['w'] - icon_size) * 0.5,
                            tile['top'] + (tile['h'] - icon_size) * 0.5, icon_size)

    def _draw_icon_slider(self):
        palette = PALETTE
        dg = self.dialog_geom
        dialog = self.dialog
        scale = dg['scale']
        inner_x, inner_w, inner_end = dg['inner_x'], dg['inner_w'], dg['inner_x'] + dg['inner_w']
        caption_y = dg['nav_top'] + 9.0 * scale
        caption_size = 11.0 * scale
        info = iface_("Icons {}–{} / {}").format(dg['start'] + 1, dg['end'], dg['total'])
        hint = iface_("Drag the slider or use the mouse wheel")
        blf.size(0, caption_size)
        hint_w = blf.dimensions(0, hint)[0]
        info = self._fit_text(info, inner_w - hint_w - 10.0 * scale, caption_size)
        self._draw_centered_text(info, inner_x, caption_y, caption_size, palette['subtitle'])
        self._draw_centered_text(hint, inner_end - hint_w, caption_y, caption_size, palette['footer'])
        track = dg['track']
        self._draw_rrect(track['x'], track['top'], track['w'], track['h'], track['r'], palette['slider_border'])
        inset = 1.0 * scale
        fill_w = max(1.0, track['w'] - 2.0 * inset)
        fill_h = max(1.0, track['h'] - 2.0 * inset)
        self._draw_rrect(track['x'] + inset, track['top'] + inset, fill_w, fill_h, max(0.0, track['r'] - inset), palette['slider_track'])
        thumb = dg.get('thumb')
        if thumb is None:
            self._draw_rrect(track['x'] + inset, track['top'] + inset, fill_w, fill_h, max(0.0, track['r'] - inset), palette['slider_fill'])
            return
        fill_right = thumb['x'] + thumb['w'] * 0.5
        active_w = _clamp(fill_right - track['x'] - inset, fill_h, fill_w)
        self._draw_rrect(track['x'] + inset, track['top'] + inset, active_w, fill_h, max(0.0, fill_h * 0.5), palette['slider_fill'])
        active = dialog.get('slider_grab') is not None
        hovered = dialog.get('hover_button') == 'slider' or active
        fill = palette['slider_thumb_active'] if active else (palette['slider_thumb_hover'] if hovered else palette['slider_thumb'])
        border = palette['title'] if hovered else palette['accent_light']
        self._draw_bordered(thumb['x'], thumb['top'], thumb['w'], thumb['h'], thumb['r'], fill, border, 1.0 * scale)
        groove_w = 1.4 * scale
        groove_h = 6.0 * scale
        center = thumb['x'] + thumb['w'] * 0.5
        for offset in (-2.2 * scale, 2.2 * scale):
            self._draw_rrect(center + offset - groove_w * 0.5, thumb['top'] + (thumb['h'] - groove_h) * 0.5,
                             groove_w, groove_h, groove_w * 0.5, palette['slider_groove'])

    def _draw_dialog(self, props, scale):
        palette = PALETTE
        dg = self.dialog_geom
        dialog = self.dialog
        kind = dg['kind']
        card = dg['card']
        self._draw_rrect(card['x'] - 2.0 * scale, card['top'] + 5.0 * scale, card['w'] + 4.0 * scale, card['h'] + 3.0 * scale,
                         card['r'] + 3.0 * scale, _color('#000000', 0.12))
        self._draw_rrect(card['x'] - 1.0 * scale, card['top'] + 2.5 * scale, card['w'] + 2.0 * scale, card['h'] + 2.0 * scale,
                         card['r'] + 1.5 * scale, _color('#000000', 0.2))
        self._draw_bordered(card['x'], card['top'], card['w'], card['h'], card['r'], palette['card'], palette['card_border'], 1.0 * scale)
        title = iface_("Edit Name and Icon") if kind == 'appearance' else iface_("Choose Icon")
        title_x = card['x'] + 25.0 * scale
        self._draw_rrect(card['x'] + 14.0 * scale, card['top'] + 16.0 * scale, 3.5 * scale, 24.0 * scale, 1.75 * scale, palette['accent'])
        self._draw_centered_text(title, title_x, card['top'] + 28.0 * scale, 17.0 * scale, palette['title'])
        close = dg['close']
        hover_id = dialog.get('hover_button')
        close_hover = hover_id == 'close'
        self._draw_push_button(close, iface_("Back"), scale,
                               palette['close_hover_bg'] if close_hover else palette['close_bg'],
                               palette['close_hover_border'] if close_hover else palette['close_border'],
                               palette['title'] if not close_hover else _color('#ffffff'))
        item = next((owner for owner in props.owners if owner.key == dialog['target']), None)
        item_name = _shown(item) if item is not None else ""
        if kind == 'appearance':
            if dialog.get('ime'):
                subtitle = iface_("Editing {} · Native input method active").format(item_name)
            else:
                subtitle = iface_("Editing {} · Click or press F2 to type").format(item_name)
        else:
            subtitle = iface_("Choose an icon for {}").format(item_name)
        sub_size = 11.5 * scale
        subtitle = self._fit_text(subtitle, close['x'] - title_x - 10.0 * scale, sub_size)
        self._draw_centered_text(subtitle, title_x, card['top'] + 47.5 * scale, sub_size, palette['subtitle'])
        divider_y = card['top'] + dg['header_h']
        self._draw_rrect(card['x'] + 12.0 * scale, divider_y, card['w'] - 24.0 * scale, 1.0 * scale, 0.0, palette['divider'])

        if kind == 'appearance':
            face = dg['face']
            draft = dialog['draft']
            preview_label = draft.strip() or (iface_(item.title) if item is not None else draft)
            self._draw_face(face['x'], face['top'], face['w'], face['h'], preview_label,
                            palette['btn_enabled_bg'], palette['btn_enabled_border'], palette['btn_text'], palette['grip'], scale, dialog['icon'])
            info_center = face['top'] + face['h'] + 12.0 * scale
            info_size = 11.0 * scale
            count_text = "{}/{}".format(len(draft), TEXT_LIMIT)
            blf.size(0, info_size)
            count_w = blf.dimensions(0, count_text)[0]
            original = iface_("Original name: {}").format(iface_(item.title) if item is not None else "")
            original = self._fit_text(original, dg['inner_w'] - count_w - 12.0 * scale, info_size)
            self._draw_centered_text(original, dg['inner_x'], info_center, info_size, palette['subtitle'])
            self._draw_centered_text(count_text, dg['inner_x'] + dg['inner_w'] - count_w, info_center, info_size, palette['subtitle'])
            self._draw_text_field(dialog, dg['field'], scale, iface_("Enter a new name (IME supported). Leave blank to restore."))
            self._draw_centered_text(iface_("Choose Icon"), dg['inner_x'] + 2.0 * scale, dg['grid_top'] - 12.0 * scale, 11.5 * scale, palette['section_title'])
        self._draw_icon_tiles()
        self._draw_icon_slider()

        footer_top = dg['footer_top']
        self._draw_rrect(card['x'] + 12.0 * scale, footer_top, card['w'] - 24.0 * scale, 1.0 * scale, 0.0, palette['divider'])
        if kind == 'appearance':
            buttons = dg['buttons']
            styles = {
                'reset': (iface_("Restore Defaults"), palette['btn_bg'], palette['btn_border'], palette['button_danger_text']),
                'cancel': (iface_("Cancel"), palette['btn_bg'], palette['btn_border'], palette['btn_text']),
                'save': (iface_("Save"), palette['button_primary_fill'], palette['button_primary_border'], _color('#ffffff')),
            }
            for name in ('reset', 'cancel', 'save'):
                label, fill, border, text_color = styles[name]
                if hover_id == name:
                    if name == 'save':
                        fill = palette['button_primary_hover']
                    else:
                        fill, border = palette['btn_hover_bg'], palette['btn_hover_border']
                self._draw_push_button(buttons[name], label, scale, fill, border, text_color)
        else:
            hint = self._fit_text(iface_("Click an icon to apply immediately · Esc to go back"), card['w'] - 28.0 * scale, 11.5 * scale)
            blf.size(0, 11.5 * scale)
            hint_w = blf.dimensions(0, hint)[0]
            self._draw_centered_text(hint, card['x'] + (card['w'] - hint_w) * 0.5, footer_top + 27.0 * scale, 11.5 * scale, palette['footer'])

    def _clear_timer(self, context):
        if getattr(self, '_timer', None) is not None:
            try:
                context.window_manager.event_timer_remove(self._timer)
            except Exception:
                pass
            self._timer = None
        self._autoscroll_dir = 0

    def _sync_timer(self, context):
        if self._autoscroll_dir and self._timer is None:
            try:
                self._timer = context.window_manager.event_timer_add(0.03, window=context.window)
            except Exception:
                self._timer = None
        elif not self._autoscroll_dir and self._timer is not None:
            try:
                context.window_manager.event_timer_remove(self._timer)
            except Exception:
                pass
            self._timer = None

    def _update_drag_target(self, px, py_top):
        drag = self.drag
        geom = self.geom
        if not drag or not drag.get('active'):
            return False
        sec_slots = [slot for slot in geom['slots'] if slot['sec'] == drag['sec']]
        if not sec_slots:
            return False
        count = len(sec_slots)
        cols = geom['columns']
        gap = geom['gap']
        first = sec_slots[0]
        height = first['h']
        width = first['w']
        virtual_y = (py_top - geom['body_top']) + self._scroll
        row_value = (virtual_y - first['top'] - height * 0.5) / (height + gap)
        col_value = (px - first['x'] - width * 0.5) / (width + gap)
        row = int(math.floor(row_value + 0.5))
        col = int(math.floor(col_value + 0.5))
        max_rows = int(math.ceil(count / float(cols)))
        row = max(0, min(max_rows - 1, row))
        col = max(0, min(cols - 1, col))
        insert_at = max(0, min(count - 1, row * cols + col))
        changed = insert_at != drag.get('insert')
        drag['insert'] = insert_at
        return changed

    def _device_from_event(self, event):
        region = self.region
        px = event.mouse_x - region.x
        py_top = region.height - (event.mouse_y - region.y)
        return px, py_top

    def _update_autoscroll(self, context, px, py_top):
        drag = self.drag
        geom = self.geom
        direction = 0
        if drag and drag.get('active') and geom['max_scroll'] > 0.0:
            scale = self._scale_factor
            card = geom['card']
            if card['x'] - 40.0 * scale <= px <= card['x'] + card['w'] + 40.0 * scale:
                zone = 34.0 * scale
                if py_top < geom['body_top'] + zone and self._scroll > 0.0:
                    direction = -1
                elif py_top > geom['body_bottom'] - zone and self._scroll < geom['max_scroll']:
                    direction = 1
        self._autoscroll_dir = direction
        self._sync_timer(context)

    def _cancel_drag(self, context):
        self._clear_timer(context)
        self.drag = None

    def _apply_reorder(self, context, sec_index, name, new_index):
        engine = runtime.engine
        props = engine.props(context) or engine.props()
        if props is None:
            return False
        names = list(self.geom['sections'][sec_index]['names'])
        if name not in names or len(names) < 2:
            return False
        old_index = names.index(name)
        reordered = list(names)
        reordered.pop(old_index)
        reordered.insert(int(_clamp(new_index, 0, len(names) - 1)), name)
        if reordered == names:
            return False
        current = [item.key for item in engine.order_items(props.owners)]
        scope = set(names)
        slots = [i for i, item_name in enumerate(current) if item_name in scope]
        if len(slots) != len(names):
            return False
        desired = list(current)
        for slot_index, item_name in zip(slots, reordered):
            desired[slot_index] = item_name
        ok, _message = engine.set_order(desired, context)
        return bool(ok)

    def _current_props(self, context):
        return runtime.engine.props(context) or runtime.engine.props()

    def _owner_item(self, props, key):
        return next((item for item in props.owners if item.key == key), None) if props is not None else None

    def _prepare_dialog(self, context):
        self.menu = None
        self.menu_hover = None
        self._cancel_drag(context)
        self._last_click = None
        self.hover = None
        self.hover_close = False
        self.hover_resize = False
        self._resize_drag = None

    def _open_appearance(self, context, key, activate_input=True):
        props = self._current_props(context)
        item = self._owner_item(props, key)
        if item is None:
            self.report({'WARNING'}, iface_("This add-on is no longer in the current catalog"))
            return False
        self._prepare_dialog(context)
        draft = _editable(item)
        self.dialog = {
            'kind': 'appearance', 'target': key, 'draft': draft, 'cursor': len(draft), 'anchor': 0,
            'icon': item.icon, 'offset': 0, 'hover_tile': None, 'hover_button': None, 'slider_grab': None, '_text_scroll': 0.0,
        }
        self._rebuild_dialog_geometry(props, self._scale_factor)
        if self.dialog_geom is not None:
            self._center_icon_window(item.icon, props)
        self.region.tag_redraw()
        if activate_input:
            self._open_ime(context)
        return True

    def _open_picker(self, context, key):
        props = self._current_props(context)
        item = self._owner_item(props, key)
        if item is None:
            return False
        self._prepare_dialog(context)
        self.dialog = {
            'kind': 'picker', 'target': key, 'alias': item.alias or '', 'icon': item.icon,
            'offset': 0, 'hover_tile': None, 'hover_button': None, 'slider_grab': None,
        }
        self._rebuild_dialog_geometry(props, self._scale_factor)
        if self.dialog_geom is not None:
            self._center_icon_window(item.icon, props)
        self.region.tag_redraw()
        return True

    def _open_inline(self, context, key):
        props = self._current_props(context)
        item = self._owner_item(props, key)
        if item is None:
            return False
        self._prepare_dialog(context)
        draft = _editable(item)
        self.dialog = {'kind': 'inline', 'target': key, 'draft': draft, 'cursor': len(draft), 'anchor': len(draft), '_text_scroll': 0.0}
        self._set_cursor('TEXT')
        self.region.tag_redraw()
        self._open_ime(context)
        return True

    def _clear_ime(self, context):
        global _IME_SYNC
        dialog = getattr(self, 'dialog', None)
        if isinstance(dialog, dict):
            dialog.pop('ime', None)
        wm = getattr(context, 'window_manager', None)
        if wm is not None and hasattr(type(wm), IME_PROPERTY):
            _IME_SYNC = True
            try:
                setattr(wm, IME_PROPERTY, "")
            except Exception:
                pass
            finally:
                _IME_SYNC = False

    def _open_ime(self, context):
        global _IME_SYNC
        dialog = self.dialog
        if not dialog or dialog['kind'] not in {'inline', 'appearance'} or dialog.get('ime'):
            return False
        wm = context.window_manager
        baseline = dialog['draft']
        dialog['ime'] = {
            'baseline': baseline, 'live': baseline, 'changed': False, 'reverted': False,
            'draft': baseline, 'cursor': dialog['cursor'], 'anchor': dialog.get('anchor'),
            '_text_scroll': dialog.get('_text_scroll', 0.0),
        }
        _IME_SYNC = True
        try:
            setattr(wm, IME_PROPERTY, baseline)
        except Exception:
            dialog.pop('ime', None)
            return False
        finally:
            _IME_SYNC = False
        try:
            result = bpy.ops.wm.call_panel(name="PM3_PT_ime_input", keep_open=False)
        except Exception as exc:
            dialog.pop('ime', None)
            self.report({'WARNING'}, iface_("Could not open the system input box: {}").format(exc))
            return False
        if 'CANCELLED' in result:
            state = dialog.pop('ime', None)
            if state is not None:
                dialog['draft'] = state['baseline']
                dialog['cursor'] = state['cursor']
                dialog['anchor'] = state['anchor']
                dialog['_text_scroll'] = state['_text_scroll']
            self.region.tag_redraw()
            return False
        self.region.tag_redraw()
        return True

    def _finish_ime(self, context, cancelled=False):
        dialog = self.dialog
        state = dialog.get('ime') if isinstance(dialog, dict) else None
        if not state:
            return
        wm = context.window_manager
        raw = getattr(wm, IME_PROPERTY, "") or ""
        self._clear_ime(context)
        baseline = state['baseline']
        kind = dialog['kind']
        if cancelled:
            if kind == 'inline':
                self._close_dialog(context)
                return
            dialog['draft'] = state['draft']
            dialog['cursor'] = len(state['draft'])
            dialog['anchor'] = len(state['draft'])
            dialog['_text_scroll'] = state['_text_scroll']
            self.region.tag_redraw()
            return
        if raw == baseline:
            if kind == 'inline':
                self._close_dialog(context)
            else:
                self.region.tag_redraw()
            return
        text = _sanitize_ime_text(raw)
        dialog['draft'] = text
        dialog['cursor'] = len(text)
        dialog['anchor'] = len(text)
        dialog['_text_scroll'] = 0.0
        if kind == 'inline':
            self._commit_inline(context)
        else:
            self.region.tag_redraw()

    def _close_dialog(self, context):
        if isinstance(self.dialog, dict) and self.dialog.get('ime'):
            self._clear_ime(context)
        self.dialog = None
        self.dialog_geom = None
        self.drag = None
        self._last_click = None
        self.hover = None
        self._set_cursor('DEFAULT')
        self.region.tag_redraw()

    def _commit_inline(self, context):
        dialog = self.dialog
        if not dialog or dialog['kind'] != 'inline':
            self._close_dialog(context)
            return
        key = dialog['target']
        props = self._current_props(context)
        item = self._owner_item(props, key)
        if item is None:
            self.report({'WARNING'}, iface_("This add-on is no longer in the current catalog"))
            self._close_dialog(context)
            return
        alias = _alias_draft(item, dialog['draft'])
        ok, message = runtime.engine.set_owner_style(key, alias, item.icon, context)
        if ok:
            self._close_dialog(context)
            self.report({'INFO'}, message)
        else:
            self.report({'ERROR'}, message)
            self.region.tag_redraw()

    def _save_appearance(self, context, reset=False):
        dialog = self.dialog
        if not dialog or dialog['kind'] != 'appearance':
            return
        key = dialog['target']
        item = self._owner_item(self._current_props(context), key)
        if item is None:
            self.report({'WARNING'}, iface_("This add-on is no longer in the current catalog"))
            self._close_dialog(context)
            return
        alias = "" if reset else _alias_draft(item, dialog['draft'])
        icon = storage.DEFAULT_ICON if reset else dialog['icon']
        ok, message = runtime.engine.set_owner_style(key, alias, icon, context)
        if ok:
            self._close_dialog(context)
            self.report({'INFO'}, message)
        else:
            self.report({'ERROR'}, message)
            self.region.tag_redraw()

    def _pick_icon(self, context, icon_name):
        dialog = self.dialog
        if not dialog or dialog['kind'] != 'picker':
            return
        key = dialog['target']
        item = self._owner_item(self._current_props(context), key)
        if item is None:
            self.report({'WARNING'}, iface_("This add-on is no longer in the current catalog"))
            self._close_dialog(context)
            return
        ok, message = runtime.engine.set_owner_style(key, dialog.get('alias', ''), icon_name, context)
        if ok:
            self._close_dialog(context)
            self.report({'INFO'}, message)
        else:
            self.report({'ERROR'}, message)
            self.region.tag_redraw()

    def _center_icon_window(self, icon_name, props=None):
        dialog = self.dialog
        if not dialog or dialog['kind'] not in {'picker', 'appearance'}:
            return
        if props is None:
            props = self._current_props(bpy.context)
        self._rebuild_dialog_geometry(props, self._scale_factor)
        dg = self.dialog_geom
        if dg is None:
            return
        index = _icon_index(icon_name)
        target = int(_clamp(index - dg['visible_count'] // 2, 0, dg['max_start']))
        if target != dialog['offset']:
            dialog['offset'] = target
            self._rebuild_dialog_geometry(props, self._scale_factor)

    def _set_icon_offset(self, context, offset):
        dialog = self.dialog
        if not dialog or dialog['kind'] not in {'picker', 'appearance'}:
            return
        props = self._current_props(context)
        self._rebuild_dialog_geometry(props, self._scale_factor)
        dg = self.dialog_geom
        if dg is None:
            return
        value = int(_clamp(int(round(float(offset))), 0, dg['max_start']))
        if value != dialog['offset']:
            dialog['offset'] = value
            dialog['hover_tile'] = None
            self._rebuild_dialog_geometry(props, self._scale_factor)
            self.region.tag_redraw()

    def _scroll_icons(self, context, step):
        dialog = self.dialog
        if dialog is not None and dialog['kind'] in {'picker', 'appearance'}:
            self._set_icon_offset(context, dialog['offset'] + step)

    def _slider_offset_from_x(self, px):
        dg = getattr(self, 'dialog_geom', None)
        if dg is None or dg['max_start'] <= 0:
            return 0
        track, thumb = dg['track'], dg['thumb']
        span = track['w'] - thumb['w']
        if span <= 0.0:
            return 0
        ratio = _clamp((px - thumb['w'] * 0.5 - track['x']) / span, 0.0, 1.0)
        return ratio * dg['max_start']

    def _hit_dialog_tile(self, px, py_top):
        dg = getattr(self, 'dialog_geom', None)
        if not dg:
            return None
        for tile in dg['tiles']:
            if tile['x'] <= px <= tile['x'] + tile['w'] and tile['top'] <= py_top <= tile['top'] + tile['h']:
                return tile
        return None

    def _inside(self, rect, px, py_top):
        return bool(rect and rect['x'] <= px <= rect['x'] + rect['w'] and rect['top'] <= py_top <= rect['top'] + rect['h'])

    def _on_dialog_move(self, context, px, py_top):
        dialog = self.dialog
        if dialog['kind'] == 'inline':
            self._set_cursor('TEXT')
            return
        dg = getattr(self, 'dialog_geom', None)
        if dg is None:
            return
        if dialog.get('slider_grab') is not None:
            self._set_cursor('DEFAULT')
            self._set_icon_offset(context, self._slider_offset_from_x(px))
            if dialog.get('hover_button') != 'slider':
                dialog['hover_button'] = 'slider'
                self.region.tag_redraw()
            return
        old_tile, old_button = dialog.get('hover_tile'), dialog.get('hover_button')
        over_field = dialog['kind'] == 'appearance' and self._inside(dg['field'], px, py_top)
        self._set_cursor('TEXT' if over_field and not self._inside(dg['close'], px, py_top) else 'DEFAULT')
        hover_button = None
        if self._inside(dg['close'], px, py_top):
            hover_button = 'close'
        elif dg['max_start'] > 0 and self._inside(dg['slider_hit'], px, py_top):
            hover_button = 'slider'
        elif dialog['kind'] == 'appearance':
            for name, rect in dg.get('buttons', {}).items():
                if self._inside(rect, px, py_top):
                    hover_button = name
                    break
        tile = None if hover_button is not None else self._hit_dialog_tile(px, py_top)
        hover_tile = tile['index'] if tile is not None else None
        if hover_tile != old_tile or hover_button != old_button:
            dialog['hover_tile'] = hover_tile
            dialog['hover_button'] = hover_button
            self.region.tag_redraw()

    def _on_dialog_press(self, context, px, py_top):
        dialog = self.dialog
        if dialog['kind'] == 'inline':
            slot = next((item for item in self.geom['slots'] if item['name'] == dialog['target']), None)
            if slot is None:
                self._close_dialog(context)
                return
            top = self._slot_abs_top(slot)
            rect = {'x': slot['x'], 'top': top, 'w': slot['w'], 'h': slot['h']}
            if rect['x'] <= px <= rect['x'] + rect['w'] and rect['top'] <= py_top <= rect['top'] + rect['h']:
                self._open_ime(context)
            else:
                self._commit_inline(context)
            return
        dg = getattr(self, 'dialog_geom', None)
        if dg is None:
            return
        if self._inside(dg['close'], px, py_top):
            self._close_dialog(context)
            return
        if not self._inside(dg['card'], px, py_top):
            self._close_dialog(context)
            return
        if dialog['kind'] == 'appearance' and self._inside(dg['field'], px, py_top):
            self._open_ime(context)
            return
        if dg['max_start'] > 0 and self._inside(dg['slider_hit'], px, py_top):
            dialog['slider_grab'] = {'start_x': px}
            dialog['hover_button'] = 'slider'
            dialog['hover_tile'] = None
            self._set_icon_offset(context, self._slider_offset_from_x(px))
            self.region.tag_redraw()
            return
        if dialog['kind'] == 'appearance':
            buttons = dg.get('buttons', {})
            if self._inside(buttons.get('reset'), px, py_top):
                self._save_appearance(context, reset=True)
                return
            if self._inside(buttons.get('cancel'), px, py_top):
                self._close_dialog(context)
                return
            if self._inside(buttons.get('save'), px, py_top):
                self._save_appearance(context, reset=False)
                return
        tile = self._hit_dialog_tile(px, py_top)
        if tile is not None:
            if dialog['kind'] == 'picker':
                self._pick_icon(context, tile['name'])
            else:
                dialog['icon'] = tile['name']
                dialog['hover_tile'] = None
                self.region.tag_redraw()

    def _on_dialog_keyboard(self, context, event):
        dialog = self.dialog
        if dialog is None:
            return {'RUNNING_MODAL'}
        event_type, event_value = event.type, event.value
        if event_type == 'F2' and event_value == 'PRESS':
            if dialog['kind'] in {'inline', 'appearance'}:
                self._open_ime(context)
            return {'RUNNING_MODAL'}
        if event_type == 'ESC' and event_value == 'PRESS':
            self._close_dialog(context)
            return {'RUNNING_MODAL'}
        if dialog['kind'] == 'picker':
            if event_value in {'PRESS', 'REPEAT'}:
                if event_type in {'LEFT_ARROW', 'UP_ARROW'}:
                    self._scroll_icons(context, -1)
                elif event_type in {'RIGHT_ARROW', 'DOWN_ARROW'}:
                    self._scroll_icons(context, 1)
                elif event_type in {'PAGE_UP', 'PAGE_DOWN'}:
                    dg = getattr(self, 'dialog_geom', None)
                    step = dg['visible_count'] if dg is not None else 16
                    self._scroll_icons(context, -step if event_type == 'PAGE_UP' else step)
                elif event_type == 'HOME':
                    self._set_icon_offset(context, 0)
                elif event_type == 'END':
                    dg = getattr(self, 'dialog_geom', None)
                    if dg is not None:
                        self._set_icon_offset(context, dg['max_start'])
            return {'RUNNING_MODAL'}
        if event_value in {'PRESS', 'REPEAT'}:
            self._open_ime(context)
        return {'RUNNING_MODAL'}

    def _on_left_press(self, context, px, py_top):
        if self.dialog is not None:
            self._on_dialog_press(context, px, py_top)
            return None
        if self.menu:
            item_index = self._hit_menu_item(px, py_top)
            if item_index is not None:
                target = self.menu['target']
                self._open_appearance(context, target)
                self._rebuild_geometry(context)
            else:
                self.menu = None
                self.menu_hover = None
                self.region.tag_redraw()
            return None
        if self._hit_resize(px, py_top):
            self._last_click = None
            self._cancel_drag(context)
            self.hover = None
            self.hover_close = False
            self._resize_drag = {'start_x': px, 'orig_width': self.geom['card']['w']}
            self._set_cursor('MOVE_X')
            self.region.tag_redraw()
            return None
        if not self._inside_card(px, py_top):
            return self._finish(context)
        if self._hit_close(px, py_top):
            return self._finish(context)
        slot = self._hit_slot(px, py_top)
        if slot is not None:
            now = time.monotonic()
            last = getattr(self, '_last_click', None)
            if last is not None and last['name'] == slot['name'] and now - last['time'] <= 0.46 and abs(px - last['x']) <= 7.0 * self._scale_factor and abs(py_top - last['y']) <= 7.0 * self._scale_factor:
                self._last_click = None
                self.drag = None
                if px < slot['x'] + 31.0 * self._scale_factor:
                    self._open_picker(context, slot['name'])
                else:
                    self._open_inline(context, slot['name'])
                return None
            top = self._slot_abs_top(slot)
            self.drag = {
                'name': slot['name'],
                'sec': slot['sec'],
                'orig': slot['idx'],
                'insert': slot['idx'],
                'src_slot_index': self.geom['slots'].index(slot),
                'press_x': px,
                'press_y': py_top,
                'off_x': px - slot['x'],
                'off_y': py_top - top,
                'active': False,
                'cursor': (px, py_top),
            }
            self.hover = None
            self.hover_close = False
            self.region.tag_redraw()
        return None

    def _on_left_release(self, context, px, py_top):
        if self._resize_drag is not None:
            self._resize_drag = None
            self.hover_resize = self._hit_resize(px, py_top)
            self._set_cursor('MOVE_X' if self.hover_resize else 'DEFAULT')
            self.hover = None
            self.hover_close = False
            self._last_click = None
            self.region.tag_redraw()
            return
        if self.dialog is not None:
            dialog = self.dialog
            if dialog.get('slider_grab') is not None:
                dialog['slider_grab'] = None
                dg = getattr(self, 'dialog_geom', None)
                if dg is not None and self._inside(dg['slider_hit'], px, py_top):
                    dialog['hover_button'] = 'slider'
                else:
                    dialog['hover_button'] = None
                self.region.tag_redraw()
            return
        if not self.drag:
            return
        drag = self.drag
        if drag.get('active'):
            self._clear_timer(context)
            self.drag = None
            if drag['insert'] != drag['orig']:
                if not self._apply_reorder(context, drag['sec'], drag['name'], drag['insert']):
                    self.report({'WARNING'}, runtime.engine.last_error or iface_("Could not save the new order"))
            self._rebuild_geometry(context)
            self.hover = None
            self.hover_close = False
            self._last_click = None
            self.region.tag_redraw()
        else:
            self._last_click = {'name': drag['name'], 'time': time.monotonic(), 'x': px, 'y': py_top}
            self.drag = None
            self.hover = None
            self.hover_close = False
            self.region.tag_redraw()

    def _on_right_press(self, context, px, py_top):
        if self.dialog is not None or self._resize_drag is not None:
            return
        if self.drag:
            self._cancel_drag(context)
        self._last_click = None
        self.menu = None
        self.menu_hover = None
        slot = self._hit_slot(px, py_top)
        if slot is not None and self._inside_card(px, py_top):
            self.menu = {
                'x': px,
                'y': py_top,
                'target': slot['name'],
                'items': [('appearance', iface_("Edit Name/Icon…"))],
            }
            self.hover = None
            self.hover_close = False
        self.region.tag_redraw()

    def _on_mouse_move(self, context, px, py_top):
        scale = self._scale_factor
        if self._resize_drag is not None:
            self._set_cursor('MOVE_X')
            resize = self._resize_drag
            geom = self.geom
            min_width = geom['min_width']
            max_width = max(min_width, float(self.region.width) - 2.0 * geom['margin'])
            width = _clamp(resize['orig_width'] + (resize['start_x'] - px), min_width, max_width)
            if abs(width - self._card_width) >= 0.25:
                self._card_width = width
                self._rebuild_geometry(context)
                self.hover = None
                self.hover_close = False
                self.region.tag_redraw()
            return
        if self.dialog is not None:
            self._on_dialog_move(context, px, py_top)
            return
        if self.drag:
            self._set_cursor('DEFAULT')
            drag = self.drag
            drag['cursor'] = (px, py_top)
            if not drag.get('active'):
                if abs(px - drag['press_x']) > 4.0 * scale or abs(py_top - drag['press_y']) > 4.0 * scale:
                    drag['active'] = True
                    self._last_click = None
                    self.hover = None
                    self.hover_close = False
                    self._update_drag_target(px, py_top)
            else:
                self._update_drag_target(px, py_top)
            self._update_autoscroll(context, px, py_top)
            self.region.tag_redraw()
            return

        if self.menu:
            self._set_cursor('DEFAULT')
            hover_index = self._hit_menu_item(px, py_top)
            if hover_index != self.menu_hover:
                self.menu_hover = hover_index
                self.region.tag_redraw()
            return

        hovered_slot = self._hit_slot(px, py_top)
        hover_key = (hovered_slot['sec'], hovered_slot['idx']) if hovered_slot is not None else None
        close_hover = self._hit_close(px, py_top)
        resize_hover = self._hit_resize(px, py_top)
        self._set_cursor('MOVE_X' if resize_hover else 'DEFAULT')
        if hover_key != getattr(self, 'hover', None) or close_hover != getattr(self, 'hover_close', False) or resize_hover != getattr(self, 'hover_resize', False):
            self.hover = hover_key
            self.hover_close = close_hover
            self.hover_resize = resize_hover
            self.region.tag_redraw()

    def _finish(self, context):
        global _ACTIVE
        self._clear_ime(context)
        self._clear_timer(context)
        handle = getattr(self, '_draw_handle', None)
        space_cls = getattr(self, '_draw_space_cls', None)
        if handle is not None and space_cls is not None:
            try:
                space_cls.draw_handler_remove(handle, 'WINDOW')
            except Exception:
                traceback.print_exc()
            self._draw_handle = None
        if _ACTIVE is self:
            _ACTIVE = None
        self.drag = None
        self.menu = None
        self.menu_hover = None
        self.hover = None
        self.hover_close = False
        self.hover_resize = False
        self._resize_drag = None
        self.dialog = None
        self.dialog_geom = None
        self._last_click = None
        self._set_cursor('DEFAULT')
        self._cursor = None
        self._shader = None
        self._rect_batch = None
        self._rect_ubo = None
        self._icon_shader = None
        self._icon_batch = None
        self._icon_ubo = None
        self._icon_texture = None
        image = getattr(self, '_icon_image', None)
        self._icon_image = None
        if image is not None:
            try:
                bpy.data.images.remove(image)
            except Exception:
                pass
        try:
            self.region.tag_redraw()
        except Exception:
            pass
        try:
            self._area.tag_redraw()
        except Exception:
            pass
        return {'FINISHED'}

    def cancel(self, context):
        self._finish(context)

    def execute(self, context):
        return self.invoke(context, None)

    def invoke(self, context, event):
        global _ACTIVE
        area = context.area
        sidebar_region = context.region
        if sidebar_region is None or sidebar_region.type != 'UI':
            sidebar_region = next((item for item in area.regions if item.type == 'UI' and item.width > 0), None) if area else None
        if sidebar_region is None or area is None:
            self.report({'ERROR'}, iface_("Start the Layout Editor from the sidebar"))
            return {'CANCELLED'}
        region = next((item for item in area.regions if item.type == 'WINDOW' and item.width > 0 and item.height > 0), None)
        if region is None:
            self.report({'ERROR'}, iface_("The current editor has no usable drawing area"))
            return {'CANCELLED'}
        space_data = context.space_data
        space_cls = type(space_data)
        if not hasattr(space_cls, 'draw_handler_add'):
            self.report({'ERROR'}, iface_("The current editor does not support the layout editing overlay"))
            return {'CANCELLED'}
        props = runtime.engine.props(context)
        if props is None:
            self.report({'ERROR'}, iface_("The launcher is not ready yet. Please try again later."))
            return {'CANCELLED'}
        if not props.engine_enabled:
            self.report({'WARNING'}, iface_("The launcher is paused. Enable it before arranging buttons."))
            return {'CANCELLED'}
        if area.type not in storage.SURFACES:
            self.report({'WARNING'}, iface_("The current editor does not support layout editing"))
            return {'CANCELLED'}

        self._window = context.window
        self._window_ptr = context.window.as_pointer()
        self._cursor = None
        self._area = area
        self._area_ptr = area.as_pointer()
        self._ui_region = sidebar_region
        self.region = region
        self._space = space_data
        self._surface = area.type
        self._tree_type = ''
        self._draw_space_cls = space_cls
        self._shader = None
        self._rect_batch = None
        self._rect_ubo = None
        self._icon_shader = None
        self._icon_batch = None
        self._icon_ubo = None
        self._icon_texture = None
        self._icon_image = None
        self.drag = None
        self.menu = None
        self.menu_hover = None
        self.hover = None
        self.hover_close = False
        self.hover_resize = False
        self._resize_drag = None
        self._card_width = None
        self.dialog = None
        self.dialog_geom = None
        self._last_click = None
        self._scroll = 0.0
        self._timer = None
        self._autoscroll_dir = 0
        self._rebuild_geometry(context)
        if self.start_mode == 'appearance':
            visible_keys = {slot['name'] for slot in self.geom['slots']} if self.geom else set()
            if self.target not in visible_keys:
                self.report({'WARNING'}, iface_("This panel is not currently shown in the launcher"))
                return {'CANCELLED'}
            self._open_appearance(context, self.target, activate_input=False)
        elif self.start_mode != 'layout':
            self.report({'WARNING'}, iface_("Unknown layout editing mode"))
            return {'CANCELLED'}

        try:
            self._draw_handle = space_cls.draw_handler_add(self._draw, (), 'WINDOW', 'POST_PIXEL')
            context.window_manager.modal_handler_add(self)
        except Exception as exc:
            if getattr(self, '_draw_handle', None) is not None:
                try:
                    space_cls.draw_handler_remove(self._draw_handle, 'WINDOW')
                except Exception:
                    pass
                self._draw_handle = None
            traceback.print_exc()
            self.report({'ERROR'}, iface_("Could not create the layout editing overlay: {}").format(exc))
            return {'CANCELLED'}
        _ACTIVE = self
        self.region.tag_redraw()
        try:
            self._area.tag_redraw()
        except Exception:
            pass
        if self.start_mode == 'appearance':
            self._open_ime(context)
        return {'RUNNING_MODAL'}

    def modal(self, context, event):
        try:
            self._window = context.window
            event_type = event.type
            event_value = event.value
            if self.dialog and self.dialog.get('ime'):
                # Native text buttons consume typing and editing keys themselves.
                if event_type.startswith('TIMER') or event_type in {'MOUSEMOVE', 'INBETWEEN_MOUSEMOVE'}:
                    return {'RUNNING_MODAL'}
                if event_type == 'ESC':
                    self._finish_ime(context, cancelled=True)
                elif event_type in {
                    'RET', 'NUMPAD_ENTER', 'TAB', 'LEFTMOUSE', 'RIGHTMOUSE', 'MIDDLEMOUSE', 'WINDOW_DEACTIVATE',
                }:
                    self._finish_ime(context)
                return {'RUNNING_MODAL'}
            if event_type == 'TIMER':
                if self.drag and self.drag.get('active') and self._autoscroll_dir:
                    direction = self._autoscroll_dir
                    step = 12.0 * self._scale_factor
                    old_scroll = self._scroll
                    self._scroll = _clamp(self._scroll + direction * step, 0.0, self.geom['max_scroll'])
                    if self._scroll != old_scroll:
                        self._update_drag_target(*self.drag['cursor'])
                        self.region.tag_redraw()
                    else:
                        self._autoscroll_dir = 0
                        self._sync_timer(context)
                return {'RUNNING_MODAL'}

            px, py_top = self._device_from_event(event)

            if event_type == 'MOUSEMOVE':
                self._on_mouse_move(context, px, py_top)
                return {'RUNNING_MODAL'}

            if self.dialog is not None and event_type not in {'LEFTMOUSE', 'RIGHTMOUSE', 'WINDOW_DEACTIVATE'}:
                if event_type in {'WHEELUPMOUSE', 'WHEELDOWNMOUSE'}:
                    if event.shift or event.ctrl:
                        return {'RUNNING_MODAL'}
                    dg = getattr(self, 'dialog_geom', None)
                    step = dg['cols'] if dg is not None else 8
                    self._scroll_icons(context, -step if event_type == 'WHEELUPMOUSE' else step)
                    return {'RUNNING_MODAL'}
                result = self._on_dialog_keyboard(context, event)
                if result is not None:
                    return result
                return {'RUNNING_MODAL'}

            if event_type in {'WHEELUPMOUSE', 'WHEELDOWNMOUSE'}:
                if not self.menu and not self.drag and self._resize_drag is None and self.geom['max_scroll'] > 0.0:
                    step = self.geom['btn_h'] + self.geom['gap']
                    delta = -step if event_type == 'WHEELUPMOUSE' else step
                    new_scroll = _clamp(self._scroll + delta, 0.0, self.geom['max_scroll'])
                    if new_scroll != self._scroll:
                        self._scroll = new_scroll
                        self.region.tag_redraw()
                return {'RUNNING_MODAL'}

            if event_type == 'LEFTMOUSE':
                if event_value == 'PRESS':
                    finished = self._on_left_press(context, px, py_top)
                    if finished:
                        return finished
                elif event_value == 'RELEASE':
                    self._on_left_release(context, px, py_top)
                return {'RUNNING_MODAL'}

            if event_type == 'RIGHTMOUSE':
                if event_value == 'PRESS':
                    self._on_right_press(context, px, py_top)
                return {'RUNNING_MODAL'}

            if event_type == 'ESC' and event_value == 'PRESS':
                if self.menu:
                    self.menu = None
                    self.menu_hover = None
                    self.region.tag_redraw()
                elif self.drag:
                    self._cancel_drag(context)
                    self.hover = None
                    self.region.tag_redraw()
                elif self._resize_drag is not None:
                    self._resize_drag = None
                    self.hover_resize = False
                    self.region.tag_redraw()
                else:
                    return self._finish(context)
                return {'RUNNING_MODAL'}

            if event_type in {'WINDOW_DEACTIVATE'}:
                self._autoscroll_dir = 0
                self._sync_timer(context)
                if self._resize_drag is not None:
                    self._resize_drag = None
                    self.hover_resize = False
                    self.region.tag_redraw()
                if self.dialog is not None and self.dialog.get('slider_grab') is not None:
                    self.dialog['slider_grab'] = None
                    self.dialog['hover_button'] = None
                    self.region.tag_redraw()
            return {'RUNNING_MODAL'}
        except Exception:
            bpy.app.driver_namespace['panel_manager_v3_layout_error'] = traceback.format_exc()
            traceback.print_exc()
            try:
                self._finish(context)
            except Exception:
                pass
            return {'CANCELLED'}


def register():
    if not hasattr(bpy.types.WindowManager, IME_PROPERTY):
        setattr(bpy.types.WindowManager, IME_PROPERTY, StringProperty(
            name="Enter Add-on Name", description="Draft add-on name with system input method support", options={'TEXTEDIT_UPDATE'}, update=_on_ime_text,
        ))
    try:
        bpy.utils.register_class(PM3_PT_ime_input)
    except Exception:
        if hasattr(bpy.types.WindowManager, IME_PROPERTY):
            delattr(bpy.types.WindowManager, IME_PROPERTY)
        raise


def unregister():
    try:
        bpy.utils.unregister_class(PM3_PT_ime_input)
    except RuntimeError:
        pass
    if hasattr(bpy.types.WindowManager, IME_PROPERTY):
        delattr(bpy.types.WindowManager, IME_PROPERTY)


def stop():
    global _ACTIVE
    operator = _ACTIVE
    if operator is None:
        return
    try:
        operator._finish(bpy.context)
    except ReferenceError:
        pass
    except Exception:
        traceback.print_exc()
    finally:
        _ACTIVE = None
