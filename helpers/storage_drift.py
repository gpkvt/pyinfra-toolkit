"""Read-only checks for selected encrypted-storage settings, without revealing values."""

import configparser
import hmac
import json
import os
import re
import shlex
from pathlib import Path
import stat
import subprocess

from helpers import backup_config, borgmatic_config, crypttab_config, rclone_crypt, storage_health, systemd_boot


def regular_bytes(path):
    """Distinguish a missing file from an unsafe or unreadable path."""
    if any(parent.is_symlink() for parent in path.parents) or path.is_symlink():
        raise ValueError("Unsafe storage configuration path")
    try:
        info = path.lstat()
    except FileNotFoundError:
        return None
    if not stat.S_ISREG(info.st_mode):
        raise ValueError("Not a regular storage configuration")
    return path.read_bytes()


def crypttab_current(desired, root, secrets=None):
    """Compare saved UUID, mapping, options and keyfile references; never inspect key bytes."""
    settings = crypttab_config.normalize(desired)
    if not settings:
        return None
    raw = regular_bytes(root / "etc/crypttab")
    records = crypttab_config.fields((raw or b"").decode("utf-8"))
    keys = crypttab_config.key_paths(settings, secrets) if secrets is not None else None
    unknown = False
    for name, entry in settings.items():
        record = records.get(name)
        uuid = entry["uuid"]
        if record is None:
            return False
        if len(record) != 4 or record[1].lower() != "uuid=" + uuid:
            return False
        options = record[3].split(",")
        if len(options) != len(set(options)) or set(options) != set(entry["options"]):
            return False
        if any(other != name and value[1].lower() in {"uuid=" + uuid, "/dev/disk/by-uuid/" + uuid}
               for other, value in records.items()):
            return False
        expected = f"/etc/cryptsetup-keys.d/{name}.key" if entry["keyfile"] else "none"
        if record[2] != expected:
            return False
        if entry["keyfile"]:
            # The deployment accepts only this path; the vault reference and its
            # private metadata must also be verified before reporting current.
            if keys is None:
                unknown = True
                continue
            if keys[name] != expected:
                return False
            if root != Path("/"):
                unknown = True
                continue
            crypttab_config.validate_keyfile(expected)
    return None if unknown else True


def rclone_current(desired, home, secrets=None):
    """Check selected remote definitions; decrypt only with explicitly supplied credentials."""
    settings = rclone_crypt.normalize(desired)
    if not settings["remotes"]:
        return None
    path = home / ".config/rclone" / settings["config_file"]
    raw = rclone_crypt.read_config(path)
    if not raw:
        return False
    headers = [line.strip() for line in raw.splitlines() if line.strip().startswith(b"RCLONE_ENCRYPT_V")]
    if headers and headers != [rclone_crypt.HEADER]:
        return None
    encrypted = bool(headers)
    if encrypted != settings["encrypted"]:
        return False
    passwords, master = (None, None) if secrets is None else rclone_crypt.credentials(settings, secrets)
    if encrypted:
        if master is None:
            return None
        # Do not execute an inventory-provided program in a diagnostic.
        actual = json.loads(rclone_crypt.config_command("/usr/bin/rclone", path, master, "dump"))
    else:
        try:
            actual = rclone_crypt.parse(raw)
        except configparser.Error:
            return None
    if not isinstance(actual, dict) or not all(isinstance(value, dict) for value in actual.values()):
        raise ValueError("Invalid rclone configuration")
    for name, wanted in settings["remotes"].items():
        old = actual.get(name)
        if old is None or not rclone_crypt.definition_matches(old, wanted):
            return False
        if not isinstance(old.get("password"), str) or not old["password"]:
            return False
        if passwords is not None and not rclone_crypt.passwords_match(old, passwords[name]):
            return False
    try:
        rclone_crypt.validate_dependencies(actual, settings["remotes"])
    except ValueError:
        return False
    return None if passwords is None else True


def boot_current(desired, root):
    """Inspect selected existing boot policy, never firmware variables or boot binaries."""
    settings = systemd_boot.normalize(desired)
    if root != Path("/") or not any(settings.values()):
        return None
    # Discover only the installed, validated local boot partitions. Inaccessible
    # or unmounted partitions raise and are reported unknown by the caller.
    esp, boot = systemd_boot.boot_paths()
    try:
        return not systemd_boot.plan(esp, boot, settings)
    except FileNotFoundError:
        return False


def unit_state_current(name, enabled, query):
    """Compare only positively identified systemd states without starting a unit."""
    properties = dict(line.split("=", 1) for line in query(
        "systemctl", "show", "--property=LoadState,UnitFileState,ActiveState", name
    ).splitlines() if "=" in line)
    if properties.get("LoadState") != "loaded":
        return None
    state = properties.get("UnitFileState")
    active = properties.get("ActiveState")
    if state not in {"enabled", "enabled-runtime", "disabled"} or active not in {"active", "inactive", "failed"}:
        return None
    return state == ("enabled" if enabled else "disabled") and active == ("active" if enabled else "inactive")


def schedule_current(root, timer, definitions, query, marker):
    """Compare managed unit files and their explicit timer lifecycle."""
    path = root / "etc/systemd/system" / timer
    if definitions is None:
        raw = regular_bytes(path)
        if raw is None:
            return True
        if not raw.startswith((marker + "\n").encode()):
            return None
    else:
        for unit, content in definitions.items():
            raw = regular_bytes(root / "etc/systemd/system" / unit)
            if raw != content.encode():
                return False
    return unit_state_current(timer, definitions is not None, query) if root == Path("/") else None


def storage_current(config, root, query, packages_current, repository=None):
    """Inspect saved health policy and timers; never invoke SMART or access disks."""
    if not isinstance(config, dict) or config.get("enabled") is not True:
        return None
    monitor = config.get("smartd", False)
    if not isinstance(monitor, bool):
        return None
    settings = storage_health.normalize(config.get("health_checks", {}))
    if any(entry is not False for entry in settings.values()):
        raw = regular_bytes(root / storage_health.SCRIPT.lstrip("/"))
        if raw is None:
            return False
        if not raw.startswith((storage_health.MARKER + "\n").encode()):
            return None
        if repository is not None:
            source = regular_bytes(repository / "helpers/storage_health.py")
            if source is not None and source != raw:
                return False
    unknown = any(entry is not False for entry in settings.values())
    for name, entry in settings.items():
        timer = storage_health.PREFIX + name + ".timer"
        result = schedule_current(root, timer, None if entry is False else storage_health.units(name, entry),
                                  query, storage_health.MARKER)
        if result is False:
            return False
        unknown |= result is None
    if not packages_current(["smartmontools", "nvme-cli"]):
        return False
    if monitor:
        result = unit_state_current("smartmontools.service", True, query) if root == Path("/") else None
        if result is False:
            return False
        unknown |= result is None
    return None if unknown else True


def private_metadata(path, mode):
    """Inspect private file metadata only; never read the password."""
    if path.is_symlink() or any(parent.is_symlink() for parent in path.parents):
        raise ValueError("Unsafe backup configuration path")
    try:
        info = path.lstat()
    except FileNotFoundError:
        return False
    return (stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and info.st_uid == os.getuid()
            and stat.S_IMODE(info.st_mode) == mode and info.st_size > 0)



def borgmatic_current(root, repository, config, home, context, secrets=None):
    """Compare exact generated policy only with explicit vault credentials; otherwise metadata only."""
    path = root / "etc/borgmatic/config.yaml"
    if path.is_symlink() or any(parent.is_symlink() for parent in path.parents):
        return None
    try:
        info = path.lstat()
    except FileNotFoundError:
        return False
    if not stat.S_ISREG(info.st_mode) or info.st_uid != 0 or info.st_gid != 0 or info.st_nlink != 1 or stat.S_IMODE(info.st_mode) != 0o600:
        return False
    if not isinstance(secrets, dict) or "borgmatic_passphrase" not in secrets or repository is None:
        return None
    source = regular_bytes(repository / "templates/workstation/borgmatic.yml.j2")
    if source is None:
        return None
    desired = borgmatic_config.render(source.decode("utf-8"), borgmatic_config.settings(config, str(home), context),
                                      secrets["borgmatic_passphrase"])
    raw = regular_bytes(path)
    if raw is None:
        return False
    return hmac.compare_digest(raw, desired.encode())


def backup_current(config, root, home, username, same_user, query, packages_current, repository_root=None, secrets=None, context=None):
    """Compare saved local backup policy without executing wrappers; compare credentials only with explicit vault access."""
    if not isinstance(config, dict) or config.get("enabled") is not True:
        return None
    backend = config.get("backend", "borgmatic")
    if backend == "borgmatic":
        if not packages_current(["restic", "borgbackup", "rsync", "borgmatic"]):
            return False
        return borgmatic_current(root, repository_root, config, home, context or {}, secrets)
    if backend != "restic" or not same_user:
        return None
    target, repository, sources, exclude, program, install_rclone, _version = backup_config.restic_settings(config, str(home))
    policy = backup_config.restic_policy(config)
    caches, compression, retention, checks = policy
    directory = home / ".config/pyinfra-restic"
    schedule, persistent, samples = backup_config.scheduled_policy(config, sources, str(directory))
    hours, failure = backup_config.freshness_policy(config, schedule)
    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_.-]*", username):
        return None
    for name, mode in (("password", 0o600), ("exclude.txt", 0o600), ("run", 0o700)):
        if not private_metadata(directory / name, mode):
            return False
    patterns = [*exclude, str(directory), str(home / ".config/rclone")]
    if regular_bytes(directory / "exclude.txt") != ("\n".join(patterns) + "\n").encode():
        return False
    raw = regular_bytes(directory / "run")
    if raw is None:
        return False
    args = ["/usr/bin/restic", "--repo", repository, "--password-file", str(directory / "password")]
    if target != "local":
        args.extend(["-o", f"rclone.program={program}"])
    command = shlex.join(args)
    cache_flag = " --exclude-caches" if caches else ""
    wanted = [
        f'    exec {command} backup --compression {compression}{cache_flag} --exclude-file {shlex.quote(str(directory / "exclude.txt"))} "$@" -- {shlex.join(sources)}',
        f'    if due "$state/data" {checks[1]}; then',
        f'    elif due "$state/repository" {checks[0]}; then',
    ]
    if retention:
        filters = shlex.join([arg for source in sources for arg in ("--path", source)])
        wanted.append(f'    exec {command} forget --host "$(hostname)" --group-by host,paths {filters} {shlex.join(retention)} "$@"')
    else:
        wanted.append('    echo "Retention is disabled; no snapshots removed." >&2')
    lines = raw.decode("utf-8").splitlines()
    if any(lines.count(line) != 1 for line in wanted):
        return False
    source = regular_bytes(repository_root / "helpers/restic_freshness.py") if hours is not None and repository_root is not None else None
    unknown = hours is not None and source is None
    if hours is None or source is not None:
        expected = backup_config.restic_wrapper(args, str(directory), sources, policy, samples, hours,
                                                source.decode("utf-8") if source is not None else None)
        if config.get("configure_rclone", False) is True:
            if target != "protondrive":
                return None
            expected = expected.replace("set -eu\n", f"set -eu\nexport RCLONE_CONFIG={shlex.quote(str(home / '.config/rclone/rclone.conf'))}\n", 1)
            unknown = True  # Private remote credentials need separate verification.
        if raw != expected.encode():
            return False
    if secrets is not None and "restic_password" in secrets:
        value = secrets["restic_password"]
        if not isinstance(value, str) or not value.strip() or value != value.strip() or not value.isprintable():
            return None
        password = regular_bytes(directory / "password")
        if password is None or not hmac.compare_digest(password.removesuffix(b"\n"), value.encode()):
            return False
    else:
        unknown = True  # Password contents require explicit vault access.
    for action, calendar in schedule.items():
        timer = f"pyinfra-restic-{username}-{action}.timer"
        definitions = None if calendar is False else backup_config.schedule_units(
            username, str(directory), action, calendar, persistent, failure
        )
        current = schedule_current(root, timer, definitions, query, "# Managed by pyinfra-toolkit")
        if current is False:
            return False
        unknown |= current is None
    packages = ["restic"]
    if target != "local" and install_rclone:
        packages.extend(["curl", "unzip", "ca-certificates"])
    if not packages_current(packages):
        return False
    # Repository access and job freshness are separate operational checks.
    # Remote rclone setup is not established by the local wrapper.
    return None if unknown or target != "local" else True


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
    """Inspect selected scheduled job outcomes, separate from configuration drift."""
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
