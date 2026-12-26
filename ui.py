"""V1.0.0 interface: compact launcher, per-row enable/disable and visibility controls, settings, and on-demand add-on access."""
import bpy
from bpy.app.translations import pgettext_iface as iface_

from . import runtime, storage

engine = runtime.engine
TAB = runtime.PANEL_CATEGORY


def _shown(item):
    return runtime.display_name(item)


def _available(props, surface):
    return [item for item in engine.order_items(props.owners)
            if item.enabled and item.managed and not item.hidden and surface in item.surfaces.split("|")]


def _grid(layout, items, columns, active_key=""):
    if not items:
        return
    width = max(1, min(int(columns), len(items)))
    grid = layout.grid_flow(row_major=True, columns=width, even_columns=True, even_rows=True, align=True)
    for item in items:
        cell = grid.column()
        cell.scale_x = 0.9
        cell.alignment = 'LEFT'
        op = cell.operator("panel_manager_v3.open_owner", text=_shown(item), icon=item.icon,
                           depress=item.key == active_key)
        op.key = item.key


def _draw_paused(layout, props):
    box = layout.box()
    box.label(text=iface_("Launcher paused — native panels restored"), icon='PAUSE')
    box.operator("panel_manager_v3.enable_engine", text=iface_("Enable Launcher"), icon='PLAY')


def _draw_launcher(layout, props, surface, width):
    active_key = engine.active_owner(surface)
    columns = max(1, min(storage.MAX_COLUMNS, int(props.columns)))
    if props.last_error:
        box = layout.box()
        box.label(text=iface_("Some panels could not be synced. The previous configuration was kept."), icon='ERROR')
        box.operator("panel_manager_v3.copy_diagnostics", text=iface_("Copy Diagnostics"), icon='COPYDOWN')
    items = _available(props, surface)
    pinned = [item for item in items if item.pinned]
    ordinary = [item for item in items if not item.pinned]
    if ordinary:
        _grid(layout, ordinary, columns, active_key)
    elif not pinned:
        box = layout.box()
        box.label(text=iface_("No add-ons are currently managed by V3"), icon='INFO')
        box.label(text=iface_("Rescan, or enable V3 management for add-ons in Settings."))
    if pinned:
        layout.separator(factor=0.6)
        layout.row().label(text=iface_("Favorites"), icon='BOOKMARKS')
        _grid(layout, pinned, columns, active_key)


def _surface_in(props, surface):
    return surface in {part.strip() for part in props.settings_surfaces.split("|") if part.strip()}


def _draw_header_actions(layout, props, surface):
    if _surface_in(props, surface):
        return
    row = layout.row(align=True)
    row.operator("panel_manager_v3.refresh", text="", icon='FILE_REFRESH')
    row.operator("panel_manager_v3.edit_layout", text="", icon='SORTALPHA')
    row.operator("panel_manager_v3.open_settings", text="", icon='PREFERENCES')


def _selected(props, collection_name, index_name):
    collection = getattr(props, collection_name, None)
    if collection is None or len(collection) == 0:
        return None
    index = max(0, min(len(collection) - 1, int(getattr(props, index_name))))
    return collection[index]


def _draw_settings(layout, props, surface, width):
    head = layout.row(align=True)
    head.label(text=iface_("Launcher Settings"), icon='SETTINGS')
    head.prop(props, "columns", text=iface_("Per Row"))
    head.operator("panel_manager_v3.close_settings", text="", icon='LOOP_BACK')
    if props.last_error:
        box = layout.box()
        box.label(text=iface_("Last Sync Issue"), icon='ERROR')
        for line in props.last_error.splitlines()[:4]:
            for start in range(0, len(line), 27):
                box.label(text=line[start:start + 27])
        box.operator("panel_manager_v3.copy_diagnostics", text=iface_("Copy Diagnostic Info"), icon='COPYDOWN')

    box = layout.box()
    box.label(text=iface_("Manage Add-ons · Enable/Disable on Left · Show/Exclude on Right"), icon='OUTLINER')
    box.template_list("PM3_UL_owners", "pm3_v33_owners", props, "owners", props, "owner_index", rows=9)
    chosen = _selected(props, "owners", "owner_index")
    if chosen is not None:
        if chosen.addon and not chosen.enabled:
            box.label(text=iface_("Disabled: the add-on is turned off and not shown in the launcher"), icon='CHECKBOX_DEHLT')
        elif not chosen.managed:
            box.label(text=iface_("Excluded: uses the add-on's native tab"), icon='CANCEL')
        elif chosen.hidden:
            box.label(text=iface_("Hidden: not shown in the launcher"), icon='HIDE_ON')
        else:
            box.label(text=iface_("Included: shown in the launcher"), icon='CHECKMARK')
        col = box.column(align=True)
        if chosen.managed:
            eye = col.row(align=True)
            eye.enabled = chosen.enabled
            op = eye.operator("panel_manager_v3.toggle_visible", text=iface_("Show in Launcher"), icon='HIDE_OFF' if not chosen.hidden else 'HIDE_ON', depress=not chosen.hidden)
            op.key = chosen.key
            op = col.operator("panel_manager_v3.toggle_managed", text=iface_("Exclude and Restore Native"), icon='CANCEL')
            op.key = chosen.key
        else:
            op = col.operator("panel_manager_v3.toggle_managed", text=iface_("Manage Again (Return to Launcher)"), icon='CHECKMARK')
            op.key = chosen.key
        row = box.row(align=True)
        row.scale_y = 1.15
        edit_row = row.row(align=True)
        edit_row.enabled = (chosen.enabled and chosen.managed and not chosen.hidden
                            and surface in chosen.surfaces.split("|"))
        op = edit_row.operator("panel_manager_v3.edit_layout", text=iface_("Rename / Change Icon"), icon='GREASEPENCIL')
        op.start_mode = 'appearance'
        op.target = chosen.key
        pin_row = row.row(align=True)
        pin_row.enabled = chosen.enabled and chosen.managed and not chosen.hidden
        pin = pin_row.operator("panel_manager_v3.toggle_pin", text=iface_("Remove from Favorites") if chosen.pinned else iface_("Add to Favorites"),
                               icon='PINNED' if chosen.pinned else 'UNPINNED')
        pin.key = chosen.key
    else:
        box.label(text=iface_("No add-on sources available to manage"), icon='INFO')

    box = layout.box()
    box.label(text=iface_("Launch Profiles"), icon='BOOKMARKS')
    box.template_list("PM3_UL_profiles", "pm3_v33_profiles", props, "profiles", props, "profile_index", rows=3)
    row = box.row(align=True)
    row.operator("panel_manager_v3.save_profile", text=iface_("Save Current"), icon='ADD')
    chosen_profile = _selected(props, "profiles", "profile_index")
    profile_index = min(len(props.profiles) - 1, max(0, props.profile_index)) if chosen_profile is not None else -1
    apply_row = box.row(align=True)
    apply_row.enabled = chosen_profile is not None
    op = apply_row.operator("panel_manager_v3.apply_profile", text=iface_("Apply Selected"), icon='CHECKMARK')
    op.index = profile_index
    op = apply_row.operator("panel_manager_v3.delete_profile", text=iface_("Delete Selected"), icon='X')
    op.index = profile_index

    box = layout.box()
    box.label(text=iface_("Maintenance"), icon='TOOL_SETTINGS')
    row = box.row(align=True)
    row.operator("panel_manager_v3.refresh", text=iface_("Rescan"), icon='FILE_REFRESH')
    if props.engine_enabled:
        row.operator("panel_manager_v3.restore_native", text=iface_("Restore All to Native"), icon='LOOP_BACK')
    else:
        row.operator("panel_manager_v3.enable_engine", text=iface_("Enable Launcher"), icon='PLAY')
    row = box.row(align=True)
    row.operator("panel_manager_v3.restore_previous", text=iface_("Undo"), icon='LOOP_BACK')
    row.operator("panel_manager_v3.reset_defaults", text=iface_("Reset"), icon='TRASH')
    row = box.row(align=True)
    row.operator("panel_manager_v3.export_stack", text=iface_("Export Layout"), icon='EXPORT')
    row.operator("panel_manager_v3.import_stack", text=iface_("Import Layout"), icon='IMPORT')
    row = box.row(align=True)
    row.operator("panel_manager_v3.copy_diagnostics", text=iface_("Copy Diagnostics"), icon='COPYDOWN')

    foot = layout.row()
    foot.scale_y = 1.15
    foot.operator("panel_manager_v3.close_settings", text=iface_("Back to Add-on Launcher"), icon='LOOP_BACK')


def _draw(surface, layout, context):
    props = engine.props(context)
    if props is None:
        layout.label(text=iface_("Initializing V1.0.0…"), icon='TIME')
        return
    if _surface_in(props, surface):
        _draw_settings(layout, props, surface, int(getattr(getattr(context, "region", None), "width", 340) or 340))
        return
    if not props.engine_enabled:
        _draw_paused(layout, props)
        return
    _draw_launcher(layout, props, surface, int(getattr(getattr(context, "region", None), "width", 340) or 340))


class PM3_UL_owners(bpy.types.UIList):
    def draw_item(self, context, layout, data, item, icon, active_data, active_propname, index, flt_flag=0):
        if self.layout_type in {'DEFAULT', 'COMPACT'}:
            row = layout.row(align=True)
            if item.addon and item.addon != __package__:
                op = row.operator("panel_manager_v3.toggle_addon", text="", icon='CHECKBOX_HLT' if item.enabled else 'CHECKBOX_DEHLT')
                op.key = item.key
            elif item.addon:
                row.label(text="", icon='CHECKBOX_HLT')
            else:
                row.label(text="", icon='LOCKED')
            row.label(text="", icon=item.icon)
            row.label(text=_shown(item))
            right = row.row(align=True)
            right.alignment = 'RIGHT'
            if item.pinned and item.enabled and item.managed and not item.hidden:
                right.label(text="", icon='PINNED')
            shown = item.enabled and item.managed and not item.hidden
            eye = right.row(align=True)
            eye.enabled = item.enabled and item.managed
            op = eye.operator("panel_manager_v3.toggle_visible", text="", icon='HIDE_OFF' if shown else 'HIDE_ON', depress=shown)
            op.key = item.key
            op = right.operator("panel_manager_v3.toggle_managed", text="", icon='CANCEL' if item.managed else 'CHECKMARK')
            op.key = item.key
        elif self.layout_type == 'GRID':
            layout.alignment = 'CENTER'
            layout.label(text="", icon=item.icon)


class PM3_UL_profiles(bpy.types.UIList):
    def draw_item(self, context, layout, data, item, icon, active_data, active_propname, index, flt_flag=0):
        if self.layout_type in {'DEFAULT', 'COMPACT'}:
            row = layout.row(align=True)
            row.label(text=item.name, icon='BOOKMARKS')
            row.label(text=item.summary)
        elif self.layout_type == 'GRID':
            layout.alignment = 'CENTER'
            layout.label(text="", icon='BOOKMARKS')


class PM3_PT_deck:
    bl_category = TAB
    bl_label = "Add-on Launcher"
    bl_options = set()
    bl_order = 0

    def draw_header_preset(self, context):
        props = engine.props(context)
        if props is not None:
            _draw_header_actions(self.layout, props, self.bl_space_type)


class PM3_PT_deck_view3d(PM3_PT_deck, bpy.types.Panel):
    bl_idname = "PM3_PT_deck_view3d"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'

    def draw(self, context):
        _draw(self.bl_space_type, self.layout, context)


class PM3_PT_deck_node_editor(PM3_PT_deck, bpy.types.Panel):
    bl_idname = "PM3_PT_deck_node_editor"
    bl_space_type = 'NODE_EDITOR'
    bl_region_type = 'UI'

    def draw(self, context):
        _draw(self.bl_space_type, self.layout, context)


class PM3_PT_deck_image_editor(PM3_PT_deck, bpy.types.Panel):
    bl_idname = "PM3_PT_deck_image_editor"
    bl_space_type = 'IMAGE_EDITOR'
    bl_region_type = 'UI'

    def draw(self, context):
        _draw(self.bl_space_type, self.layout, context)


CLASSES = (PM3_UL_owners, PM3_UL_profiles, PM3_PT_deck_view3d, PM3_PT_deck_node_editor, PM3_PT_deck_image_editor)


def register():
    for cls in CLASSES:
        bpy.utils.register_class(cls)


def unregister():
    for cls in reversed(CLASSES):
        bpy.utils.unregister_class(cls)
