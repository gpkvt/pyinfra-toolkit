"""Install storage health tools and opt-in SMART/NVMe checks."""

from io import StringIO
from pathlib import Path

from pyinfra import host
from pyinfra.facts.files import File, FileContents
from pyinfra.operations import apt, files, systemd
from pyinfra.operations.util import any_changed

from helpers.storage_health import MARKER, PREFIX, SCRIPT, normalize, units


def owned(path):
    """Check existing ownership before planning any writes."""
    info = host.get_fact(File, path=path, _sudo=True)
    if info is None:
        return False
    if not isinstance(info, dict) or info.get("user") != "root":
        raise ValueError("Unsafe existing storage monitoring file")
    content = host.get_fact(FileContents, path=path, _sudo=True)
    if not isinstance(content, list) or not content or content[0] != MARKER:
        raise ValueError("Refusing to overwrite an unmanaged storage monitoring file")
    return True


def prepare(settings):
    """Validate all managed destinations before package or file operations."""
    planned = {}
    if any(entry is not False for entry in settings.values()):
        owned(SCRIPT)
    for name, entry in settings.items():
        timer = PREFIX + name + ".timer"
        if entry is False:
            if owned("/etc/systemd/system/" + timer):
                planned[timer] = None
        else:
            definitions = units(name, entry)
            for unit in definitions:
                owned("/etc/systemd/system/" + unit)
            planned[timer] = definitions
    return planned


def deploy(plans):
    """Install root-owned files, reload on change and enable only the timers."""
    if any(definitions is not None for definitions in plans.values()):
        files.put(name="Install storage health checker", src=StringIO(Path("helpers/storage_health.py").read_text(encoding="utf-8")),
                  dest=SCRIPT, user="root", group="root", mode="0644", _sudo=True)
    results = {}
    for timer, definitions in plans.items():
        if definitions is not None:
            results[timer] = [
                files.put(name=f"Configure storage monitoring unit {unit}", src=StringIO(content),
                          dest="/etc/systemd/system/" + unit, user="root", group="root", mode="0644", _sudo=True)
                for unit, content in definitions.items()
            ]
    changed = [item for operations in results.values() for item in operations]
    if changed:
        systemd.daemon_reload(name="Reload changed storage monitoring units", _if=any_changed(*changed), _sudo=True)
    for timer, definitions in plans.items():
        if definitions is None:
            systemd.service(name=f"Disable storage monitoring timer {timer}", service=timer, running=False, enabled=False, _sudo=True)
        else:
            systemd.service(name=f"Enable storage monitoring timer {timer}", service=timer, running=True, enabled=True, _sudo=True)
            systemd.service(name=f"Refresh changed storage monitoring timer {timer}", service=timer, running=None,
                            restarted=True, _if=results[timer][-1].did_change, _sudo=True)


config = host.data.get("storage", {})
if config.get("enabled", False):
    monitor = config.get("smartd", False)
    if not isinstance(monitor, bool):
        raise ValueError("storage.smartd must be a bool")
    monitor_plans = prepare(normalize(config.get("health_checks", {})))
    apt.packages(
        name="Install storage health tools",
        packages=["smartmontools", "nvme-cli"],
        present=True,
        _sudo=True,
    )

    if monitor:
        systemd.service(name="Enable SMART disk monitoring", service="smartmontools.service",
                        enabled=True, running=True, _sudo=True)
    deploy(monitor_plans)
