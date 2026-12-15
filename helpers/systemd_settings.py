"""Validate and render selected non-secret systemd manager settings."""

import re

BOOL = r"(?:yes|no|true|false|on|off|0|1)"
SIZE = r"(?:[0-9]+[KMGTPE]?|infinity)"
DURATION = r"(?:[0-9]+(?:ms|s|min|h|d|w|month|y)?(?: [0-9]+(?:ms|s|min|h|d|w|month|y))*|infinity)"
HOSTS = r"(?:[A-Za-z0-9][A-Za-z0-9.:-]*(?: [A-Za-z0-9][A-Za-z0-9.:-]*)*)?"
LOGIND_ACTION = r"(?:ignore|poweroff|reboot|halt|kexec|suspend|hibernate|hybrid-sleep|suspend-then-hibernate|lock)"
SETTINGS = {
    "journald": ("Journal", {
        "Storage": r"(?:volatile|persistent|auto|none)", "Compress": BOOL,
        "SystemMaxUse": SIZE, "RuntimeMaxUse": SIZE, "MaxRetentionSec": DURATION,
    }),
    "timesyncd": ("Time", {"NTP": HOSTS, "FallbackNTP": HOSTS}),
    "sleep": ("Sleep", {
        "AllowSuspend": BOOL, "AllowHibernation": BOOL,
        "AllowSuspendThenHibernate": BOOL, "AllowHybridSleep": BOOL,
        "HibernateDelaySec": DURATION,
    }),
    "coredump": ("Coredump", {
        "Storage": r"(?:none|external|journal)", "Compress": BOOL,
        "ProcessSizeMax": SIZE, "ExternalSizeMax": SIZE, "JournalSizeMax": SIZE,
    }),
    "logind": ("Login", {
        "HandlePowerKey": LOGIND_ACTION, "HandleSuspendKey": LOGIND_ACTION,
        "HandleHibernateKey": LOGIND_ACTION, "HandleRebootKey": LOGIND_ACTION,
        "HandleLidSwitch": LOGIND_ACTION, "HandleLidSwitchExternalPower": LOGIND_ACTION,
        "HandleLidSwitchDocked": LOGIND_ACTION, "IdleAction": LOGIND_ACTION,
        "IdleActionSec": DURATION,
    }),
}


def normalize(settings):
    """Reject unknown settings and values before any deployment operations."""
    if not isinstance(settings, dict) or not settings.keys() <= SETTINGS.keys():
        raise ValueError("Unsupported systemd_settings family")
    result = {}
    for family, options in settings.items():
        allowed = SETTINGS[family][1]
        if not isinstance(options, dict) or not options.keys() <= allowed.keys():
            raise ValueError("Unsupported systemd_settings option")
        result[family] = {}
        for key, value in options.items():
            if isinstance(value, bool):
                value = "yes" if value else "no"
            elif isinstance(value, int):
                value = str(value)
            if not isinstance(value, str) or not re.fullmatch(allowed[key], value):
                raise ValueError("Invalid systemd_settings value")
            result[family][key] = value
    return result


def render(family, options):
    """Render deterministic drop-in content, including list reset semantics."""
    settings = normalize({family: options})[family]
    lines = [f"[{SETTINGS[family][0]}]"]
    for key, value in sorted(settings.items()):
        if family == "timesyncd" and value:
            lines.append(f"{key}=")
        lines.append(f"{key}={value}")
    return "\n".join(lines) + "\n"


def parse_selected(family, content):
    """Read supported non-secret keys from a selected administrator file."""
    section, allowed = SETTINGS[family]
    options = {}
    active = False
    for raw in content.splitlines():
        line = raw.strip()
        if not line or line.startswith(("#", ";")):
            continue
        if line.endswith("\\"):
            raise ValueError("Continued systemd settings require manual review")
        if line.startswith("[") and line.endswith("]"):
            active = line == f"[{section}]"
            continue
        if not active:
            continue
        key, separator, value = line.partition("=")
        key, value = key.strip(), value.strip()
        if not separator:
            raise ValueError("Invalid selected systemd setting")
        if key not in allowed:
            continue
        if family == "timesyncd" and value and options.get(key):
            value = f"{options[key]} {value}"
        options[key] = value
    return normalize({family: options})[family]
