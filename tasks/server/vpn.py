"""Deploy and enable configured WireGuard interfaces for a server."""

import builtins

from pyinfra import host, local
from pyinfra.operations import server

from helpers.wireguard_config import validated_interfaces

if not hasattr(builtins, "secrets"):
    from common import initialize
    initialize(host)

wireguard_config = host.data.get("wireguard_config", {})
wireguard_secrets = secrets.get("wireguard", {})  # pylint: disable=undefined-variable
interfaces = validated_interfaces(wireguard_config, wireguard_secrets)
if not interfaces:
    raise ValueError("server.vpn.enabled requires wireguard_config and matching secrets.wireguard entries")

local.include("tasks/wireguard.py")
for name, _settings, _credentials in interfaces:
    server.service(
        name=f"Enable server WireGuard interface {name}",
        service=f"wg-quick@{name}",
        running=True,
        enabled=True,
        _sudo=True,
    )
