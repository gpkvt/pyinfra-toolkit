#!/usr/bin/env python3
"""Import explicitly reviewed literal Zsh aliases, functions and environment definitions."""

import os
from pathlib import Path

from sync_common import contains_secret, report_discovery
from sync_inventory import assignment, configured, replace_value, run_sync
from helpers.shell_preferences import discover, render


def collect(root, inventory, source, args):
    """Never start a shell or read the live environment."""
    if not args.shell_file:
        report_discovery(args, "Shell preferences: select reviewed files using --shell-file.")
        return source
    current, _ = assignment(source, "shell_preferences")
    declarations = configured(root, inventory, source, "shell_preferences")
    if len(declarations) > 1 or (declarations and current is None):
        raise ValueError("Select the inventory declaring shell_preferences")
    current = {} if current is None else current
    render(current)
    updated = {key: dict(value) for key, value in current.items()}
    for path in args.shell_file:
        if path.is_symlink() or not path.is_file() or path.stat().st_uid != os.getuid():
            raise ValueError("Select a regular user-owned shell configuration file")
        additions = discover(path.read_text(encoding="utf-8"))
        if contains_secret(additions):
            raise ValueError("Potential credential in shell configuration; review privately")
        for key, values in additions.items():
            existing = updated.setdefault(key, {})
            for name, value in values.items():
                existing.setdefault(name, value)
    render(updated)
    report_discovery(args, "Shell: reviewed definitions imported additively; existing declarations retained.")
    return replace_value(source, "shell_preferences", updated)


def options(parser):
    """Select reviewed definition-only files."""
    parser.add_argument("--shell-file", action="append", type=Path, default=[], metavar="PATH")


if __name__ == "__main__":
    run_sync(collect, options=options)
