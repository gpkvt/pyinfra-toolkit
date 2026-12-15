#!/usr/bin/env python3
"""Preview explicitly reviewed SANE client files and optionally discover devices."""

from pathlib import Path

from sync_common import report_discovery
from sync_inventory import assignment, configured, replace_value, run_sync

from helpers.scanner_preferences import discover_backends, discover_net, normalize, scan_count


def options(parser):
    """Select files explicitly; live discovery is opt-in."""
    parser.set_defaults(target="workstation")
    parser.add_argument("--scanner-net-file", type=Path)
    parser.add_argument("--scanner-backend-file", type=Path)
    parser.add_argument("--discover-scanners", action="store_true")


def read_selected(path):
    """Do not follow symlinked configuration sources."""
    if path.is_symlink() or any(parent.is_symlink() for parent in path.parents) or not path.is_file():
        raise ValueError("Select a regular SANE configuration file")
    return path.read_text(encoding="utf-8")


def collect(root, inventory, source, args):
    """Import portable settings additively without activating scanning."""
    if args.discover_scanners:
        report_discovery(args, f"SANE: {scan_count()} devices reported; runtime identifiers excluded.")
    additions = {}
    if args.scanner_net_file:
        additions.update(discover_net(read_selected(args.scanner_net_file)))
    if args.scanner_backend_file:
        backends = discover_backends(read_selected(args.scanner_backend_file))
        if backends:
            additions["backends"] = backends
    if not additions:
        return source
    current, _ = assignment(source, "peripherals")
    declarations = configured(root, inventory, source, "peripherals")
    if len(declarations) > 1 or (declarations and current is None):
        raise ValueError("Select the inventory declaring peripherals")
    current = {} if current is None else current
    if not isinstance(current, dict):
        raise ValueError("Invalid peripherals mapping")
    settings = dict(normalize(current.get("scanner", {})))
    for key, value in additions.items():
        if isinstance(value, list):
            settings[key] = list(dict.fromkeys(settings.get(key, []) + value))
        else:
            settings.setdefault(key, value)
    normalize(settings)
    report_discovery(args, "SANE: selected client settings discovered; server policy and credentials excluded.")
    return replace_value(source, "peripherals", {**current, "scanner": settings})


if __name__ == "__main__":
    run_sync(collect, options=options)
