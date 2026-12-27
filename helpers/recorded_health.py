"""Inspect recorded managed backup and SMART job outcomes, without running jobs."""

from pathlib import Path
import re
import subprocess

from helpers import backup_config, storage_health
from helpers.local_files import regular_bytes


def last_job_result(root, unit, definition, query, smart=False):
    """Report only retained completed job evidence; never invoke a service."""
    if regular_bytes(root / "etc/systemd/system" / unit) != definition.encode():
        return "unknown"
    properties = dict(line.split("=", 1) for line in query(
        "systemctl", "show",
        "--property=LoadState,ActiveState,Result,ExecMainCode,ExecMainStatus,ExecMainExitTimestampMonotonic,FragmentPath,NeedDaemonReload,DropInPaths",
        "--", unit
    ).splitlines() if "=" in line)
    if (properties.get("LoadState") != "loaded"
            or properties.get("ActiveState") not in {"inactive", "failed"}
            or properties.get("FragmentPath") != "/etc/systemd/system/" + unit
            or properties.get("NeedDaemonReload") != "no"
            or properties.get("DropInPaths") != ""):
        return "unknown"
    stamp = properties.get("ExecMainExitTimestampMonotonic", "")
    if not stamp.isdecimal() or int(stamp) == 0:
        return "unknown"
    if properties.get("ExecMainCode") != "1":
        return "unknown"
    result = properties.get("Result")
    status = properties.get("ExecMainStatus")
    if result == "success" and status == "0":
        return "last-run-success"
    if result == "exit-code" and status and status.isdecimal() and int(status) != 0:
        if smart and status != "1":
            return "unknown"
        return "last-run-failed"
    return "unknown"


def recorded_health(configured, root, query):
    """Inspect selected scheduled job outcomes without executing jobs."""
    rows = []
    backup = configured.get("backup")
    actions = ("backup", "maintenance", "verify-restore", "freshness")
    statuses = {action: "unknown" for action in actions}
    try:
        if isinstance(backup, dict) and backup.get("enabled") is False:
            statuses = dict.fromkeys(actions, "not-managed")
        elif isinstance(backup, dict) and backup.get("enabled") is True and backup.get("backend") == "restic":
            owner = configured.get("username")
            home = configured.get("homedir")
            if not isinstance(owner, str) or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_.-]*", owner):
                raise ValueError("Invalid owner")
            _, _, sources, _, _, _, _ = backup_config.restic_settings(backup, home)
            directory = str(Path(home) / ".config/pyinfra-restic")
            schedule, persistent, _ = backup_config.scheduled_policy(backup, sources, directory)
            _, failure = backup_config.freshness_policy(backup, schedule)
            for action in actions:
                calendar = schedule.get(action)
                if not calendar:
                    statuses[action] = "not-managed"
                    continue
                unit = f"pyinfra-restic-{owner}-{action}.service"
                definition = backup_config.schedule_units(owner, directory, action, backup_config.ScheduleOptions(calendar, persistent, failure))[unit]
                try:
                    statuses[action] = last_job_result(root, unit, definition, query)
                except (OSError, ValueError, subprocess.SubprocessError):
                    pass
    except (OSError, ValueError, subprocess.SubprocessError):
        pass
    rows.extend({"setting": "restic-" + action, "status": statuses[action]} for action in actions)

    status = "unknown"
    storage = configured.get("storage")
    try:
        if isinstance(storage, dict) and storage.get("enabled") is False:
            status = "not-managed"
        elif isinstance(storage, dict) and storage.get("enabled") is True:
            results = []
            for name, entry in storage_health.normalize(storage.get("health_checks", {})).items():
                if entry is False:
                    continue
                unit = storage_health.PREFIX + name + ".service"
                try:
                    results.append(last_job_result(root, unit, storage_health.units(name, entry)[unit], query, smart=True))
                except (OSError, ValueError, subprocess.SubprocessError):
                    results.append("unknown")
            if not results:
                status = "not-managed"
            elif "last-run-failed" in results:
                status = "last-run-failed"
            elif all(value == "last-run-success" for value in results):
                status = "last-run-success"
    except (OSError, ValueError, subprocess.SubprocessError):
        pass
    rows.append({"setting": "smart", "status": status})
    return rows
