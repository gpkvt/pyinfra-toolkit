#!/usr/bin/env python3
"""Import reviewed non-secret audio, security, Bluetooth, login and desktop preferences."""

from pathlib import Path

from sync_common import report_discovery
from sync_inventory import read_selected_text, replace_value, run_sync, selected_mapping
from preference_discovery import add_discovery_options, discover_safe, kde_sources, discover_paired_bluetooth, warn
from helpers import kdeconnect_preferences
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


def _preference_files(args, explicit, devices):
    """Resolve explicit files and optional standard-path KDE Connect discovery."""
    automatic = getattr(args, "discover_preferences", None)
    if automatic is None:
        automatic = not (explicit or devices) or bool(getattr(args, "preference_family", []))
    files = list(args.preference_file)
    if getattr(args, "discover_kdeconnect", False):
        files.extend((family, path) for family, path in kde_sources(Path.home(), args) if family not in explicit)
    return files, discover_safe(args, explicit) if automatic else {}


def _read_preference_file(family, filename):
    """Read one selected regular file and discover only supported non-secret values."""
    path = Path(filename)
    if family not in FILES or family == "bluetooth_devices" or path.is_symlink() or not path.is_file():
        raise ValueError("Select a supported family and regular reviewed file")
    if family == "kdeconnect_plugin_settings":
        plugin, device = path.parent.name, path.parent.parent.name
        if (path.name != "config" or plugin not in kdeconnect_preferences.SCHEMAS
                or not kde_device_id(device) or any(parent.is_symlink() for parent in path.parents)):
            raise ValueError("Select an existing KDE Connect device plugin configuration")
        kde_device_paths(path.parent.parent.parent, {device: {plugin: True}})
        settings = kdeconnect_preferences.discover(plugin, read_selected_text(path))
        return {device: {plugin: settings}} if settings else {}
    if family == "kdeconnect_plugins":
        if path.name != "config" or not kde_device_id(path.parent.name) or any(parent.is_symlink() for parent in path.parents):
            raise ValueError("Select the saved config file in a KDE Connect device-ID directory")
        plugins = discover_kde_plugins(read_selected_text(path))
        return {path.parent.name: plugins} if plugins else {}
    return selected_preferences(family, read_selected_text(path))


def _merge_preference_file(state, args, family, filename):
    """Merge one reviewed file into discovery additions without overwriting."""
    values = _read_preference_file(family, filename)
    if family == "mc":
        warn(family, "close Midnight Commander before discovery; a running session may have unsaved preferences.")
    normalize({family: values})
    previous = state["additions"].get(family, {})
    if conflicts(previous, values):
        raise ValueError("Conflicting selected preference files")
    state["additions"][family] = merge_missing(previous, values)
    report_discovery(args, f"{family}: {len(values)} supported options discovered; existing values retained.")


def _merge_bluetooth_discovery(state, args, devices):
    """Merge explicitly requested paired-device preferences, never pairing secrets."""
    if getattr(args, "discover_bluetooth", False):
        values = discover_paired_bluetooth()
        state["additions"]["bluetooth_devices"] = values
        report_discovery(args, f"Bluetooth: {sum(map(len, values.values()))} paired devices discovered; no pairing keys read.")
    for adapter, device in devices:
        if device in state["additions"].get("bluetooth_devices", {}).get(adapter, {}):
            continue
        values = discover_bluetooth_device(adapter, device)
        state["additions"]["bluetooth_devices"] = merge_missing(
            state["additions"].get("bluetooth_devices", {}), values)
        report_discovery(args, "Bluetooth: selected paired device preferences discovered; no pairing keys read.")


def collect(root, inventory, source, args):
    """Discover safe saved preferences or import explicitly reviewed settings."""
    devices = getattr(args, "bluetooth_device", [])
    explicit = {family for family, _ in args.preference_file}
    files, additions = _preference_files(args, explicit, devices)
    if not files and not devices and not additions and not getattr(args, "discover_bluetooth", False):
        return source
    current = selected_mapping(root, inventory, source, "portable_preferences")
    normalize(current)
    state = {"current": current, "additions": additions}
    for family, filename in files:
        _merge_preference_file(state, args, family, filename)
    _merge_bluetooth_discovery(state, args, devices)
    if conflicts(current, state["additions"]):
        report_discovery(args, "Portable preferences: differing existing inventory declarations retained.")
    updated = merge_missing(current, {family: values for family, values in state["additions"].items() if values})
    normalize(updated)
    return replace_value(source, "portable_preferences", updated) if updated != current else source


def add_options(parser):
    """Select reviewed files or conservative standard-path discovery."""
    add_discovery_options(parser)
    parser.add_argument("--bluetooth-device", nargs=2, action="append", default=[], metavar=("ADAPTER", "DEVICE"),
                        help="Select an already paired BlueZ device by addresses")
    parser.add_argument("--preference-file", nargs=2, action="append", default=[], metavar=("FAMILY", "PATH"),
                        help="Select a reviewed file for a supported preference family")


if __name__ == "__main__":
    run_sync(collect, options=add_options)
