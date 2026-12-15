#!/usr/bin/env python3
"""Import portable MIME defaults and XDG directories from the desktop user."""

import os
from pathlib import Path

from sync_common import report_discovery
from sync_inventory import assignment, configured, replace_value, run_sync
from helpers.desktop_preferences import discover_directories, discover_mime, validate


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
    return replace_value(source, "desktop", updated) if updated != current else source


def collector_options(parser):
    """Use the workstation role by default."""
    parser.set_defaults(target="workstation")


if __name__ == "__main__":
    run_sync(collect, options=collector_options)
