#!/usr/bin/env python3
"""Import reviewed persistent TLP policies without starting TLP or reading live state."""

from pathlib import Path

from sync_common import report_discovery
from sync_inventory import assignment, configured, replace_value, run_sync
from helpers.tlp_preferences import discover, tlp_policy


def collect(root, inventory, source, args):
    """Use explicitly selected persistent configuration files in supplied precedence order."""
    if not args.tlp_file:
        report_discovery(args, "TLP: select reviewed persistent configuration files with --tlp-file.")
        return source
    current, _ = assignment(source, "power")
    declarations = configured(root, inventory, source, "power")
    if len(declarations) > 1 or (declarations and current is None):
        raise ValueError("Select the inventory declaring power")
    current = {"enabled": False, "manager": "tlp"} if current is None else current
    if not isinstance(current, dict) or current.get("manager", "power-profiles-daemon") != "tlp":
        raise ValueError("TLP import requires power.manager set to tlp; never switches the active manager")
    existing = current.get("tlp_settings", {})
    tlp_policy(existing)
    found = {}
    for path in args.tlp_file:
        if path.is_symlink() or not path.is_file():
            raise ValueError("Select a regular TLP configuration file")
        found.update(discover(path.read_text(encoding="utf-8").splitlines()))
    desired = {**found, **existing}
    tlp_policy(desired)
    if desired == existing:
        return source
    report_discovery(args, f"TLP: {len(desired) - len(existing)} additions; existing declarations retained.")
    return replace_value(source, "power", {**current, "tlp_settings": desired})


def options(parser):
    """Use workstation inventory by default and explicit persistent sources."""
    parser.set_defaults(target="workstation")
    parser.add_argument("--tlp-file", action="append", type=Path, default=[], metavar="PATH")


if __name__ == "__main__":
    run_sync(collect, options=options)
