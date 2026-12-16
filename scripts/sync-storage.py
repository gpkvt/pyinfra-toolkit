#!/usr/bin/env python3
"""Import selected toolkit SMART monitoring policies without inspecting disks."""

from pathlib import Path
import re

from sync_common import report_discovery
from sync_inventory import read_selected_text, replace_value, run_sync, selected_mapping
from helpers.storage_health import PREFIX, SCRIPT, normalize, units


def discover(directory, name):
    """Require a complete exact generated service and timer for the selected name."""
    normalize({name: False})
    service_name, timer_name = PREFIX + name + ".service", PREFIX + name + ".timer"
    service = read_selected_text(directory / service_name)
    timer = read_selected_text(directory / timer_name)
    command = re.findall(r"^ExecStart=/usr/bin/python3 " + re.escape(SCRIPT) + r" (\S+) (\S+)$", service, re.MULTILINE)
    intervals = re.findall(r"^OnUnitActiveSec=([0-9]{1,5})min$", timer, re.MULTILINE)
    handlers = re.findall(r"^OnFailure=(\S+)$", service, re.MULTILINE)
    if len(command) != 1 or len(intervals) != 1 or len(handlers) > 1:
        raise ValueError("Select a complete generated SMART service and timer")
    device, kind = command[0]
    entry = normalize({name: {"device": device, "type": kind, "interval_minutes": int(intervals[0]),
                              "failure_unit": handlers[0] if handlers else None}})[name]
    expected = units(name, entry)
    if service.splitlines() != expected[service_name].splitlines() or timer.splitlines() != expected[timer_name].splitlines():
        raise ValueError("Unsupported or modified SMART service or timer")
    return entry


def collect(root, inventory, source, args):
    """Import selected complete policies additively without enabling monitoring."""
    if not args.storage_check:
        report_discovery(args, "SMART: select reviewed generated policies with --storage-check NAME.")
        return source
    current = selected_mapping(root, inventory, source, "storage")
    if any(key in current and not isinstance(current[key], bool) for key in ("enabled", "smartd")):
        raise ValueError("Invalid storage role policy")
    existing = current.get("health_checks", {})
    normalized = normalize(existing)
    found = {name: discover(args.storage_unit_dir, name) for name in dict.fromkeys(args.storage_check)}
    desired = {**found, **existing}
    normalize(desired)
    retained = sum(name in normalized and normalized[name] != entry for name, entry in found.items())
    report_discovery(args, f"SMART: {len(found)} saved policies discovered; {len(set(found) - set(existing))} additions; "
                     f"{retained} differing declared policies retained; no live disk checks.")
    if desired == existing:
        return source
    return replace_value(source, "storage", {"enabled": False, **current, "health_checks": desired})


def options(parser):
    """Select named policy pairs explicitly and default to workstation inventory."""
    parser.set_defaults(target="workstation")
    parser.add_argument("--storage-check", action="append", default=[], metavar="NAME")
    parser.add_argument("--storage-unit-dir", type=Path, default=Path("/etc/systemd/system"), metavar="DIR")


if __name__ == "__main__":
    run_sync(collect, options=options)
