"""Validate and render selected persistent non-secret workstation and security preferences."""

import configparser
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import tempfile
from urllib.parse import urlsplit
import xml.etree.ElementTree as ET

MARKER = "# Managed by pyinfra-toolkit"
# Dedicated files and existing files have different ownership/update rules.
FILES = {
    "pipewire": ("user", ".config/pipewire/pipewire.conf.d/90-pyinfra-toolkit.conf", "spa"),
    "wireplumber": ("user", ".config/wireplumber/wireplumber.conf.d/90-pyinfra-toolkit.conf", "spa"),
    "bluetooth": ("system", "/etc/bluetooth/main.conf", "ini"),
    "bluetooth_devices": ("system", "/org/bluez", "dbus"),
    "sshd": ("system", "/etc/ssh/sshd_config.d/00-pyinfra-toolkit.conf", "ssh"),
    "pam_limits": ("system", "/etc/security/limits.d/90-pyinfra-toolkit.conf", "limits"),
    "gpg": ("user", ".gnupg/gpg.conf", "gpg"),
    "gpg_agent": ("user", ".gnupg/gpg-agent.conf", "gpg"),
    "gdm": ("system", "/etc/gdm3/custom.conf", "ini"),
    "sddm": ("system", "/etc/sddm.conf.d/90-pyinfra-toolkit.conf", "ini_dropin"),
    "greetd": ("system", "/etc/greetd/config.toml", "toml"),
    "rclone": ("user", ".config/rclone/rclone.conf", "rclone"),
    "kdeconnect": ("user", ".config/kdeconnect/config", "ini"),
    "fontconfig": ("user", ".config/fontconfig/conf.d/90-pyinfra-toolkit.conf", "xml"),
}
SECTIONS = {"pipewire": "context.properties", "wireplumber": "wireplumber.settings"}
SCHEMAS = {
    "pipewire": {
        "default.clock.rate": (8000, 384000),
        "default.clock.allowed-rates": "rates",
        "default.clock.quantum": (16, 8192),
        "default.clock.min-quantum": (16, 8192),
        "default.clock.max-quantum": (16, 8192),
    },
    "wireplumber": {
        "bluetooth.autoswitch-to-headset-profile": bool,
        "device.restore-profile": bool,
        "device.restore-routes": bool,
        "linking.allow-moving-streams": bool,
        "linking.follow-default-target": bool,
        "stream.restore-props": bool,
        "stream.restore-target": bool,
    },
    "bluetooth": {
        "General.ControllerMode": {"dual", "bredr", "le"},
        "General.DiscoverableTimeout": (1, 86400),
        "General.PairableTimeout": (1, 86400),
        "General.FastConnectable": bool,
        "Policy.AutoEnable": bool,
    },
    "sshd": {
        "PermitRootLogin": {"no", "prohibit-password", "forced-commands-only"},
        "PasswordAuthentication": {"no"},
        "KbdInteractiveAuthentication": {"no"},
        "PubkeyAuthentication": {"yes"},
        "PermitEmptyPasswords": {"no"},
        "X11Forwarding": {"no"},
        "AllowTcpForwarding": {"no", "local", "remote", "yes"},
        "MaxAuthTries": (1, 20),
        "LoginGraceTime": (1, 600),
        "ClientAliveInterval": (0, 86400),
        "ClientAliveCountMax": (0, 100),
        "Port": (1, 65535),
    },
    "gpg": {
        "keyid-format": {"long", "0xlong"},
        "default-key": "fingerprint",
        "no-emit-version": bool,
        "no-comments": bool,
        "with-fingerprint": bool,
    },
    "gpg_agent": {
        "default-cache-ttl": (0, 86400),
        "max-cache-ttl": (0, 86400),
        "default-cache-ttl-ssh": (0, 86400),
        "max-cache-ttl-ssh": (0, 86400),
        "enable-ssh-support": bool,
    },
    "gdm": {"daemon.WaylandEnable": bool},
    "sddm": {"General.DisplayServer": {"x11", "wayland"}, "Theme.Current": "name"},
    "greetd": {"terminal.vt": (1, 63)},
    "kdeconnect": {"General.name": "device-name", "General.customDevices": "device-addresses"},
    "fontconfig": {
        "antialias": bool, "hinting": bool,
        "hintstyle": {"hintnone", "hintslight", "hintmedium", "hintfull"},
        "rgba": {"none", "rgb", "bgr", "vrgb", "vbgr"},
        "sans-serif": "fonts", "serif": "fonts", "monospace": "fonts",
    },
}


def integer(value, low, high):
    """Distinguish booleans from numeric policy values."""
    return isinstance(value, int) and not isinstance(value, bool) and low <= value <= high


def valid(value, rule):
    """Accept only known portable typed values."""
    if rule is bool:
        return isinstance(value, bool)
    if isinstance(rule, tuple):
        return integer(value, *rule)
    if isinstance(rule, set):
        return isinstance(value, str) and value in rule
    if rule == "rates":
        return isinstance(value, list) and bool(value) and all(integer(item, 8000, 384000) for item in value) and len(set(value)) == len(value)
    if rule == "fingerprint":
        return isinstance(value, str) and bool(re.fullmatch(r"[A-Fa-f0-9]{40}|[A-Fa-f0-9]{64}", value))
    if rule == "name":
        return isinstance(value, str) and bool(re.fullmatch(r"[A-Za-z0-9_.-]+", value))
    if rule == "device-name":
        return isinstance(value, str) and bool(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9 ._-]{0,80}", value))
    if rule == "device-addresses":
        return isinstance(value, str) and all(
            re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9.:-]{0,252}", item) for item in value.split(", ")
        )
    if rule == "fonts":
        return isinstance(value, list) and bool(value) and all(
            isinstance(item, str) and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9 ._+-]{0,80}", item) for item in value
        )
    return False


def normalize_limits(values):
    """Validate explicit resource limits, not PAM authentication directives."""
    if not isinstance(values, dict):
        raise ValueError("PAM limits must be a mapping")
    for domain, items in values.items():
        if not isinstance(domain, str) or not re.fullmatch(r"\*|@?[A-Za-z_][A-Za-z0-9_.-]*", domain) or not isinstance(items, dict):
            raise ValueError("Invalid PAM limits domain")
        for item, bounds in items.items():
            if item not in {"nofile", "nproc", "memlock", "core", "fsize", "stack", "as"} or not isinstance(bounds, dict):
                raise ValueError("Unsupported PAM limit")
            if not bounds or set(bounds) - {"soft", "hard"} or not all(integer(value, 0, 2**31 - 1) for value in bounds.values()):
                raise ValueError("Invalid PAM limit bound")
            if "soft" in bounds and "hard" in bounds and bounds["soft"] > bounds["hard"]:
                raise ValueError("PAM soft limit exceeds hard limit")
    return values



# Credential-bearing backends must already exist and match their declared
# endpoints: changing them could send stored credentials to another server.
RCLONE_FIELDS = {
    "alias": {"remote"}, "local": set(),
    "sftp": {"host", "user", "port"},
    "webdav": {"url", "vendor", "user"},
    "http": {"url"}, "s3": {"provider", "region", "endpoint"},
    "drive": {"scope"}, "crypt": {"remote"},
}


def rclone_option(key, value):
    """Allow only non-secret, single-line options without credential-bearing URLs."""
    if not isinstance(value, str) or not value or not value.isprintable() or len(value) > 1024:
        return False
    if re.search(r"(?i)(?:password|passwd|passphrase|secret|token|credential|api[_-]?key)\s*=|"
                 r"-----BEGIN |(?:gh[pousr]_|github_pat_|sk-)[A-Za-z0-9_-]{8,}", value):
        return False
    if key in {"url", "endpoint"}:
        try:
            parsed = urlsplit(value)
            return (parsed.scheme == "https" and bool(parsed.hostname) and not any(
                (parsed.username, parsed.password, parsed.query, parsed.fragment)))
        except ValueError:
            return False
    if key == "remote":
        return not any(char in value for char in "\\\r\n") and "://" not in value and "?" not in value and "@" not in value
    if key == "port":
        return value.isascii() and value.isdigit() and 1 <= int(value) <= 65535
    return bool(re.fullmatch(r"[A-Za-z0-9_.:@-]+", value))


def normalize_rclone(settings):
    """Validate selected backend definitions; never allow auth or token keys."""
    if not isinstance(settings, dict):
        raise ValueError("Rclone remotes must be a mapping")
    for remote, entry in settings.items():
        if not isinstance(remote, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,80}", remote):
            raise ValueError("Invalid rclone remote name")
        if remote == "DEFAULT" or not isinstance(entry, dict):
            raise ValueError("Invalid rclone remote definition")
        kind = entry.get("type")
        if not isinstance(kind, str) or kind not in RCLONE_FIELDS:
            raise ValueError("Unsupported rclone backend")
        if set(entry) - (RCLONE_FIELDS[kind] | {"type"}):
            raise ValueError("Unsupported or credential-bearing rclone option")
        if kind == "alias" and "remote" not in entry:
            raise ValueError("Rclone alias requires a remote path")
        if not all(rclone_option(key, value) for key, value in entry.items() if key != "type"):
            raise ValueError("Invalid rclone option")
    return settings


def rclone_sections(text):
    """Parse only plaintext INI, rejecting duplicate sections and inherited defaults."""
    parser = configparser.ConfigParser(interpolation=None, strict=True)
    try:
        parser.read_string(text)
    except configparser.Error:
        raise ValueError("Encrypted or unsupported rclone configuration") from None
    if parser.defaults():
        raise ValueError("Unsupported rclone defaults")
    return parser


def discover_rclone(text):
    """Export allowlisted non-secret options only, never raw authenticated config."""
    parser = rclone_sections(text)
    found = {}
    for remote in parser.sections():
        kind = parser[remote].get("type")
        if kind not in RCLONE_FIELDS:
            continue
        entry = {"type": kind}
        for key in RCLONE_FIELDS[kind]:
            value = parser[remote].get(key)
            if value is not None and rclone_option(key, value):
                entry[key] = value
        try:
            normalize_rclone({remote: entry})
        except ValueError:
            continue
        found[remote] = entry
    return found


def merge_rclone(original, settings):
    """Only add/change credential-free aliases and local remotes; verify other backends."""
    normalize_rclone(settings)
    parser = rclone_sections(original or "")
    updates = {}
    for remote, entry in settings.items():
        kind = entry["type"]
        exists = parser.has_section(remote)
        if exists and parser[remote].get("type") != kind:
            raise ValueError("Rclone backend differs; migrate manually")
        if kind not in {"alias", "local"}:
            if not exists or any(parser[remote].get(key) != value for key, value in entry.items()):
                raise ValueError("Authenticated or external rclone remote requires manual setup")
            continue
        for key, value in entry.items():
            if not exists or parser[remote].get(key) != value:
                updates[f"{remote}.{key}"] = value
    if not updates:
        return original
    return "\n".join(merge_ini((original or "").splitlines(), updates)).lstrip("\n") + "\n"


BLUETOOTH_ADDRESS = re.compile(r"(?:[0-9A-F]{2}:){5}[0-9A-F]{2}")
BLUETOOTH_PROPERTIES = {"Alias": "s", "Trusted": "b"}


def normalize_bluetooth_devices(settings):
    """Validate explicit adapter/device address mappings; no pairing credentials."""
    if not isinstance(settings, dict):
        raise ValueError("Bluetooth devices must be a mapping")
    for adapter, devices in settings.items():
        if not isinstance(adapter, str) or not BLUETOOTH_ADDRESS.fullmatch(adapter) or not isinstance(devices, dict):
            raise ValueError("Invalid Bluetooth adapter selection")
        for device, options in devices.items():
            if not isinstance(device, str) or not BLUETOOTH_ADDRESS.fullmatch(device):
                raise ValueError("Invalid Bluetooth device selection")
            if not isinstance(options, dict) or set(options) - BLUETOOTH_PROPERTIES.keys():
                raise ValueError("Unsupported Bluetooth device preference")
            if "Alias" in options and (not valid(options["Alias"], "device-name") or not rclone_option("remote", options["Alias"])):
                raise ValueError("Invalid Bluetooth device alias")
            if "Trusted" in options and not isinstance(options["Trusted"], bool):
                raise ValueError("Bluetooth trust must be an explicit boolean")
    return settings


def bluez_call(*args):
    """Use the running system bus service only; do not activate or start BlueZ."""
    try:
        return subprocess.run(
            ["/usr/bin/busctl", "--system", "--auto-start=no", "--timeout=10s", "--json=short",
             "call", "org.bluez", *args],
            check=True, capture_output=True, text=True, timeout=15, stdin=subprocess.DEVNULL,
        ).stdout
    except (OSError, subprocess.SubprocessError):
        raise ValueError("Cannot safely query or change BlueZ device preferences") from None


def bluez_objects():
    """Read ObjectManager state without querying pairing files or scanning."""
    payload = json.loads(bluez_call("/", "org.freedesktop.DBus.ObjectManager", "GetManagedObjects"))
    if not isinstance(payload, dict) or payload.get("type") != "a{oa{sa{sv}}}":
        raise ValueError("Unsupported BlueZ object response")
    data = payload.get("data")
    if not isinstance(data, list) or len(data) != 1 or not isinstance(data[0], dict):
        raise ValueError("Unsupported BlueZ object response")
    return data[0]


def bluez_value(properties, name, signature):
    """Validate the typed scalar returned by busctl."""
    entry = properties.get(name)
    if not isinstance(entry, dict) or entry.get("type") != signature:
        raise ValueError("Missing or invalid BlueZ property")
    value = entry.get("data")
    if not isinstance(value, bool if signature == "b" else str):
        raise ValueError("Invalid BlueZ property type")
    return value


def paired_bluez_device(objects, adapter, device):
    """Resolve a unique paired device by adapter and remote addresses."""
    matches = []
    for path, interfaces in objects.items():
        if not re.fullmatch(r"/org/bluez/hci[0-9]+/dev_(?:[0-9A-F]{2}_){5}[0-9A-F]{2}", path):
            continue
        properties = interfaces.get("org.bluez.Device1")
        if not isinstance(properties, dict) or bluez_value(properties, "Address", "s") != device:
            continue
        adapter_path = bluez_value(properties, "Adapter", "o")
        if adapter_path != path.rsplit("/", 1)[0]:
            raise ValueError("Inconsistent BlueZ adapter path")
        adapter_properties = objects.get(adapter_path, {}).get("org.bluez.Adapter1", {})
        if bluez_value(adapter_properties, "Address", "s") == adapter:
            matches.append((path, properties))
    if len(matches) != 1 or not bluez_value(matches[0][1], "Paired", "b"):
        raise ValueError("Bluetooth device must already be uniquely paired")
    return matches[0]


def bluetooth_plan(settings, objects):
    """Check all selected devices and properties before changing any of them."""
    normalize_bluetooth_devices(settings)
    pending = []
    for adapter, devices in settings.items():
        for device, options in devices.items():
            if not options:
                continue
            path, properties = paired_bluez_device(objects, adapter, device)
            for name, value in options.items():
                if bluez_value(properties, name, BLUETOOTH_PROPERTIES[name]) != value:
                    pending.append((path, name, value))
    return pending


def reconcile_bluetooth_devices(settings, apply=False):
    """Set only selected drifted properties; never pair, scan or connect."""
    pending = bluetooth_plan(settings, bluez_objects())
    if not apply or not pending:
        return bool(pending)
    for path, name, value in pending:
        bluez_call(path, "org.freedesktop.DBus.Properties", "Set", "ssv", "org.bluez.Device1",
                   name, BLUETOOTH_PROPERTIES[name], literal(value))
    if bluetooth_plan(settings, bluez_objects()):
        raise ValueError("Bluetooth device changes could not be verified")
    return True


def discover_bluetooth_device(adapter, device):
    """Read only explicitly selected paired device preferences."""
    normalize_bluetooth_devices({adapter: {device: {}}})
    _, properties = paired_bluez_device(bluez_objects(), adapter, device)
    values = {name: bluez_value(properties, name, signature) for name, signature in BLUETOOTH_PROPERTIES.items()}
    return normalize_bluetooth_devices({adapter: {device: values}})


def normalize(settings):
    """Validate all desired families before any deployment read."""
    if not isinstance(settings, dict) or set(settings) - FILES.keys():
        raise ValueError("Unsupported portable_preferences family")
    for family, options in settings.items():
        if family == "bluetooth_devices":
            normalize_bluetooth_devices(options)
            continue
        if family == "rclone":
            normalize_rclone(options)
            continue
        if family == "pam_limits":
            normalize_limits(options)
            continue
        schema = SCHEMAS[family]
        if not isinstance(options, dict) or set(options) - schema.keys():
            raise ValueError("Unsupported portable preference")
        if not all(valid(value, schema[key]) for key, value in options.items()):
            raise ValueError("Invalid portable preference value")
        if family == "pipewire":
            if options.get("default.clock.min-quantum", 16) > options.get("default.clock.max-quantum", 8192):
                raise ValueError("PipeWire minimum quantum exceeds maximum")
            rate = options.get("default.clock.rate")
            if rate is not None and "default.clock.allowed-rates" in options and rate not in options["default.clock.allowed-rates"]:
                raise ValueError("PipeWire default rate must be in allowed rates")
    return settings


def literal(value):
    """Serialize a typed scalar without permitting syntax injection."""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, list):
        return "[ " + " ".join(map(str, value)) + " ]"
    return str(value)


def ini_positions(lines, desired):
    """Index relevant INI sections and options, rejecting duplicate relevant entries."""
    sections = {}
    entries = {}
    section = None
    wanted_sections = {key.split(".", 1)[0] for key in desired}
    for index, line in enumerate(lines):
        match = re.fullmatch(r"\s*\[([A-Za-z0-9_-]+)\]\s*", line)
        if match:
            section = match[1]
            if section in wanted_sections and section in sections:
                raise ValueError("Duplicate selected configuration section")
            sections[section] = index
            continue
        if not section or line.lstrip().startswith(("#", ";")):
            continue
        key, separator, raw = line.partition("=")
        identity = section + "." + key.strip()
        if separator and identity in desired:
            if identity in entries:
                raise ValueError("Duplicate selected configuration option")
            entries[identity] = (index, raw.strip())
    return sections, entries


def merge_ini(lines, desired):
    """Preserve unrelated entries and comments; add absent selected sections."""
    sections, entries = ini_positions(lines, desired)
    replacements = {}
    additions = {}
    for key, value in sorted(desired.items()):
        section, option = key.split(".", 1)
        rendered = literal(value)
        if key in entries:
            index, previous = entries[key]
            if previous != rendered:
                replacements[index] = f"{option}={rendered}"
        else:
            if section in sections:
                end = next((index for index in range(sections[section] + 1, len(lines))
                            if lines[index].lstrip().startswith("[")), len(lines))
                additions.setdefault(end, []).append(f"{option}={rendered}")
            else:
                additions.setdefault(section, []).append(f"{option}={rendered}")
    result = []
    for index, line in enumerate(lines):
        result.extend(additions.get(index, []))
        result.append(replacements.get(index, line))
    result.extend(additions.get(len(lines), []))
    for section in sorted(key for key in additions if isinstance(key, str)):
        result.extend(["", f"[{section}]", *additions[section]])
    return result


def gpg_entries(lines, desired):
    """Find exact selected directives without reading or displaying unrelated values."""
    entries = {}
    for index, line in enumerate(lines):
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        fields = stripped.split(None, 1)
        key = fields[0]
        if key in desired:
            if key in entries:
                raise ValueError("Duplicate selected GnuPG directive")
            entries[key] = (index, fields[1] if len(fields) == 2 else "")
    return entries


def merge_gpg(lines, desired):
    """Replace selected directives only; false removes the selected flag."""
    entries = gpg_entries(lines, desired)
    replacements = {}
    additions = []
    for key, value in sorted(desired.items()):
        rendered = None if value is False else key if value is True else f"{key} {value}"
        if key in entries:
            index, previous = entries[key]
            if rendered != (key + (" " + previous if previous else "")):
                replacements[index] = rendered
        elif rendered is not None:
            additions.append(rendered)
    return [replacements.get(index, line) for index, line in enumerate(lines)
            if replacements.get(index, line) is not None] + additions


def render_fonts(options):
    """Generate a dedicated Fontconfig XML fragment using structured XML elements."""
    root = ET.Element("fontconfig")
    attributes = {key: value for key, value in options.items() if key not in {"sans-serif", "serif", "monospace"}}
    if attributes:
        match = ET.SubElement(root, "match", {"target": "font"})
        for key, value in sorted(attributes.items()):
            edit = ET.SubElement(match, "edit", {"name": key, "mode": "assign"})
            ET.SubElement(edit, "bool" if isinstance(value, bool) else "const").text = literal(value)
    for generic in ("sans-serif", "serif", "monospace"):
        if generic in options:
            alias = ET.SubElement(root, "alias")
            ET.SubElement(alias, "family").text = generic
            preferred = ET.SubElement(alias, "prefer")
            for font in options[generic]:
                ET.SubElement(preferred, "family").text = font
    ET.indent(root, space="  ")
    return '<?xml version="1.0"?>\n<!DOCTYPE fontconfig SYSTEM "urn:fontconfig:fonts.dtd">\n<!-- Managed by pyinfra-toolkit -->\n' + ET.tostring(root, encoding="unicode") + "\n"


def render(family, options):
    """Render a dedicated managed file; never render arbitrary program directives."""
    normalize({family: options})
    kind = FILES[family][2]
    if kind == "spa":
        return MARKER + "\n" + SECTIONS[family] + " = {\n" + "".join(
            f"    {key} = {literal(value)}\n" for key, value in sorted(options.items())
        ) + "}\n"
    if kind == "ssh":
        return MARKER + "\n" + "".join(f"{key} {value}\n" for key, value in sorted(options.items()))
    if kind == "limits":
        return MARKER + "\n" + "".join(f"{domain} {bound} {item} {value}\n"
            for domain, items in sorted(options.items()) for item, bounds in sorted(items.items()) for bound, value in sorted(bounds.items()))
    if kind == "xml":
        return render_fonts(options)
    if kind == "ini_dropin":
        return MARKER + "\n" + "\n".join(merge_ini([], options)).lstrip("\n") + "\n"
    raise ValueError("Family requires a preserving merge")


def typed(raw, rule):
    """Parse reviewed configuration values; unknown or unsupported values are omitted."""
    if rule is bool:
        if raw.lower() not in {"true", "false", "yes", "no"}:
            raise ValueError("Unsupported boolean")
        return raw.lower() in {"true", "yes"}
    if isinstance(rule, tuple):
        return int(raw)
    if rule == "rates":
        if not re.fullmatch(r"\[\s*\d+(?:\s+\d+)*\s*\]", raw):
            raise ValueError("Unsupported rate list")
        return [int(item) for item in raw[1:-1].split()]
    return raw


def selected_preferences(family, text):
    """Read selected supported directives, not arbitrary configuration or runtime state."""
    if family == "rclone":
        return discover_rclone(text)
    schema = SCHEMAS.get(family, {})
    kind = FILES[family][2]
    lines = text.splitlines()
    raw = {}
    if kind in {"ini", "ini_dropin", "toml"}:
        _, entries = ini_positions(lines, schema)
        raw = {key: value for key, (_, value) in entries.items()}
    elif kind == "gpg":
        entries = gpg_entries(lines, schema)
        raw = {key: ("true" if schema[key] is bool and not value else value) for key, (_, value) in entries.items()}
    elif kind == "ssh":
        names = {key.lower(): key for key in schema}
        for line in lines:
            fields = line.strip().split(None, 1)
            if not fields or fields[0].startswith("#"):
                continue
            if fields[0].lower() == "match":
                break
            key = names.get(fields[0].lower())
            if key and len(fields) == 2:
                if key in raw:
                    raise ValueError("Duplicate SSH server directive")
                raw[key] = fields[1].split("#", 1)[0].strip()
    elif kind == "spa":
        active = False
        for line in lines:
            stripped = line.split("#", 1)[0].strip()
            if stripped == SECTIONS[family] + " = {":
                active = True
                continue
            if stripped == "}":
                active = False
                continue
            if active:
                key, separator, value = stripped.partition("=")
                key = key.strip()
                if separator and key in schema:
                    if key in raw:
                        raise ValueError("Duplicate audio setting")
                    raw[key] = value.strip()
    elif kind == "limits":
        result = {}
        for line in lines:
            fields = line.split("#", 1)[0].split()
            if len(fields) != 4:
                continue
            domain, bound, item, value = fields
            try:
                entry = {domain: {item: {bound: int(value)}}}
                normalize_limits(entry)
            except ValueError:
                continue
            target = result.setdefault(domain, {}).setdefault(item, {})
            if bound in target:
                raise ValueError("Duplicate PAM limit")
            target[bound] = int(value)
        return normalize_limits(result)
    elif kind == "xml":
        try:
            root = ET.fromstring(text)
        except ET.ParseError:
            raise ValueError("Invalid Fontconfig XML") from None
        result = {}
        for match in root.findall("match"):
            if match.attrib != {"target": "font"} or any(child.tag != "edit" for child in match):
                continue
            for edit in match:
                key = edit.get("name")
                if key in schema and edit.get("mode") == "assign" and len(edit) == 1:
                    raw[key] = edit[0].text or ""
        for alias in root.findall("alias"):
            generic = alias.findtext("family")
            if generic in {"sans-serif", "serif", "monospace"} and len(alias) == 2:
                fonts = [element.text for element in alias.findall("prefer/family")]
                if valid(fonts, "fonts"):
                    result[generic] = fonts
        for key, value in raw.items():
            parsed = typed(value, schema[key])
            if valid(parsed, schema[key]):
                result[key] = parsed
        return result
    result = {}
    for key, value in raw.items():
        try:
            parsed = typed(value, schema[key])
        except ValueError:
            continue
        if valid(parsed, schema[key]):
            result[key] = parsed
    return result


def desired_text(family, original, options):
    """Merge existing files privately or render a dedicated ownership-marked fragment."""
    kind = FILES[family][2]
    if kind == "rclone":
        return merge_rclone(original, options)
    if kind in {"ini", "toml", "gpg"}:
        if original is None and kind != "gpg":
            raise ValueError("Existing application configuration required")
        previous = (original or "").splitlines()
        updated = merge_gpg(previous, options) if kind == "gpg" else merge_ini(previous, options)
        if updated == previous:
            return original
        return "\n".join(updated) + "\n"
    wanted = render(family, options)
    if original is not None and original != wanted:
        owned = original.startswith(MARKER + "\n") or "<!-- Managed by pyinfra-toolkit -->" in original
        if not owned:
            raise ValueError("Conflicting unmanaged preference file")
    return wanted


def safe_info(path, directory=False):
    """Refuse symlinks, foreign owners, special files and hardlinked files."""
    try:
        info = path.lstat()
    except FileNotFoundError:
        return None
    correct_type = stat.S_ISDIR(info.st_mode) if directory else stat.S_ISREG(info.st_mode)
    if not correct_type or info.st_uid != os.getuid() or (not directory and info.st_nlink != 1):
        raise ValueError("Unsafe preference path")
    if directory and info.st_mode & 0o022:
        raise ValueError("Unsafe writable configuration directory")
    return info


def reconcile(path, family, options, apply=False):
    """Compare privately, preserving existing mode and group; atomically update on drift."""
    normalize({family: options})
    if family == "bluetooth_devices":
        return reconcile_bluetooth_devices(options, apply)
    for parent in path.parents:
        if parent.is_symlink():
            raise ValueError("Unsafe configuration ancestor")
    parent = safe_info(path.parent, directory=True)
    info = safe_info(path)
    original = path.read_bytes() if info else None
    updated = desired_text(family, original.decode("utf-8") if original is not None else None, options)
    if updated is None or updated.encode() == original:
        return False
    if not apply:
        return True
    if parent is None:
        path.parent.mkdir(mode=0o700 if family.startswith("gpg") or family == "rclone" else 0o755, parents=True, exist_ok=True)
        safe_info(path.parent, directory=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, prefix=".pyinfra-settings-", delete=False) as handle:
        temporary = Path(handle.name)
        try:
            os.fchmod(handle.fileno(), stat.S_IMODE(info.st_mode) if info else (0o600 if family.startswith("gpg") or family == "rclone" else 0o644))
            if info and os.fstat(handle.fileno()).st_gid != info.st_gid:
                os.fchown(handle.fileno(), -1, info.st_gid)
            handle.write(updated.encode())
            handle.flush()
            os.fsync(handle.fileno())
            if info is None:
                os.link(temporary, path)
            else:
                current = safe_info(path)
                if current is None or path.read_bytes() != original or current.st_ino != info.st_ino:
                    raise ValueError("Configuration changed during deployment")
                os.replace(temporary, path)
        finally:
            temporary.unlink(missing_ok=True)
    return True


def main():
    """Report only status; never print raw configuration or errors."""
    mode, family, filename = sys.argv[1:]
    try:
        options = json.load(sys.stdin)
        if mode not in {"status", "apply"}:
            raise ValueError("Invalid mode")
        changed = reconcile(Path(filename), family, options, apply=mode == "apply")
        print("needed" if changed else "current")
    except (OSError, ValueError, TypeError, KeyError):
        print("invalid", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
