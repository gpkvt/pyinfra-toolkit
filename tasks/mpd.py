"""Install the opt-in MPD system daemon and/or terminal clients.

Configuration:
    mpd.server.enabled: Install and manage the system daemon (default False).
    mpd.server.music_directory: Existing readable music library (absolute path).
    mpd.server.bind_address: Explicit IP address (default 127.0.0.1).
    mpd.server.port: TCP control port (default 6600).
    mpd.server.alsa_device: ALSA playback device (default "default").
    mpd.client.enabled: Install mpc and ncmpcpp (default False).

Clients control playback on the server; no audio streaming or firewall changes
are configured. Restrict remote access to a trusted LAN or VPN.
"""

import ipaddress
import posixpath

from pyinfra import host
from pyinfra.facts.server import Command
from pyinfra.operations import apt, files, server, systemd
from pyinfra.operations.util import any_changed

from common import command_output_text
from tasks.config_preflight import mpd_mapping_errors


SOCKET_DRIFT = (
    "if systemctl is-active --quiet mpd.service && "
    "! systemctl is-active --quiet mpd.socket; then echo yes; fi"
)


def safe_value(value, key):
    """Reject values that could break MPD's quoted configuration syntax."""
    if (not isinstance(value, str) or not value or not value.isprintable()
            or '"' in value or "\\" in value):
        raise ValueError(f"mpd.server.{key} must be a non-empty, safe string")
    return value


def server_settings(config):
    """Validate settings before preparing any operations."""
    music_directory = safe_value(config.get("music_directory", "/var/lib/mpd/music"), "music_directory")
    if not posixpath.isabs(music_directory):
        raise ValueError("mpd.server.music_directory must be an absolute path")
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
        "music_directory": music_directory,
        "bind_address": str(address),
        "port": port,
        "socket_address": f"[{address}]:{port}" if address.version == 6 else f"{address}:{port}",
        "alsa_device": safe_value(config.get("alsa_device", "default"), "alsa_device"),
    }


def deploy_server(settings):
    """Keep the package's socket activation and daemon listener in agreement."""
    # Install the listener override before APT can start the packaged socket.
    listener = files.template(
        name="Configure MPD systemd socket listener",
        src="templates/mpd/socket.conf.j2",
        dest="/etc/systemd/system/mpd.socket.d/99-pyinfra.conf",
        socket_address=settings["socket_address"],
        user="root", group="root", mode="0644", _sudo=True,
    )
    configuration = files.template(
        name="Configure MPD server",
        src="templates/mpd/mpd.conf.j2", dest="/etc/pyinfra-mpd.conf",
        user="root", group="root", mode="0644", _sudo=True,
        **settings,
    )
    environment = files.template(
        name="Select managed MPD configuration",
        src="templates/mpd/mpd.env.j2", dest="/etc/default/pyinfra-mpd",
        user="root", group="root", mode="0644", _sudo=True,
    )
    service_override = files.template(
        name="Use managed configuration in the packaged MPD service",
        src="templates/mpd/service.conf.j2",
        dest="/etc/systemd/system/mpd.service.d/99-pyinfra.conf",
        user="root", group="root", mode="0644", _sudo=True,
    )
    server.shell(
        name="Reload changed MPD unit definitions",
        commands=["systemctl daemon-reload"], _sudo=True,
        _if=any_changed(listener, service_override),
    )
    apt.packages(name="Install MPD server", packages=["mpd"], no_recommends=True, _sudo=True)

    listener_changed = any_changed(listener)
    configuration_changed = any_changed(configuration, environment, service_override)

    def needs_service_stop():
        """Release listeners held by MPD before (re)starting its socket."""
        return listener_changed() or command_output_text(
            host.get_fact(Command, command=SOCKET_DRIFT)
        ).strip() == "yes"

    # Stop activation first so new requests cannot restart MPD during rebinding.
    systemd.service(
        name="Stop old MPD socket listener", service="mpd.socket",
        running=False, _sudo=True, _if=listener_changed,
    )
    systemd.service(
        name="Release MPD listener before rebinding", service="mpd.service",
        running=False, _sudo=True, _if=needs_service_stop,
    )
    systemd.service(
        name="Enable and start MPD socket", service="mpd.socket",
        enabled=True, running=True, _sudo=True,
    )
    systemd.service(
        name="Restart MPD after configuration changes", service="mpd.service",
        restarted=True, _sudo=True,
        _if=lambda: not listener_changed() and configuration_changed(),
    )
    systemd.service(
        name="Enable and start MPD server", service="mpd.service",
        enabled=True, running=True, _sudo=True,
    )


mpd_config = host.data.get("mpd", {})
if errors := mpd_mapping_errors(mpd_config):
    raise ValueError("; ".join(errors))
if mpd_config.get("server", {}).get("enabled", False):
    deploy_server(server_settings(mpd_config["server"]))
if mpd_config.get("client", {}).get("enabled", False):
    apt.packages(
        name="Install MPD clients", packages=["mpc", "ncmpcpp"],
        no_recommends=True, _sudo=True,
    )
