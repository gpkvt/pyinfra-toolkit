"""Inspect recorded managed backup and SMART job outcomes, without running jobs."""

from dataclasses import dataclass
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


@dataclass(frozen=True)
class ResticHealthContext:
    """Inputs required to inspect recorded Restic schedules without running them."""

    backup: dict
    owner: str
    home: str
    root: Path
    query: object
    actions: tuple


def _restic_action_status(context, action, schedule_state):
    """Read one scheduled action's retained result against its exact unit definition."""
    directory, schedule, persistent, failure = schedule_state
    calendar = schedule.get(action)
    if not calendar:
        return "not-managed"
    unit = f"pyinfra-restic-{context.owner}-{action}.service"
    options = backup_config.ScheduleOptions(calendar, persistent, failure)
    definition = backup_config.schedule_units(context.owner, directory, action, options)[unit]
    try:
        return last_job_result(context.root, unit, definition, context.query)
    except (OSError, ValueError, subprocess.SubprocessError):
        return "unknown"


def _restic_action_statuses(context):
    """Read retained results for the configured Restic action schedules."""
    settings = backup_config.restic_settings(context.backup, context.home)
    directory = str(Path(context.home) / ".config/pyinfra-restic")
    policy = backup_config.scheduled_policy(context.backup, settings[2], directory)
    schedule, persistent = policy[:2]
    failure = backup_config.freshness_policy(context.backup, schedule)[1]
    schedule_state = directory, schedule, persistent, failure
    return {
        action: _restic_action_status(context, action, schedule_state)
        for action in context.actions
    }


def _restic_health(configured, root, query):
    """Inspect only enabled Restic schedule units using exact current definitions."""
    backup = configured.get("backup")
    actions = ("backup", "maintenance", "verify-restore", "freshness")
    statuses = dict.fromkeys(actions, "unknown")
    try:
        if isinstance(backup, dict) and backup.get("enabled") is False:
            statuses = dict.fromkeys(actions, "not-managed")
        elif isinstance(backup, dict) and backup.get("enabled") is True and backup.get("backend") == "restic":
            owner, home = configured.get("username"), configured.get("homedir")
            if not isinstance(owner, str) or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_.-]*", owner):
                raise ValueError("Invalid owner")
            statuses = _restic_action_statuses(ResticHealthContext(backup, owner, home, root, query, actions))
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
    return rows
