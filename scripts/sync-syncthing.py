#!/usr/bin/env python3
"""Import reviewed Syncthing devices and folders without secrets or runtime state."""

import http.client
import os
from pathlib import Path
import subprocess
import xml.etree.ElementTree as ET

from sync_common import contains_secret, report_discovery
from sync_inventory import assignment, configured, replace_value, run_sync
from helpers import syncthing_config as sc


def read_snapshot():
    """Read local running configuration privately; sanitize failures."""
    try:
        return sc.snapshot(sc.LocalAPI(sc.config_path()))
    except (OSError, ValueError, TypeError, KeyError, AttributeError, ET.ParseError,
            http.client.HTTPException, subprocess.SubprocessError):
        raise ValueError("Cannot read local Syncthing configuration") from None


def _export_folder(identity, record, own, peers):
    """Build one selected folder and verify its sharing peers are trusted."""
    members = sc.index(record["devices"], "deviceID")
    remote = sorted(set(members) - {own})
    if any(member.get("encryptionPassword") for member in members.values()) or any(
        peers.get(peer, {}).get("untrusted") for peer in remote
    ):
        raise ValueError("Encrypted or untrusted folder sharing must be configured manually")
    path = sc.folder_path(record["path"])
    portable = "~/" + str(path.relative_to(Path.home())) if path.is_relative_to(Path.home()) else str(path)
    definition = {"path": portable, "type": record["type"], "devices": remote}
    for key, field in sc.FOLDER_FIELDS.items():
        if key != "paused" and field in record:
            definition[key] = record[field]
    return definition, remote


def _export_device(identity, peers, own):
    """Build one selected trusted peer without copying credentials or transient state."""
    if identity == own or identity not in peers or peers[identity].get("untrusted"):
        raise ValueError("Select an existing trusted remote Syncthing device")
    record = peers[identity]
    definition = {}
    if "name" in record:
        definition["name"] = record["name"]
    values = record.get("addresses")
    if isinstance(values, list) and values and all(sc.address(value) for value in values):
        definition["addresses"] = values
    return definition


def export_selected(own, devices, folders, selected_devices, selected_folders):
    """Export only reviewed definitions; include referenced trusted peers."""
    peers = sc.index(devices, "deviceID")
    records = sc.index(folders, "id")
    result = {"devices": {}, "folders": {}}
    wanted = set(selected_devices)
    for identity in selected_folders:
        if identity not in records:
            raise ValueError("Selected Syncthing folder does not exist")
        definition, remote = _export_folder(identity, records[identity], own, peers)
        result["folders"][identity] = definition
        wanted.update(remote)
    for identity in sorted(wanted):
        result["devices"][identity] = _export_device(identity, peers, own)
    sc.normalize(result)
    if contains_secret(result):
        raise ValueError("Selected Syncthing configuration contains suspicious values; review privately")
    return resultdef collect(root, inventory, source, args):
    """Import selected sharing settings additively without enabling deployment."""
    if not args.device and not args.folder:
        report_discovery(args, "Syncthing: select reviewed device IDs or folder IDs with --device / --folder.")
        return source
    if os.getuid() == 0:
        raise ValueError("Run as the Syncthing service account, not root")
    current, _ = assignment(source, "syncthing")
    declarations = configured(root, inventory, source, "syncthing")
    if len(declarations) > 1 or (declarations and current is None):
        raise ValueError("Select the inventory declaring syncthing")
    current = {"enabled": False} if current is None else current
    if not isinstance(current, dict):
        raise ValueError("Invalid syncthing mapping")
    sc.normalize({key: current[key] for key in ("devices", "folders") if key in current})
    additions = export_selected(*read_snapshot(), args.device, args.folder)
    updated = dict(current)
    for key, values in additions.items():
        if values:
            existing = current.get(key, {})
            updated[key] = {**values, **existing}
    sc.normalize({key: updated[key] for key in ("devices", "folders") if key in updated})
    report_discovery(args, "Syncthing: imported reviewed persistent settings; existing entries retained; credentials and pause state excluded.")
    return replace_value(source, "syncthing", updated) if updated != current else source


def add_options(parser):
    """Require explicit selection of trusted sharing configuration."""
    parser.add_argument("--device", action="append", default=[], metavar="ID", help="Select a trusted remote device")
    parser.add_argument("--folder", action="append", default=[], metavar="ID", help="Select a folder and its trusted remote peers")


if __name__ == "__main__":
    run_sync(collect, options=add_options)
