"""Validate WireGuard configuration and determine local network membership."""

import ipaddress
import re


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


def on_local_network(addresses, cidr):
    """Match the deployment's IPv4 membership decision without probing a network."""
    network = ipaddress.ip_network(cidr)
    return any(
        address in network
        for address in map(ipaddress.ip_address, addresses)
        if not address.is_loopback and not address.is_link_local and not address.is_unspecified
    )
