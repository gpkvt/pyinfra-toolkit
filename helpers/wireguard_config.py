"""Shared WireGuard validation and read-only saved-configuration comparison."""

import re
import stat


def interface_entries(config):
    """Validate mapping structure and safe destination names."""
    if not isinstance(config, dict):
        raise ValueError("wireguard_config must be a mapping")
    for interface, entry in config.items():
        if (
            not isinstance(interface, str)
            or not re.fullmatch(r"[A-Za-z0-9_.-]{1,15}", interface)
            or interface in {".", ".."}
        ):
            raise ValueError(
                f"Invalid WireGuard interface name: {interface!r}; "
                "names must be 1-15 characters and contain only letters, digits, '.', '_' or '-'"
            )
        if not isinstance(entry, dict) or not isinstance(entry.get("interface"), dict):
            raise ValueError(f"WireGuard interface {interface!r} requires an 'interface' mapping")
    return config.items()


def validated_interfaces(config, secrets):
    """Require the same secret structure as deployment before rendering files."""
    if not isinstance(config, dict):
        raise ValueError("wireguard_config must be a mapping")
    if not isinstance(secrets, dict):
        raise ValueError("secrets.wireguard must be a mapping")
    result = []
    for interface, entry in interface_entries(config):
        credentials = secrets.get(interface)
        if not isinstance(credentials, dict):
            raise ValueError(f"Missing WireGuard secrets for interface {interface!r}")
        if not isinstance(credentials.get("privatekey"), str) or not credentials["privatekey"]:
            raise ValueError(f"WireGuard interface {interface!r} requires a privatekey secret")
        peers = credentials.get("peers")
        if not isinstance(peers, list) or any(not isinstance(peer, dict) for peer in peers):
            raise ValueError(f"WireGuard interface {interface!r} requires peers to be a list of mappings")
        result.append((interface, entry, credentials))
    return result


def directives(settings, allow_lists=False):
    """Mirror ordered template directives for supported scalar and list values."""
    result = []
    for key, value in settings.items():
        if not isinstance(key, str) or not re.fullmatch(r"[A-Za-z][A-Za-z0-9]*", key):
            raise ValueError("Unsupported WireGuard directive")
        values = value if allow_lists and isinstance(value, (list, tuple)) else [value]
        for item in values:
            if (not isinstance(item, (str, int)) or isinstance(item, bool)
                    or not str(item).strip() or not str(item).isprintable()):
                raise ValueError("Unsupported WireGuard directive value")
            result.append((key, str(item).strip()))
    return result


def sections(text):
    """Parse saved ordered sections without executing hook commands or reading referenced files."""
    result = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line in {"[Interface]", "[Peer]"}:
            name = line[1:-1]
            if (not result and name != "Interface") or (result and name == "Interface"):
                raise ValueError("Ambiguous WireGuard sections")
            result.append((name, []))
            continue
        key, separator, value = line.partition("=")
        if not result or not separator or not re.fullmatch(r"[A-Za-z][A-Za-z0-9]*", key.strip()):
            raise ValueError("Unsupported WireGuard configuration")
        if not value.strip():
            raise ValueError("Empty WireGuard directive")
        result[-1][1].append((key.strip(), value.strip()))
    return result


def content_current(entry, text, credentials=None):
    """Compare public directives and, only when supplied, vault private and peer values."""
    expected = directives(entry["interface"], allow_lists=True)
    if any(key.lower() == "privatekey" for key, _ in expected):
        raise ValueError("PrivateKey belongs in the encrypted vault")
    actual = sections(text)
    if not actual:
        return False
    private = [value for key, value in actual[0][1] if key == "PrivateKey"]
    public = [(key, value) for key, value in actual[0][1] if key != "PrivateKey"]
    if len(private) != 1 or public != expected:
        return False
    if credentials is None:
        return None
    private_expected = directives({"PrivateKey": credentials["privatekey"]})
    peers_expected = [("Peer", directives(peer)) for peer in credentials["peers"]]
    return private == [private_expected[0][1]] and actual[1:] == peers_expected


def metadata_current(path):
    """Match the deployment's private root-owned mode, without exposing file contents."""
    info = path.stat()
    return info.st_uid == 0 and info.st_gid == 0 and stat.S_IMODE(info.st_mode) == 0o640
