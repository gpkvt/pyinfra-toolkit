"""
Configure a conservative laptop power-management baseline.

Power Profiles Daemon and TLP are alternatives. This task installs only the
selected manager. Optional TLP thresholds and power policies are explicit.
"""

from io import StringIO

from pyinfra import host
from pyinfra.operations import apt, files, server

from helpers.apt_state import apt_change_needed
from helpers.tlp_preferences import tlp_policy


config = host.data.get("power", {})
if config.get("enabled", False):
    manager = config.get("manager", "power-profiles-daemon")
    if manager not in ("power-profiles-daemon", "tlp"):
        raise ValueError(
            "power.manager must be "
            "'power-profiles-daemon' or 'tlp'"
        )

    policy = tlp_policy(config.get("tlp_settings", {}))
    if policy and manager != "tlp":
        raise ValueError("power.tlp_settings requires manager tlp")

    package = "power-profiles-daemon" if manager == "power-profiles-daemon" else "tlp"
    conflicting = "tlp" if manager == "power-profiles-daemon" else "power-profiles-daemon"

    apt.packages(
        name=f"Install {manager}",
        packages=[package],
        present=True,
        _sudo=True,
    )
    apt.packages(
        name=f"Remove conflicting power manager: {conflicting}",
        packages=[conflicting],
        present=False,
        _if=lambda: apt_change_needed(host, [conflicting], present=False, _sudo=True),
        _sudo=True,
    )
    if policy:
        files.put(name="Configure selected TLP power policies", src=StringIO(policy),
                  dest="/etc/tlp.d/90-pyinfra-toolkit.conf", user="root", group="root",
                  mode="0644", _sudo=True)
    server.service(
        name=f"Enable {manager}",
        service=manager,
        running=True,
        enabled=True,
        _sudo=True,
    )
