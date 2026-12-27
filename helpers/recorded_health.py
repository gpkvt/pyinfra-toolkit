"""Inspect recorded managed backup and SMART job outcomes, without running jobs."""

from pathlib import Path
import re
import subprocess

from helpers import backup_config, storage_health
from helpers.local_files import regular_bytes


def _valid_job_properties(unit, properties):
    """Confirm retained result belongs to the exact current managed unit."""
    return (
        properties.get("LoadState") == "loaded"
        and properties.get("ActiveState") in {"inactive", "failed"}
        and properties.get("FragmentPath") == "/etc/systemd/system/" + unit
        and properties.get("NeedDaemonReload") == "no"
        and properties.get("DropInPaths") == ""
        and properties.get("ExecMainCode") == "1"
        and properties.get("ExecMainExitTimestampMonotonic", "").isdecimal()
        and int(properties.get("ExecMainExitTimestampMonotonic", "0")) > 0
    )


def _classify_job_result(properties, smart):
    """Return a fixed success/failure/unknown label for one retained job result."""
    result, status = properties.get("Result"), properties.get("ExecMainStatus")
    success = result == "success" and status == "0"
    failed = result == "exit-code" and status and status.isdecimal() and int(status) != 0
    failed = failed and (not smart or status == "1")
    return "last-run-success" if success else "last-run-failed" if failed else "unknown"


def last_job_result(root, unit, definition, query, smart=False):
    """Report only retained completed job evidence; never invoke a service."""
    if regular_bytes(root / "etc/systemd/system" / unit) != definition.encode():
        return "unknown"
    properties = dict(line.split("=", 1) for line in query(
        "systemctl", "show",
        "--property=LoadState,ActiveState,Result,ExecMainCode,ExecMainStatus,ExecMainExitTimestampMonotonic,FragmentPath,NeedDaemonReload,DropInPaths",
        "--", unit
    ).splitlines() if "=" in line)
    return _classify_job_result(properties, smart) if _valid_job_properties(unit, properties) else "unknown"


def _restic_health(configured, root, query):
    """Inspect only enabled Restic schedule units using exact current definitions."""
    backup = configured.get("backup")
    actions = ("backup", "maintenance", "verify-restore", "freshness")
    statuses = {action: "unknown" for action in actions}
    try:
        if isinstance(backup, dict) and backup.get("enabled") is False:
            statuses = dict.fromkeys(actions, "not-managed")
        elif isinstance(backup, dict) and backup.get("enabled") is True and backup.get("backend") == "restic":
            owner, home = configured.get("username"), configured.get("homedir")
            if not isinstance(owner, str) or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_.-]*", owner):
                raise ValueError("Invalid owner")
            _, _, sources, _, _, _, _ = backup_config.restic_settings(backup, home)
            directory = str(Path(home) / ".config/pyinfra-restic")
            schedule, persistent, _ = backup_config.scheduled_policy(backup, sources, directory)
            _, failure = backup_config.freshness_policy(backup, schedule)
            units = backup_config.ScheduleOptions("", persistent, failure)
            for action in actions:
                calendar = schedule.get(action)
                if not calendar:
                    statuses[action] = "not-managed"
                    continue
                unit = f"pyinfra-restic-{owner}-{action}.service"
                definition = backup_config.schedule_units(owner, directory, action,
                                                         backup_config.ScheduleOptions(calendar, persistent, failure))[unit]
                try:
                    statuses[action] = last_job_result(root, unit, definition, query)
                except (OSError, ValueError, subprocess.SubprocessError):
                    pass
    except (OSError, ValueError, subprocess.SubprocessError):
        pass
    return [{"setting": "restic-" + action, "status": statuses[action]} for action in actions]


def _storage_health(configured, root, query):
    """Aggregate retained SMART health job results without starting any unit."""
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
                    results.append(last_job_result(root, unit, storage_health.units(name, entry)[unit],
                                                  query, smart=True))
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
    return status


def recorded_health(configured, root, query):
    """Inspect selected scheduled job outcomes without executing jobs."""
    rows = _restic_health(configured, root, query)
    rows.append({"setting": "smart", "status": _storage_health(configured, root, query)})
    return rowsdef recorded_health(configured, root, query):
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
                definition = backup_config.schedule_units(owner, directory, action, calendar, persistent, failure)[unit]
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
