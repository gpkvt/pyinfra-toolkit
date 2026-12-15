#!/usr/bin/env python3
"""Import reviewed Zsh definitions and literal tmux options."""

import os
from pathlib import Path

from sync_common import contains_secret, report_discovery
from sync_inventory import assignment, configured, replace_value, run_sync
from helpers.shell_preferences import discover, render
from helpers.tmux_preferences import discover as discover_tmux, render as render_tmux


def collect_shell(root, inventory, source, args):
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


def collect_tmux(root, inventory, source, args):
    """Import selected option-only fragments without running tmux."""
    paths = getattr(args, "tmux_file", [])
    if not paths:
        report_discovery(args, "Tmux preferences: select reviewed option fragments using --tmux-file.")
        return source
    current, _ = assignment(source, "tmux_settings")
    declarations = configured(root, inventory, source, "tmux_settings")
    if len(declarations) > 1 or (declarations and current is None):
        raise ValueError("Select the inventory declaring tmux_settings")
    current = {} if current is None else current
    render_tmux(current)
    found = {}
    for path in paths:
        if path.is_symlink() or not path.is_file() or path.stat().st_uid != os.getuid():
            raise ValueError("Select a regular user-owned tmux fragment")
        for key, value in discover_tmux(path.read_text(encoding="utf-8")).items():
            if key in found and found[key] != value:
                raise ValueError("Conflicting selected tmux options")
            found[key] = value
    additions = {key: value for key, value in found.items() if key not in current}
    report_discovery(args, f"Tmux: {len(additions)} options to import; existing declarations retained.")
    return replace_value(source, "tmux_settings", {**current, **additions}) if additions else source


def collect(root, inventory, source, args):
    """Import only explicitly selected preferences; never enable either task."""
    return collect_tmux(root, inventory, collect_shell(root, inventory, source, args), args)


def options(parser):
    """Select reviewed definition-only files."""
    parser.add_argument("--shell-file", action="append", type=Path, default=[], metavar="PATH")
    parser.add_argument("--tmux-file", action="append", type=Path, default=[], metavar="PATH", help="Select a reviewed tmux option-only fragment")


if __name__ == "__main__":
    run_sync(collect, options=options)
