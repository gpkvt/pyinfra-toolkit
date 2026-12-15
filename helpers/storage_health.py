# Managed by pyinfra-toolkit
"""Validate stable disk monitoring policies and read SMART health without changing drives."""

import json
import re
import subprocess
import sys

MARKER = "# Managed by pyinfra-toolkit"
SCRIPT = "/etc/pyinfra-toolkit/storage-health.py"
PREFIX = "pyinfra-storage-health-"
TYPES = {"auto", "ata", "sat", "scsi", "nvme"}


def normalize(settings):
    """Allow only explicitly selected stable whole-disk identifiers and intervals."""
    if not isinstance(settings, dict):
        raise ValueError("storage.health_checks must be a mapping")
    result = {}
    seen = set()
    for name, entry in sorted(settings.items(), key=lambda item: str(item[0])):
        if not isinstance(name, str) or not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_-]{0,63}", name):
            raise ValueError("Invalid storage health check name")
        if entry is False:
            result[name] = False
            continue
        if not isinstance(entry, dict) or set(entry) - {"device", "type", "interval_minutes", "failure_unit"}:
            raise ValueError("Unsupported storage health check policy")
        device = entry.get("device")
        if (not isinstance(device, str) or not re.fullmatch(r"/dev/disk/by-id/[A-Za-z0-9][A-Za-z0-9_.:+-]{0,250}", device)
                or re.search(r"-part[0-9]+$", device) or device in seen):
            raise ValueError("Storage health checks require distinct stable whole-disk by-id paths")
        kind = entry.get("type", "auto")
        interval = entry.get("interval_minutes", 60)
        if not isinstance(kind, str) or kind not in TYPES:
            raise ValueError("Unsupported SMART device type")
        if not isinstance(interval, int) or isinstance(interval, bool) or not 5 <= interval <= 10080:
            raise ValueError("Storage health interval must be 5–10080 minutes")
        failure = entry.get("failure_unit")
        if failure is not None and (not isinstance(failure, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.@-]{0,180}\.service", failure)
                                    or failure.startswith(PREFIX) or "@." in failure):
            raise ValueError("Storage failure handler must name an existing non-monitor service")
        seen.add(device)
        result[name] = {"device": device, "type": kind, "interval_minutes": interval, "failure_unit": failure}
    return result


def units(name, entry):
    """Render separate timer/service definitions; one failed disk cannot skip other disks."""
    service = (MARKER + "\n[Unit]\nDescription=SMART health check " + name + "\n"
               + (f"OnFailure={entry['failure_unit']}\n" if entry["failure_unit"] else "")
               + "[Service]\nType=oneshot\n"
               f"ExecStart=/usr/bin/python3 {SCRIPT} {entry['device']} {entry['type']}\n"
               "TimeoutStartSec=120\nNoNewPrivileges=true\n")
    timer = (MARKER + "\n[Unit]\nDescription=SMART health check schedule " + name + "\n"
             "[Timer]\nOnActiveSec=5min\n"
             f"OnUnitActiveSec={entry['interval_minutes']}min\n[Install]\nWantedBy=timers.target\n")
    return {PREFIX + name + ".service": service, PREFIX + name + ".timer": timer}


def check(device, kind):
    """Return 0 for confirmed health, 1 for reported failure, 2 for unavailable status."""
    try:
        result = subprocess.run(["/usr/sbin/smartctl", "-j", "-H", "-d", kind, device],
                                capture_output=True, check=False, timeout=90)
        data = json.loads(result.stdout)
        verdict = data.get("smart_status", {}).get("passed")
        # Bits 0–2 denote command/device/SMART query errors. Do not call them healthy.
        if result.returncode < 0 or result.returncode & 7:
            return 2
        if result.returncode or verdict is False:
            return 1
        return 0 if verdict is True else 2
    except (OSError, ValueError, TypeError, AttributeError, subprocess.SubprocessError):
        return 2


def main():
    """Never print raw SMART output or drive identifiers."""
    try:
        device, kind = sys.argv[1:]
        normalize({"check": {"device": device, "type": kind}})
    except ValueError:
        print("Invalid storage monitoring policy.", file=sys.stderr)
        return 2
    status = check(device, kind)
    messages = {0: "SMART health check passed.", 1: "SMART health check reported a drive problem.",
                2: "SMART health check unavailable."}
    print(messages[status], file=sys.stdout if status == 0 else sys.stderr)
    return status


if __name__ == "__main__":
    sys.exit(main())
