"""Read-only comparisons for selected system and peripheral policies."""

from pathlib import Path
import re

from helpers import apt_periodic, cups_preferences, scanner_preferences, tlp_preferences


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


def scanner_current(settings, root, regular_text):
    """Compare only selected SANE client settings; never contact a scanner."""
    backends = list(settings.get("backends", []))
    net = bool(settings.get("hosts")) or "connect_timeout" in settings
    if net and "net" not in backends:
        backends.append("net")
    if backends:
        original = regular_text(root / "etc/sane.d/dll.conf", missing=True) or ""
        if scanner_preferences.append_lines(original, backends) != original:
            return False
    if net:
        original = regular_text(root / "etc/sane.d/net.conf", missing=True) or ""
        if scanner_preferences.merge_net(original, settings) != original:
            return False
    return True


def printer_current(settings, home, same_user, root, service_current, regular_text):
    """Compare CUPS lifecycle and selected local queues and saved user options."""
    state = service_current("system", "cups.service", {"enabled": True, "running": True}, root)
    if state is False:
        return False
    unknown = state is None
    if settings["queues"]:
        if root != Path("/"):
            unknown = True
        else:
            actual = cups_preferences.queue_rows(cups_preferences.read_command("lpstat", "-h", "localhost", "-v"))
            if any(actual.get(name) != uri for name, uri in settings["queues"].items()):
                return False
    if settings["options"] or settings["default"] is not None:
        if not same_user:
            unknown = True
        else:
            content = regular_text(home / ".cups/lpoptions", missing=True) or ""
            if cups_preferences.user_changes(cups_preferences.user_rows(content.splitlines()), settings):
                return False
    return None if unknown else True


def peripherals_current(desired, home, same_user, root, packages_current, service_current, regular_text):
    """Verify installed support and all explicitly selected saved configuration."""
    if not isinstance(desired, dict) or not isinstance(desired.get("enabled", False), bool):
        raise ValueError("Invalid peripherals configuration")
    if not desired.get("enabled", False):
        return None
    printing, scanning = desired.get("printing", False), desired.get("scanning", False)
    if not isinstance(printing, bool) or not isinstance(scanning, bool):
        raise ValueError("Invalid peripherals selector")
    if not printing and not scanning:
        return None
    packages = []
    cups, scanner = None, None
    if printing:
        cups = cups_preferences.normalize(desired.get("cups", {}))
        packages.extend(["cups", "cups-client", "system-config-printer"])
    if scanning:
        scanner = scanner_preferences.normalize(desired.get("scanner", {}))
        packages.extend(["sane-utils", "simple-scan"])
        if "airscan" in scanner.get("backends", []):
            packages.append("sane-airscan")
    if not packages_current(packages):
        return False
    if scanning and not scanner_current(scanner, root, regular_text):
        return False
    if printing:
        return printer_current(cups, home, same_user, root, service_current, regular_text)
    return True
