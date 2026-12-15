#!/usr/bin/env python3
"""Import reviewed non-secret audio, security, Bluetooth, login and font preferences."""

from pathlib import Path

from sync_common import report_discovery
from sync_inventory import assignment, configured, replace_value, run_sync
from helpers.portable_preferences import FILES, normalize, selected_preferences, discover_bluetooth_device


def merge_missing(current, additions):
    """Recursively add absent values without replacing declared settings."""
    result = dict(current)
    for key, value in additions.items():
        if key not in result:
            result[key] = value
        elif isinstance(value, dict) and isinstance(result[key], dict):
            result[key] = merge_missing(result[key], value)
    return result


def collect(root, inventory, source, args):
    """Import only explicitly selected regular files and supported typed settings."""
    devices = getattr(args, "bluetooth_device", [])
    if not args.preference_file and not devices:
        report_discovery(args, "Portable preferences: select reviewed files using --preference-file FAMILY PATH.")
        return source
    current, _ = assignment(source, "portable_preferences")
    declarations = configured(root, inventory, source, "portable_preferences")
    if len(declarations) > 1 or (declarations and current is None):
        raise ValueError("Select the inventory declaring portable_preferences")
    current = {} if current is None else current
    normalize(current)
    additions = {}
    for family, filename in args.preference_file:
        path = Path(filename)
        if family not in FILES or family == "bluetooth_devices" or path.is_symlink() or not path.is_file():
            raise ValueError("Select a supported family and regular reviewed file")
        values = selected_preferences(family, path.read_text(encoding="utf-8"))
        normalize({family: values})
        previous = additions.get(family, {})
        if any(key in previous and previous[key] != value for key, value in values.items()):
            raise ValueError("Conflicting selected preference files")
        additions[family] = merge_missing(previous, values)
        report_discovery(args, f"{family}: {len(values)} supported options discovered; existing values retained.")
    for adapter, device in devices:
        values = discover_bluetooth_device(adapter, device)
        additions["bluetooth_devices"] = merge_missing(additions.get("bluetooth_devices", {}), values)
        report_discovery(args, "Bluetooth: selected paired device preferences discovered; no pairing keys read.")
    updated = merge_missing(current, {family: values for family, values in additions.items() if values})
    normalize(updated)
    return replace_value(source, "portable_preferences", updated) if updated != current else source


def add_options(parser):
    """Select reviewed configuration files, never whole profile directories."""
    parser.add_argument("--bluetooth-device", nargs=2, action="append", default=[], metavar=("ADAPTER", "DEVICE"),
                        help="Select an already paired BlueZ device by addresses")
    parser.add_argument("--preference-file", nargs=2, action="append", default=[], metavar=("FAMILY", "PATH"),
                        help="Select a reviewed file for a supported preference family")


if __name__ == "__main__":
    run_sync(collect, options=add_options)
