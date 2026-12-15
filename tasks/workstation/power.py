"""
Configure a conservative laptop power-management baseline.

Power Profiles Daemon and TLP are alternatives. This task installs only the
selected manager. Optional TLP thresholds and power policies are explicit.
"""

from io import StringIO

from pyinfra import host
from pyinfra.operations import apt, files, server

from helpers.apt_state import apt_change_needed

def tlp_policy(settings):
    """Render a limited set of portable TLP settings with validated thresholds."""
    allowed = {
        "CPU_ENERGY_PERF_POLICY_ON_AC": {"performance", "balance_performance", "default", "balance_power", "power"},
        "CPU_ENERGY_PERF_POLICY_ON_BAT": {"performance", "balance_performance", "default", "balance_power", "power"},
        "CPU_BOOST_ON_AC": {0, 1},
        "CPU_BOOST_ON_BAT": {0, 1},
        "WIFI_PWR_ON_AC": {"on", "off"},
        "WIFI_PWR_ON_BAT": {"on", "off"},
    }
    if not isinstance(settings, dict):
        raise ValueError("power.tlp_settings must be a mapping")
    remaining = dict(settings)
    for battery in ("BAT0", "BAT1"):
        start, stop = f"START_CHARGE_THRESH_{battery}", f"STOP_CHARGE_THRESH_{battery}"
        if start not in settings and stop not in settings:
            continue
        low, high = remaining.pop(start, None), remaining.pop(stop, None)
        if not (all(isinstance(item, int) and not isinstance(item, bool) for item in (low, high)) and 0 <= low < high <= 100):
            raise ValueError("TLP battery thresholds require an integer start/stop pair from 0 to 100")
    for key, value in remaining.items():
        if key not in allowed or not isinstance(value, (str, int)) or isinstance(value, bool):
            raise ValueError("Unsupported TLP policy setting")
        if value not in allowed[key]:
            raise ValueError("Invalid TLP policy value")
    return "".join(f"{key}={value}\n" for key, value in sorted(settings.items()))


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
