"""Intent configuration for V1.0.3: managed scope, launcher order, labels, icons, and per-node-editor selections.

RNA only mirrors the control surface. No UI controls or executable objects are stored here.
"""
import json
import os
import re
import tempfile
import time

from bpy.app.translations import pgettext_iface as iface_

FORMAT = 7
APP_ID = "panel_manager_v3"
SURFACES = ("VIEW_3D", "NODE_EDITOR", "IMAGE_EDITOR")
SURFACE_NAMES = {
    "VIEW_3D": "3D Viewport",
    "NODE_EDITOR": "Node Editor",
    "IMAGE_EDITOR": "Image Editor",
}
NODE_TARGET_PREFIX = "NODE_EDITOR::"
NODE_TREE_TYPES = ("ShaderNodeTree", "GeometryNodeTree", "CompositorNodeTree", "TextureNodeTree")
NODE_TREE_NAMES = {
    "ShaderNodeTree": "Shader Editor",
    "GeometryNodeTree": "Geometry Node Editor",
    "CompositorNodeTree": "Compositor",
    "TextureNodeTree": "Texture Node Editor",
}
NODE_TARGETS = tuple(NODE_TARGET_PREFIX + tree for tree in NODE_TREE_TYPES)
ACTIVE_TARGETS = ("VIEW_3D", "IMAGE_EDITOR", *NODE_TARGETS)
_LEGACY_ACTIVE = ("VIEW_3D", "NODE_EDITOR", "IMAGE_EDITOR")
MAX_RANK = 1_000_000_000
MAX_REVISION = 2_000_000_000
MAX_ITEMS = 1000
MAX_PROFILES = 100
DEFAULT_COLUMNS = 2
MAX_COLUMNS = 8
MAX_ALIAS = 48
DEFAULT_ICON = "SCRIPT"
MAX_ICON = 64
_ICON_NAME = re.compile(r"^[A-Z][A-Z0-9_]*$")


def default_document():
    return {
        "format": FORMAT,
        "revision": 0,
        "settings": {"engine_enabled": True, "columns": DEFAULT_COLUMNS},
        "excluded": [],
        "favorites": [],
        "hidden": [],
        "order": [],
        "active": {target: "" for target in ACTIVE_TARGETS},
        "appearance": {},
        "profiles": [],
    }


def _text(value, label, limit, required=False, strip=False):
    if not isinstance(value, str):
        raise ValueError(iface_("{} must be text").format(label))
    if len(value) > limit:
        raise ValueError(iface_("{} exceeds {} characters").format(label, limit))
    if any(ord(char) < 32 or ord(char) == 127 for char in value):
        raise ValueError(iface_("{} contains control characters").format(label))
    if strip:
        value = value.strip()
    if required and not value:
        raise ValueError(iface_("{} must not be empty").format(label))
    return value


def _flag(value, label):
    if not isinstance(value, bool):
        raise ValueError(iface_("{} must be a boolean (true/false)").format(label))
    return value


def _integer(value, label, maximum):
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(iface_("{} must be an integer").format(label))
    if not 0 <= value <= maximum:
        raise ValueError(iface_("{} is outside the allowed range 0..{}").format(label, maximum))
    return value


def _owner_list(value, label, limit):
    if not isinstance(value, list) or len(value) > limit:
        raise ValueError(iface_("{} must be a list of at most {} items").format(label, limit))
    result = []
    seen = set()
    for index, raw in enumerate(value):
        key = _text(raw, "{}[{}]".format(label, index), 512, required=True)
        if key in seen:
            raise ValueError(iface_("{} contains duplicate add-ons: {}").format(label, key))
        seen.add(key)
        result.append(key)
    return result


def node_target(tree_type):
    return NODE_TARGET_PREFIX + tree_type


def target_surface(target):
    return "NODE_EDITOR" if target.startswith(NODE_TARGET_PREFIX) else target


def _active(value, label, legacy=False):
    if not isinstance(value, dict):
        raise ValueError(iface_("{} must be an object").format(label))
    if legacy:
        if any(key not in _LEGACY_ACTIVE for key in value):
            raise ValueError(iface_("{} contains an unknown editor area").format(label))
        old_node = _text(value.get("NODE_EDITOR", ""), "{}.NODE_EDITOR".format(label), 512)
        result = {target: old_node for target in NODE_TARGETS}
        result["VIEW_3D"] = _text(value.get("VIEW_3D", ""), "{}.VIEW_3D".format(label), 512)
        result["IMAGE_EDITOR"] = _text(value.get("IMAGE_EDITOR", ""), "{}.IMAGE_EDITOR".format(label), 512)
        return {target: result[target] for target in ACTIVE_TARGETS}
    if any(key not in ACTIVE_TARGETS for key in value):
        raise ValueError(iface_("{} contains an unknown editor area").format(label))
    return {target: _text(value.get(target, ""), "{}.{}".format(label, target), 512)
            for target in ACTIVE_TARGETS}


def normalize_icon(value, label=None):
    label = iface_("Icon") if label is None else label
    icon = _text(value, label, MAX_ICON, required=True)
    if not _ICON_NAME.fullmatch(icon):
        raise ValueError(iface_("{} is not a Blender Native Icon identifier").format(label))
    return icon


def normalize_alias(value, label=None):
    label = iface_("Display name") if label is None else label
    return _text(value, label, MAX_ALIAS, strip=True)


def normalize_columns(value, label=None):
    label = iface_("Columns per row") if label is None else label
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(iface_("{} must be an integer").format(label))
    if not 1 <= value <= MAX_COLUMNS:
        raise ValueError(iface_("{} is outside the allowed range 1..{}").format(label, MAX_COLUMNS))
    return value


def _appearance(value, label):
    if not isinstance(value, dict) or len(value) > MAX_ITEMS:
        raise ValueError(iface_("{} must be a mapping of at most {} icon and label entries").format(label, MAX_ITEMS))
    result = {}
    for owner, raw_style in value.items():
        key = _text(owner, iface_("{} source key").format(label), 512, required=True)
        if not isinstance(raw_style, dict) or set(raw_style) - {"label", "icon"}:
            raise ValueError(iface_("{}[{!r}] may only contain label and icon").format(label, key))
        alias = normalize_alias(raw_style.get("label", ""), label + ".label")
        icon = normalize_icon(raw_style.get("icon", DEFAULT_ICON), label + ".icon")
        entry = {}
        if alias:
            entry["label"] = alias
        if icon != DEFAULT_ICON:
            entry["icon"] = icon
        if entry:
            result[key] = entry
    return result


def _snapshot(raw, label, legacy=False):
    if not isinstance(raw, dict):
        raise ValueError(iface_("{} must be an object").format(label))
    excluded = _owner_list(raw.get("excluded", []), label + ".excluded", MAX_ITEMS)
    favorites = _owner_list(raw.get("favorites", []), label + ".favorites", MAX_ITEMS)
    if set(excluded) & set(favorites):
        raise ValueError(iface_("{}: the same add-on cannot be both excluded and in Favorites").format(label))
    hidden = _owner_list(raw.get("hidden", []), label + ".hidden", MAX_ITEMS)
    if set(excluded) & set(hidden):
        raise ValueError(iface_("{}: the same add-on cannot be both excluded and hidden").format(label))
    if set(hidden) & set(favorites):
        raise ValueError(iface_("{}: the same add-on cannot be both hidden and in Favorites").format(label))
    return {
        "excluded": excluded,
        "favorites": favorites,
        "hidden": hidden,
        "order": _owner_list(raw.get("order", []), label + ".order", MAX_ITEMS),
        "active": _active(raw.get("active", {}), label + ".active", legacy),
        "appearance": _appearance(raw.get("appearance", {}), label + ".appearance"),
    }


def normalize_document(raw):
    if not isinstance(raw, dict):
        raise ValueError(iface_("Configuration top level is not a JSON object"))
    fmt = raw.get("format")
    legacy = not isinstance(fmt, bool) and fmt in (4, 5, 6)
    if legacy:
        raw = dict(raw)
        if fmt in (4, 5) and isinstance(raw.get("settings"), dict):
            raw["settings"] = dict(raw["settings"])
            if fmt == 4:
                raw["settings"].pop("columns", None)
        raw["format"] = FORMAT
        fmt = FORMAT
    if isinstance(fmt, bool) or fmt != FORMAT:
        raise ValueError(iface_("Configuration format is not supported by V1.0.3; expected format 7 (got {!r})").format(fmt))
    revision = _integer(raw.get("revision", 0), "revision", MAX_REVISION)
    settings = raw.get("settings", {})
    if not isinstance(settings, dict):
        raise ValueError(iface_("settings must be an object"))
    enabled = _flag(settings.get("engine_enabled", True), "settings.engine_enabled")
    columns = normalize_columns(settings.get("columns", DEFAULT_COLUMNS), "settings.columns")
    doc = default_document()
    doc.update(_snapshot(raw, iface_("Configuration"), legacy))
    doc["revision"] = revision
    doc["settings"] = {"engine_enabled": enabled, "columns": columns}
    raw_profiles = raw.get("profiles", [])
    if not isinstance(raw_profiles, list) or len(raw_profiles) > MAX_PROFILES:
        raise ValueError(iface_("profiles must be a list of at most {} items").format(MAX_PROFILES))
    profiles = []
    names = set()
    for index, raw_profile in enumerate(raw_profiles):
        label = "profiles[{}]".format(index)
        if not isinstance(raw_profile, dict):
            raise ValueError(iface_("{} must be an object").format(label))
        name = _text(raw_profile.get("name"), label + ".name", 40, required=True, strip=True)
        if name in names:
            raise ValueError(iface_("Duplicate profile name: {}").format(name))
        names.add(name)
        entry = {"name": name}
        entry.update(_snapshot(raw_profile, label, legacy))
        profiles.append(entry)
    doc["profiles"] = profiles
    return doc


def copy_document(document):
    return normalize_document(json.loads(json.dumps(document, ensure_ascii=False)))


def snapshot_of(document):
    return {key: copy_document(document)[key] for key in ("excluded", "favorites", "hidden", "order", "active", "appearance")}


class Storage:
    def __init__(self, root):
        self.root = root
        self.current = os.path.join(root, "stack.json")
        self.previous = os.path.join(root, "stack.previous.json")
        self.inactive_addons = os.path.join(root, "inactive_addons.json")
        self.notes = []

    def _ensure_dir(self):
        os.makedirs(self.root, exist_ok=True)

    @staticmethod
    def _write_bytes(path, payload):
        directory = os.path.dirname(path)
        os.makedirs(directory, exist_ok=True)
        fd, temporary = tempfile.mkstemp(prefix="pm3-", suffix=".tmp", dir=directory)
        try:
            with os.fdopen(fd, "wb") as handle:
                handle.write(payload)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temporary, path)
        finally:
            if os.path.exists(temporary):
                os.unlink(temporary)

    @staticmethod
    def _encode(document):
        return (json.dumps(document, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode("utf-8")

    def _backup_path(self, path, label):
        stamp = time.strftime("%Y%m%d-%H%M%S")
        target = os.path.join(self.root, "{}-{}.json".format(label, stamp))
        suffix = 1
        while os.path.exists(target):
            target = os.path.join(self.root, "{}-{}-{}.json".format(label, stamp, suffix))
            suffix += 1
        return target

    def _archive_legacy(self, path):
        target = self._backup_path(path, "legacy-v3.0")
        os.replace(path, target)
        self.notes.append(iface_("Legacy V3.0 configuration fully backed up to {}").format(os.path.basename(target)))
        return target

    def load(self):
        self.notes = []
        if not os.path.exists(self.current):
            return None
        try:
            with open(self.current, "r", encoding="utf-8") as handle:
                raw = json.load(handle)
            if isinstance(raw, dict) and raw.get("format") == 3:
                self._archive_legacy(self.current)
                if os.path.exists(self.previous):
                    try:
                        with open(self.previous, "r", encoding="utf-8") as handle:
                            older = json.load(handle)
                        if isinstance(older, dict) and older.get("format") == 3:
                            os.replace(self.previous, self._backup_path(self.previous, "legacy-v3.0-previous"))
                    except Exception:
                        pass
                return None
            doc = normalize_document(raw)
            if raw.get("format") in (4, 5, 6):
                self.notes.append(iface_("Loaded legacy launcher configuration; saving will upgrade it to format 7 with separate node-editor states, keeping the old file as the previous version."))
            return doc
        except Exception as exc:
            saved = self._backup_path(self.current, "corrupt")
            try:
                os.replace(self.current, saved)
            except OSError:
                saved = self.current
            self.notes.append(iface_("Could not read configuration; preserved as {!s}: {}").format(os.path.basename(saved), exc))
            return None

    def load_previous(self):
        if not os.path.exists(self.previous):
            return None
        try:
            with open(self.previous, "r", encoding="utf-8") as handle:
                return normalize_document(json.load(handle))
        except Exception as exc:
            self.notes.append(iface_("Could not read previous configuration: {}").format(exc))
            return None

    def save(self, document, rotate=True, increment=True):
        self._ensure_dir()
        doc = normalize_document(document)
        old = None
        if os.path.exists(self.current):
            with open(self.current, "rb") as handle:
                old = handle.read()
        if old is not None:
            try:
                previous_raw = json.loads(old.decode("utf-8"))
                previous_doc = normalize_document(previous_raw)
                compare = lambda value: {k: v for k, v in value.items() if k != "revision"}
                if previous_raw.get("format") == FORMAT and compare(previous_doc) == compare(doc):
                    return previous_doc
                if increment:
                    doc["revision"] = max(previous_doc["revision"], doc["revision"]) + 1
                else:
                    doc["revision"] = max(doc["revision"], previous_doc["revision"])
            except Exception:
                if increment:
                    doc["revision"] += 1
        elif increment:
            doc["revision"] += 1
        if doc["revision"] > MAX_REVISION:
            raise ValueError(iface_("Configuration revision is out of the allowed range"))
        payload = self._encode(doc)
        if old != payload:
            if rotate and old is not None:
                prior = None
                if os.path.exists(self.previous):
                    with open(self.previous, "rb") as handle:
                        prior = handle.read()
                self._write_bytes(self.previous, old)
                try:
                    self._write_bytes(self.current, payload)
                except Exception:
                    try:
                        if prior is None:
                            if os.path.exists(self.previous):
                                os.unlink(self.previous)
                        else:
                            self._write_bytes(self.previous, prior)
                    except Exception:
                        pass
                    raise
            else:
                self._write_bytes(self.current, payload)
        return doc

    def load_inactive_addons(self):
        if not os.path.exists(self.inactive_addons):
            return {}
        try:
            with open(self.inactive_addons, "r", encoding="utf-8") as handle:
                raw = json.load(handle)
            if not isinstance(raw, dict) or raw.get("version") != 1 or not isinstance(raw.get("owners"), dict):
                raise ValueError(iface_("Invalid inactive add-on list format"))
            records = {}
            for owner, entry in raw["owners"].items():
                key = _text(owner, iface_("Inactive add-ons"), 512, required=True)
                if not isinstance(entry, dict):
                    raise ValueError(iface_("The record for {} must be an object").format(key))
                addon = _text(entry.get("addon"), "addon", 512, required=True)
                if addon != key:
                    raise ValueError(iface_("The add-on identifier for {} does not match").format(key))
                title = _text(entry.get("title"), "title", 512, required=True).strip()
                surfaces = entry.get("surfaces")
                if not isinstance(surfaces, list) or any(surface not in SURFACES for surface in surfaces):
                    raise ValueError(iface_("{} has invalid display areas").format(key))
                count = entry.get("panel_count")
                if isinstance(count, bool) or not isinstance(count, int) or count < 0:
                    raise ValueError(iface_("{} has an invalid panel count").format(key))
                records[key] = {"addon": addon, "title": title,
                                "surfaces": list(dict.fromkeys(surfaces)), "panel_count": count}
            return records
        except Exception as exc:
            self.notes.append(iface_("Could not read the inactive add-on list; ignored: {}").format(exc))
            return {}

    def save_inactive_addons(self, records):
        payload = json.dumps({"version": 1, "owners": records}, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
        self._write_bytes(self.inactive_addons, payload.encode("utf-8"))

    def export(self, path, document):
        doc = normalize_document(document)
        self._write_bytes(os.path.abspath(path), self._encode(doc))
        return doc

    def import_file(self, path):
        with open(os.path.abspath(path), "r", encoding="utf-8") as handle:
            return normalize_document(json.load(handle))
