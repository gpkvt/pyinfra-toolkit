# pylint: disable=C0301, E0401
"""
Install WireGuard and deploy VPN interface configurations using pyinfra.

This module installs the WireGuard package and generates configuration files for each VPN interface defined in the host configuration. Private keys are retrieved from the decrypted secrets dictionary and passed securely to the Jinja2 configuration template.

Configuration:

wireguard_config (dict): Mapping of Linux interface names (1-15 characters)
    to interface settings. Each entry must contain an `interface` mapping.

wireguard_secrets (dict): Decrypted values from `secrets.wireguard`, keyed
    by interface name. Each entry requires a non-empty `privatekey` and a
    `peers` list containing peer configuration mappings.

Operations:

1. Install the WireGuard package using APT.
2. Iterate over all configured WireGuard interfaces.
3. Render a configuration file for each interface using
   `templates/wireguard.conf.j2`.
4. Deploy each generated configuration to
   `/etc/wireguard/<interface>.conf`.
5. Pass the interface configuration and corresponding private key
   to the Jinja2 template.

File permissions:

- Configuration files: root:root, mode 0640.

Notes:

- Package installation uses the system package manager.
- Configuration deployment requires sudo.
- Private keys are retrieved from decrypted secrets rather than
  being stored directly in host configuration.
- Interface names are validated before being used in destination paths.
- Each interface is configured independently and must have matching secrets.
- This module deploys WireGuard configurations but does not
  start or enable the corresponding VPN services.
"""

from pyinfra.operations import apt, files
from pyinfra import host
from helpers.wireguard_config import validated_interfaces

if not hasattr(__import__('builtins'), 'homedir'):
    from common import initialize
    initialize(host)

wireguard_secrets = secrets.get("wireguard", {})  # pylint: disable=undefined-variable
wireguard_config = host.data.get("wireguard_config", {})

interfaces = validated_interfaces(wireguard_config, wireguard_secrets)

apt.packages(
    name="Install wireguard",
    packages=[ "wireguard" ],
)

for key, vpn, interface_secrets in interfaces:
    files.template(
        name=f"Configure wireguard for {key}",
        src="templates/wireguard.conf.j2",
        dest=f"/etc/wireguard/{key}.conf",
        user="root",
        group="root",
        mode="640",
        _sudo=True,
        config=vpn,
        secrets=interface_secrets
    )
