"""V1.0.4 runtime: enable or disable add-ons and take panels over on demand, with independent node-editor selections; the persistent launcher only changes presentation.

The original classes of managed add-ons are actually suspended, but proxies are registered only for the add-on selected in the current editor area.
Built-in Blender panels are not treated as sources; QAddons' pure property registration hooks are inherited by the proxies. Excluding an add-on restores its native panels; shutting down the manager returns every original class it still suspended.
Blender caches callbacks at registration, so replacing only an original class's poll cannot prevent native drawing.
"""
from dataclasses import dataclass
import hashlib
import json
import os
import sys
import time

import bpy
from bpy.app.translations import pgettext_iface as iface_

from . import storage

# Keep Blender's native functions before the entry point installs the coordinator; internal register/unregister calls bypass it.
REAL_UNREGISTER = bpy.utils.unregister_class
REAL_REGISTER = bpy.utils.register_class
PROTECTED = {"panel_manager", "panel_manager_v2", "panel_manager_v3", __package__}
INTERNAL_PREFIXES = ("bpy.", "bpy_types", "_bpy", "rna_", "bpy.app", "bpy.app.handlers", "bpy_extras")
NATIVE_MODULE_PREFIX = "bl_ui."
# The invisible sentinel namespaces the category away from built-in translation catalogs.
PANEL_CATEGORY = "Simple N-Panel\u2063"


def _context_tree_type(context=None):
    context = context or bpy.context
    area = getattr(context, "area", None)
    area_type = str(getattr(area, "type", "") or "")
    if area is not None and area_type and area_type != "NODE_EDITOR":
        return ""
    space = getattr(context, "space_data", None)
    if space is None or not hasattr(space, "tree_type"):
        spaces = getattr(area, "spaces", None) if area is not None else None
        space = getattr(spaces, "active", None) if spaces is not None else None
    tree = str(getattr(space, "tree_type", "") or "")
    return tree if tree in storage.NODE_TREE_TYPES else ""


def _ui_locale():
    try:
        return str(bpy.app.translations.locale or "")
    except Exception:
        return ""


def _retired_native_key(key):
    return key == "bl_ui" or key.startswith("bl_ui.") or key.startswith("bl_ui::")


def _available_modules(refresh=False):
    try:
        import addon_utils

        return {str(module.__name__): module for module in addon_utils.modules(refresh=refresh)}
    except Exception:
        return None


def _module_available(name, installed):
    if installed is None:
        return True
    module = installed.get(name)
    path = getattr(module, "__file__", None) if module is not None else None
    try:
        return bool(path) and os.path.exists(path)
    except (OSError, TypeError, ValueError):
        return False


def display_name(item):
    return (getattr(item, "alias", "") or "").strip() or item.title


def _owner(module):
    if module.startswith("bl_ext."):
        bits = module.split(".")
        return ".".join(bits[:3]) if len(bits) >= 3 else module
    return module.split(".")[0]


def _enabled_owner_names(context=None, installed=None):
    context = context or bpy.context
    if installed is None:
        installed = _available_modules()
    names = set()
    try:
        keys = list(context.preferences.addons.keys())
    except Exception:
        keys = []
    for name in keys:
        if not _module_available(name, installed):
            continue
        names.add(name)
        if not name.startswith("bl_ext."):
            names.add(name.rsplit(".", 1)[-1])
    return names


def _addon_owner_ids(context=None, installed=None):
    context = context or bpy.context
    if installed is None:
        installed = _available_modules()
    try:
        return {name for name in context.preferences.addons.keys() if _module_available(name, installed)}
    except Exception:
        return set()


def _addon_for_owner(owner, addon_keys):
    if owner in addon_keys:
        return owner
    return next((name for name in sorted(addon_keys)
                 if not name.startswith("bl_ext.") and name.rsplit(".", 1)[-1] == owner), "")


def _qaddons_property_hooks(cls, module):
    """Allow only verified QAddons registration hooks made of WindowManager properties; proxies inherit them."""
    hooks = cls.__dict__
    return (module.endswith("q_addons_manager.ui.addon_panel")
            and cls.__name__ == "VIEW3D_PT_q_addons_local"
            and isinstance(hooks.get("register"), classmethod)
            and isinstance(hooks.get("unregister"), classmethod)
            and "__init_subclass__" not in hooks)


def _all_panel_classes():
    seen = set()
    result = []
    stack = list(bpy.types.Panel.__subclasses__())
    while stack:
        cls = stack.pop()
        if cls in seen:
            continue
        seen.add(cls)
        result.append(cls)
        try:
            stack.extend(cls.__subclasses__())
        except Exception:
            pass
    return result


def _unknown_icon(document):
    from . import properties

    valid = {entry[0] for entry in properties._native_icon_items()}
    collections = [document.get("appearance", {})]
    collections.extend(profile.get("appearance", {}) for profile in document.get("profiles", []))
    for collection in collections:
        for style in collection.values():
            icon = style.get("icon", storage.DEFAULT_ICON)
            if icon not in valid:
                return icon
    return None


def redraw():
    try:
        windows = list(bpy.context.window_manager.windows)
    except Exception:
        windows = []
    for window in windows:
        screen = getattr(window, "screen", None)
        if screen is None:
            continue
        for area in screen.areas:
            try:
                area.tag_redraw()
            except Exception:
                pass


@dataclass
class PanelInfo:
    key: str
    cls: object
    module: str
    name: str
    original_id: str
    owner: str
    space: str
    region: str
    raw_category: str
    parent_raw: str
    label: str
    base_reason: str = ""
    eligible: bool = False
    reason: str = ""
    parent_key: str = ""
    depth: int = 0
    order_hint: int = 0
    original_registered: bool = False


@dataclass
class Adapter:
    proxy: object
    proxy_id: str
    signature: tuple
    original_cls: object
    key: str
    owner: str = ""
    space: str = ""
    depth: int = 0
    order_hint: int = 0
    registered: bool = False
    allowed_trees: tuple = ()


class Engine:
    def __init__(self, store=None):
        self.storage = store
        self.loading = False
        self.initialized = False
        self._defs = {}
        self._unsupported = []
        self._owner_meta = {}
        self._inactive_addons = {}
        self._inactive_catalog_dirty = False
        self._adapters = {}
        self._shadowed = {}
        self._doc = storage.default_document()
        self._last_signature = None
        self._syncing = False
        self._reconciling = False
        self.notes = []
        self.last_report = ""
        self.last_error = ""
        self.revision = 0

    def storage_for(self):
        if self.storage is None:
            root = bpy.utils.user_resource('CONFIG', path=storage.APP_ID, create=True)
            self.storage = storage.Storage(root)
        return self.storage

    @staticmethod
    def props(context=None):
        context = context or bpy.context
        manager = getattr(context, "window_manager", None)
        if manager is None:
            manager = getattr(bpy.context, "window_manager", None)
        return getattr(manager, "panel_manager_v3", None) if manager is not None else None

    # ---------- discovery ----------

    @staticmethod
    def _display_title(owner):
        module = sys.modules.get(owner)
        title = ""
        info = getattr(module, "bl_info", None) if module is not None else None
        if isinstance(info, dict):
            candidate = info.get("name")
            if isinstance(candidate, str):
                title = " ".join(candidate.split())
        if not title:
            title = owner.rsplit(".", 1)[-1].replace("_", " ").strip()
            if title:
                title = title[0].upper() + title[1:]
        if title.endswith(")") and "(" in title:
            base = title.rsplit("(", 1)[0].strip()
            if base and not base.endswith(("_", "-")):
                title = base
        if len(title) > 64:
            title = title[:63] + "…"
        return title or owner

    def _definition_available(self, info, context, tree_type):
        seen = set()
        current = info
        while current is not None and current.key not in seen:
            seen.add(current.key)
            record = self._shadowed.get(current.key)
            poll = None
            if record is not None and record.get("cls") is current.cls and not record.get("released"):
                poll = record.get("saved")
            else:
                poll = getattr(current.cls, "poll", None)
            if poll is not None:
                try:
                    if not bool(poll(context)):
                        return False
                except Exception:
                    return False
            if current.space != "NODE_EDITOR":
                return True
            parent = self._defs.get(current.parent_key) if current.parent_key else None
            current = parent if parent is not None and parent.owner == current.owner else None
        return current is None and (tree_type in storage.NODE_TREE_TYPES)

    def _owner_available(self, key, surface, context=None, tree_type=None):
        meta = self._owner_meta.get(key)
        if meta is None or surface not in meta["surfaces"]:
            return False
        if surface != "NODE_EDITOR":
            return True
        context = context or bpy.context
        tree = tree_type if tree_type is not None else _context_tree_type(context)
        if tree not in storage.NODE_TREE_TYPES:
            return False
        return any(self._definition_available(info, context, tree) for info in self._defs.values()
                   if info.owner == key and info.space == surface)

    def available_items(self, props, surface, context=None, tree_type=None):
        return [item for item in self.order_items(props.owners)
                if item.enabled and item.managed and not item.hidden and surface in item.surfaces.split("|")
                and (surface != "NODE_EDITOR" or self._owner_available(item.key, surface, context, tree_type))]

    def _editor_target(self, surface, context=None, tree_type=None):
        if surface == "NODE_EDITOR":
            tree = tree_type if tree_type is not None else _context_tree_type(context)
            if tree in storage.NODE_TREE_TYPES:
                return storage.node_target(tree), iface_(storage.NODE_TREE_NAMES[tree])
            return "", ""
        if surface in storage.SURFACES:
            return surface, iface_(storage.SURFACE_NAMES[surface])
        return "", ""

    def _discover(self, context=None, refresh_catalog=False):
        installed = _available_modules(refresh=refresh_catalog)
        enabled = _enabled_owner_names(context, installed)
        addon_keys = _addon_owner_ids(context, installed)
        if installed is not None:
            for owner in [key for key, entry in self._inactive_addons.items()
                          if not _module_available(entry.get("addon", ""), installed)]:
                self._inactive_addons.pop(owner, None)
                self._inactive_catalog_dirty = True
            for record in self._shadowed.values():
                owner = record.get("owner", "")
                if owner in enabled:
                    continue
                addon = self._owner_meta.get(owner, {}).get("addon", owner)
                if not _module_available(addon, installed):
                    record["released"] = True
        for record in self._shadowed.values():
            if not record.get("released"):
                continue
            owner = record.get("owner", "")
            meta = self._owner_meta.get(owner)
            if not owner or owner in enabled or not meta or meta.get("addon") in ("", None):
                continue
            addon = meta["addon"]
            if not _module_available(addon, installed):
                continue
            if addon in addon_keys or owner in self._inactive_addons:
                continue
            self._inactive_addons[owner] = {
                "addon": addon, "title": meta["title"], "surfaces": list(meta.get("surfaces", ())),
                "panel_count": int(meta.get("panel_count", 0)),
            }
            self._inactive_catalog_dirty = True
        suspended = {id(record["cls"]) for record in self._shadowed.values()
                     if not record.get("released")}
        raw = {}
        order = 0
        for cls in _all_panel_classes():
            module = str(getattr(cls, "__module__", "") or "")
            if not module or module == "bpy" or module.startswith(INTERNAL_PREFIXES) or module.startswith("panel_manager"):
                continue
            if module == "bl_ui" or module.startswith(NATIVE_MODULE_PREFIX):
                continue
            owner = _owner(module)
            if owner in PROTECTED or owner not in enabled:
                continue
            try:
                registered = bool(getattr(cls, "is_registered", False))
                if not registered and id(cls) not in suspended:
                    continue
                explicit = getattr(cls, "bl_idname", None)
                original_id = explicit if isinstance(explicit, str) and explicit.strip() else str(getattr(cls, "__name__", ""))
                if not original_id or original_id.startswith("PM3_PT_"):
                    continue
                name = str(getattr(cls, "__qualname__", cls.__name__))
                key = module + "." + name
                if key in raw:
                    continue
                space = str(getattr(cls, "bl_space_type", "") or "")
                region = str(getattr(cls, "bl_region_type", "") or "")
                raw_category = str(getattr(cls, "bl_category", "") or "").strip()
                parent_raw = str(getattr(cls, "bl_parent_id", "") or "")
                raw_label = getattr(cls, "bl_label", "")
                label = " ".join(str(raw_label).split()) if raw_label else ""
                reason = ""
                custom_hooks = any(hook in cls.__dict__ for hook in ("register", "unregister", "__init_subclass__"))
                if region != "UI":
                    reason = "Not an N-panel region"
                elif space not in storage.SURFACES:
                    reason = "Not a supported sidebar editor"
                elif not callable(getattr(cls, "draw", None)):
                    reason = "No callable draw method"
                elif custom_hooks and not _qaddons_property_hooks(cls, module):
                    reason = "Custom lifecycle hooks; not taken over automatically"
                info = PanelInfo(key=key, cls=cls, module=module, name=name, original_id=original_id,
                                 owner=owner, space=space, region=region, raw_category=raw_category,
                                 parent_raw=parent_raw, label=label, base_reason=reason,
                                 order_hint=order, original_registered=registered)
                raw[key] = info
                order += 1
            except Exception:
                continue

        lookup = {}
        for info in raw.values():
            lookup.setdefault(info.original_id, info)
            lookup.setdefault(info.cls.__name__, info)
        done = {}

        def resolve(info, trail):
            if info.key in done:
                return done[info.key]
            if info.key in trail:
                return info
            trail.add(info.key)
            if info.base_reason:
                info.reason = iface_(info.base_reason)
            if info.parent_raw:
                parent = lookup.get(info.parent_raw)
                if parent is not None and parent is not info:
                    info.parent_key = parent.key
                    resolve(parent, trail)
                    if parent.eligible:
                        info.depth = parent.depth + 1
                    elif not info.reason:
                        info.reason = iface_("Parent panel failed checks: {}").format(parent.reason or iface_("Incompatible"))
            if not info.reason and not info.raw_category and not info.parent_key:
                info.reason = iface_("No N-panel category")
            if not info.reason:
                info.eligible = True
            trail.discard(info.key)
            done[info.key] = info
            return info

        for info in raw.values():
            resolve(info, set())

        hooked = {info.owner for info in raw.values()
                  if info.base_reason == "Custom lifecycle hooks; not taken over automatically"}
        for info in raw.values():
            if info.owner in hooked and info.eligible:
                info.eligible = False
                info.reason = iface_("The same add-on has a self-managed lifecycle panel; keeping the whole group native")
        defs = {key: info for key, info in raw.items() if info.eligible}

        # Panels from the same source that are not currently eligible should also explain why, rather than disappearing into an empty UI.
        self._unsupported = [{"key": info.key, "module": info.module, "class": info.name,
                              "reason": info.reason} for info in raw.values() if not info.eligible]

        meta = {}
        for owner in sorted({info.owner for info in defs.values()}):
            members = [info for info in defs.values() if info.owner == owner]
            surfaces = [surface for surface in storage.SURFACES
                        if any(info.space == surface for info in members)]
            title = self._display_title(owner)
            meta[owner] = {"key": owner, "title": title,
                           "surfaces": tuple(surfaces), "panel_count": len(members),
                           "addon": _addon_for_owner(owner, addon_keys), "enabled": True}
        counts = {}
        for entry in meta.values():
            counts[entry["title"]] = counts.get(entry["title"], 0) + 1
        for entry in meta.values():
            if counts[entry["title"]] > 1:
                tail = entry["key"].rsplit(".", 1)[-1]
                entry["title"] = "{} · {}".format(entry["title"], tail)
        revived = [owner for owner, entry in self._inactive_addons.items() if entry["addon"] in addon_keys]
        for owner in revived:
            self._inactive_addons.pop(owner, None)
        if revived:
            self._inactive_catalog_dirty = True
        for owner, entry in self._inactive_addons.items():
            if owner in meta:
                continue
            meta[owner] = {"key": owner, "title": entry["title"],
                           "surfaces": tuple(entry["surfaces"]), "panel_count": entry["panel_count"],
                           "addon": entry["addon"], "enabled": False}
        self._defs = defs
        self._owner_meta = meta
        return meta

    # ---------- external change detection ----------

    def _external_signature(self, context=None):
        context = context or bpy.context
        try:
            addons = tuple(sorted(_addon_owner_ids(context)))
        except Exception:
            addons = ()
        items = []
        for cls in _all_panel_classes():
            module = str(getattr(cls, "__module__", "") or "")
            if not module or module == "bpy" or module.startswith(INTERNAL_PREFIXES) or module.startswith("panel_manager"):
                continue
            if module == "bl_ui" or module.startswith(NATIVE_MODULE_PREFIX):
                continue
            owner = _owner(module)
            if owner in PROTECTED:
                continue
            items.append((module, str(getattr(cls, "__qualname__", cls.__name__)), id(cls),
                          bool(getattr(cls, "is_registered", False))))
        return (addons, tuple(sorted(items)), _ui_locale())

    def _sources_changed(self):
        if any(record.get("released") for record in self._shadowed.values()):
            return True
        for adapter in self._adapters.values():
            if bool(getattr(adapter.proxy, "is_registered", False)) != adapter.registered:
                return True
        if self._inactive_addons:
            installed = _available_modules()
            if any(not _module_available(entry.get("addon", ""), installed)
                   for entry in self._inactive_addons.values()):
                return True
        return self._external_signature() != self._last_signature

    def _source_unregistering(self, cls):
        found = False
        for record in self._shadowed.values():
            if record.get("cls") is cls:
                record["released"] = True
                found = True
        return found

    # ---------- real suspend / restore ----------

    def _healthy_record(self, key):
        info = self._defs.get(key)
        record = self._shadowed.get(key)
        return bool(info is not None and record is not None and record.get("cls") is info.cls
                    and not record.get("released")
                    and not bool(getattr(info.cls, "is_registered", False)))

    def _pause_original(self, info):
        key = info.key
        record = self._shadowed.get(key)
        actual = bool(getattr(info.cls, "is_registered", False))
        if record is not None and record.get("cls") is info.cls and not record.get("released") and not actual:
            return ""
        if record is not None:
            self._shadowed.pop(key, None)
        if not actual:
            return iface_("Cannot take over: the original panel is not registered")
        saved_poll = getattr(info.cls, "poll", None)
        try:
            REAL_UNREGISTER(info.cls)
        except Exception as exc:
            return iface_("Failed to suspend the original panel: {}: {}").format(type(exc).__name__, exc)
        if bool(getattr(info.cls, "is_registered", False)):
            return iface_("The original panel is still registered after suspension")
        self._shadowed[key] = {"cls": info.cls, "saved": saved_poll, "released": False, "owner": info.owner}
        return ""

    def _restore_shadow(self, key):
        record = self._shadowed.get(key)
        if record is None:
            return ""
        info = self._defs.get(key)
        cls = record["cls"]
        actual = bool(getattr(cls, "is_registered", False))
        if record.get("released") or info is None or cls is not info.cls or actual:
            self._shadowed.pop(key, None)
            return ""
        if any(adapter.original_cls is cls for adapter in self._adapters.values()):
            return iface_("A proxy still references the original panel")
        try:
            REAL_REGISTER(cls)
        except Exception as exc:
            return iface_("Failed to restore the original panel: {}: {}").format(type(exc).__name__, exc)
        if not bool(getattr(cls, "is_registered", False)):
            return iface_("Restoring the original panel did not take effect")
        self._shadowed.pop(key, None)
        return ""

    # ---------- proxy lifecycle ----------

    @staticmethod
    def _proxy_id(key):
        return "PM3_PT_" + hashlib.sha1(key.encode("utf-8")).hexdigest()[:16].upper()

    @staticmethod
    def _signature(info, allowed_trees=()):
        trees = tuple(allowed_trees) if info.space == "NODE_EDITOR" else ()
        return (id(info.cls), info.owner, info.space, info.parent_key, info.label, info.order_hint, _ui_locale(), trees)

    def _make_adapter(self, info, record, desired_keys, allowed_trees=()):
        saved_poll = record["saved"]
        key = info.key
        allowed = tuple(allowed_trees) if info.space == "NODE_EDITOR" else ()
        engine = self

        def visible(cls, context):
            current = engine._shadowed.get(key)
            if current is not record or current.get("released"):
                return False
            if bool(getattr(current["cls"], "is_registered", False)):
                return False
            if info.space == "NODE_EDITOR" and _context_tree_type(context) not in allowed:
                return False
            if saved_poll is None:
                return True
            try:
                return bool(saved_poll(context))
            except Exception:
                return False

        proxy_id = self._proxy_id(key)
        options = set(getattr(info.cls, "bl_options", ()) or ())
        options.discard('DEFAULT_CLOSED')
        parent_id = self._proxy_id(info.parent_key) if info.parent_key in desired_keys else ""
        attrs = {
            "__module__": __name__,
            "bl_idname": proxy_id,
            "bl_label": info.label,
            "bl_space_type": info.space,
            "bl_region_type": 'UI',
            "bl_category": PANEL_CATEGORY,
            "bl_options": options,
            "bl_order": int(info.order_hint),
            "bl_parent_id": parent_id,
            "poll": classmethod(visible),
        }
        proxy = type(proxy_id, (info.cls,), attrs)
        return Adapter(proxy=proxy, proxy_id=proxy_id, signature=self._signature(info),
                       original_cls=info.cls, key=key, owner=info.owner, space=info.space,
                       depth=info.depth, order_hint=info.order_hint, allowed_trees=allowed)

    def _drop_adapter(self, key):
        adapter = self._adapters.get(key)
        if adapter is None:
            return ""
        proxy = adapter.proxy
        actual = bool(getattr(proxy, "is_registered", False))
        if actual:
            try:
                REAL_UNREGISTER(proxy)
            except Exception as exc:
                actual = bool(getattr(proxy, "is_registered", False))
                if actual:
                    adapter.registered = True
                    return iface_("Failed to unregister proxy {}: {}: {}").format(adapter.proxy_id, type(exc).__name__, exc)
        actual = bool(getattr(proxy, "is_registered", False))
        if actual:
            adapter.registered = True
            return iface_("Proxy {} is still registered after unregistration").format(adapter.proxy_id)
        if self._adapters.get(key) is adapter:
            self._adapters.pop(key, None)
        return ""

    # ---------- desired-state convergence ----------

    @staticmethod
    def _drop_native_entries(document):
        doc = storage.copy_document(document)
        def clean(snapshot):
            for field in ("excluded", "favorites", "hidden", "order"):
                snapshot[field] = [key for key in snapshot[field] if not _retired_native_key(key)]
            for surface, key in snapshot["active"].items():
                if _retired_native_key(key):
                    snapshot["active"][surface] = ""
            snapshot["appearance"] = {key: style for key, style in snapshot["appearance"].items()
                                      if not _retired_native_key(key)}

        clean(doc)
        for profile in doc["profiles"]:
            clean(profile)
        return doc

    def _effective_document(self, document):
        doc = self._drop_native_entries(document)
        from . import properties

        native_icons = {entry[0] for entry in properties._native_icon_items()}
        valid = set(self._owner_meta)
        for snapshot in [doc, *doc["profiles"]]:
            for field in ("excluded", "favorites", "hidden", "order"):
                snapshot[field] = [key for key in snapshot[field] if key in valid]
            for surface, key in snapshot["active"].items():
                if key and key not in valid:
                    snapshot["active"][surface] = ""
            for key, style in list(snapshot["appearance"].items()):
                if key not in valid:
                    snapshot["appearance"].pop(key)
                    continue
                if "icon" in style and style["icon"] not in native_icons:
                    style.pop("icon")
                if not style:
                    snapshot["appearance"].pop(key)
        excluded = set(doc["excluded"])
        hidden = set(doc["hidden"])
        for target in list(doc["active"]):
            key = doc["active"][target]
            if not key:
                continue
            surface = storage.target_surface(target)
            entry = self._owner_meta.get(key)
            if (key in excluded or key in hidden or entry is None
                    or not entry.get("enabled", True) or surface not in entry["surfaces"]):
                doc["active"][target] = ""
        return self._materialize_order(doc)

    def _converge(self, document):
        """Converge the actual registry to the validated document; return all incomplete items."""
        errors = []
        defs = self._defs
        doc = storage.normalize_document(document)
        enabled = doc["settings"]["engine_enabled"]
        excluded = set(doc["excluded"])
        active = doc["active"]
        managed = doc["excluded"]
        shadow_keys = set()
        proxy_keys = set()
        node_trees = {}
        if enabled:
            for key, info in defs.items():
                if info.owner in excluded:
                    continue
                shadow_keys.add(key)
                if info.space == "NODE_EDITOR":
                    allowed = tuple(tree for tree in storage.NODE_TREE_TYPES
                                    if active.get(storage.node_target(tree)) == info.owner)
                    if allowed:
                        proxy_keys.add(key)
                        node_trees[key] = allowed
                elif active.get(info.space) == info.owner:
                    proxy_keys.add(key)

        def info_order(key, reverse=False):
            info = defs.get(key)
            return ((info.depth if info else 0), (info.order_hint if info else 0), key)

        # 1. Remove proxies that are no longer needed or are stale; child panels before parent panels.
        for key in sorted(list(self._adapters), key=lambda value: self._adapter_order(value), reverse=True):
            adapter = self._adapters.get(key)
            if adapter is None:
                continue
            actual = bool(getattr(adapter.proxy, "is_registered", False))
            if not actual:
                self._adapters.pop(key, None)
                continue
            info = defs.get(key)
            record = self._shadowed.get(key)
            compatible = (key in proxy_keys and info is not None and record is not None
                          and record.get("cls") is info.cls and not record.get("released")
                          and not bool(getattr(info.cls, "is_registered", False))
                          and adapter.original_cls is info.cls
                          and adapter.signature == self._signature(info, node_trees.get(key, ())))
            if compatible:
                adapter.registered = True
                continue
            error = self._drop_adapter(key)
            if error:
                errors.append(error)

        # 2. Restore original classes no longer managed (excluded, disabled, or engine paused); parents before children.
        for key in sorted(list(self._shadowed), key=lambda value: info_order(value)):
            record = self._shadowed.get(key)
            if record is None:
                continue
            info = defs.get(key)
            actual_original = bool(getattr(record["cls"], "is_registered", False))
            desired_pause = (key in shadow_keys and info is not None and record.get("cls") is info.cls
                             and not record.get("released"))
            if desired_pause:
                if not actual_original:
                    continue
                # The original class was re-registered externally; clear the stale record and suspend it again below.
                self._shadowed.pop(key, None)
                continue
            referenced = any(adapter.original_cls is record["cls"] for adapter in self._adapters.values())
            if referenced:
                errors.append(iface_("{}: still has active proxies; cannot return its original panel yet").format(record["cls"].__name__))
                continue
            if record.get("released") or info is None or record.get("cls") is not info.cls or actual_original:
                self._shadowed.pop(key, None)
                continue
            error = self._restore_shadow(key)
            if error:
                errors.append(error)

        # 3. Suspend original classes for all managed sources so they cannot silently appear in native tabs.
        for key in sorted(shadow_keys, key=lambda value: info_order(value), reverse=True):
            info = defs[key]
            if self._healthy_record(key):
                continue
            if any(adapter.original_cls is info.cls for adapter in self._adapters.values()):
                errors.append(iface_("{}: an old proxy is still registered; cannot suspend the original panel").format((info.label or info.name)))
                continue
            error = self._pause_original(info)
            if error:
                errors.append(iface_("{}: {}").format((info.label or info.name), error))

        # 4. Install proxies only for the add-on currently selected in each editor area; parents before children.
        for key in sorted(proxy_keys, key=lambda value: info_order(value)):
            info = defs[key]
            record = self._shadowed.get(key)
            if not self._healthy_record(key):
                continue
            adapter = self._adapters.get(key)
            expected = self._signature(info, node_trees.get(key, ()))
            if adapter is not None:
                actual = bool(getattr(adapter.proxy, "is_registered", False))
                if actual and adapter.original_cls is info.cls and adapter.signature == expected:
                    adapter.registered = True
                    continue
                if actual:
                    errors.append(iface_("{}: an active proxy has a mismatched signature").format((info.label or info.name)))
                    continue
                self._adapters.pop(key, None)
            if info.parent_key:
                parent_adapter = self._adapters.get(info.parent_key)
                if parent_adapter is None or not bool(getattr(parent_adapter.proxy, "is_registered", False)):
                    errors.append(iface_("{}: the parent panel is not ready").format((info.label or info.name)))
                    continue
            try:
                adapter = self._make_adapter(info, record, proxy_keys, node_trees.get(key, ()))
            except Exception as exc:
                errors.append(iface_("Failed to create proxy {}: {}: {}").format((info.label or info.name), type(exc).__name__, exc))
                continue
            self._adapters[key] = adapter
            try:
                REAL_REGISTER(adapter.proxy)
            except Exception as exc:
                actual = bool(getattr(adapter.proxy, "is_registered", False))
                if actual:
                    adapter.registered = True
                    cleanup = self._drop_adapter(key)
                    errors.append(iface_("Failed to register proxy {}: {}: {}{}").format(
                        (info.label or info.name), type(exc).__name__, exc, iface_("; cleanup failed: {}").format(cleanup) if cleanup else ""))
                else:
                    if self._adapters.get(key) is adapter:
                        self._adapters.pop(key, None)
                    errors.append(iface_("Failed to register proxy {}: {}: {}").format((info.label or info.name), type(exc).__name__, exc))
                continue
            if not bool(getattr(adapter.proxy, "is_registered", False)):
                if self._adapters.get(key) is adapter:
                    self._adapters.pop(key, None)
                errors.append(iface_("Proxy {} did not take effect after registration").format((info.label or info.name)))
                continue
            adapter.registered = True
        return errors

    def _adapter_order(self, key):
        adapter = self._adapters.get(key)
        if adapter is None:
            return (0, 0, key)
        return (adapter.depth, adapter.order_hint, key)

    # ---------- control surface / transactions ----------

    def _flush_inactive_catalog(self):
        if not self._inactive_catalog_dirty:
            return True, ""
        saver = getattr(self.storage_for(), "save_inactive_addons", None)
        if saver is None:
            self._inactive_catalog_dirty = False
            return True, ""
        try:
            saver(self._inactive_addons)
            self._inactive_catalog_dirty = False
            return True, ""
        except Exception as exc:
            return False, iface_("Failed to save the inactive add-on list: {}: {}").format(type(exc).__name__, exc)

    def _ordered_keys(self, document, alias_order=True):
        rank = {key: index for index, key in enumerate(document.get("order", []))}
        appearance = document.get("appearance", {})

        def sort_key(key):
            meta = self._owner_meta[key]
            label = meta["title"]
            if alias_order:
                label = (appearance.get(key, {}).get("label") or "").strip() or label
            return (rank.get(key, len(rank)), label.casefold(), key)

        return sorted(self._owner_meta, key=sort_key)

    def _materialize_order(self, document, alias_order=True):
        keys = self._ordered_keys(document, alias_order)
        if list(document.get("order", [])) == keys:
            return document
        target = storage.copy_document(document)
        target["order"] = keys
        return target

    def _profile_summary(self, profile):
        excluded = len(profile.get("excluded", []))
        favorites = len(profile.get("favorites", []))
        active = sum(1 for value in profile.get("active", {}).values() if value)
        summary = iface_("Favorites {} · Excluded {} · Active {}").format(favorites, excluded, active)
        hidden = len(profile.get("hidden", []))
        if hidden:
            summary += iface_(" · Hidden {}").format(hidden)
        custom = len(profile.get("appearance", {}))
        if custom:
            summary += iface_(" · Customized {}").format(custom)
        return summary

    def _populate(self, props, doc):
        if props is None:
            return
        self._syncing = True
        try:
            props.engine_enabled = doc["settings"]["engine_enabled"]
            props.columns = doc["settings"]["columns"]
            props.owners.clear()
            excluded = set(doc["excluded"])
            favorites = set(doc["favorites"])
            hidden = set(doc["hidden"])
            appearance = doc["appearance"]
            rank = {key: index for index, key in enumerate(doc["order"])}
            keys = sorted(self._owner_meta, key=lambda key: (
                rank.get(key, len(rank)),
                self._owner_meta[key]["title"].casefold(),
                key))
            for key in keys:
                meta = self._owner_meta[key]
                style = appearance.get(key, {})
                item = props.owners.add()
                item.key = key
                item.title = meta["title"]
                item.surfaces = "|".join(meta["surfaces"])
                item.panel_count = meta["panel_count"]
                item.addon = meta.get("addon", "")
                item.enabled = bool(meta.get("enabled", True))
                item.managed = key not in excluded
                item.pinned = key in favorites
                item.hidden = key in hidden
                item.alias = style.get("label", "")
                try:
                    item.icon = style.get("icon", storage.DEFAULT_ICON)
                except (TypeError, ValueError):
                    item.icon = storage.DEFAULT_ICON
                item.error = ""
            props.profiles.clear()
            for entry in doc["profiles"]:
                item = props.profiles.add()
                item.name = entry["name"]
                item.summary = self._profile_summary(entry)
            if props.profile_index >= len(doc["profiles"]):
                props.profile_index = max(0, len(doc["profiles"]) - 1)
            elif props.profile_index < 0:
                props.profile_index = 0
            props.revision = doc["revision"]
            props.status = self.last_report
            props.last_error = self.last_error
        finally:
            self._syncing = False

    def _commit(self, target, context=None, persist=True, report=""):
        if self._reconciling:
            return False, iface_("Sync in progress; please try again shortly")
        self._reconciling = True
        old = self._doc
        props = self.props(context)
        try:
            target = self._effective_document(target)
            errors = self._converge(target)
            if errors:
                rollback = self._converge(old)
                self._doc = old
                message = iface_("; ").join(errors[:3])
                if len(errors) > 3:
                    message += iface_("; plus {} more").format(len(errors) - 3)
                if rollback:
                    message += iface_("; rollback error: {}").format(iface_("; ").join(rollback[:2]))
                self.last_error = iface_("Operation did not take effect: {}").format(message)
                self._last_signature = self._external_signature(context)
                self._populate(props, self._doc)
                redraw()
                return False, self.last_error
            saved = target
            if persist:
                try:
                    saved = self.storage_for().save(target)
                except Exception as exc:
                    rollback = self._converge(old)
                    self._doc = old
                    self.last_error = iface_("Save failed: {}: {}{}").format(type(exc).__name__, exc,
                                                               iface_("; rollback error: {}").format(iface_("; ").join(rollback[:2])) if rollback else "")
                    self._last_signature = self._external_signature(context)
                    self._populate(props, self._doc)
                    redraw()
                    return False, self.last_error
            self._doc = saved
            self.revision = saved["revision"]
            self.last_error = ""
            if report:
                self.last_report = report
            self._last_signature = self._external_signature(context)
            self._populate(props, self._doc)
            redraw()
            return True, report or iface_("Completed")
        finally:
            self._reconciling = False

    def initialize(self, context=None, rediscover=True):
        context = context or bpy.context
        if self.initialized:
            return True, self.last_report
        self.loading = True
        try:
            store = self.storage_for()
            loaded = store.load()
            loader = getattr(store, "load_inactive_addons", None)
            loaded_inactive = loader() if loader is not None else {}
            self._inactive_addons = {}
            for owner, entry in loaded_inactive.items():
                if not _retired_native_key(owner) and not _retired_native_key(entry["addon"]):
                    self._inactive_addons[owner] = entry
            self._inactive_catalog_dirty = len(self._inactive_addons) != len(loaded_inactive)
            self.notes = list(store.notes)
            self._doc = loaded or storage.default_document()
            self.revision = self._doc["revision"]
            self._discover(context, refresh_catalog=True)
            self._flush_inactive_catalog()
            self._doc = self._materialize_order(self._doc)
            self.initialized = True
            ok, message = self._commit(self._doc, context, persist=True, report=iface_("Launcher ready"))
            return ok, message
        finally:
            self.loading = False
            self._last_signature = self._external_signature(context)

    def on_engine_changed(self, props, context):
        if self._syncing or self._reconciling or not self.initialized:
            return
        self.set_engine_enabled(bool(props.engine_enabled), context)

    def on_managed_changed(self, item, context):
        if self._syncing or self._reconciling or not self.initialized:
            return
        self.set_managed(item.key, bool(item.managed), context)

    def on_columns_changed(self, props, context):
        if self._syncing or self._reconciling or not self.initialized:
            return
        self.set_columns(props.columns, context)

    def order_items(self, items):
        rank = {key: index for index, key in enumerate(self._doc["order"])}
        return sorted(items, key=lambda item: (
            rank.get(item.key, len(rank)),
            item.title.casefold(),
            item.key,
        ))

    def set_order(self, keys, context=None):
        try:
            clean = storage._owner_list(list(keys), iface_("Launcher order"), storage.MAX_ITEMS)
        except (TypeError, ValueError) as exc:
            return False, iface_("Could not reorder: {}").format(exc)
        unknown = next((key for key in clean if key not in self._owner_meta), None)
        if unknown is not None:
            return False, iface_("Could not reorder: add-on source not found: {}").format(unknown)
        target = storage.copy_document(self._doc)
        target["order"] = clean
        return self._commit(target, context, report=iface_("Launcher order updated"))

    def begin_owner_edit(self, props, key):
        meta = self._owner_meta.get(key)
        if props is None or meta is None:
            return False, iface_("Add-on source not found")
        style = self._doc["appearance"].get(key, {})
        from . import properties

        names = [entry[0] for entry in properties._native_icon_items()]
        stored_icon = style.get("icon", storage.DEFAULT_ICON)
        edit_icon = stored_icon if stored_icon in names else storage.DEFAULT_ICON
        self._syncing = True
        try:
            props.edit_key = key
            props.edit_alias = style.get("label", "")
            props.edit_icon = edit_icon
            index = names.index(props.edit_icon) if props.edit_icon in names else 0
            props.edit_icon_page = index // properties.ICON_PAGE_SIZE
        except (TypeError, ValueError) as exc:
            return False, iface_("Could not read label and icon: {}").format(exc)
        finally:
            self._syncing = False
        return True, ""

    def on_edit_icon_changed(self, props, context):
        if self._syncing or self._reconciling or not self.initialized or not props.edit_key:
            return
        self.set_owner_style(props.edit_key, props.edit_alias, props.edit_icon, context)

    def set_columns(self, columns, context=None):
        try:
            clean = storage.normalize_columns(columns)
        except ValueError as exc:
            return False, iface_("Could not set columns: {}").format(exc)
        target = storage.copy_document(self._doc)
        target["settings"]["columns"] = clean
        return self._commit(target, context, report=iface_("Launcher shows {} add-ons per row").format(clean))

    def set_owner_style(self, key, alias, icon, context=None):
        meta = self._owner_meta.get(key)
        if meta is None:
            return False, iface_("Add-on source not found: {}").format(key)
        try:
            clean_alias = storage.normalize_alias(alias if alias is not None else "", iface_("Display name"))
            clean_icon = storage.normalize_icon(icon)
        except ValueError as exc:
            return False, iface_("Could not update label and icon: {}").format(exc)
        from . import properties

        if clean_icon not in {entry[0] for entry in properties._native_icon_items()}:
            return False, iface_("Could not update label and icon: {} is not a Native Icon in the current Blender").format(clean_icon)
        target = storage.copy_document(self._materialize_order(self._doc))
        style = {}
        if clean_alias and clean_alias != meta["title"]:
            style["label"] = clean_alias
        if clean_icon != storage.DEFAULT_ICON:
            style["icon"] = clean_icon
        if style:
            target["appearance"][key] = style
        else:
            target["appearance"].pop(key, None)
        report_name = meta["title"] if not clean_alias or clean_alias == meta["title"] else clean_alias
        return self._commit(target, context, report=iface_("Updated the label and icon for {}").format(report_name))

    def is_addon_enabled(self, key, context=None):
        context = context or bpy.context
        meta = self._owner_meta.get(key)
        addon = meta.get("addon", "") if meta is not None else ""
        try:
            return bool(addon and context.preferences.addons.get(addon) is not None
                        and _module_available(addon, _available_modules()))
        except Exception:
            return False

    def toggle_addon_enabled(self, key, context=None):
        context = context or bpy.context
        meta = self._owner_meta.get(key)
        if meta is None:
            return False, iface_("Add-on source not found: {}").format(key)
        if not meta.get("addon"):
            return False, iface_("{} has no associated add-on to enable or disable").format(self._shown_key(key))
        return self.set_addon_enabled(key, not self.is_addon_enabled(key, context), context)

    def set_addon_enabled(self, key, enabled, context=None):
        context = context or bpy.context
        meta = self._owner_meta.get(key)
        if meta is None:
            return False, iface_("Add-on source not found: {}").format(key)
        addon = meta.get("addon", "")
        if not addon:
            return False, iface_("{} has no associated add-on to enable or disable").format(self._shown_key(key))
        if not enabled and addon == __package__:
            return False, iface_("The panel manager cannot disable itself; use Blender's add-on preferences instead")
        enabled = bool(enabled)
        label = self._shown_key(key)
        if not _module_available(addon, _available_modules()):
            self.refresh(context)
            return False, iface_("Add-on {} is no longer installed; removed the stale launcher entry").format(label)
        current = self.is_addon_enabled(key, context)
        if current == enabled:
            if enabled:
                return True, iface_("Add-on {} is already enabled").format(label)
            return True, iface_("Add-on {} is already disabled").format(label)
        verb = iface_("enable") if enabled else iface_("disable")
        if not enabled:
            keys = [item_key for item_key, adapter in self._adapters.items() if adapter.owner == key]
            for item_key in sorted(keys, key=self._adapter_order, reverse=True):
                error = self._drop_adapter(item_key)
                if error:
                    self.refresh(context)
                    return False, iface_("Could not {} {}: {}").format(verb, label, error)
        operation = bpy.ops.preferences.addon_enable if enabled else bpy.ops.preferences.addon_disable
        try:
            result = operation(module=addon)
        except Exception as exc:
            _, recovery = self.refresh(context)
            return False, iface_("Could not {} {}: {}: {}; {}").format(
                verb, label, type(exc).__name__, exc,
                iface_("resynchronized") if recovery else iface_("synchronization recovery failed"))
        if 'FINISHED' not in result:
            _, recovery = self.refresh(context)
            return False, iface_("Blender could not {} {}; {}").format(
                verb, label, iface_("resynchronized") if recovery else iface_("synchronization recovery failed"))
        if enabled:
            if key in self._inactive_addons:
                self._inactive_addons.pop(key, None)
                self._inactive_catalog_dirty = True
        else:
            for record in self._shadowed.values():
                if record.get("owner") == key:
                    record["released"] = True
            self._inactive_addons[key] = {
                "addon": addon, "title": meta["title"], "surfaces": list(meta.get("surfaces", ())),
                "panel_count": int(meta.get("panel_count", 0)),
            }
            self._inactive_catalog_dirty = True
        catalog_ok, catalog_warning = self._flush_inactive_catalog()
        self.loading = True
        try:
            self._discover(context, refresh_catalog=True)
            target = storage.copy_document(self._doc)
            if not enabled:
                for slot, owner in list(target["active"].items()):
                    if owner == key:
                        target["active"][slot] = ""
            report = iface_("Enabled add-on {}").format(label) if enabled else iface_("Disabled add-on {}").format(label)
            ok, message = self._commit(target, context, report=report)
        finally:
            self.loading = False
        warnings = []
        if not catalog_ok:
            warnings.append(catalog_warning)
        try:
            saved = bpy.ops.wm.save_userpref()
            if 'FINISHED' not in saved:
                warnings.append(iface_("Blender did not confirm saving the preferences"))
        except Exception as exc:
            warnings.append(iface_("Failed to save preferences: {}").format(exc))
        if not ok:
            return False, message
        return True, report + (iface_("; ") + iface_("; ").join(warnings) if warnings else "")

    def set_engine_enabled(self, enabled, context=None):
        target = storage.copy_document(self._doc)
        target["settings"]["engine_enabled"] = bool(enabled)
        report = iface_("Launcher enabled") if enabled else iface_("Takeover paused; all panels restored to native")
        return self._commit(target, context, report=report)

    def _shown_key(self, key, target=None):
        document = target if target is not None else self._doc
        label = (document.get("appearance", {}).get(key, {}).get("label") or "").strip()
        return label or self._owner_meta[key]["title"]

    def set_managed(self, key, managed, context=None):
        meta = self._owner_meta.get(key)
        if meta is None:
            return False, iface_("Add-on source not found: {}").format(key)
        target = storage.copy_document(self._doc)
        excluded = target["excluded"]
        if managed:
            if key in excluded:
                excluded.remove(key)
            report = iface_("{} is now included in management").format(self._shown_key(key))
        else:
            if key not in excluded:
                excluded.append(key)
                excluded.sort()
            if key in target["favorites"]:
                target["favorites"].remove(key)
            if key in target["hidden"]:
                target["hidden"].remove(key)
            for slot, owner in list(target["active"].items()):
                if owner == key:
                    target["active"][slot] = ""
            report = iface_("{} is now excluded from management; native panels restored").format(self._shown_key(key))
        return self._commit(target, context, report=report)

    def set_visible(self, key, visible, context=None):
        meta = self._owner_meta.get(key)
        if meta is None:
            return False, iface_("Add-on source not found: {}").format(key)
        if not meta.get("enabled", True):
            return False, iface_("The add-on for {} is disabled; enable the add-on first").format(self._shown_key(key))
        if key in self._doc["excluded"]:
            return False, iface_("{} is excluded from management; include it in management again first").format(self._shown_key(key))
        hidden = key in self._doc["hidden"]
        if visible == (not hidden):
            return True, iface_("{} is shown in the launcher").format(self._shown_key(key)) if visible else iface_("{} is hidden").format(self._shown_key(key))
        target = storage.copy_document(self._doc)
        if visible:
            target["hidden"].remove(key)
            report = iface_("{} is shown in the launcher").format(self._shown_key(key))
        else:
            target["hidden"].append(key)
            target["hidden"].sort()
            if key in target["favorites"]:
                target["favorites"].remove(key)
            for slot, owner in list(target["active"].items()):
                if owner == key:
                    target["active"][slot] = ""
            report = iface_("{} is hidden from the launcher").format(self._shown_key(key))
        return self._commit(target, context, report=report)

    def toggle_visible(self, key, context=None):
        return self.set_visible(key, key in self._doc["hidden"], context)

    def set_pinned(self, key, pinned, context=None):
        meta = self._owner_meta.get(key)
        if meta is None:
            return False, iface_("Add-on source not found: {}").format(key)
        if pinned and not meta.get("enabled", True):
            return False, iface_("The add-on for {} is disabled; enable it before adding to Favorites").format(self._shown_key(key))
        target = storage.copy_document(self._doc)
        favorites = target["favorites"]
        if pinned:
            if key in target["excluded"] or key in target["hidden"]:
                return False, iface_("Cannot add an excluded or hidden add-on to Favorites; show it in the launcher first")
            if key not in favorites:
                favorites.append(key)
            report = iface_("Added {} to Favorites").format(self._shown_key(key))
        else:
            if key in favorites:
                favorites.remove(key)
            report = iface_("Removed {} from Favorites").format(self._shown_key(key))
        return self._commit(target, context, report=report)

    def toggle_pinned(self, key, context=None):
        return self.set_pinned(key, key not in self._doc["favorites"], context)

    def active_owner(self, surface, context=None, tree_type=None):
        target, _name = self._editor_target(surface, context, tree_type)
        if not target:
            return ""
        return self._doc["active"].get(target, "")

    def activate(self, key, surface, context=None, tree_type=None):
        if surface not in storage.SURFACES:
            return False, iface_("This editor area does not support the add-on launcher")
        target, area_name = self._editor_target(surface, context, tree_type)
        if not target:
            return False, iface_("Open a supported node editor before choosing an add-on")
        meta = self._owner_meta.get(key)
        if meta is None:
            return False, iface_("This add-on has no manageable sidebar panels right now")
        if not meta.get("enabled", True):
            return False, iface_("The add-on for {} is disabled; enable it in Settings").format(self._shown_key(key))
        if surface not in meta["surfaces"]:
            return False, iface_("{} has no manageable panels in {}").format(self._shown_key(key), area_name)
        if key in self._doc["excluded"]:
            return False, iface_("{} is excluded from management; include it in management again in Settings").format(self._shown_key(key))
        if key in self._doc["hidden"]:
            return False, iface_("{} is hidden from the launcher; show it again in Settings").format(self._shown_key(key))
        if not self._doc["settings"]["engine_enabled"]:
            return False, iface_("The launcher is paused; resume takeover first")
        if surface == "NODE_EDITOR" and not self._owner_available(key, surface, context, tree_type):
            return False, iface_("{} has no panels available in the {}").format(self._shown_key(key), area_name)
        target_doc = storage.copy_document(self._doc)
        target_doc["active"][target] = key
        return self._commit(target_doc, context, report=iface_("Opened {}").format(self._shown_key(key)))

    def deactivate(self, surface, context=None, tree_type=None):
        if surface not in storage.SURFACES:
            return False, iface_("Unknown editor area")
        target, _area_name = self._editor_target(surface, context, tree_type)
        if not target:
            return False, iface_("Open a supported node editor before choosing an add-on")
        if not self._doc["active"].get(target):
            return True, iface_("Already on the add-on selection page")
        target_doc = storage.copy_document(self._doc)
        target_doc["active"][target] = ""
        return self._commit(target_doc, context, report=iface_("Collapsed; returned to add-on selection"))

    def refresh(self, context=None, persist=True):
        self.loading = True
        try:
            self._discover(context, refresh_catalog=True)
            self._flush_inactive_catalog()
            target = self._effective_document(self._doc)
            report = iface_("Rescan complete: {} add-ons, {} sidebar panels").format(len(self._owner_meta), len(self._defs))
            return self._commit(target, context, persist=persist, report=report)
        finally:
            self.loading = False

    def save_profile(self, props, name, context=None):
        try:
            clean = storage._text(name, iface_("Profile name"), 40, required=True, strip=True)
            target = storage.copy_document(self._doc)
            entry = {"name": clean}
            entry.update(storage.snapshot_of(self._doc))
            for index, existing in enumerate(target["profiles"]):
                if existing["name"] == clean:
                    target["profiles"][index] = entry
                    break
            else:
                if len(target["profiles"]) >= storage.MAX_PROFILES:
                    return False, iface_("At most {} profiles can be saved").format(storage.MAX_PROFILES)
                target["profiles"].append(entry)
            storage.normalize_document(target)
        except Exception as exc:
            return False, iface_("Could not save profile: {}").format(exc)
        return self._commit(target, context, report=iface_("Profile saved: {}").format(clean))

    def apply_profile(self, props, index, context=None):
        try:
            index = int(index)
        except (TypeError, ValueError):
            return False, iface_("Invalid profile index")
        if not 0 <= index < len(self._doc["profiles"]):
            return False, iface_("Profile not found")
        profile = self._doc["profiles"][index]
        target = storage.copy_document(self._doc)
        for key in ("excluded", "favorites", "hidden", "order", "active", "appearance"):
            target[key] = json.loads(json.dumps(profile[key], ensure_ascii=False))
        target["settings"]["engine_enabled"] = True
        return self._commit(target, context, report=iface_("Profile applied: {}").format(profile["name"]))

    def delete_profile(self, props, index, context=None):
        try:
            index = int(index)
        except (TypeError, ValueError):
            return False, iface_("Invalid profile index")
        if not 0 <= index < len(self._doc["profiles"]):
            return False, iface_("Profile not found")
        target = storage.copy_document(self._doc)
        removed = target["profiles"].pop(index)
        return self._commit(target, context, report=iface_("Profile deleted: {}").format(removed["name"]))

    def reset_defaults(self, props=None, context=None):
        return self._commit(storage.default_document(), context, report=iface_("Reset to V1.0.4; the previous configuration can still be restored"))

    def restore_previous(self, props=None, context=None):
        previous = self.storage_for().load_previous()
        if previous is None:
            message = iface_("; ").join(self.storage.notes) if self.storage.notes else iface_("No previous configuration to restore")
            return False, message
        return self._commit(previous, context, report=iface_("Previous configuration restored"))

    def export_stack(self, path):
        if not path:
            return False, iface_("No export file selected")
        try:
            saved = self.storage_for().export(path, self._doc)
        except Exception as exc:
            return False, iface_("Export failed: {}: {}").format(type(exc).__name__, exc)
        return True, iface_("Configuration exported (revision {})").format(saved["revision"])

    def import_document(self, props, path, context=None):
        try:
            imported = self.storage_for().import_file(path)
            unknown = _unknown_icon(imported)
            if unknown is not None:
                raise ValueError(iface_("{} is not a Native Icon in the current Blender").format(unknown))
        except Exception as exc:
            self.last_error = iface_("Import did not take effect: {}: {}").format(type(exc).__name__, exc)
            if props is not None:
                props.last_error = self.last_error
            redraw()
            return False, self.last_error
        return self._commit(imported, context, report=iface_("Configuration imported"))

    def diagnostics(self):
        owner_keys = set(self._owner_meta) | set(self._doc["excluded"]) | set(self._doc["favorites"]) | set(self._doc["hidden"]) | set(self._doc["appearance"])
        return {
            "product": "panel_manager_v3",
            "version": "1.0.4",
            "format": self._doc["format"],
            "revision": self._doc["revision"],
            "engine_enabled": self._doc["settings"]["engine_enabled"],
            "columns": self._doc["settings"]["columns"],
            "order": list(self._doc["order"]),
            "hidden": list(self._doc["hidden"]),
            "initialized": self.initialized,
            "report": self.last_report,
            "last_error": self.last_error,
            "notes": list(self.notes),
            "active": dict(self._doc["active"]),
            "owners": [{"key": key, "title": self._owner_meta.get(key, {}).get("title", key),
                        "surfaces": list(self._owner_meta.get(key, {}).get("surfaces", ())),
                        "panel_count": self._owner_meta.get(key, {}).get("panel_count", 0),
                        "addon": self._owner_meta.get(key, {}).get("addon", ""),
                        "enabled": self._owner_meta.get(key, {}).get("enabled", False),
                        "managed": key not in self._doc["excluded"],
                        "visible": key not in self._doc["excluded"] and key not in self._doc["hidden"],
                        "favorite": key in self._doc["favorites"],
                        "label": self._doc["appearance"].get(key, {}).get("label") or self._owner_meta.get(key, {}).get("title", key),
                        "icon": self._doc["appearance"].get(key, {}).get("icon", storage.DEFAULT_ICON)}
                       for key in sorted(owner_keys, key=lambda value: self._owner_meta.get(value, {}).get("title", value).casefold())],
            "definitions": len(self._defs),
            "suspended_originals": len(self._shadowed),
            "adapters": len(self._adapters),
            "registered_adapters": sum(1 for adapter in self._adapters.values()
                                       if bool(getattr(adapter.proxy, "is_registered", False))),
            "unsupported": list(self._unsupported),
            "profiles": [entry["name"] for entry in self._doc["profiles"]],
            "storage": getattr(self.storage, "root", ""),
        }

    def shutdown(self):
        # Remove proxies first (children before parents), then return any original classes still suspended by this manager whose sources remain enabled.
        for key in sorted(list(self._adapters), key=lambda value: self._adapter_order(value), reverse=True):
            error = self._drop_adapter(key)
            if error:
                print("[PM3] " + error)
        enabled = _enabled_owner_names(bpy.context)
        records = sorted(self._shadowed.items(),
                         key=lambda pair: (self._defs.get(pair[0]).depth if pair[0] in self._defs else 0, pair[0]))
        for key, record in records:
            cls = record["cls"]
            if self._shadowed.get(key) is not record:
                continue
            if record.get("released") or record.get("owner") not in enabled:
                self._shadowed.pop(key, None)
                continue
            if bool(getattr(cls, "is_registered", False)):
                self._shadowed.pop(key, None)
                continue
            if any(adapter.original_cls is cls for adapter in self._adapters.values()):
                continue
            try:
                REAL_REGISTER(cls)
            except Exception as exc:
                print(iface_("[PM3] Failed to restore {} on shutdown: {}: {}").format(getattr(cls, "__name__", cls), type(exc).__name__, exc))
                continue
            if bool(getattr(cls, "is_registered", False)):
                self._shadowed.pop(key, None)
        self._last_signature = None
        self.initialized = False


engine = Engine()
