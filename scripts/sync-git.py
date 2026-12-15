#!/usr/bin/env python3
"""Import selected non-secret Git preferences without resolving includes."""

import os
from pathlib import Path

from sync_common import report_discovery
from sync_inventory import assignment, configured, merge_additions, read_command, run_sync
from helpers.git_preferences import discover, validate


def collect(root, inventory, source, args):
    """Capture only supported values and preserve all existing declarations."""
    if os.getuid() == 0:
        raise ValueError("Run as desktop user")
    current, _ = assignment(source, "git_settings")
    declarations = configured(root, inventory, source, "git_settings")
    if len(declarations) > 1:
        raise ValueError("Duplicate git_settings declarations")
    if declarations and current is None:
        print("Git preferences belong to another inventory file; select that file explicitly.")
        return source
    validate(current if current is not None else {})
    path = Path.home() / ".gitconfig"
    if path.is_symlink():
        raise ValueError("Git configuration symlink requires manual review")
    if not path.exists():
        report_discovery(args, "Git: no user configuration file.")
        return source
    if not path.is_file():
        raise ValueError("Git configuration must be a regular file")
    values = discover(read_command("git", "config", "--file", str(path), "--null", "--list", "--no-includes"))
    additions = {key: value for key, value in values.items() if key not in (current or {})}
    report_discovery(args, f"Git preferences: {len(additions)} additions; credentials, includes and shell aliases excluded.")
    return merge_additions(source, "git_settings", additions)


if __name__ == "__main__":
    run_sync(collect)
