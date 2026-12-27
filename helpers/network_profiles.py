"""NetworkManager profile normalization, non-secret discovery and keyfile creation."""

import ipaddress
import re
import shlex
import uuid

KINDS = {"802-3-ethernet": "ethernet", "802-11-wireless": "wifi", "ethernet": "ethernet", "wifi": "wifi"}
BOOLS = {"connection.autoconnect", "ipv4.ignore-auto-dns", "ipv6.ignore-auto-dns"}
LISTS = {"ipv4.dns", "ipv6.dns", "ipv4.addresses", "ipv6.addresses", "ipv4.dns-search", "ipv6.dns-search"}
METHODS = {"ipv4.method": {"auto", "manual", "disabled"}, "ipv6.method": {"auto", "manual", "disabled", "link-local"}}
FIELDS = tuple(sorted(BOOLS | LISTS | set(METHODS) | {"ipv4.gateway", "ipv6.gateway", "connection.autoconnect-priority"}))
PROFILE_MARKER = " && printf '\\nPYINFRA_NM_OK\\n'"
PROFILES_QUERY = "LC_ALL=C nmcli --terse --escape no --fields UUID,TYPE,NAME connection show"


def profile_uuid(value):
    """Require a canonical UUID; never select a connection ambiguously by its name."""
    if not isinstance(value, str) or str(uuid.UUID(value)) != value:
        raise ValueError("Invalid NetworkManager profile UUID")
    return value


def text_value(value):
    """Accept portable printable values without keyfile injection or surrounding whitespace."""
    return isinstance(value, str) and bool(value) and value == value.strip() and value.isascii() and value.isprintable() and not any(char in value for char in "\\;")


def _normalize_boolean(value):
    if not isinstance(value, bool):
        raise ValueError("Network profile boolean expected")
    return "yes" if value else "no"


def _normalize_method(key, value):
    if not isinstance(value, str) or value not in METHODS[key]:
        raise ValueError("Unsupported network address method")
    return value


def _normalize_priority(value):
    if not isinstance(value, int) or isinstance(value, bool) or not -999 <= value <= 999:
        raise ValueError("Invalid connection priority")
    return str(value)


def _normalize_list(key, value, family):
    if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
        raise ValueError("Network profile list expected")
    normalized = []
    for item in value:
        if key.endswith("dns-search"):
            if not re.fullmatch(r"~?\\.|~?[A-Za-z0-9][A-Za-z0-9.-]*", item):
                raise ValueError("Invalid DNS search domain")
            normalized.append(item)
            continue
        address = ipaddress.ip_interface(item) if key.endswith("addresses") else ipaddress.ip_address(item)
        if address.version != family:
            raise ValueError("Incorrect IP address family")
        normalized.append(str(address))
    if len(set(normalized)) != len(normalized):
        raise ValueError("Duplicate network profile entries")
    return ",".join(normalized)


def _normalize_gateway(value, family):
    if value == "":
        return ""
    if not isinstance(value, str):
        raise ValueError("Network gateway must be an IP address")
    address = ipaddress.ip_address(value)
    if address.version != family:
        raise ValueError("Incorrect gateway address family")
    return str(address)


def normalize_value(key, value):
    """Normalize supported typed properties to the nmcli input representation."""
    if key in BOOLS:
        return _normalize_boolean(value)
    if key in METHODS:
        return _normalize_method(key, value)
    if key == "connection.autoconnect-priority":
        return _normalize_priority(value)
    family = int(key[3]) if key.startswith("ipv") else 0
    if key in LISTS:
        return _normalize_list(key, value, family)
    if key in {"ipv4.gateway", "ipv6.gateway"}:
        return _normalize_gateway(value, family)
    raise ValueError("Unsupported NetworkManager property")


def _validate_profile_creation(entry, kind, values):
    """Validate Wi-Fi creation fields and manual address requirements."""
    if entry.get("create"):
        if kind == "wifi":
            ssid = entry.get("ssid")
            if not text_value(ssid) or len(ssid.encode()) > 32 or entry.get("security") not in {"wpa-psk", "sae"}:
                raise ValueError("New Wi-Fi profiles require a portable SSID and WPA-PSK or SAE")
        elif "ssid" in entry or "security" in entry:
            raise ValueError("Wi-Fi properties are not valid for Ethernet")
        for family in ("ipv4", "ipv6"):
            if values.get(f"{family}.method") == "manual" and not values.get(f"{family}.addresses"):
                raise ValueError("New manual network profiles require addresses")
    elif "ssid" in entry or "security" in entry:
        raise ValueError("SSID and security are creation-only fields")


def _normalize_profile(identity, entry):
    """Validate one UUID-selected profile and normalize its supported properties."""
    profile_uuid(identity)
    if not isinstance(entry, dict) or set(entry) - {"name", "kind", "create", "ssid", "security", "settings"}:
        raise ValueError("Invalid network profile definition")
    name, kind = entry.get("name"), entry.get("kind")
    if not text_value(name) or kind not in {"ethernet", "wifi"}:
        raise ValueError("Network profile requires a name and ethernet/wifi kind")
    if not isinstance(entry.get("create", False), bool):
        raise ValueError("Network profile create must be a bool")
    properties = entry.get("settings", {})
    if not isinstance(properties, dict) or not properties.keys() <= set(FIELDS):
        raise ValueError("Unsupported network profile settings")
    values = {key: normalize_value(key, value) for key, value in properties.items()}
    _validate_profile_creation(entry, kind, values)
    return {**entry, "settings": values}


def _validate_unique_profile_names(result):
    """Reject duplicate names only among profiles explicitly created by this task."""
    names = [entry["name"] for entry in result.values() if entry.get("create")]
    if len(set(names)) != len(names):
        raise ValueError("New NetworkManager profile names must be unique")


def normalize(settings):
    """Validate all desired profiles before reading or mutating the network manager."""
    if not isinstance(settings, dict):
        raise ValueError("network_profiles must be a mapping")
    result = {identity: _normalize_profile(identity, entry) for identity, entry in settings.items()}
    _validate_unique_profile_names(result)
    return result


def profile_rows(output):
    """Parse UUID/type/name rows; names may contain colons."""
    profiles = {}
    for line in output.splitlines():
        if not line:
            continue
        fields = line.split(":", 2)
        if len(fields) != 3:
            raise ValueError("Unexpected NetworkManager profile listing")
        identity, kind, name = fields
        profile_uuid(identity)
        if identity in profiles:
            raise ValueError("Duplicate NetworkManager UUID")
        profiles[identity] = (KINDS.get(kind, kind), name)
    return profiles


def profile_query(identity, fields=FIELDS):
    """Request only persistent, explicitly supported non-secret properties."""
    profile_uuid(identity)
    if not set(fields) <= set(FIELDS):
        raise ValueError("Unsupported NetworkManager query")
    return "LC_ALL=C " + shlex.join(["nmcli", "--terse", "--escape", "no", "--fields", ",".join(fields), "connection", "show", "uuid", identity])


def parse_properties(output, requested):
    """Require a complete reply; never confuse absent fields with empty values."""
    values = {}
    for line in output.splitlines():
        key, separator, raw = line.partition(":")
        if not separator or key not in requested or key in values:
            raise ValueError("Unexpected NetworkManager property response")
        raw = raw.strip()
        if raw == "--":
            raw = ""
        if key in LISTS:
            raw = ",".join(part.strip() for part in raw.split(",") if part.strip())
        values[key] = raw
    if set(values) != set(requested):
        raise ValueError("Incomplete NetworkManager property response")
    return values


def export_properties(values):
    """Convert supported properties to literal inventory data, omitting unsupported values."""
    result = {}
    for key, raw in values.items():
        if key in BOOLS:
            if raw not in {"yes", "no"}:
                continue
            value = raw == "yes"
        elif key in LISTS:
            value = raw.split(",") if raw else []
        elif key == "connection.autoconnect-priority":
            if not re.fullmatch(r"-?\d+", raw):
                continue
            value = int(raw)
        else:
            value = raw
        try:
            normalize_value(key, value)
        except ValueError:
            continue
        result[key] = value
    return result


def create_keyfile(identity, entry, password=None):
    """Render a new profile; Wi-Fi secrets are supplied only from the encrypted vault."""
    props = entry["settings"]
    lines = ["[connection]", f"id={entry['name']}", f"uuid={identity}", f"type={entry['kind']}",
             "autoconnect=" + ("true" if props.get("connection.autoconnect", "no") == "yes" else "false")]
    if "connection.autoconnect-priority" in props:
        lines.append("autoconnect-priority=" + props["connection.autoconnect-priority"])
    if entry["kind"] == "wifi":
        if not text_value(password) or not (8 <= len(password) <= 63 or re.fullmatch(r"[a-fA-F0-9]{64}", password)):
            raise ValueError("New Wi-Fi profile requires a supported vault passphrase")
        lines.extend(["", "[wifi]", "mode=infrastructure", f"ssid={entry['ssid']}", "", "[wifi-security]",
                      f"key-mgmt={entry['security']}", f"psk={password}"])
    else:
        lines.extend(["", "[ethernet]"])
    for family in ("ipv4", "ipv6"):
        lines.extend(["", f"[{family}]", "method=" + props.get(f"{family}.method", "auto")])
        for suffix in ("dns", "dns-search", "ignore-auto-dns", "gateway", "addresses"):
            key = f"{family}.{suffix}"
            if key not in props:
                continue
            value = props[key]
            if suffix == "addresses":
                for index, address in enumerate(filter(None, value.split(",")), 1):
                    lines.append(f"address{index}={address}")
            elif suffix in {"dns", "dns-search"}:
                lines.append(f"{suffix}=" + (value.replace(",", ";") + ";" if value else ""))
            elif suffix == "ignore-auto-dns":
                lines.append(f"{suffix}=" + ("true" if value == "yes" else "false"))
            else:
                lines.append(f"{suffix}={value}")
    return "\n".join(lines) + "\n"
