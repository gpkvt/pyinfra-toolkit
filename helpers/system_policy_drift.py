"""Read-only comparisons for selected system editor, power and maintenance settings."""

import re

from helpers import apt_periodic, tlp_preferences


def editor_current(desired, path, name, regular_text):
    """Compare one literal editor assignment, without parsing unrelated variables."""
    if not isinstance(desired, str) or not re.fullmatch(r"[a-zA-Z0-9_.+-]+", desired):
        raise ValueError("Invalid editor")
    values = []
    for line in (regular_text(path, missing=True) or "").splitlines():
        stripped = line.strip()
        if not re.match(r"(?:export\s+)?" + name + r"(?=\s|=|$)", stripped):
            continue
        key, separator, raw = stripped.partition("=")
        if not separator or key.strip() != name:
            raise ValueError("Unsupported editor assignment")
        raw = raw.strip()
        if len(raw) >= 2 and raw[0] == raw[-1] and raw[0] in ('"', "'"):
            raw = raw[1:-1]
        if not re.fullmatch(r"[a-zA-Z0-9_./+-]+", raw):
            raise ValueError("Unsupported editor value")
        values.append(raw)
    if len(values) > 1:
        raise ValueError("Ambiguous editor assignment")
    return values == [desired]


def power_current(desired, root, installed_apt_packages, matches_text, unit_lifecycle_current):
    """Verify selected package, absence of its alternative, policy and service."""
    if not isinstance(desired.get("enabled", False), bool):
        raise ValueError("Invalid power selector")
    if not desired.get("enabled", False):
        return None
    manager = desired.get("manager", "power-profiles-daemon")
    if manager not in ("power-profiles-daemon", "tlp"):
        raise ValueError("Invalid power manager")
    policy = tlp_preferences.tlp_policy(desired.get("tlp_settings", {}))
    if policy and manager != "tlp":
        raise ValueError("TLP settings require TLP")
    conflicting = "tlp" if manager == "power-profiles-daemon" else "power-profiles-daemon"
    installed = installed_apt_packages()
    if manager not in installed or conflicting in installed:
        return False
    if policy and not matches_text(root / "etc/tlp.d/90-pyinfra-toolkit.conf", policy):
        return False
    return unit_lifecycle_current("system", manager + ".service", {"enabled": True, "running": True}, root)


def maintenance_current(desired, root, apt_current, matches_text):
    """Check all requested utilities and the optional managed upgrade policy."""
    if not isinstance(desired.get("enabled", False), bool):
        raise ValueError("Invalid maintenance selector")
    if not desired.get("enabled", False):
        return None
    automatic = desired.get("unattended_upgrades", False)
    if not isinstance(automatic, bool):
        raise ValueError("Invalid unattended upgrades selector")
    policy = apt_periodic.render(desired)
    packages = ["needrestart", "debian-goodies", "apt-file"]
    if automatic:
        packages.append("unattended-upgrades")
    if not apt_current(packages):
        return False
    return not automatic or matches_text(root / "etc/apt/apt.conf.d/99-pyinfra-unattended-upgrades", policy)
