"""Read typed, explicitly supported preference values without exporting unknown settings."""

import json
import re
from typing import Any, Callable

CORE_NAMES = (
    "KEYFILE_FAMILIES", "ini_positions", "gpg_entries", "SECTIONS", "normalize_limits",
    "FILES", "SCHEMAS", "discover_grub", "discover_rclone", "fontconfig_preferences", "valid",
)
def _unconfigured(*_args, **_kwargs):
    """Fail closed if selection is attempted before core initialization."""
    raise RuntimeError("Portable preference selection core is not initialized")


KEYFILE_FAMILIES: set = set()
ini_positions: Callable = _unconfigured
gpg_entries: Callable = _unconfigured
SECTIONS: dict = {}
normalize_limits: Callable = _unconfigured
FILES: dict = {}
SCHEMAS: dict = {}
discover_grub: Callable = _unconfigured
discover_rclone: Callable = _unconfigured
fontconfig_preferences: Any = type("FontconfigAdapter", (), {
    "discover": staticmethod(_unconfigured), "normalize": staticmethod(_unconfigured),
})()
valid: Callable = _unconfigured


def configure(core):
    """Bind the already initialized core module without creating an import cycle."""
    globals().update({name: core[name] for name in CORE_NAMES})



def typed(raw, rule):
    """Parse reviewed configuration values; unknown or unsupported values are omitted."""
    if rule is bool:
        if raw.lower() not in {"true", "false", "yes", "no"}:
            raise ValueError("Unsupported boolean")
        return raw.lower() in {"true", "yes"}
    if isinstance(rule, tuple):
        return int(raw)
    if rule == "volume":
        return float(raw)
    if rule == "rates":
        if not re.fullmatch(r"\[\s*\d+(?:\s+\d+)*\s*\]", raw):
            raise ValueError("Unsupported rate list")
        return [int(item) for item in raw[1:-1].split()]
    return raw


def typed_gtk(raw, rule):
    """Use GLib key-file boolean syntax, including numeric equivalents."""
    if rule == "gtk-label":
        return raw.replace(r"\s", " ")
    raw = raw.rstrip(" \t")
    if rule is bool:
        if raw not in {"true", "false", "1", "0"}:
            raise ValueError("Unsupported GTK boolean")
        return raw in {"true", "1"}
    if isinstance(rule, tuple) and not re.fullmatch(r"[+-]?[0-9]+", raw):
        raise ValueError("Unsupported GTK integer")
    return typed(raw, rule)


def _selected_ini(lines, family, schema):

    """Read selected options from INI-compatible files."""
    _, entries = ini_positions(lines, schema, preserve_value_whitespace=family in KEYFILE_FAMILIES)
    return {key: value for key, (_, value) in entries.items()}


def _selected_gpg(lines, schema):

    """Read selected non-secret GnuPG directives."""
    entries = gpg_entries(lines, schema)
    return {key: ("true" if schema[key] is bool and not value else value)
            for key, (_, value) in entries.items()}


def _selected_ssh(lines, schema):
    """Read supported SSH directives before any Match-specific section."""
    names = {key.lower(): key for key in schema}
    raw = {}
    for line in lines:
        fields = line.strip().split(None, 1)
        if not fields or fields[0].startswith("#"):
            continue
        if fields[0].lower() == "match":
            break
        key = names.get(fields[0].lower())
        if key and len(fields) == 2:
            if key in raw:
                raise ValueError("Duplicate SSH server directive")
            raw[key] = fields[1].split("#", 1)[0].strip()
    return raw


def _selected_spa(lines, family, schema):

    """Read selected PipeWire/SPA values from the managed section."""
    raw, active = {}, False
    for line in lines:
        stripped = line.split("#", 1)[0].strip()
        if stripped == SECTIONS[family] + " = {":
            active = True
            continue
        if stripped == "}":
            active = False
            continue
        if active:
            key, separator, value = stripped.partition("=")
            key = key.strip()
            if separator and key in schema:
                if key in raw:
                    raise ValueError("Duplicate audio setting")
                raw[key] = value.strip()
    return raw


def _selected_limits(lines):

    """Collect valid explicit PAM resource limits while ignoring other directives."""
    result = {}
    for line in lines:
        fields = line.split("#", 1)[0].split()
        if len(fields) != 4:
            continue
        domain, bound, item, value = fields
        try:
            entry = {domain: {item: {bound: int(value)}}}
            normalize_limits(entry)
        except ValueError:
            continue
        target = result.setdefault(domain, {}).setdefault(item, {})
        if bound in target:
            raise ValueError("Duplicate PAM limit")
        target[bound] = int(value)
    return normalize_limits(result)


def _parse_selected_value(family, kind, schema, key, value):

    """Convert one selected textual value to its typed setting."""
    if kind == "spa" and isinstance(schema[key], set) and value.startswith('"'):
        value = json.loads(value)
    return typed_gtk(value, schema[key]) if family in KEYFILE_FAMILIES else typed(value, schema[key])


def selected_preferences(family, text):

    """Read selected supported directives, not arbitrary configuration or runtime state."""
    special = {"grub": discover_grub, "rclone": discover_rclone}
    if family in special:
        return special[family](text)
    schema = SCHEMAS.get(family, {})
    kind = FILES[family][2]
    lines = text.splitlines()
    readers = {
        "ini": lambda: _selected_ini(lines, family, schema),
        "ini_dropin": lambda: _selected_ini(lines, family, schema),
        "toml": lambda: _selected_ini(lines, family, schema),
        "gpg": lambda: _selected_gpg(lines, schema),
        "ssh": lambda: _selected_ssh(lines, schema),
        "spa": lambda: _selected_spa(lines, family, schema),
        "limits": lambda: _selected_limits(lines),
        "xml": lambda: fontconfig_preferences.discover(text),
    }
    raw = readers[kind]() if kind in readers else {}
    if kind in {"limits", "xml"}:
        return raw
    result = {}
    for key, value in raw.items():
        try:
            parsed = _parse_selected_value(family, kind, schema, key, value)
        except ValueError:
            continue
        if valid(parsed, schema[key]):
            result[key] = parsed
    return result
