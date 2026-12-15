"""Install desktop integration utilities and manage selected freedesktop preferences."""

from io import StringIO
import json
from pathlib import Path, PurePosixPath
import shlex

from pyinfra import host
from pyinfra.facts.files import File, FileContents
from pyinfra.operations import apt, files, server

from helpers.desktop_preferences import merge_directories, merge_mime, validate, validate_launchers


def preference_update(path, desired, merge, account, account_group):
    """Read an existing regular user-owned file and plan a non-destructive merge."""
    metadata = host.get_fact(File, path=path, _sudo=True, _sudo_user=account)
    if metadata is None:
        current = []
        mode = "0600"
    else:
        if not isinstance(metadata, dict) or metadata.get("user") != account:
            raise ValueError("Desktop preference file must be regular and owned by the configured user")
        current = host.get_fact(FileContents, path=path, _sudo=True, _sudo_user=account)
        if not isinstance(current, list):
            raise ValueError("Cannot read desktop preference file")
        mode = str(metadata["mode"]).zfill(4)
        account_group = metadata["group"]
    updated = merge(current, desired)
    if updated != current:
        return path, "\n".join(updated) + "\n", account_group, mode
    return None


def configure_preferences(defaults, directories):
    """Apply selected preferences without removing associations or moving data."""
    validate(defaults, directories)
    if not defaults and not directories:
        return
    account = host.data.get("username")
    account_group = host.data.get("usergroup")
    home = host.data.get("homedir")
    if not account or not account_group or not home or not PurePosixPath(home).is_absolute() or ".." in PurePosixPath(home).parts:
        raise ValueError("Desktop preferences require explicit username, usergroup and absolute homedir")
    updates = []
    for filename, desired, merge in (
        ("mimeapps.list", defaults, merge_mime),
        ("user-dirs.dirs", directories, merge_directories),
    ):
        if desired:
            change = preference_update(f"{home.rstrip('/')}/.config/{filename}", desired, merge, account, account_group)
            if change:
                updates.append(change)
    # Complete validation and all reads before scheduling any preference writes.
    for path, content, group, mode in updates:
        files.put(name=f"Manage desktop preferences: {PurePosixPath(path).name}",
                  src=StringIO(content), dest=path, user=account, group=group, mode=mode,
                  _sudo=True, _sudo_user=account)


def configure_launchers(settings, *, autostart=False):
    """Privately compare selected files as their owner; avoid rewriting unchanged files."""
    validate_launchers(settings, autostart=autostart)
    if not settings:
        return
    account = host.data.get("username")
    home = host.data.get("homedir")
    if not account or not isinstance(home, str):
        raise ValueError("Desktop launchers require an explicit username and home")
    if not PurePosixPath(home).is_absolute() or ".." in PurePosixPath(home).parts:
        raise ValueError("Desktop launchers require an absolute home")
    directory = str(PurePosixPath(home) / (".config/autostart" if autostart else ".local/share/applications"))
    scope = ["autostart"] if autostart else []
    script = Path("helpers/desktop_preferences.py").read_text(encoding="utf-8")
    payload = json.dumps(settings)
    status_command = shlex.join(["/usr/bin/python3", "-c", script, "status", directory, *scope])
    apply_command = shlex.join(["/usr/bin/python3", "-c", script, "apply", directory, *scope])

    def needs_change():
        success, output = host.run_shell_command(status_command, _stdin=payload, _sudo=True, _sudo_user=account,
                                                 print_input=False, print_output=False)
        status = output.stdout.strip() if success else "invalid"
        if status not in {"needed", "current"}:
            raise ValueError("Cannot safely inspect selected desktop launchers")
        return status == "needed"

    if needs_change():
        server.shell(name="Manage selected desktop autostart entries" if autostart else "Manage selected desktop launchers", commands=[apply_command], _stdin=payload,
                     _sudo=True, _sudo_user=account, _if=needs_change)


config = host.data.get("desktop", {})
if config.get("enabled", False):
    packages = config.get(
        "packages",
        ["xdg-utils", "xdg-user-dirs", "xdg-user-dirs-gtk"],
    )
    if not isinstance(packages, list) or not all(
        isinstance(package, str) and package for package in packages
    ):
        raise ValueError("desktop.packages must be a list of package names")

    validate(config.get("mime_defaults", {}), config.get("user_dirs", {}))
    validate_launchers(config.get("autostart", {}), autostart=True)
    configure_launchers(config.get("launchers", {}))
    configure_launchers(config.get("autostart", {}), autostart=True)
    configure_preferences(config.get("mime_defaults", {}), config.get("user_dirs", {}))
    if packages:
        apt.packages(
            name="Install desktop integration utilities",
            packages=packages,
            present=True,
            _sudo=True,
        )
