"""Private, additive Syncthing configuration via its granular REST API."""

from dataclasses import dataclass
import http.client
import http.client
import ipaddress
import json
import os
from pathlib import Path
import re
import ssl
import stat
import subprocess
import sys
import time
from urllib.parse import quote, urlsplit
import xml.etree.ElementTree as ET

ALPHABET = "ABCDEFGHIJKLMNOPQRSTUVWXYZ234567"
FOLDER_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,127}")
FOLDER_TYPES = {"sendreceive", "sendonly", "receiveonly"}
DEVICE_FIELDS = {"name": "name", "addresses": "addresses", "paused": "paused"}
FOLDER_FIELDS = {"label": "label", "paused": "paused", "rescan_interval": "rescanIntervalS",
                 "watcher_enabled": "fsWatcherEnabled"}


def device_id(value):
    """Validate the canonical device ID including its four check digits."""
    if not isinstance(value, str) or not re.fullmatch(r"[A-Z2-7]{7}(?:-[A-Z2-7]{7}){7}", value):
        raise ValueError("Invalid Syncthing device ID")
    digits = value.replace("-", "")
    for offset in range(0, 56, 14):
        total = 0
        for position, char in enumerate(digits[offset:offset + 13]):
            addend = ALPHABET.index(char) * (1 + position % 2)
            total += addend // 32 + addend % 32
        if digits[offset + 13] != ALPHABET[-total % 32]:
            raise ValueError("Invalid Syncthing device ID checksum")
    return value


def text(value):
    """Recognize printable, single-line configuration strings."""
    return isinstance(value, str) and len(value) <= 1024 and all(char.isprintable() for char in value)


def address(value):
    """Allow dynamic discovery or plain TCP/QUIC endpoints, never credentials."""
    if value == "dynamic":
        return True
    if not isinstance(value, str) or not re.fullmatch(r"(?:tcp|quic)://(?:[A-Za-z0-9.-]+|\[[A-Fa-f0-9:]+\]):[0-9]{1,5}", value):
        return False
    try:
        return 1 <= urlsplit(value).port <= 65535
    except (ValueError, TypeError):
        return False


def folder_path(value):
    """Use explicit absolute or portable home-relative paths, not traversal."""
    if not text(value) or not value.startswith(("/", "~/")) or ".." in Path(value).parts:
        raise ValueError("Syncthing folder requires an absolute or ~/ path")
    path = Path(value).expanduser()
    if path == Path("/") or path == Path.home():
        raise ValueError("Refusing to manage an entire root or home directory")
    return path


def _validate_device_entry(identity, entry):
    """Validate one UUID-selected remote device definition."""
    device_id(identity)
    if not isinstance(entry, dict) or set(entry) - DEVICE_FIELDS.keys():
        raise ValueError("Unsupported Syncthing device option")
    if "name" in entry and not text(entry["name"]):
        raise ValueError("Invalid Syncthing device name")
    if "paused" in entry and not isinstance(entry["paused"], bool):
        raise ValueError("Invalid Syncthing device pause setting")
    if "addresses" in entry:
        values = entry["addresses"]
        if not isinstance(values, list) or not values or not all(address(item) for item in values) or len(set(values)) != len(values):
            raise ValueError("Invalid Syncthing device addresses")


def _validate_folder_entry(identity, entry):
    """Validate one folder path, property set and selected peer list."""
    if not isinstance(identity, str) or not FOLDER_ID.fullmatch(identity) or not isinstance(entry, dict):
        raise ValueError("Invalid Syncthing folder definition")
    if set(entry) - (FOLDER_FIELDS.keys() | {"path", "type", "devices"}):
        raise ValueError("Unsupported Syncthing folder option")
    folder_path(entry.get("path"))
    if "type" in entry and (not isinstance(entry["type"], str) or entry["type"] not in FOLDER_TYPES):
        raise ValueError("Unsupported Syncthing folder type")
    if "label" in entry and not text(entry["label"]):
        raise ValueError("Invalid Syncthing folder label")
    for key in ("paused", "watcher_enabled"):
        if key in entry and not isinstance(entry[key], bool):
            raise ValueError("Invalid Syncthing folder boolean")
    if "rescan_interval" in entry:
        value = entry["rescan_interval"]
        if not isinstance(value, int) or isinstance(value, bool) or not 0 <= value <= 86400:
            raise ValueError("Invalid Syncthing rescan interval")
    values = entry.get("devices", [])
    if not isinstance(values, list):
        raise ValueError("Syncthing folder devices must be a list")
    for value in values:
        device_id(value)
    if len(set(values)) != len(values):
        raise ValueError("Duplicate Syncthing folder device")


def normalize(settings):
    """Validate all selected definitions without contacting the service."""
    if not isinstance(settings, dict) or set(settings) - {"devices", "folders"}:
        raise ValueError("Invalid Syncthing sharing settings")
    devices, folders = settings.get("devices", {}), settings.get("folders", {})
    if not isinstance(devices, dict) or not isinstance(folders, dict):
        raise ValueError("Syncthing devices and folders must be mappings")
    for identity, entry in devices.items():
        _validate_device_entry(identity, entry)
    for identity, entry in folders.items():
        _validate_folder_entry(identity, entry)
    return devices, folders


def index(records, key):
    """Reject incomplete or ambiguous API records, rather than assuming absence."""
    if not isinstance(records, list):
        raise ValueError("Invalid Syncthing configuration response")
    result = {}
    for record in records:
        if not isinstance(record, dict) or not isinstance(record.get(key), str) or record[key] in result:
            raise ValueError("Invalid Syncthing configuration record")
        result[record[key]] = record
    return result


def patch(entry, actual, fields):
    """Select only explicitly requested differing properties."""
    return {remote: entry[local] for local, remote in fields.items()
            if local in entry and entry[local] != actual.get(remote)}


@dataclass
class PlanContext:
    """Live and desired Syncthing records used for a single all-before-write plan."""

    own: str
    wanted_devices: dict
    actual_devices: dict
    actual_folders: dict
    occupied: dict
    changes: list


def _plan_device(context, identity, entry):
    """Plan a remote device create or a granular changed-property patch."""
    current = context.actual_devices.get(identity)
    if current is None:
        context.changes.append(("POST", "config/devices", {
            "deviceID": identity, "introducer": False, "autoAcceptFolders": False,
            "untrusted": False, **patch(entry, {}, DEVICE_FIELDS)}))
        return
    desired = patch(entry, current, DEVICE_FIELDS)
    if desired:
        context.changes.append(("PATCH", "config/devices/" + quote(identity, safe=""), desired))


def _plan_folder(context, identity, entry):
    """Plan one folder and its peer additions, rejecting unsafe overlap/sharing."""
    current = context.actual_folders.get(identity)
    path, peers = folder_path(entry["path"]), entry.get("devices", [])
    if context.own in peers or not set(peers) <= (context.actual_devices.keys() | context.wanted_devices.keys()):
        raise ValueError("Folder references an unknown or local device")
    desired = patch(entry, current or {}, FOLDER_FIELDS)
    if current is None:
        resolved = path.resolve()
        if resolved in {Path("/"), Path.home().resolve()} or not path.is_dir() or any(
            resolved.is_relative_to(other) or other.is_relative_to(resolved)
            for other in context.occupied.values()
        ):
            raise ValueError("New Syncthing folder requires an existing nonoverlapping directory")
        context.occupied[identity] = resolved
        existing = []
        desired.update({"id": identity, "path": str(path), "type": entry.get("type", "sendreceive"),
                       "paused": entry.get("paused", True)})
    else:
        if (folder_path(current["path"]) != path or current.get("type") not in FOLDER_TYPES
                or entry.get("type", current["type"]) != current["type"]):
            raise ValueError("Existing Syncthing folder path/type differs; migrate manually")
        existing = current["devices"]
    members = index(existing, "deviceID")
    additions = [peer for peer in peers if peer not in members]
    if additions and (any(item.get("encryptionPassword") for item in existing)
                      or any(context.actual_devices.get(peer, {}).get("untrusted") for peer in additions)):
        raise ValueError("Encrypted or untrusted sharing requires manual review")
    if current is None or additions:
        desired["devices"] = existing + [{"deviceID": peer} for peer in additions]
        if context.own not in members:
            desired["devices"].append({"deviceID": context.own})
    if desired:
        context.changes.append(("POST" if current is None else "PATCH",
                                "config/folders" if current is None else "config/folders/" + quote(identity, safe=""),
                                desired))


def _plan_folders(context, folders):
    """Plan selected folders in stable identity order."""
    for identity, entry in sorted(folders.items()):
        _plan_folder(context, identity, entry)


def plan(settings, own, devices, folders):
    """Plan all changes before any write, preserving unselected devices and shares."""
    wanted_devices, wanted_folders = normalize(settings)
    device_id(own)
    actual_devices, actual_folders = index(devices, "deviceID"), index(folders, "id")
    if own not in actual_devices or own in wanted_devices:
        raise ValueError("Local Syncthing identity cannot be managed as a remote device")
    context = PlanContext(
        own, wanted_devices, actual_devices, actual_folders,
        {identity: Path(record["path"]).expanduser().resolve()
         for identity, record in actual_folders.items()}, [])
    for identity, entry in sorted(wanted_devices.items()):
        _plan_device(context, identity, entry)
    _plan_folders(context, wanted_folders)
    return context.changes
class LocalAPI:
    """Use only the owner's local GUI; never expose keys in CLI arguments or output."""

    def __init__(self, config):
        gui = ET.fromstring(config.read_bytes()).find("gui")
        if gui is None or gui.get("enabled") != "true" or not gui.findtext("apikey"):
            raise ValueError("Syncthing GUI API is unavailable")
        endpoint = gui.findtext("address", "")
        parsed = urlsplit("//" + endpoint)
        hostname = parsed.hostname
        if hostname in {None, "0.0.0.0", "localhost"}:
            hostname = "127.0.0.1"
        elif hostname == "::":
            hostname = "::1"
        if any((parsed.username, parsed.password, parsed.path, parsed.query, parsed.fragment)):
            raise ValueError("Syncthing GUI endpoint must not contain credentials or a path")
        if not parsed.port or not ipaddress.ip_address(hostname).is_loopback:
            raise ValueError("Syncthing sharing requires a local TCP GUI endpoint")
        self.host = hostname
        self.port = parsed.port
        self.key = gui.findtext("apikey")
        self.cert = None
        if gui.get("tls") == "true":
            self.cert = ssl.PEM_cert_to_DER_cert((config.parent / "https-cert.pem").read_text(encoding="ascii"))

    def request(self, method, endpoint, data=None):
        """Pin the local HTTPS certificate before transmitting API credentials."""
        if self.cert is None:
            connection = http.client.HTTPConnection(self.host, self.port, timeout=5)
        else:
            # Trust the exact locally stored certificate, not a public CA or hostname.
            context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
            context.check_hostname = False
            context.load_verify_locations(cadata=ssl.DER_cert_to_PEM_cert(self.cert))
            connection = http.client.HTTPSConnection(self.host, self.port, timeout=5, context=context)
        try:
            connection.connect()
            if self.cert is not None and connection.sock.getpeercert(binary_form=True) != self.cert:
                raise ValueError("Syncthing HTTPS certificate differs from local certificate")
            connection.request(method, "/rest/" + endpoint, None if data is None else json.dumps(data),
                               {"X-API-Key": self.key, "Content-Type": "application/json"})
            response = connection.getresponse()
            if response.status != 200:
                raise ValueError("Syncthing API request failed")
            body = response.read(16 * 1024 * 1024 + 1)
            if len(body) > 16 * 1024 * 1024:
                raise ValueError("Syncthing response too large")
            return json.loads(body) if method == "GET" else None
        finally:
            connection.close()


def config_path():
    """Ask Syncthing for its standard config location (v2 and v1 syntax)."""
    for args in (("syncthing", "paths"), ("syncthing", "--paths")):
        result = subprocess.run(args, capture_output=True, text=True, timeout=5, check=False)
        if result.returncode == 0:
            match = re.search(r"^Configuration file:\s*\n\s*(.+)$", result.stdout, re.M)
            if match:
                path = Path(match[1].strip())
                info = path.lstat()
                if not path.is_absolute() or not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid():
                    raise ValueError("Unsafe Syncthing configuration file")
                return path
    raise ValueError("Cannot locate Syncthing configuration")


def snapshot(api):
    """Fetch only the identity and persistent device/folder records."""
    return (api.request("GET", "system/status")["myID"], api.request("GET", "config/devices"),
            api.request("GET", "config/folders"))


def reconcile(api, settings, apply=False):
    """Use granular writes only for drift; verify the resulting selected state."""
    changes = plan(settings, *snapshot(api))
    if apply and changes:
        for method, endpoint, data in changes:
            api.request(method, endpoint, data)
        if plan(settings, *snapshot(api)):
            raise ValueError("Syncthing configuration did not converge")
    return bool(changes)


def main():
    """Read private desired data from stdin and emit status only."""
    try:
        mode = sys.argv[1]
        settings = json.load(sys.stdin)
        normalize(settings)
        if mode not in {"status", "apply"}:
            raise ValueError("Invalid Syncthing configuration mode")
        # The package service may still be starting. Retry reads only, never writes.
        for attempt in range(10):
            try:
                api = LocalAPI(config_path())
                if mode == "status":
                    changed = reconcile(api, settings)
                else:
                    changed = None
                break
            except (OSError, http.client.HTTPException, subprocess.SubprocessError):
                if attempt == 9:
                    raise
                time.sleep(1)
        if mode == "apply":
            changed = reconcile(api, settings, apply=True)
        print("needed" if changed else "current")
    except (OSError, ValueError, TypeError, KeyError, IndexError, AttributeError, ET.ParseError,
            http.client.HTTPException, subprocess.SubprocessError):
        print("Syncthing configuration failed; inspect local service and selected settings privately.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
