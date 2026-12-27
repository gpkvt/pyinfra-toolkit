"""Install ZFS tools and safely manage configured pools, datasets and snapshots.

Management is opt-in. Creation is explicit; existing objects are never destroyed
or recreated. Selected properties are reconciled only when their values differ.
"""
import json

from pyinfra import host
from pyinfra.operations import apt, files, server

from helpers.zfs_manager import validate

config = host.data.get("zfs", {})
if config.get("enabled", False):
    validate({key: config.get(key, {}) for key in ("pools", "datasets", "snapshots")})
    apt.packages(
        name="Install ZFS administration utilities and event daemon",
        packages=["zfsutils-linux", "zfs-zed"],
        present=True,
        _sudo=True,
    )

    if any(config.get(key) for key in ("pools", "datasets", "snapshots")):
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
            for key in ("pools", "datasets", "snapshots")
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
