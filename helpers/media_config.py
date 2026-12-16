"""Shared Samba and MPD settings validation for deployment and discovery."""

import ipaddress
import os
import posixpath

from helpers.samba_session import settings as samba_network_settings


def samba_settings(config):
    """Validate the same public settings as the on-demand deployment."""
    upload_path = config.get("upload", {}).get("path", "/srv/samba/upload")
    download_path = config.get("download", {}).get("path", "/srv/samba/download")
    networks = config.get("allowed_networks", [])
    idle_timeout = config.get("idle_timeout", 1800)
    interface = config.get("interface", "lo")

    if (
        not isinstance(idle_timeout, int)
        or isinstance(idle_timeout, bool)
        or idle_timeout < 0
    ):
        raise ValueError("samba.idle_timeout must be a non-negative integer")
    if not isinstance(interface, str) or not interface or not all(
        character.isalnum() or character in "_.:-" for character in interface
    ):
        raise ValueError("samba.interface must be a valid Linux interface name")
    for label, path in (("upload", upload_path), ("download", download_path)):
        if not isinstance(path, str) or not os.path.isabs(path):
            raise ValueError(f"samba.{label}.path must be an absolute path")
    if upload_path == download_path:
        raise ValueError("Samba upload and download paths must be different")
    if not isinstance(networks, list) or not networks:
        raise ValueError("samba.allowed_networks must contain at least one LAN/VPN CIDR")
    try:
        networks = [str(ipaddress.ip_network(value, strict=False)) for value in networks]
    except (TypeError, ValueError) as error:
        raise ValueError(f"Invalid samba.allowed_networks entry: {error}") from error

    samba_network_settings(config, networks, idle_timeout, interface)
    return upload_path, download_path, networks, idle_timeout, interface


def safe_value(value, key):
    """Reject values that could break MPD's quoted configuration syntax."""
    if (not isinstance(value, str) or not value or not value.isprintable()
            or '"' in value or "\\" in value):
        raise ValueError(f"mpd.server.{key} must be a non-empty, safe string")
    return value


def mpd_settings(config, home):
    """Validate settings before preparing any operations."""
    mode = config.get("mode", "system")
    if mode not in ("system", "user"):
        raise ValueError("mpd.server.mode must be system or user")
    default_music = "/var/lib/mpd/music"
    if mode == "user":
        home = safe_value(home, "homedir")
        if not posixpath.isabs(home) or posixpath.normpath(home) == "/":
            raise ValueError("mpd.server.homedir must be an absolute non-root path")
        default_music = posixpath.join(home, "Music")
    music_directory = safe_value(config.get("music_directory", default_music), "music_directory")
    if not posixpath.isabs(music_directory):
        raise ValueError("mpd.server.music_directory must be an absolute path")
    manage_acl = config.get("manage_acl", False)
    if mode == "system" and manage_acl and (posixpath.normpath(music_directory) in ("/", "//")
                       or music_directory.startswith("//") or ".." in music_directory.split("/")):
        raise ValueError("mpd.server.music_directory must be a non-root absolute path without '..' for ACL management")
    bind_address = config.get("bind_address", "127.0.0.1")
    try:
        if not isinstance(bind_address, str) or "%" in bind_address:
            raise ValueError
        address = ipaddress.ip_address(bind_address)
        if address.is_unspecified or address.is_multicast:
            raise ValueError
    except ValueError as error:
        raise ValueError("mpd.server.bind_address must be a specific unicast IP address") from error
    port = config.get("port", 6600)
    if not isinstance(port, int) or isinstance(port, bool) or not 1 <= port <= 65535:
        raise ValueError("mpd.server.port must be an integer from 1 to 65535")
    return {
        "mode": mode,
        "music_directory": music_directory,
        "manage_acl": manage_acl if mode == "system" else False,
        "bind_address": str(address),
        "port": port,
        "socket_address": f"[{address}]:{port}" if address.version == 6 else f"{address}:{port}",
        "alsa_device": safe_value(config.get("alsa_device", "default"), "alsa_device"),
    }
