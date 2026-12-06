"""Configure Borgmatic or Restic without initializing or running backups."""

from io import StringIO
from pathlib import PurePosixPath
import re
import shlex

from pyinfra import host
from pyinfra.operations import apt, files


def absolute_path(value):
    """Validate a non-root absolute path without traversal or control characters."""
    return (isinstance(value, str) and value.startswith("/") and value != "/"
            and not any(ord(char) < 32 or ord(char) == 127 for char in value)
            and ".." not in PurePosixPath(value).parts
            and PurePosixPath(value) != PurePosixPath("/"))


def restic_settings(config, home):
    """Validate repository and source settings before scheduling operations."""
    if not absolute_path(home):
        raise ValueError("Restic requires an absolute homedir")
    target = config.get("target", "local")
    repository = config.get("repository")
    sources = config.get("sources", [home])
    exclude = config.get("exclude", [])
    if target == "local":
        if not absolute_path(repository):
            raise ValueError("Restic local repository must be an absolute path")
    elif target in ("rclone", "protondrive"):
        if (not isinstance(repository, str)
                or not re.fullmatch(r"rclone:[A-Za-z0-9_-]+:[^:\x00-\x1f\x7f]+", repository)
                or not repository.split(":", 2)[2].strip("/ ")
                or ".." in PurePosixPath(repository.split(":", 2)[2]).parts):
            raise ValueError("Restic rclone repository must use rclone:remote:path")
    else:
        raise ValueError("Restic target must be local, rclone or protondrive")
    if not isinstance(sources, list) or not sources or not all(absolute_path(path) for path in sources):
        raise ValueError("Restic sources must be a nonempty list of absolute paths")
    if target == "local" and any(
        PurePosixPath(repository).is_relative_to(PurePosixPath(path))
        or PurePosixPath(path).is_relative_to(PurePosixPath(repository)) for path in sources
    ):
        raise ValueError("Restic local repository and backup sources must not overlap")
    if not isinstance(exclude, list) or not all(
        isinstance(pattern, str) and pattern.strip()
        and not any(ord(char) < 32 or ord(char) == 127 for char in pattern)
        for pattern in exclude
    ):
        raise ValueError("Restic exclude must be a list of nonempty single-line patterns")
    program = config.get("rclone_program", "/usr/bin/rclone")
    install_rclone = config.get("install_rclone", True)
    if not absolute_path(program) or not isinstance(install_rclone, bool):
        raise ValueError("Invalid Restic rclone_program or install_rclone")
    return target, repository, sources, exclude, program, install_rclone


def deploy_restic(config):
    """Deploy user-owned configuration; leave credentials and repositories alone."""
    home = host.data.get("homedir")
    target, repository, sources, exclude, program, install_rclone = restic_settings(config, home)
    owner = host.data.get("username")
    group = host.data.get("usergroup")
    if not owner or not group:
        raise ValueError("Restic requires username and usergroup")
    directory = f"{home.rstrip('/')}/.config/pyinfra-restic"
    password = f"{directory}/password"
    exclusion_file = f"{directory}/exclude.txt"
    packages = ["restic"]
    if target != "local" and install_rclone:
        packages.append("rclone")
    apt.packages(name="Install Restic backup tools", packages=packages, _sudo=True)
    files.directory(name="Create Restic configuration directory", path=directory,
                    user=owner, group=group, mode="0700", _sudo=True)
    # Use exact literal patterns; no shell expansion or extra implicit exclusions
    # except the local credential/config directory and rclone's standard config.
    patterns = [*exclude, directory, f"{home.rstrip('/')}/.config/rclone"]
    files.put(name="Configure Restic exclusions", src=StringIO("\n".join(patterns) + "\n"),
              dest=exclusion_file, user=owner, group=group, mode="0600", _sudo=True,
              create_remote_dir=False)
    args = ["/usr/bin/restic", "--repo", repository, "--password-file", password]
    if target != "local":
        args.extend(["-o", f"rclone.program={program}"])
    command = shlex.join(args)
    script = (
        "#!/bin/sh\nset -eu\n"
        'if [ "$#" -eq 0 ]; then\n'
        '    echo "Usage: run backup [--dry-run] | init | snapshots | check | restore ..." >&2\n'
        "    exit 2\nfi\n"
        f"if [ ! -r {shlex.quote(password)} ]; then\n"
        '    echo "Restic password file missing or unreadable; configure it first." >&2\n'
        "    exit 1\nfi\n"
        'if [ "$1" = backup ]; then\n'
        '    shift\n'
        f'    exec {command} backup --exclude-file {shlex.quote(exclusion_file)} "$@" -- {shlex.join(sources)}\n'
        "fi\n"
        f'exec {command} "$@"\n'
    )
    files.put(name="Configure Restic backup command", src=StringIO(script),
              dest=f"{directory}/run", user=owner, group=group, mode="0700", _sudo=True,
              create_remote_dir=False)


config = host.data.get("workstation", {}).get("backup", {})
if config.get("enabled", False):
    backend = config.get("backend", "borgmatic")
    if backend == "restic":
        deploy_restic(config)
    elif backend == "borgmatic":
        apt.packages(
            name="Install workstation backup tools",
            packages=["restic", "borgbackup", "rsync", "borgmatic"],
            present=True,
            _sudo=True,
        )
        files.template(
            name="Create borgmatic config",
            src="templates/workstation/borgmatic.yml.j2",
            dest="/etc/borgmatic/config.yaml",
            mode="600",
            user="root",
            group="root",
            _sudo=True,
        )
    else:
        raise ValueError("workstation.backup.backend must be borgmatic or restic")
