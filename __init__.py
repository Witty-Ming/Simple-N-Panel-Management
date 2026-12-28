"""Simple N-Panel Management 1.0.1: a compact launcher, custom appearance and on-demand panel takeover."""
bl_info = {
    "name": "Simple N-Panel Management",
    "author": "WittyMing",
    "version": (1, 0, 1),
    "blender": (4, 2, 0),
    "location": "Sidebar in 3D Viewport / Node Editor / Image Editor > Simple N-Panel Management",
    "description": "Compact icon launcher for side-panel add-ons on demand",
    "category": "Interface",
}

import traceback

import bpy
from bpy.app.translations import pgettext_iface as iface_

from . import layout_editor, operators, properties, runtime, translation, ui

_RAW_UNREGISTER = None


def _install_guard():
    """Coordinate only classes paused by V3; pass other unregister requests to Blender unchanged."""
    global _RAW_UNREGISTER
    current = bpy.utils.unregister_class
    raw = getattr(current, "_pm3_raw", None) or current
    _RAW_UNREGISTER = raw

    def guarded(cls):
        if runtime.engine._source_unregistering(cls):
            return None
        return raw(cls)

    guarded._pm3_raw = raw
    bpy.utils.unregister_class = guarded


def _remove_guard():
    if _RAW_UNREGISTER is not None and getattr(bpy.utils.unregister_class, "_pm3_raw", None) is _RAW_UNREGISTER:
        bpy.utils.unregister_class = _RAW_UNREGISTER


def _redraw_all():
    wm = getattr(bpy.context, "window_manager", None)
    if wm is None:
        return
    for window in wm.windows:
        screen = getattr(window, "screen", None)
        if screen is None:
            continue
        for area in screen.areas:
            area.tag_redraw()


def _deferred_initialize():
    try:
        runtime.engine.initialize(bpy.context)
    except Exception as exc:
        traceback.print_exc()
        props = runtime.engine.props(bpy.context)
        if props is not None:
            props.last_error = iface_("V3 initialization failed: {}: {}").format(type(exc).__name__, exc)
    try:
        _redraw_all()
    except Exception:
        pass
    return None


def _watch_sources():
    try:
        engine = runtime.engine
        if engine.initialized and not engine.loading and engine._sources_changed():
            engine.refresh(bpy.context)
    except KeyboardInterrupt:
        return 0.5
    except Exception:
        traceback.print_exc()
    return 0.5


@bpy.app.handlers.persistent
def _after_load(_dummy):
    try:
        layout_editor.stop()
    except Exception:
        traceback.print_exc()
    try:
        runtime.engine.initialized = False
        runtime.engine.shutdown()
    except Exception:
        traceback.print_exc()
    if not bpy.app.timers.is_registered(_deferred_initialize):
        bpy.app.timers.register(_deferred_initialize, first_interval=0.05)


def register():
    if hasattr(bpy.types.WindowManager, "panel_manager_v3"):
        raise RuntimeError(iface_("Another Simple N-Panel Management installation is already enabled. Disable it in Blender's add-on preferences first."))
    guard_installed = False
    translation_registered = False
    properties_registered = False
    layout_registered = False
    operators_list = []
    panels_list = []
    try:
        _install_guard()
        guard_installed = True
        translation.register()
        translation_registered = True
        properties.register()
        properties_registered = True
        layout_editor.register()
        layout_registered = True
        for cls in operators.CLASSES:
            bpy.utils.register_class(cls)
            operators_list.append(cls)
        for cls in ui.CLASSES:
            bpy.utils.register_class(cls)
            panels_list.append(cls)
    except Exception:
        for cls in reversed(panels_list + operators_list):
            try:
                bpy.utils.unregister_class(cls)
            except Exception:
                traceback.print_exc()
        if layout_registered:
            try:
                layout_editor.unregister()
            except Exception:
                traceback.print_exc()
        if properties_registered:
            try:
                properties.unregister()
            except Exception:
                traceback.print_exc()
        if translation_registered:
            try:
                translation.unregister()
            except Exception:
                traceback.print_exc()
        if guard_installed:
            _remove_guard()
        raise
    runtime.engine.shutdown()
    runtime.engine.__init__()
    bpy.app.handlers.load_post.append(_after_load)
    if not bpy.app.timers.is_registered(_deferred_initialize):
        bpy.app.timers.register(_deferred_initialize, first_interval=0.15)
    if not bpy.app.timers.is_registered(_watch_sources):
        bpy.app.timers.register(_watch_sources, first_interval=0.6, persistent=True)


def unregister():
    try:
        layout_editor.stop()
    except Exception:
        traceback.print_exc()
    for timer in (_deferred_initialize, _watch_sources):
        if bpy.app.timers.is_registered(timer):
            bpy.app.timers.unregister(timer)
    if _after_load in bpy.app.handlers.load_post:
        bpy.app.handlers.load_post.remove(_after_load)
    try:
        runtime.engine.shutdown()
    except Exception:
        traceback.print_exc()
    for cls in reversed(ui.CLASSES):
        try:
            bpy.utils.unregister_class(cls)
        except Exception:
            traceback.print_exc()
    for cls in reversed(operators.CLASSES):
        try:
            bpy.utils.unregister_class(cls)
        except Exception:
            traceback.print_exc()
    layout_editor.unregister()
    properties.unregister()
    translation.unregister()
    _remove_guard()
