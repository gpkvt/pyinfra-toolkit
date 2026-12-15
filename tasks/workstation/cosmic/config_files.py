# pylint: disable=E0401
"""
Synchronize optional, user-supplied COSMIC configuration directories.

Each cosmic.config_files entry has a repository-relative "src"
directory and a destination "dest" relative to the configured user's home.
"""

import json
from pathlib import Path, PurePosixPath
import shlex

from pyinfra import host
from pyinfra.operations import files, server

from helpers.cosmic_outputs import reviewed, validate_seed

def configure_displays(layouts, home_directory, account, fingerprints=None):
    """Read saved display state privately and apply only selected matching layouts."""
    reviewed(layouts)
    if fingerprints is not None:
        validate_seed(layouts, fingerprints)
    if not layouts:
        return
    if not PurePosixPath(home_directory).is_absolute() or ".." in PurePosixPath(home_directory).parts:
        raise ValueError("COSMIC display management requires an absolute home")
    filename = str(PurePosixPath(home_directory) / ".local/state/cosmic-comp/outputs.ron")
    script = Path("helpers/cosmic_outputs.py").read_text(encoding="utf-8")
    payload = json.dumps(layouts if fingerprints is None else {"entries": layouts, "fingerprints": fingerprints})
    check = shlex.join(["/usr/bin/python3", "-c", script, "status", filename])
    apply = shlex.join(["/usr/bin/python3", "-c", script, "apply", filename])

    def needed():
        success, output = host.run_shell_command(check, _stdin=payload, _sudo=True, _sudo_user=account,
                                                 print_input=False, print_output=False)
        status = output.stdout.strip() if success else "invalid"
        if status not in {"current", "needed"}:
            raise ValueError("Cannot safely inspect COSMIC saved display layouts")
        return status == "needed"

    if needed():
        server.shell(name="Manage selected COSMIC saved output layouts", commands=[apply],
                     _stdin=payload, _sudo=True, _sudo_user=account, _if=needed)


cosmic = host.data.get("cosmic", {})

if cosmic.get("enabled", False):
    entries = cosmic.get("config_files", {})
    if not isinstance(entries, dict):
        raise ValueError("cosmic.config_files must be a mapping")

    home = host.data.get("homedir", "/root").rstrip("/")
    user = host.data.get("username", "root")
    group = host.data.get("usergroup", "root")

    configure_displays(cosmic.get("display_layouts", []), home, user, cosmic.get("display_seed_edids"))

    for component, entry in entries.items():
        if not isinstance(entry, dict):
            raise ValueError(
                f"COSMIC config_files entry {component!r} must be a mapping"
            )

        source = entry.get("src")
        destination = entry.get("dest")
        if not source or not destination:
            raise ValueError(
                f"COSMIC config_files entry {component!r} requires src and dest"
            )

        source_path = PurePosixPath(source)
        destination_path = PurePosixPath(destination)

        if source_path.is_absolute() or ".." in source_path.parts:
            raise ValueError(
                f"COSMIC config source must be repository-relative: {source}"
            )
        if destination_path.is_absolute() or ".." in destination_path.parts:
            raise ValueError(
                f"COSMIC config destination must be home-relative: {destination}"
            )

        files.sync(
            name=f"Synchronize custom COSMIC {component} configuration",
            src=str(source_path),
            dest=f"{home}/{destination_path}",
            user=user,
            group=group,
            mode="0644",
            dir_mode="0755",
            _sudo=False,
        )
