#!/usr/bin/env python3
"""Import persistent system preferences and explicitly selected sysctl settings."""

import re
import shlex
from pathlib import Path

from sync_common import report_discovery
from sync_inventory import assignment, configured, merge_additions, replace_value, run_sync


def read_fields(path, wanted):
    """Read selected simple assignments without evaluating shell syntax."""
    values = {}
    if not path.exists():
        return values
    for line in path.read_text(encoding="utf-8").splitlines():
        key, separator, raw = line.partition("=")
        if separator and key.strip() in wanted:
            tokens = shlex.split(raw, comments=True)
            if len(tokens) != 1:
                raise ValueError("Unsupported persistent setting")
            values[key.strip()] = tokens[0]
    return values


def read_sysctl(paths):
    """Read only explicitly selected administrator files, not runtime defaults."""
    result = {}
    for path in paths:
        if path.name == "99-local.conf":
            continue
        for line in path.read_text(encoding="utf-8").splitlines():
            line = line.split("#", 1)[0].split(";", 1)[0].strip()
            if not line:
                continue
            key, sep, value = line.partition("=")
            key, value = key.strip(), value.strip()
            if not sep or not re.fullmatch(r"[A-Za-z0-9_.-]+", key) or not re.fullmatch(r"[-0-9 \t]+", value):
                raise ValueError("Unsupported sysctl entry")
            result[key] = int(value) if re.fullmatch(r"-?\d+", value) else value
    return result


def persistent_settings(etc):
    """Read supported persistent operating-system settings."""
    values = {}
    for name in ("hostname", "timezone"):
        path = etc / name
        if path.is_file():
            value = path.read_text(encoding="utf-8").strip()
            pattern = r"[A-Za-z0-9][A-Za-z0-9.-]*" if name == "hostname" else r"[A-Za-z0-9_+-]+(?:/[A-Za-z0-9_+-]+)*"
            if re.fullmatch(pattern, value):
                values[name] = value
    locale = read_fields(etc / "default/locale", {"LANG"}).get("LANG")
    if locale and re.fullmatch(r"[A-Za-z0-9_@.-]+", locale) and locale.upper().endswith("UTF-8"):
        values["locale"] = locale
    editors = read_fields(etc / "environment", {"EDITOR", "VISUAL"})
    for key, name in (("EDITOR", "editor"), ("VISUAL", "visual_editor")):
        if re.fullmatch(r"[A-Za-z0-9_.+-]+", editors.get(key, "")):
            values[name] = editors[key]
    keyboard = read_fields(etc / "default/keyboard", {"XKBLAYOUT", "XKBMODEL", "XKBVARIANT", "XKBOPTIONS"})
    if keyboard.get("XKBLAYOUT") and all(re.fullmatch(r"[A-Za-z0-9_,+-]*", value) for value in keyboard.values()):
        values["keyboard"] = {key[3:].lower(): value for key, value in keyboard.items()}
    return values


def collect(root, inventory, source, args):
    """Import missing settings from persistent OS configuration."""
    for name, value in persistent_settings(args.etc).items():
        old, _ = assignment(source, name)
        if old is None and not configured(root, inventory, source, name):
            source = replace_value(source, name, value)
        elif old is not None and old != value:
            print(f"  Preserve configured: {name} (differs from system)")
    managed = {key for mapping in configured(root, inventory, source, "sysctl") for key in mapping}
    additions = {key: value for key, value in read_sysctl(args.sysctl_file).items() if key not in managed}
    report_discovery(args, f"Sysctl: {len(additions)} settings to import from selected files.")
    return merge_additions(source, "sysctl", additions)


def options(parser):
    """Select persistent sysctl files explicitly."""
    parser.add_argument("--etc", type=Path, default=Path("/etc"), help="Read persistent OS configuration from this directory (default: %(default)s)")
    parser.add_argument("--sysctl-file", type=Path, action="append", default=[],
                        help="Import numeric settings from this persistent sysctl file (repeatable; none by default)")


if __name__ == "__main__":
    run_sync(collect, options=options)
