"""Deploy and enable configured WireGuard interfaces for a server."""

import re

from pyinfra import host, local
from pyinfra.operations import server

from helpers.wireguard_config import validated_interfaces

config = host.data.get("server", {}).get("vpn", {})
wireguard_config = host.data.get("wireguard_config", {})
wireguard_secrets = secrets.get("wireguard", {})  # pylint: disable=undefined-variable
interfaces = validated_interfaces(wireguard_config, wireguard_secrets)
if not interfaces:
    raise ValueError("server.vpn.enabled requires wireguard_config and matching secrets.wireguard entries")

local.include("tasks/wireguard.py")
for name, _settings, _credentials in interfaces:
    if not re.fullmatch(r"[A-Za-z0-9_=+.-]{1,15}", name):
        raise ValueError("Invalid WireGuard interface name")
    server.service(
        name=f"Enable server WireGuard interface {name}",
        service=f"wg-quick@{name}",
        running=True,
        enabled=True,
        _sudo=True,
    )
