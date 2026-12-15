"""
Install local storage health inspection tools.

Optionally enable the distribution's existing smartd monitoring policy.
"""

from pyinfra import host
from pyinfra.operations import apt, systemd

config = host.data.get("storage", {})
if config.get("enabled", False):
    monitor = config.get("smartd", False)
    if not isinstance(monitor, bool):
        raise ValueError("storage.smartd must be a bool")
    apt.packages(
        name="Install storage health tools",
        packages=["smartmontools", "nvme-cli"],
        present=True,
        _sudo=True,
    )

    if monitor:
        systemd.service(name="Enable SMART disk monitoring", service="smartmontools.service",
                        enabled=True, running=True, _sudo=True)
