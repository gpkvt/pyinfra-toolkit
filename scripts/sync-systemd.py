#!/usr/bin/env python3
"""Import reviewed, supported systemd daemon settings without changing live services."""

from pathlib import Path

from sync_common import report_discovery
from sync_inventory import assignment, configured, replace_value, run_sync
from helpers.systemd_settings import SETTINGS, normalize, parse_selected


def selected_settings(paths):
    """Read explicit regular files, rejecting ambiguity rather than guessing precedence."""
    result = {}
    for path in paths:
        family = path.name.removesuffix(".conf") if path.name in {f"{name}.conf" for name in SETTINGS} else path.parent.name.removesuffix(".conf.d")
        if family not in SETTINGS or not path.name.endswith(".conf") or path.is_symlink() or not path.is_file():
            raise ValueError("Select a regular supported systemd configuration file")
        if path.name == "90-pyinfra-toolkit.conf":
            raise ValueError("Select administrator files, not the toolkit-managed drop-in")
        options = parse_selected(family, path.read_text(encoding="utf-8"))
        current = result.setdefault(family, {})
        if any(key in current and current[key] != value for key, value in options.items()):
            raise ValueError("Conflicting selected systemd settings; review file precedence")
        current.update(options)
    return {family: options for family, options in result.items() if options}


def collect(root, inventory, source, args):
    """Import missing supported options while preserving existing desired state."""
    if not args.systemd_config_file:
        for family in SETTINGS:
            base = Path("/etc/systemd")
            candidates = int((base / f"{family}.conf").is_file()) + sum(
                path.name != "90-pyinfra-toolkit.conf" for path in (base / f"{family}.conf.d").glob("*.conf")
            )
            report_discovery(args, f"Systemd {family}: {candidates} candidate files; select with --systemd-config-file.")
        return source
    additions = selected_settings(args.systemd_config_file)
    if not additions:
        report_discovery(args, "No supported systemd settings found in selected files.")
        return source
    old, _ = assignment(source, "systemd_settings")
    declarations = configured(root, inventory, source, "systemd_settings")
    if len(declarations) > 1:
        raise ValueError("Duplicate systemd_settings declarations")
    if declarations and old is None:
        print("Systemd settings belong to another inventory file; select that file explicitly.")
        return source
    updated = {} if old is None else old
    normalize(updated)
    for family, options in additions.items():
        current = updated.setdefault(family, {})
        for key, value in options.items():
            current.setdefault(key, value)
    report_discovery(args, "Selected systemd settings reviewed; existing desired values retained.")
    return replace_value(source, "systemd_settings", updated)


def add_options(parser):
    """Require explicit review of administrator files before importing settings."""
    parser.add_argument("--systemd-config-file", action="append", type=Path, default=[], metavar="PATH",
                        help="Select a journald, timesyncd, sleep or coredump configuration file (repeatable)")


if __name__ == "__main__":
    run_sync(collect, options=add_options)
