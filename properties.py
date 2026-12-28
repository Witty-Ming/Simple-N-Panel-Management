"""Control-surface mirror for V1.0.3. Runtime reconciles all real state; RNA is not persisted separately."""
from functools import lru_cache

import bpy
from bpy.app.translations import pgettext_iface as iface_
from bpy.props import BoolProperty, CollectionProperty, EnumProperty, IntProperty, PointerProperty, StringProperty
from bpy.types import PropertyGroup

from . import storage

ICON_COLUMNS = 14
ICON_ROWS = 10
ICON_PAGE_SIZE = ICON_COLUMNS * ICON_ROWS

_ICON_PREFIXES = (
    "BRUSH_", "MATCAP_", "EVENT_", "MOUSE_", "COLORSET_",
    "IPO_", "DRIVER_", "DECORATE_", "KEYTYPE_",
)


@lru_cache(maxsize=1)
def _native_icon_entries():
    names = bpy.types.UILayout.bl_rna.functions["prop"].parameters["icon"].enum_items.keys()
    items = []
    for position, icon in enumerate(names):
        if icon in {"NONE", "BLANK1"} or any(icon.startswith(prefix) for prefix in _ICON_PREFIXES):
            continue
        items.append((icon, position))
    if not any(icon == storage.DEFAULT_ICON for icon, _position in items):
        raise RuntimeError(iface_("This Blender version is missing the default native icon {}").format(storage.DEFAULT_ICON))
    return tuple(items)


def _native_icon_items():
    return tuple((icon, icon, iface_("Blender native icon {}").format(icon), icon, position)
                 for icon, position in _native_icon_entries())


def get_icon_enum_items(self, context):
    return _native_icon_items()


def get_default_icon_index():
    return next(position for icon, position in _native_icon_entries() if icon == storage.DEFAULT_ICON)


def _engine():
    from . import runtime
    return runtime.engine


def _redraw(self, context):
    from . import runtime
    runtime.redraw()


def _columns_changed(self, context):
    _engine().on_columns_changed(self, context)


def _edit_icon_changed(self, context):
    _engine().on_edit_icon_changed(self, context)


class PM3_Owner(PropertyGroup):
    key: StringProperty(default="")
    title: StringProperty(default="")
    surfaces: StringProperty(default="")
    panel_count: IntProperty(default=0)
    addon: StringProperty(default="")
    enabled: BoolProperty(name="Add-on Enabled", default=True)
    managed: BoolProperty(name="Managed", default=True,
                          update=lambda self, context: _engine().on_managed_changed(self, context))
    pinned: BoolProperty(name="Favorite", default=False)
    hidden: BoolProperty(name="Hidden from Launcher", default=False)
    alias: StringProperty(name="Display Name", default="", maxlen=storage.MAX_ALIAS)
    icon: EnumProperty(name="Native Icon", items=get_icon_enum_items, default=get_default_icon_index())
    error: StringProperty(default="")


class PM3_Profile(PropertyGroup):
    name: StringProperty(default="")
    summary: StringProperty(default="")


class PM3_Props(PropertyGroup):
    engine_enabled: BoolProperty(name="Enable Panel Launcher", default=True,
                                 update=lambda self, context: _engine().on_engine_changed(self, context))
    columns: IntProperty(name="Columns", description="Number of add-ons arranged per row in the launcher grid.", default=storage.DEFAULT_COLUMNS,
                         min=1, max=storage.MAX_COLUMNS, update=_columns_changed)
    owners: CollectionProperty(type=PM3_Owner)
    profiles: CollectionProperty(type=PM3_Profile)
    owner_index: IntProperty(name="Current Add-on", default=0, min=0, options={'SKIP_SAVE'})
    profile_index: IntProperty(name="Current Profile", default=0, min=0, options={'SKIP_SAVE'})
    edit_key: StringProperty(default="", options={'SKIP_SAVE'})
    edit_alias: StringProperty(name="Display Name", description="Leave blank to restore the original name.", default="",
                               maxlen=storage.MAX_ALIAS, options={'SKIP_SAVE'}, update=_redraw)
    edit_icon: EnumProperty(name="Native Icon", items=get_icon_enum_items, default=get_default_icon_index(),
                            options={'SKIP_SAVE'}, update=_edit_icon_changed)
    edit_icon_page: IntProperty(default=0, min=0, options={'SKIP_SAVE'})
    settings_surfaces: StringProperty(default="")
    status: StringProperty(default="")
    last_error: StringProperty(default="")
    revision: IntProperty(default=0)


CLASSES = (PM3_Owner, PM3_Profile, PM3_Props)


def register():
    registered = []
    try:
        for cls in CLASSES:
            bpy.utils.register_class(cls)
            registered.append(cls)
        bpy.types.WindowManager.panel_manager_v3 = PointerProperty(type=PM3_Props)
    except Exception:
        if hasattr(bpy.types.WindowManager, "panel_manager_v3"):
            delattr(bpy.types.WindowManager, "panel_manager_v3")
        for cls in reversed(registered):
            try:
                bpy.utils.unregister_class(cls)
            except Exception:
                pass
        raise


def unregister():
    if hasattr(bpy.types.WindowManager, "panel_manager_v3"):
        del bpy.types.WindowManager.panel_manager_v3
    for cls in reversed(CLASSES):
        bpy.utils.unregister_class(cls)
