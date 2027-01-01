"""Install ZFS tools and safely manage configured pools, datasets and snapshots.

Management is opt-in. Creation is explicit; existing objects are never destroyed
or recreated. Selected properties are reconciled only when their values differ.
Schedules removed from the configuration are removed from root's crontab.
"""
import json
import shlex

from pyinfra import host
from pyinfra.operations import apt, files, server

from helpers.cron_config import normalize as normalize_cron
from helpers.cron_deployment import reconcile_cron_jobs
from helpers.zfs_manager import validate

config = host.data.get("zfs", {})
if not isinstance(config, dict) or not isinstance(config.get("enabled", False), bool):
    raise ValueError("zfs configuration and enabled flag must be mappings/boolean")
if config.get("enabled", False):
    validate({key: config.get(key, {}) for key in ("pools", "datasets", "snapshots", "snapshot_schedules", "scrub_schedules")})
    apt.packages(
        name="Install ZFS administration utilities and event daemon",
        packages=["zfsutils-linux", "zfs-zed"],
        present=True,
        _sudo=True,
    )

    if any(config.get(key) for key in ("pools", "datasets", "snapshots", "snapshot_schedules", "scrub_schedules")):
        files.directory(
            name="Create ZFS configuration manager directory",
            path="/usr/local/lib/pyinfra-zfs",
            user="root",
            group="root",
            mode="0755",
            _sudo=True,
        )
        files.put(
            name="Install ZFS configuration manager",
            src="helpers/zfs_manager.py",
            dest="/usr/local/lib/pyinfra-zfs/zfs_manager.py",
            user="root",
            group="root",
            mode="0755",
            _sudo=True,
        )
        payload = json.dumps({
            key: config.get(key, {})
            for key in ("pools", "datasets", "snapshots", "snapshot_schedules", "scrub_schedules")
        })

        status_command = "python3 /usr/local/lib/pyinfra-zfs/zfs_manager.py status"
        apply_command = "python3 /usr/local/lib/pyinfra-zfs/zfs_manager.py apply"

        def needs_change():
            success, output = host.run_shell_command(
                status_command,
                _stdin=payload,
                _sudo=True,
                print_input=False,
                print_output=False,
            )
            status = output.stdout.strip() if success else "invalid"
            if status not in {"needed", "current"}:
                raise ValueError(
                    "Cannot safely inspect ZFS state; verify installed tools, pool availability and configuration"
                )
            return status == "needed"

        server.shell(
            name="Create configured ZFS pools, datasets and snapshots and reconcile properties",
            commands=[apply_command],
            _stdin=payload,
            _sudo=True,
            _if=needs_change,
        )


    scheduled_jobs = []
    for name, settings in config.get("snapshot_schedules", {}).items():
        command = shlex.join([
            "python3", "/usr/local/lib/pyinfra-zfs/zfs_manager.py", "snapshot",
            settings["dataset"], settings.get("prefix", "pyinfra"), str(settings["keep"]),
        ])
        scheduled_jobs.append({
            "name": f"pyinfra-zfs-snapshot-{name}",
            "command": command,
            "scope": "root",
            "present": settings.get("present", True),
            **{field: settings[field] for field in ("minute", "hour", "day_of_month", "month", "day_of_week", "special_time") if field in settings},
        })
    for pool, settings in config.get("scrub_schedules", {}).items():
        command = shlex.join(["python3", "/usr/local/lib/pyinfra-zfs/zfs_manager.py", "scrub", pool])
        scheduled_jobs.append({
            "name": f"pyinfra-zfs-scrub-{pool}",
            "command": command,
            "scope": "root",
            "present": settings.get("present", True),
            **{field: settings[field] for field in ("minute", "hour", "day_of_month", "month", "day_of_week", "special_time") if field in settings},
        })
    validated_jobs = normalize_cron(scheduled_jobs, host.data.get("username"))
    if validated_jobs:
        apt.packages(name="Install cron for ZFS maintenance schedules", packages=["cron"], present=True, _sudo=True)
        server.service(name="Enable cron for ZFS maintenance schedules", service="cron", running=True, enabled=True, _sudo=True)
    reconcile_cron_jobs(validated_jobs, host, server, label="ZFS schedules", owned={
        "user": "root",
        "names": ["pyinfra-zfs-snapshot-", "pyinfra-zfs-scrub-"],
        "command": "python3 /usr/local/lib/pyinfra-zfs/zfs_manager.py ",
    })
