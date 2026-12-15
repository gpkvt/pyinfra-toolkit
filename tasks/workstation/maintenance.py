"""
Install opt-in workstation maintenance utilities.

Unattended upgrades are opt-in and never request an automatic reboot.
"""

from io import StringIO

from pyinfra import host
from pyinfra.operations import apt, files

config = host.data.get("maintenance", {})
if config.get("enabled", False):
    automatic = config.get("unattended_upgrades", False)
    if not isinstance(automatic, bool):
        raise ValueError("maintenance.unattended_upgrades must be a bool")
    apt.packages(
        name="Install workstation maintenance utilities",
        packages=["needrestart", "debian-goodies", "apt-file"] + (["unattended-upgrades"] if automatic else []),
        present=True,
        _sudo=True,
    )

    if automatic:
        files.put(
            name="Enable periodic unattended upgrades without automatic reboot",
            src=StringIO('APT::Periodic::Update-Package-Lists "1";\n'
                         'APT::Periodic::Unattended-Upgrade "1";\n'
                         'Unattended-Upgrade::Automatic-Reboot "false";\n'),
            dest="/etc/apt/apt.conf.d/99-pyinfra-unattended-upgrades",
            user="root", group="root", mode="0644", _sudo=True,
        )
