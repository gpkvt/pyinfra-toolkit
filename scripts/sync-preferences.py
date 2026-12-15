#!/usr/bin/env python3
"""Import reviewed non-secret audio, security, Bluetooth, login and desktop preferences."""

from pathlib import Path

from helpers import kdeconnect_preferences

from sync_common import report_discovery
from sync_inventory import assignment, configured, replace_value, run_sync
from helpers.portable_preferences import FILES, normalize, selected_preferences, kde_device_id, discover_kde_plugins, discover_bluetooth_device, kde_device_paths


def merge_missing(current, additions):
    """Recursively add absent values without replacing declared settings."""
    result = dict(current)
    for key, value in additions.items():
        if key not in result:
            result[key] = value
        elif isinstance(value, dict) and isinstance(result[key], dict):
            result[key] = merge_missing(result[key], value)
    return result


def conflicts(current, additions):
    """Refuse conflicting overlapping leaves; allow multiple plugin files per device."""
    for key, value in additions.items():
        if key not in current:
            continue
        previous = current[key]
        if isinstance(value, dict) and isinstance(previous, dict):
            if conflicts(previous, value):
                return True
        elif value != previous:
            return True
    return False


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
        if family == "kdeconnect_plugin_settings":
            plugin, device = path.parent.name, path.parent.parent.name
            if (path.name != "config" or plugin not in kdeconnect_preferences.SCHEMAS
                    or not kde_device_id(device) or any(parent.is_symlink() for parent in path.parents)):
                raise ValueError("Select an existing KDE Connect device plugin configuration")
            kde_device_paths(path.parent.parent.parent, {device: {plugin: True}})
            settings = kdeconnect_preferences.discover(plugin, path.read_text(encoding="utf-8"))
            values = {device: {plugin: settings}} if settings else {}
        elif family == "kdeconnect_plugins":
            if path.name != "config" or not kde_device_id(path.parent.name) or any(parent.is_symlink() for parent in path.parents):
                raise ValueError("Select the saved config file in a KDE Connect device-ID directory")
            plugins = discover_kde_plugins(path.read_text(encoding="utf-8"))
            values = {path.parent.name: plugins} if plugins else {}
        else:
            values = selected_preferences(family, path.read_text(encoding="utf-8"))
        normalize({family: values})
        previous = additions.get(family, {})
        if conflicts(previous, values):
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
