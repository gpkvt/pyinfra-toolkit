"""Review selected per-device KDE Connect QSettings plugin options."""

import re

SCHEMAS = {
    "kdeconnect_clipboard": {"autoShare": bool, "sendPassword": bool, "maxClipboardFileSizeMB": (0, 1000000)},
    "kdeconnect_sendnotifications": {"generalPersistent": bool, "generalIncludeBody": bool,
                                    "generalSynchronizeIcons": bool, "generalUrgency": (0, 2)},
}


def valid_device(value):
    """Recognize saved KDE Connect device IDs, never paths."""
    return isinstance(value, str) and bool(re.fullmatch(
        r"[a-fA-F0-9]{32}|[a-fA-F0-9]{8}(?:-[a-fA-F0-9]{4}){3}-[a-fA-F0-9]{12}", value))


def normalize(settings):
    """Require a device, plugin and explicitly typed allowlisted options."""
    if not isinstance(settings, dict):
        raise ValueError("Invalid KDE Connect plugin settings")
    for device, plugins in settings.items():
        if not valid_device(device) or not isinstance(plugins, dict):
            raise ValueError("Invalid KDE Connect device")
        for plugin, options in plugins.items():
            schema = SCHEMAS.get(plugin)
            if schema is None or not isinstance(options, dict) or set(options) - schema.keys():
                raise ValueError("Unsupported KDE Connect plugin option")
            for key, value in options.items():
                rule = schema[key]
                if rule is bool:
                    valid = isinstance(value, bool)
                else:
                    valid = isinstance(value, int) and not isinstance(value, bool) and rule[0] <= value <= rule[1]
                if not valid:
                    raise ValueError("Invalid KDE Connect plugin option value")
    return settings


def positions(text, schema):
    """Recognize QSettings General keys, refusing ambiguous or qualified directives."""
    lines = text.splitlines(keepends=True)
    group = None
    insertion = None
    entries = {}
    groups = set()
    for index, line in enumerate(lines):
        stripped = line.strip()
        if not stripped or stripped.startswith(("#", ";")):
            continue
        if stripped.startswith("["):
            if not re.fullmatch(r"\[[A-Za-z0-9_.% -]+\]", stripped):
                raise ValueError("Qualified KDE Connect group requires manual review")
            group = stripped[1:-1]
            if group in groups:
                raise ValueError("Duplicate KDE Connect group")
            groups.add(group)
            if group == "General":
                insertion = index + 1
            continue
        key, separator, raw = stripped.partition("=")
        key = key.strip()
        if any(key.startswith(name + "[") or key.startswith(name + "%") for name in schema):
            raise ValueError("Qualified KDE Connect option requires manual review")
        if group is None:
            raise ValueError("Missing KDE Connect QSettings group")
        if group != "General" or key not in schema:
            continue
        if not separator or key in entries:
            raise ValueError("Ambiguous KDE Connect plugin option")
        entries[key] = (index, raw.strip())
    return lines, entries, insertion


def typed(raw, rule):
    """Parse only QSettings scalar representations."""
    if rule is bool:
        if raw not in {"true", "false"}:
            raise ValueError("Unsupported KDE Connect boolean")
        return raw == "true"
    if not re.fullmatch(r"[0-9]{1,7}", raw) or not rule[0] <= int(raw) <= rule[1]:
        raise ValueError("Unsupported KDE Connect integer")
    return int(raw)


def discover(plugin, text):
    """Export only reviewed keys from the actual plugin's General group."""
    schema = SCHEMAS[plugin]
    _, entries, _ = positions(text, schema)
    return {key: typed(raw, schema[key]) for key, (_, raw) in entries.items()}


def merge(plugin, original, options):
    """Preserve unrelated groups and values; reconcile only selected keys."""
    schema = SCHEMAS[plugin]
    lines, entries, insertion = positions(original or "", schema)
    missing = []
    changed = False
    for key, value in sorted(options.items()):
        rendered = ("true" if value else "false") if isinstance(value, bool) else str(value)
        if key in entries:
            index, raw = entries[key]
            if typed(raw, schema[key]) != value:
                ending = "\r\n" if lines[index].endswith("\r\n") else "\n" if lines[index].endswith("\n") else ""
                lines[index] = f"{key}={rendered}{ending}"
                changed = True
        else:
            missing.append(f"{key}={rendered}\n")
    if missing:
        if insertion is None:
            insertion = len(lines)
            missing.insert(0, "[General]\n")
        if insertion and not lines[insertion - 1].endswith("\n"):
            lines[insertion - 1] += "\n"
        lines[insertion:insertion] = missing
    return "".join(lines) if missing or changed else original
