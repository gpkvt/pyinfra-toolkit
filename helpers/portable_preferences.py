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
from helpers import fontconfig_preferences, kdeconnect_preferences

MARKER = "# Managed by pyinfra-toolkit"
# Dedicated files and existing files have different ownership/update rules.
FILES = {
    "pipewire": ("user", ".config/pipewire/pipewire.conf.d/90-pyinfra-toolkit.conf", "spa"),
    "wireplumber": ("user", ".config/wireplumber/wireplumber.conf.d/90-pyinfra-toolkit.conf", "spa"),
    "bluetooth": ("system", "/etc/bluetooth/main.conf", "ini"),
    "bluetooth_devices": ("system", "/org/bluez", "dbus"),
    "grub": ("system", "/etc/default/grub.d/90-pyinfra-toolkit.cfg", "grub"),
    "sshd": ("system", "/etc/ssh/sshd_config.d/00-pyinfra-toolkit.conf", "ssh"),
    "pam_limits": ("system", "/etc/security/limits.d/90-pyinfra-toolkit.conf", "limits"),
    "gpg": ("user", ".gnupg/gpg.conf", "gpg"),
    "gpg_agent": ("user", ".gnupg/gpg-agent.conf", "gpg"),
    "gdm": ("system", "/etc/gdm3/custom.conf", "ini"),
    "sddm": ("system", "/etc/sddm.conf.d/90-pyinfra-toolkit.conf", "ini_dropin"),
    "greetd": ("system", "/etc/greetd/config.toml", "toml"),
    "rclone": ("user", ".config/rclone/rclone.conf", "rclone"),
    "kdeconnect": ("user", ".config/kdeconnect/config", "ini"),
    "kdeconnect_plugins": ("user", ".config/kdeconnect", "kdeconnect_plugins"),
    "kdeconnect_plugin_settings": ("user", ".config/kdeconnect", "kdeconnect_plugin_settings"),
    "fontconfig": ("user", ".config/fontconfig/conf.d/90-pyinfra-toolkit.conf", "xml"),
    "gtk3": ("user", ".config/gtk-3.0/settings.ini", "ini"),
    "gtk4": ("user", ".config/gtk-4.0/settings.ini", "ini"),
    "mc": ("user", ".config/mc/ini", "ini"),
}
SECTIONS = {"pipewire": "context.properties", "wireplumber": "wireplumber.settings"}
KEYFILE_FAMILIES = {"gtk3", "gtk4", "mc"}
GTK_OPTIONS = {
    **dict.fromkeys(("Settings.gtk-theme-name", "Settings.gtk-icon-theme-name", "Settings.gtk-font-name",
                    "Settings.gtk-cursor-theme-name"), "gtk-label"),
    "Settings.gtk-cursor-theme-size": (0, 256),
    **dict.fromkeys(("Settings.gtk-enable-animations", "Settings.gtk-cursor-blink", "Settings.gtk-overlay-scrolling"), bool),
}
SCHEMAS = {
    "gtk3": {**GTK_OPTIONS, "Settings.gtk-application-prefer-dark-theme": bool},
    "gtk4": dict(GTK_OPTIONS),
    "mc": {
        **{f"Midnight-Commander.{key}": bool for key in (
            "use_internal_edit", "use_internal_view", "auto_save_setup", "editor_fill_tabs_with_spaces",
            "editor_return_does_auto_indent", "editor_syntax_highlighting", "editor_line_state")},
        "Midnight-Commander.editor_tab_spacing": (1, 16),
        **{f"Panels.{key}": bool for key in (
            "show_dot_files", "show_backups", "show_mini_info", "mix_all_files", "kilobyte_si", "mark_moves_down")},
    },
    "pipewire": {
        "default.clock.rate": (8000, 384000),
        "default.clock.allowed-rates": "rates",
        **dict.fromkeys(("default.clock.quantum", "default.clock.min-quantum", "default.clock.max-quantum"), (16, 8192)),
        **dict.fromkeys(("clock.power-of-two-quantum", "settings.check-quantum", "settings.check-rate"), bool),
    },
    "wireplumber": {
        **dict.fromkeys((
            "bluetooth.autoswitch-to-headset-profile", "device.restore-profile", "device.restore-routes",
            "linking.allow-moving-streams", "linking.follow-default-target", "stream.restore-props",
            "stream.restore-target", "stream.restore-default-targets", "linking.pause-playback", "linking.allow-passthrough",
            "device.routes.mute-on-alsa-playback-removed", "device.routes.mute-on-bluetooth-playback-removed"), bool),
        **dict.fromkeys(("stream.default-playback-volume", "stream.default-capture-volume",
                        "device.routes.default-sink-volume", "device.routes.default-source-volume"), "volume"),
        "bluetooth.profile-preference": {"quality", "latency"},
    },
    "bluetooth": {
        "General.ControllerMode": {"dual", "bredr", "le"},
        **dict.fromkeys(("General.DiscoverableTimeout", "General.PairableTimeout"), (1, 86400)),
        "General.FastConnectable": bool, "Policy.AutoEnable": bool,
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
        **dict.fromkeys(("no-emit-version", "no-comments", "with-fingerprint"), bool),
    },
    "gpg_agent": {
        **dict.fromkeys(("default-cache-ttl", "max-cache-ttl", "default-cache-ttl-ssh", "max-cache-ttl-ssh"), (0, 86400)),
        "enable-ssh-support": bool,
    },
    "gdm": {"daemon.WaylandEnable": bool},
    "sddm": {"General.DisplayServer": {"x11", "wayland", "x11-user"}, "Theme.Current": "name",
             "General.Numlock": {"on", "off", "none"}, "General.InputMethod": {"", "qtvirtualkeyboard", "ibus", "compose"},
             "Theme.CursorTheme": "name", "Theme.CursorSize": (0, 256), "Theme.Font": "font-name",
             "Theme.EnableAvatars": bool, "X11.EnableHiDPI": bool, "Wayland.EnableHiDPI": bool},
    "greetd": {"terminal.vt": (1, 63)},
    "kdeconnect": {"General.name": "device-name", "General.customDevices": "device-addresses"},
    "fontconfig": fontconfig_preferences.SCHEMA,
}


def integer(value, low, high):
    """Distinguish booleans from numeric policy values."""
    return isinstance(value, int) and not isinstance(value, bool) and low <= value <= high


def _valid_named_value(value, rule):
    """Validate constrained portable string formats."""
    if rule == "fingerprint":
        return isinstance(value, str) and bool(re.fullmatch(r"[A-Fa-f0-9]{40}|[A-Fa-f0-9]{64}", value))
    if rule == "name":
        return isinstance(value, str) and bool(re.fullmatch(r"[A-Za-z0-9_.-]+", value))
    if rule == "gtk-label":
        pattern = r"[A-Za-z0-9][A-Za-z0-9 _.,+-]{0,127}"
        credential = r"(?i)\b(?:gh[pousr]_|github_pat_|sk-)[A-Za-z0-9_-]{8,}"
        return (isinstance(value, str) and value == value.strip()
                and bool(re.fullmatch(pattern, value)) and not re.search(credential, value))
    if rule == "device-name":
        return isinstance(value, str) and bool(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9 ._-]{0,80}", value))
    if rule == "device-addresses":
        address = r"[A-Za-z0-9][A-Za-z0-9.:-]{0,252}"
        return isinstance(value, str) and all(re.fullmatch(address, item) for item in value.split(", "))
    if rule == "volume":
        return isinstance(value, (int, float)) and not isinstance(value, bool) and 0 <= value <= 1
    if rule in ("font-name", "fonts", "font-aliases", "font-rules"):
        return fontconfig_preferences.valid(value, rule)
    return False


def valid(value, rule):
    """Accept only known portable typed values."""
    if rule is bool:
        return isinstance(value, bool)
    if isinstance(rule, tuple):
        return integer(value, *rule)
    if isinstance(rule, set):
        return isinstance(value, str) and value in rule
    if rule == "rates":
        return (isinstance(value, list) and bool(value)
                and all(integer(item, 8000, 384000) for item in value)
                and len(set(value)) == len(value))
    return _valid_named_value(value, rule)


def normalize_limits(values):
    """Validate explicit resource limits, not PAM authentication directives."""
    if not isinstance(values, dict):
        raise ValueError("PAM limits must be a mapping")
    for domain, items in values.items():
        _validate_limit_domain(domain, items)
    return values


def _validate_limit_domain(domain, items):
    """Validate one domain's requested PAM resource bounds."""
    domain_pattern = r"\*|@?[A-Za-z_][A-Za-z0-9_.-]*"
    if not isinstance(domain, str) or not re.fullmatch(domain_pattern, domain) or not isinstance(items, dict):
        raise ValueError("Invalid PAM limits domain")
    for item, bounds in items.items():
        _validate_limit_item(item, bounds)


def _validate_limit_item(item, bounds):
    """Validate one allowed PAM resource and its soft/hard bounds."""
    allowed = {"nofile", "nproc", "memlock", "core", "fsize", "stack", "as"}
    if item not in allowed or not isinstance(bounds, dict):
        raise ValueError("Unsupported PAM limit")
    if not bounds or set(bounds) - {"soft", "hard"} or not all(integer(value, 0, 2**31 - 1) for value in bounds.values()):
        raise ValueError("Invalid PAM limit bound")
    if "soft" in bounds and "hard" in bounds and bounds["soft"] > bounds["hard"]:
        raise ValueError("PAM soft limit exceeds hard limit")


def rclone_option(key, value):
    """Allow only non-secret, single-line options without credential-bearing URLs."""
    if not isinstance(value, str) or not value or not value.isprintable() or len(value) > 1024:
        return False
    if _contains_credential_option(value):
        return False
    if key in {"url", "endpoint"}:
        return _valid_rclone_endpoint(value)
    if key == "remote":
        return not any(char in value for char in "\\\\r\\n") and "://" not in value and "?" not in value and "@" not in value
    if key == "port":
        return value.isascii() and value.isdigit() and 1 <= int(value) <= 65535
    return bool(re.fullmatch(r"[A-Za-z0-9_.:@-]+", value))


def _contains_credential_option(value):
    """Reject credential-bearing options and private key material."""
    pattern = (r"(?i)(?:password|passwd|passphrase|secret|token|credential|api[_-]?key)\s*=|"
               r"-----BEGIN |(?:gh[pousr]_|github_pat_|sk-)[A-Za-z0-9_-]{8,}")
    return bool(re.search(pattern, value))


def _valid_rclone_endpoint(value):
    """Accept only HTTPS endpoints without embedded credentials or query data."""
    try:
        parsed = urlsplit(value)
        return (parsed.scheme == "https" and bool(parsed.hostname)
                and not any((parsed.username, parsed.password, parsed.query, parsed.fragment)))
    except ValueError:
        return False


def normalize_rclone(settings):
    """Validate selected backend definitions; never allow auth or token keys."""
    if not isinstance(settings, dict):
        raise ValueError("Rclone remotes must be a mapping")
    for remote, entry in settings.items():
        _validate_rclone_remote(remote, entry)
    return settings


def _validate_rclone_remote(remote, entry):
    """Validate one remote's name, backend and permitted non-secret options."""
    if not isinstance(remote, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,80}", remote):
        raise ValueError("Invalid rclone remote name")
    if remote == "DEFAULT" or not isinstance(entry, dict):
        raise ValueError("Invalid rclone remote definition")
    kind = entry.get("type")
    if not isinstance(kind, str) or kind not in RCLONE_FIELDS:
        raise ValueError("Unsupported rclone backend")
    allowed = RCLONE_FIELDS[kind] | {"type"}
    if set(entry) - allowed:
        raise ValueError("Unsupported or credential-bearing rclone option")
    if not all(rclone_option(key, value) for key, value in entry.items() if key != "type"):
        raise ValueError("Invalid rclone option")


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
        if set(entry) - (RCLONE_FIELDS[kind] | {"type", "create"}):
            raise ValueError("Unsupported or credential-bearing rclone option")
        if "create" in entry and (kind != "http" or not isinstance(entry["create"], bool)):
            raise ValueError("Explicit rclone creation is supported only for public HTTP remotes")
        if entry.get("create") and "url" not in entry:
            raise ValueError("Public HTTP remote requires a URL")
        if kind == "alias" and "remote" not in entry:
            raise ValueError("Rclone alias requires a remote path")
        if not all(rclone_option(key, value) for key, value in entry.items() if key not in {"type", "create"}):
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
    """Create opted-in public HTTP remotes; never redirect existing external remotes."""
    normalize_rclone(settings)
    parser = rclone_sections(original or "")
    updates = {}
    for remote, entry in settings.items():
        kind = entry["type"]
        exists = parser.has_section(remote)
        if exists and parser[remote].get("type") != kind:
            raise ValueError("Rclone backend differs; migrate manually")
        definition = {key: value for key, value in entry.items() if key != "create"}
        create_http = kind == "http" and entry.get("create", False) and not exists
        if kind not in {"alias", "local"} and not create_http:
            if not exists or any(parser[remote].get(key) != value for key, value in definition.items()):
                raise ValueError("Authenticated or external rclone remote requires manual setup")
            continue
        for key, value in definition.items():
            if not exists or parser[remote].get(key) != value:
                updates[f"{remote}.{key}"] = value
    if not updates:
        return original
    return "\n".join(merge_ini((original or "").splitlines(), updates)).lstrip("\n") + "\n"


KDE_PLUGIN_IDS = {
    "kdeconnect_battery", "kdeconnect_ping", "kdeconnect_findmyphone",
    "kdeconnect_notifications", "kdeconnect_mpriscontrol", "kdeconnect_clipboard",
}


def kde_device_id(value):
    """Recognize portable KDE Connect device IDs, not arbitrary paths."""
    return isinstance(value, str) and bool(re.fullmatch(r"[a-fA-F0-9]{32}|[a-fA-F0-9]{8}(?:-[a-fA-F0-9]{4}){3}-[a-fA-F0-9]{12}", value))


def normalize_kde_plugins(settings):
    """Accept only explicit booleans for selected well-known plugins."""
    if not isinstance(settings, dict):
        raise ValueError("KDE Connect plugin preferences must be a mapping")
    for device, plugins in settings.items():
        if not kde_device_id(device) or not isinstance(plugins, dict) or set(plugins) - KDE_PLUGIN_IDS:
            raise ValueError("Unsupported KDE Connect device or plugin selection")
        if not all(isinstance(value, bool) for value in plugins.values()):
            raise ValueError("KDE Connect plugin states must be booleans")
    return settings


def kde_plugin_options(plugins):
    """Convert reviewed plugin IDs to KDE's stored Enabled keys."""
    return {f"Plugins.{name}Enabled": value for name, value in plugins.items()}


def kde_review_lines(text):
    """Refuse KConfig immutable or otherwise qualified plugin directives."""
    lines = text.splitlines()
    for line in lines:
        if line.lstrip().startswith("[") and not re.fullmatch(r"\s*\[[A-Za-z0-9_-]+\]\s*", line):
            raise ValueError("Unsupported KDE Connect group header requires manual review")
        if re.match(r"\s*kdeconnect_[A-Za-z0-9_]+Enabled\[", line):
            raise ValueError("Qualified KDE Connect plugin directives require manual review")
    return lines


def discover_kde_plugins(text):
    """Import only selected known plugin flags, never device secrets."""
    schema = kde_plugin_options(dict.fromkeys(KDE_PLUGIN_IDS, False))
    _, entries = ini_positions(kde_review_lines(text), schema)
    result = {}
    for key, (_, value) in entries.items():
        if value in {"true", "false"}:
            result[key.removeprefix("Plugins.").removesuffix("Enabled")] = value == "true"
    return result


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


GRUB_ARGUMENTS = {"quiet", "splash"}
GRUB_SELECTION = "# Reviewed GRUB settings: "


def normalize_grub(options):
    """Allow only limited presentation policies, never arbitrary shell or boot arguments."""
    if not isinstance(options, dict) or set(options) - {"timeout", "timeout_style", "kernel_arguments"}:
        raise ValueError("Unsupported GRUB preference")
    if "timeout" in options and not integer(options["timeout"], 1, 120):
        raise ValueError("GRUB timeout must be between 1 and 120 seconds")
    if "timeout_style" in options and options["timeout_style"] not in ("menu", "countdown"):
        raise ValueError("GRUB menu must remain accessible")
    arguments = options.get("kernel_arguments", [])
    if not isinstance(arguments, list) or not all(isinstance(item, str) and item in GRUB_ARGUMENTS for item in arguments):
        raise ValueError("Only quiet and splash kernel arguments are supported")
    if len(set(arguments)) != len(arguments):
        raise ValueError("Duplicate GRUB kernel argument")
    return options


def render_grub(options):
    """Stage an owned shell fragment with fixed syntax and reviewed values."""
    normalize_grub(options)
    lines = [MARKER, GRUB_SELECTION + json.dumps(options, sort_keys=True, separators=(",", ":"))]
    if "timeout" in options:
        lines.append(f"GRUB_TIMEOUT={options['timeout']}")
    if "timeout_style" in options:
        lines.append(f"GRUB_TIMEOUT_STYLE={options['timeout_style']}")
    for argument in options.get("kernel_arguments", []):
        lines.extend((
            'case " ${GRUB_CMDLINE_LINUX:-} ${GRUB_CMDLINE_LINUX_DEFAULT:-} " in',
            f'    *" {argument} "*) ;;',
            '    *) GRUB_CMDLINE_LINUX_DEFAULT="${GRUB_CMDLINE_LINUX_DEFAULT:+$GRUB_CMDLINE_LINUX_DEFAULT }' + argument + '" ;;',
            "esac",
        ))
    return "\n".join(lines) + "\n"


def discover_grub(source):
    """Import only an exact toolkit-generated fragment; never execute shell configuration."""
    lines = source.splitlines()
    if len(lines) < 2 or lines[0] != MARKER or not lines[1].startswith(GRUB_SELECTION):
        raise ValueError("Only reviewed toolkit GRUB fragments can be imported")
    options = json.loads(lines[1][len(GRUB_SELECTION):])
    if render_grub(options) != source:
        raise ValueError("GRUB fragment differs from reviewed settings")
    return options


def normalize(settings):
    """Validate all desired families before any deployment read."""
    if not isinstance(settings, dict) or set(settings) - FILES.keys():
        raise ValueError("Unsupported portable_preferences family")
    for family, options in settings.items():
        if family == "grub":
            normalize_grub(options)
            continue
        if family == "bluetooth_devices":
            normalize_bluetooth_devices(options)
            continue
        if family == "rclone":
            normalize_rclone(options)
            continue
        if family == "kdeconnect_plugins":
            normalize_kde_plugins(options)
            continue
        if family == "kdeconnect_plugin_settings":
            kdeconnect_preferences.normalize(options)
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


def ini_positions(lines, desired, *, preserve_value_whitespace=False):
    """Index relevant INI sections and options, rejecting duplicate relevant entries."""
    sections = {}
    entries = {}
    section = None
    wanted_sections = {key.split(".", 1)[0] for key in desired}
    for index, line in enumerate(lines):
        match = re.fullmatch(r"\s*\[([^\[\]\r\n]+)\]\s*", line)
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
            value = raw.lstrip(" \t") if preserve_value_whitespace else raw.strip()
            entries[identity] = (index, value)
    return sections, entries


def merge_ini(lines, desired, *, preserve_value_whitespace=False):
    """Preserve unrelated entries and comments; add absent selected sections."""
    sections, entries = ini_positions(lines, desired, preserve_value_whitespace=preserve_value_whitespace)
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


def render(family, options):
    """Render a dedicated managed file; never render arbitrary program directives."""
    normalize({family: options})
    kind = FILES[family][2]
    if kind == "grub":
        return render_grub(options)
    if kind == "spa":
        return MARKER + "\n" + SECTIONS[family] + " = {\n" + "".join(
            f"    {key} = {json.dumps(value) if isinstance(value, str) else literal(value)}\n" for key, value in sorted(options.items())
        ) + "}\n"
    if kind == "ssh":
        return MARKER + "\n" + "".join(f"{key} {value}\n" for key, value in sorted(options.items()))
    if kind == "limits":
        return MARKER + "\n" + "".join(f"{domain} {bound} {item} {value}\n"
            for domain, items in sorted(options.items()) for item, bounds in sorted(items.items()) for bound, value in sorted(bounds.items()))
    if kind == "xml":
        return fontconfig_preferences.render_fonts(options)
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
    if rule == "volume":
        return float(raw)
    if rule == "rates":
        if not re.fullmatch(r"\[\s*\d+(?:\s+\d+)*\s*\]", raw):
            raise ValueError("Unsupported rate list")
        return [int(item) for item in raw[1:-1].split()]
    return raw


def typed_gtk(raw, rule):
    """Use GLib key-file boolean syntax, including numeric equivalents."""
    if rule == "gtk-label":
        return raw.replace(r"\s", " ")
    raw = raw.rstrip(" \t")
    if rule is bool:
        if raw not in {"true", "false", "1", "0"}:
            raise ValueError("Unsupported GTK boolean")
        return raw in {"true", "1"}
    if isinstance(rule, tuple) and not re.fullmatch(r"[+-]?[0-9]+", raw):
        raise ValueError("Unsupported GTK integer")
    return typed(raw, rule)


def selected_preferences(family, text):
    """Read selected supported directives, not arbitrary configuration or runtime state."""
    if family == "grub":
        return discover_grub(text)
    if family == "rclone":
        return discover_rclone(text)
    schema = SCHEMAS.get(family, {})
    kind = FILES[family][2]
    lines = text.splitlines()
    raw = {}
    if kind in {"ini", "ini_dropin", "toml"}:
        _, entries = ini_positions(lines, schema, preserve_value_whitespace=family in KEYFILE_FAMILIES)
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
        return fontconfig_preferences.discover(text)
    result = {}
    for key, value in raw.items():
        try:
            if kind == "spa" and isinstance(schema[key], set) and value.startswith('"'):
                value = json.loads(value)
            parsed = typed_gtk(value, schema[key]) if family in KEYFILE_FAMILIES else typed(value, schema[key])
        except ValueError:
            continue
        if valid(parsed, schema[key]):
            result[key] = parsed
    return result


def merge_keyfile(family, original, options):
    """Create or merge GLib key files without rewriting equivalent values."""
    normalize({family: options})
    if not options:
        return original
    previous = (original or "").splitlines()
    current = selected_preferences(family, original or "")
    changes = {key: value for key, value in options.items() if current.get(key) != value}
    if not changes:
        return original
    updated = "\n".join(merge_ini(previous, changes, preserve_value_whitespace=True)) + "\n"
    return updated if original is not None else updated.lstrip("\n")


def merge_mc(original, options, skin):
    """Keep the Solarized skin in its actual application section, not another group."""
    if not skin.startswith("/") or any(ord(char) < 32 for char in skin):
        raise ValueError("Invalid Midnight Commander skin path")
    # Earlier versions could leave a single ungrouped skin entry in an otherwise empty file.
    previous = (original or "").splitlines()
    first_section = next((index for index, line in enumerate(previous) if line.lstrip().startswith("[")), len(previous))
    ungrouped = [index for index, line in enumerate(previous[:first_section])
                 if line.strip() and not line.lstrip().startswith(("#", ";"))]
    if ungrouped:
        if len(ungrouped) != 1 or not re.fullmatch(r"\s*skin\s*=.*", previous[ungrouped[0]]):
            raise ValueError("Malformed Midnight Commander configuration requires review")
        del previous[ungrouped[0]]
        original = "\n".join(previous) + "\n"
    configured = merge_keyfile("mc", original, options)
    previous = (configured or "").splitlines()
    updated = merge_ini(previous, {"Midnight-Commander.skin": skin.replace("\\", "\\\\")})
    if updated == previous:
        return configured
    return "\n".join(updated).lstrip("\n") + "\n" if configured is None else "\n".join(updated) + "\n"


def desired_text(family, original, options):
    """Merge existing files privately or render a dedicated ownership-marked fragment."""
    if family == "kdeconnect_plugin_file":
        plugin, settings = options
        return kdeconnect_preferences.merge(plugin, original, settings)
    if family == "kdeconnect_device":
        previous = kde_review_lines(original or "")
        updated = merge_ini(previous, kde_plugin_options(options))
        if updated == previous:
            return original
        rendered = "\n".join(updated) + "\n"
        return rendered if original is not None else rendered.lstrip("\n")
    kind = FILES[family][2]
    if kind == "rclone":
        return merge_rclone(original, options)
    if family in KEYFILE_FAMILIES:
        return merge_keyfile(family, original, options)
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


def kde_device_paths(root, options):
    """Confirm existing trusted records without reading or exporting certificate values."""
    if any(parent.is_symlink() for parent in root.parents) or safe_info(root, directory=True) is None:
        raise ValueError("KDE Connect configuration directory is missing or unsafe; pair devices first")
    trusted = root / "trusted_devices"
    if safe_info(trusted) is None:
        raise ValueError("KDE Connect trusted-device registry is missing")
    with trusted.open(encoding="utf-8") as handle:
        groups = {line.strip()[1:-1] for line in handle if line.startswith("[") and line.strip().endswith("]")}
    paths = {}
    for device, plugins in options.items():
        if not plugins:
            continue
        if device not in groups or safe_info(root / device, directory=True) is None:
            raise ValueError("KDE Connect device must already be paired with a saved configuration directory")
        paths[root / device / "config"] = plugins
    return paths


def reconcile_kde_plugins(root, options, apply):
    """Preflight every selected file; never pair, contact or unpair a device."""
    if not any(options.values()):
        return False
    paths = kde_device_paths(root, options)
    changes = {path: plugins for path, plugins in paths.items() if reconcile_file(path, "kdeconnect_device", plugins)}
    if apply:
        for path, plugins in changes.items():
            reconcile_file(path, "kdeconnect_device", plugins, apply=True)
    return bool(changes)


def reconcile_kde_plugin_settings(root, options, apply=False):
    """Preflight every selected trusted device and separate plugin file."""
    devices = kde_device_paths(root, {device: plugins for device, plugins in options.items()
                                     if any(plugins.values())}) if any(any(plugins.values()) for plugins in options.values()) else {}
    changes = []
    for path in devices:
        for plugin, settings in options[path.parent.name].items():
            if settings:
                target = path.parent / plugin / "config"
                if reconcile_file(target, "kdeconnect_plugin_file", (plugin, settings)):
                    changes.append((target, (plugin, settings)))
    if apply:
        for target, settings in changes:
            reconcile_file(target, "kdeconnect_plugin_file", settings, apply=True)
    return bool(changes)


def reconcile(path, family, options, apply=False):
    """Compare privately, preserving existing mode and group; atomically update on drift."""
    normalize({family: options})
    if family == "bluetooth_devices":
        return reconcile_bluetooth_devices(options, apply)
    if family == "kdeconnect_plugins":
        return reconcile_kde_plugins(path, options, apply)
    if family == "kdeconnect_plugin_settings":
        return reconcile_kde_plugin_settings(path, options, apply)
    return reconcile_file(path, family, options, apply)


def reconcile_file(path, family, options, apply=False):
    """Apply one validated file preference, without reinterpreting a device ID."""
    for parent in path.parents:
        if parent.is_symlink():
            raise ValueError("Unsafe configuration ancestor")
    parent = safe_info(path.parent, directory=True)
    if family == "grub" and (parent is None or safe_info(path.parent.parent / "grub") is None):
        raise ValueError("Existing GRUB configuration and drop-in directory required")
    info = safe_info(path)
    original = path.read_bytes() if info else None
    text = original.decode("utf-8") if original is not None else None
    updated = merge_mc(text, options, str(path.parent / "solarized.ini")) if family == "mc" else desired_text(family, text, options)
    if updated is None or updated.encode() == original:
        return False
    if not apply:
        return True
    if parent is None:
        path.parent.mkdir(mode=0o700 if family.startswith("gpg") or family in {"rclone", "kdeconnect_device", "kdeconnect_plugin_file", "mc"} else 0o755, parents=True, exist_ok=True)
        safe_info(path.parent, directory=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, prefix=".pyinfra-settings-", delete=False) as handle:
        temporary = Path(handle.name)
        try:
            os.fchmod(handle.fileno(), stat.S_IMODE(info.st_mode) if info else (0o600 if family.startswith("gpg") or family in {"rclone", "kdeconnect_device", "kdeconnect_plugin_file", "mc"} else 0o644))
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


def target_source():
    """Bundle reviewed helper dependencies for a target without the toolkit installed."""
    source = Path(__file__).read_text(encoding="utf-8")
    modules = ("fontconfig_preferences", "kdeconnect_preferences")
    dependencies = ""
    for name in modules:
        module_source = Path(__file__).with_name(name + ".py").read_text(encoding="utf-8")
        dependencies += (f"module = types.ModuleType('helpers.{name}')\n"
                         "sys.modules[module.__name__] = module\n"
                         f"package.{name} = module\n"
                         f"exec({module_source!r}, module.__dict__)\n")
    return (
        "import sys, types\n"
        "package = types.ModuleType('helpers')\n"
        "package.__path__ = []\n"
        "sys.modules['helpers'] = package\n"
        + dependencies + f"exec({source!r})\n"
    )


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
