#!/usr/bin/env python3
"""Import portable MIME defaults, XDG directories and reviewed custom launchers."""

import os
from pathlib import Path

from sync_common import contains_secret, report_discovery
from sync_inventory import assignment, configured, replace_value, run_sync
from helpers.desktop_preferences import discover_directories, discover_mime, validate, launcher_id, parse_launcher, read_launcher, validate_launchers


def read_preferences(path):
    """Read only regular preference files; reject ambiguous links."""
    if path.is_symlink():
        raise ValueError("Desktop preference symlink requires manual review")
    if not path.exists():
        return []
    if not path.is_file():
        raise ValueError("Desktop preference source must be a regular file")
    return path.read_text(encoding="utf-8").splitlines()


def collect(root, inventory, source, args):
    """Add missing preferences, preserving existing options and enable flags."""
    if os.getuid() == 0:
        raise ValueError("Run as desktop user")
    current, _ = assignment(source, "desktop")
    declarations = configured(root, inventory, source, "desktop")
    if len(declarations) > 1:
        raise ValueError("Duplicate desktop declarations")
    if declarations and current is None:
        print("Desktop preferences belong to another inventory file; select that file explicitly.")
        return source
    if current is None:
        current = {"enabled": False}
    if not isinstance(current, dict):
        raise ValueError("desktop must be a mapping")
    validate(current.get("mime_defaults", {}), current.get("user_dirs", {}))
    config_dir = Path.home() / ".config"
    updated = dict(current)
    for key, filename, discover in (
        ("mime_defaults", "mimeapps.list", discover_mime),
        ("user_dirs", "user-dirs.dirs", discover_directories),
    ):
        existing = current.get(key, {})
        found = discover(read_preferences(config_dir / filename))
        additions = {name: value for name, value in found.items() if name not in existing}
        report_discovery(args, f"Desktop {key}: {len(additions)} additions; existing declarations retained.")
        if additions:
            updated[key] = {**existing, **additions}
    for key, option, folder in (
        ("launchers", "launcher", ".local/share/applications"),
        ("autostart", "autostart", ".config/autostart"),
    ):
        autostart = key == "autostart"
        existing = validate_launchers(current.get(key, {}), autostart=autostart)
        selected = getattr(args, option, [])
        if not selected:
            continue
        additions = {}
        for identity in selected:
            launcher_id(identity)
            _, content = read_launcher(Path.home() / folder / identity)
            if content is None:
                raise ValueError("Selected desktop launcher does not exist")
            entry = parse_launcher(content.decode("utf-8"), autostart=autostart)
            if contains_secret(entry):
                raise ValueError("Selected launcher contains a potentially sensitive value; review privately")
            if identity not in existing:
                additions[identity] = entry
        report_discovery(args, f"Desktop {key}: {len(additions)} additions; existing declarations retained.")
        if additions:
            updated[key] = {**existing, **additions}
    return replace_value(source, "desktop", updated) if updated != current else source


def collector_options(parser):
    """Use the workstation role by default."""
    parser.set_defaults(target="workstation")
    parser.add_argument("--launcher", action="append", default=[], metavar="ID.desktop", help="Select a reviewed user application launcher")
    parser.add_argument("--autostart", action="append", default=[], metavar="ID.desktop", help="Select a reviewed user autostart entry or mask")


if __name__ == "__main__":
    run_sync(collect, options=collector_options)
