"""
Install opt-in workstation maintenance utilities.

Unattended upgrades are opt-in and never request an automatic reboot.
"""

from io import StringIO

from pyinfra import host
from pyinfra.operations import apt, files

from helpers.apt_periodic import render

config = host.data.get("maintenance", {})
if config.get("enabled", False):
    automatic = config.get("unattended_upgrades", False)
    if not isinstance(automatic, bool):
        raise ValueError("maintenance.unattended_upgrades must be a bool")
    periodic_config = render(config)
    apt.packages(
        name="Install workstation maintenance utilities",
        packages=["needrestart", "debian-goodies", "apt-file"] + (["unattended-upgrades"] if automatic else []),
        present=True,
        _sudo=True,
    )

    if automatic:
        files.put(
            name="Enable periodic unattended upgrades without automatic reboot",
            src=StringIO(periodic_config),
            dest="/etc/apt/apt.conf.d/99-pyinfra-unattended-upgrades",
            user="root", group="root", mode="0644", _sudo=True,
        )
