"""UI actions for V1.0.4. Persistent state and failure rollback are handled by runtime transactions."""
import json

import bpy
from bpy.app.translations import pgettext_iface as iface_
from bpy.props import IntProperty, StringProperty

from . import properties, runtime, storage
from .layout_editor import PM3_OT_edit_layout

engine = runtime.engine


def _surface(context):
    area = getattr(context, "area", None)
    return area.type if area is not None else ""


def _finish(operator, ok, message, level='INFO'):
    operator.report({level if ok else 'WARNING'}, message)
    return {'FINISHED'} if ok else {'CANCELLED'}


class PM3_OT_open_owner(bpy.types.Operator):
    bl_idname = "panel_manager_v3.open_owner"
    bl_label = "Open Add-on"
    bl_description = "Open this add-on in this editor's sidebar; click again to close it. Other add-ons remain in the launcher."
    bl_options = {'INTERNAL'}
    key: StringProperty(options={'SKIP_SAVE'})

    def execute(self, context):
        surface = _surface(context)
        if engine.active_owner(surface, context) == self.key:
            ok, message = engine.deactivate(surface, context)
        else:
            ok, message = engine.activate(self.key, surface, context)
        return _finish(self, ok, message)


class PM3_OT_close_owner(bpy.types.Operator):
    bl_idname = "panel_manager_v3.close_owner"
    bl_label = "Close Current"
    bl_description = "Close the add-on panel open in this editor; the launcher and all entry points stay in place."
    bl_options = {'INTERNAL'}
    icon: StringProperty(default='LOOP_BACK', options={'SKIP_SAVE'})

    def execute(self, context):
        ok, message = engine.deactivate(_surface(context), context)
        return _finish(self, ok, message)


class PM3_OT_toggle_pin(bpy.types.Operator):
    bl_idname = "panel_manager_v3.toggle_pin"
    bl_label = "Favorite"
    bl_description = "Add this add-on to the Favorites section below; click again to remove it from Favorites."
    bl_options = {'INTERNAL'}
    key: StringProperty(options={'SKIP_SAVE'})

    def execute(self, context):
        ok, message = engine.toggle_pinned(self.key, context)
        return _finish(self, ok, message)


class PM3_OT_toggle_visible(bpy.types.Operator):
    bl_idname = "panel_manager_v3.toggle_visible"
    bl_label = "Show in Launcher"
    bl_description = "Toggle whether this add-on appears in this editor's launcher grid; hiding it does not remove or disable the add-on."
    bl_options = {'INTERNAL'}
    key: StringProperty(options={'SKIP_SAVE'})

    def execute(self, context):
        ok, message = engine.toggle_visible(self.key, context)
        return _finish(self, ok, message)


class PM3_OT_toggle_managed(bpy.types.Operator):
    bl_idname = "panel_manager_v3.toggle_managed"
    bl_label = "Exclude and Restore Native"
    bl_description = "Excluding this add-on restores its own native panel; run again to bring it back under launcher management."
    bl_options = {'INTERNAL'}
    key: StringProperty(options={'SKIP_SAVE'})

    def execute(self, context):
        managed = self.key not in engine._doc["excluded"]
        ok, message = engine.set_managed(self.key, not managed, context)
        return _finish(self, ok, message)


class PM3_OT_toggle_addon(bpy.types.Operator):
    bl_idname = "panel_manager_v3.toggle_addon"
    bl_label = "Enable or Disable Add-on"
    bl_description = "Enable or disable this add-on itself and save Blender preferences; when disabled, it stays in the list and launcher settings so you can enable it again."
    bl_options = {'INTERNAL'}
    key: StringProperty(options={'SKIP_SAVE'})

    def execute(self, context):
        ok, message = engine.toggle_addon_enabled(self.key, context)
        return _finish(self, ok, message)


class PM3_OT_edit_owner(bpy.types.Operator):
    bl_idname = "panel_manager_v3.edit_owner"
    bl_label = "Rename and Change Icon"
    bl_description = "Set a recognizable short name and native icon for this add-on; this only changes its appearance in the launcher."
    bl_options = {'INTERNAL'}
    key: StringProperty(options={'SKIP_SAVE'})

    def invoke(self, context, event):
        props = engine.props(context)
        ok, message = engine.begin_owner_edit(props, self.key)
        if not ok:
            self.report({'WARNING'}, message)
            return {'CANCELLED'}
        return context.window_manager.invoke_popup(self, width=420)

    def execute(self, context):
        props = engine.props(context)
        if props is None or props.edit_key != self.key:
            return {'CANCELLED'}
        ok, message = engine.set_owner_style(self.key, props.edit_alias, props.edit_icon, context)
        return _finish(self, ok, message)

    def draw(self, context):
        props = engine.props(context)
        item = next((owner for owner in props.owners if owner.key == self.key), None) if props is not None else None
        if item is None:
            self.layout.label(text=iface_("This add-on is no longer in the current catalog."), icon='ERROR')
            return
        layout = self.layout
        shown = props.edit_alias.strip() or iface_(item.title)
        head = layout.row(align=True)
        head.label(text=shown, icon=props.edit_icon, translate=False)
        head.label(text=iface_("Original name: {}").format(iface_(item.title)), translate=False)
        layout.prop(props, "edit_alias", text=iface_("Name"))
        icons = properties._native_icon_items()
        page_size = properties.ICON_PAGE_SIZE
        pages = max(1, (len(icons) + page_size - 1) // page_size)
        page = max(0, min(pages - 1, int(props.edit_icon_page)))
        start = page * page_size
        end = min(len(icons), start + page_size)
        layout.label(text=iface_("Leave blank to restore the original name · Click an icon to save immediately · Esc to close"), icon='INFO')
        nav = layout.row(align=True)
        prev = nav.row(align=True)
        prev.enabled = page > 0
        prev.operator("panel_manager_v3.icon_page", text=iface_("Previous Page"), icon='TRIA_LEFT').delta = -1
        nav.label(text=iface_("Native icons {} / {} ({}–{})").format(page + 1, pages, start + 1, end), icon='IMAGE_DATA')
        nxt = nav.row(align=True)
        nxt.enabled = page < pages - 1
        nxt.operator("panel_manager_v3.icon_page", text=iface_("Next Page"), icon='TRIA_RIGHT').delta = 1
        grid = layout.grid_flow(row_major=True, columns=properties.ICON_COLUMNS,
                                even_columns=True, even_rows=True, align=True)
        for icon, _name, _description, _id, _number in icons[start:end]:
            op = grid.operator("panel_manager_v3.apply_owner_style", text="", icon=icon,
                               depress=props.edit_icon == icon)
            op.key = self.key
            op.icon = icon
        layout.separator(factor=0.35)
        row = layout.row(align=True)
        row.scale_y = 1.2
        row.operator("panel_manager_v3.save_owner_edit", text=iface_("Save"), icon='CHECKMARK')
        pin_text = iface_("Remove from Favorites") if item.pinned else iface_("Add to Favorites")
        row.operator("panel_manager_v3.toggle_pin", text=pin_text, icon='PINNED' if item.pinned else 'UNPINNED', depress=item.pinned).key = self.key
        row.operator("panel_manager_v3.reset_owner_style", text=iface_("Restore Defaults"), icon='LOOP_BACK')


class PM3_OT_apply_owner_style(bpy.types.Operator):
    bl_idname = "panel_manager_v3.apply_owner_style"
    bl_label = "Select Icon and Save"
    bl_description = "Save the current display name and this native icon to the launcher."
    bl_options = {'INTERNAL'}
    key: StringProperty(options={'SKIP_SAVE'})
    icon: StringProperty(default=storage.DEFAULT_ICON, options={'SKIP_SAVE'})

    def execute(self, context):
        props = engine.props(context)
        if props is None or props.edit_key != self.key:
            return _finish(self, False, iface_("The add-on being edited has changed. Please reopen it."))
        ok, message = engine.set_owner_style(self.key, props.edit_alias, self.icon, context)
        if ok:
            engine._syncing = True
            try:
                props.edit_icon = self.icon
            except (TypeError, ValueError):
                pass
            finally:
                engine._syncing = False
            runtime.redraw()
        return _finish(self, ok, message)


class PM3_OT_icon_page(bpy.types.Operator):
    bl_idname = "panel_manager_v3.icon_page"
    bl_label = "Browse All Native Icons"
    bl_description = "Go to the previous or next page; choose from all native icons provided by the current Blender version."
    bl_options = {'INTERNAL'}
    delta: IntProperty(default=1, options={'SKIP_SAVE'})

    def execute(self, context):
        props = engine.props(context)
        if props is None:
            return {'CANCELLED'}
        total = len(properties._native_icon_items())
        pages = max(1, (total + properties.ICON_PAGE_SIZE - 1) // properties.ICON_PAGE_SIZE)
        props.edit_icon_page = max(0, min(pages - 1, int(props.edit_icon_page) + int(self.delta)))
        runtime.redraw()
        return {'FINISHED'}


class PM3_OT_save_owner_edit(bpy.types.Operator):
    bl_idname = "panel_manager_v3.save_owner_edit"
    bl_label = "Save Name"
    bl_description = "Save the current display name and the selected native icon."
    bl_options = {'INTERNAL'}

    def execute(self, context):
        props = engine.props(context)
        if props is None or not props.edit_key:
            return {'CANCELLED'}
        ok, message = engine.set_owner_style(props.edit_key, props.edit_alias, props.edit_icon, context)
        return _finish(self, ok, message)


class PM3_OT_reset_owner_style(bpy.types.Operator):
    bl_idname = "panel_manager_v3.reset_owner_style"
    bl_label = "Restore Original Name and Default Icon"
    bl_description = "Clear this add-on's custom display name and icon."
    bl_options = {'INTERNAL'}

    def execute(self, context):
        props = engine.props(context)
        if props is None or not props.edit_key:
            return {'CANCELLED'}
        ok, message = engine.set_owner_style(props.edit_key, "", storage.DEFAULT_ICON, context)
        if ok:
            ok2, message2 = engine.begin_owner_edit(props, props.edit_key)
            if not ok2:
                message = message2
        return _finish(self, ok, message)


class PM3_OT_open_settings(bpy.types.Operator):
    bl_idname = "panel_manager_v3.open_settings"
    bl_label = "Settings"
    bl_description = "Manage add-ons, columns, icons and names, profiles, and backups; opening settings closes the current add-on first."
    bl_options = {'INTERNAL'}

    def execute(self, context):
        surface = _surface(context)
        if surface not in storage.SURFACES:
            return _finish(self, False, iface_("Launcher settings are not available in this editor."))
        if engine.active_owner(surface, context):
            ok, message = engine.deactivate(surface, context)
            if not ok:
                return _finish(self, False, message)
        props = engine.props(context)
        if props is not None:
            tokens = {part.strip() for part in props.settings_surfaces.split("|") if part.strip()}
            tokens.add(surface)
            props.settings_surfaces = "|".join(sorted(tokens))
            runtime.redraw()
        return {'FINISHED'}


class PM3_OT_close_settings(bpy.types.Operator):
    bl_idname = "panel_manager_v3.close_settings"
    bl_label = "Back to Launcher"
    bl_description = "Leave settings and return to the add-on launcher."
    bl_options = {'INTERNAL'}

    def execute(self, context):
        props = engine.props(context)
        if props is not None:
            tokens = {part.strip() for part in props.settings_surfaces.split("|") if part.strip()}
            tokens.discard(_surface(context))
            props.settings_surfaces = "|".join(sorted(tokens))
            runtime.redraw()
        return {'FINISHED'}


class PM3_OT_save_profile(bpy.types.Operator):
    bl_idname = "panel_manager_v3.save_profile"
    bl_label = "Save Current Profile"
    bl_description = "Save the managed scope, Favorites, launcher order, names, and icons; a profile with the same name is updated in place."
    bl_options = {'INTERNAL'}
    name: StringProperty(name="Profile Name", description="For example: Modeling, Rendering, or Lightweight Troubleshooting", maxlen=40)

    def invoke(self, context, event):
        return context.window_manager.invoke_props_dialog(self, width=330)

    def draw(self, context):
        self.layout.prop(self, "name", text=iface_("Name"))

    def execute(self, context):
        ok, message = engine.save_profile(engine.props(context), self.name, context)
        return _finish(self, ok, message)


class PM3_OT_apply_profile(bpy.types.Operator):
    bl_idname = "panel_manager_v3.apply_profile"
    bl_label = "Apply Profile"
    bl_description = "Apply the managed scope, Favorites, order, and appearance from the profile; the column count keeps its global setting; the launcher is also resumed if it was paused."
    bl_options = {'INTERNAL'}
    index: IntProperty(default=-1, options={'SKIP_SAVE'})

    def execute(self, context):
        ok, message = engine.apply_profile(engine.props(context), self.index, context)
        return _finish(self, ok, message)


class PM3_OT_delete_profile(bpy.types.Operator):
    bl_idname = "panel_manager_v3.delete_profile"
    bl_label = "Delete Profile"
    bl_description = "Delete only this saved profile; current settings stay unchanged."
    bl_options = {'INTERNAL'}
    index: IntProperty(default=-1, options={'SKIP_SAVE'})

    def execute(self, context):
        ok, message = engine.delete_profile(engine.props(context), self.index, context)
        return _finish(self, ok, message)


class PM3_OT_refresh(bpy.types.Operator):
    bl_idname = "panel_manager_v3.refresh"
    bl_label = "Rescan"
    bl_description = "Rediscover enabled sidebar add-ons and other managed panels; preserve the managed scope, order, and appearance."
    bl_options = {'INTERNAL'}

    def execute(self, context):
        ok, message = engine.refresh(context)
        return _finish(self, ok, message)


class PM3_OT_restore_native(bpy.types.Operator):
    bl_idname = "panel_manager_v3.restore_native"
    bl_label = "Restore All Add-on Panels"
    bl_description = "Pause the launcher and immediately return every add-on's own panels; settings are kept so you can resume later."
    bl_options = {'INTERNAL'}

    def execute(self, context):
        ok, message = engine.set_engine_enabled(False, context)
        return _finish(self, ok, message)


class PM3_OT_enable_engine(bpy.types.Operator):
    bl_idname = "panel_manager_v3.enable_engine"
    bl_label = "Enable Launcher"
    bl_description = "Take over again according to your settings; add-ons are not removed, only their sidebar entries switch to opening on demand."
    bl_options = {'INTERNAL'}

    def execute(self, context):
        ok, message = engine.set_engine_enabled(True, context)
        return _finish(self, ok, message)


class PM3_OT_reset_defaults(bpy.types.Operator):
    bl_idname = "panel_manager_v3.reset_defaults"
    bl_label = "Reset All Settings"
    bl_description = "Restore the initial state: Favorites, profiles, order, labels, and icons are cleared, and the column count returns to its default; the previous configuration can still be restored."
    bl_options = {'INTERNAL'}

    def invoke(self, context, event):
        return context.window_manager.invoke_confirm(self, event)

    def execute(self, context):
        ok, message = engine.reset_defaults(engine.props(context), context)
        return _finish(self, ok, message)


class PM3_OT_restore_previous(bpy.types.Operator):
    bl_idname = "panel_manager_v3.restore_previous"
    bl_label = "Undo Last Change"
    bl_description = "Roll back to the previously saved configuration; run again to return to the configuration you just had."
    bl_options = {'INTERNAL'}

    def execute(self, context):
        ok, message = engine.restore_previous(engine.props(context), context)
        return _finish(self, ok, message)


class PM3_OT_export_stack(bpy.types.Operator):
    bl_idname = "panel_manager_v3.export_stack"
    bl_label = "Export Settings"
    bl_description = "Export a portable layout JSON file; it contains no secret keys or add-on code."
    bl_options = {'INTERNAL'}
    filepath: StringProperty(subtype='FILE_PATH')

    def invoke(self, context, event):
        self.filepath = "panel_manager_v35.json"
        context.window_manager.fileselect_add(self)
        return {'RUNNING_MODAL'}

    def execute(self, context):
        ok, message = engine.export_stack(self.filepath)
        return _finish(self, ok, message)


class PM3_OT_import_stack(bpy.types.Operator):
    bl_idname = "panel_manager_v3.import_stack"
    bl_label = "Import Settings"
    bl_description = "Validate everything before applying; if validation fails, current settings are not replaced."
    bl_options = {'INTERNAL'}
    filepath: StringProperty(subtype='FILE_PATH')

    def invoke(self, context, event):
        context.window_manager.fileselect_add(self)
        return {'RUNNING_MODAL'}

    def execute(self, context):
        ok, message = engine.import_document(engine.props(context), self.filepath, context)
        return _finish(self, ok, message)


class PM3_OT_copy_diagnostics(bpy.types.Operator):
    bl_idname = "panel_manager_v3.copy_diagnostics"
    bl_label = "Copy Diagnostics"
    bl_description = "Copy the current actual takeover status, failure details, and reasons why panels are not managed to the clipboard."
    bl_options = {'INTERNAL'}

    def execute(self, context):
        try:
            text = json.dumps(engine.diagnostics(), ensure_ascii=False, indent=2)
            context.window_manager.clipboard = text
        except Exception as exc:
            return _finish(self, False, iface_("Copy failed: {}").format(exc))
        return _finish(self, True, iface_("Copied V1.0.4 diagnostic information"))


CLASSES = (
    PM3_OT_open_owner, PM3_OT_close_owner, PM3_OT_toggle_pin, PM3_OT_toggle_visible,
    PM3_OT_toggle_managed, PM3_OT_toggle_addon, PM3_OT_edit_owner,
    PM3_OT_apply_owner_style, PM3_OT_icon_page, PM3_OT_save_owner_edit, PM3_OT_reset_owner_style,
    PM3_OT_open_settings, PM3_OT_close_settings, PM3_OT_edit_layout,
    PM3_OT_save_profile, PM3_OT_apply_profile, PM3_OT_delete_profile,
    PM3_OT_refresh, PM3_OT_restore_native, PM3_OT_enable_engine, PM3_OT_reset_defaults,
    PM3_OT_restore_previous, PM3_OT_export_stack, PM3_OT_import_stack, PM3_OT_copy_diagnostics,
)


def register():
    for cls in CLASSES:
        bpy.utils.register_class(cls)


def unregister():
    for cls in reversed(CLASSES):
        bpy.utils.unregister_class(cls)
