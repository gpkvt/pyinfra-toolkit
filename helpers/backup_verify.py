"""Explicit operational repository verification, never used by deployment."""

from dataclasses import dataclass
import os
from pathlib import Path
import pwd
import re
import signal
import stat
import subprocess

from helpers import backup_config, borgmatic_config, local_files

MODES = ("access", "integrity", "data")
RCLONE_PROGRAMS = {"/usr/bin/rclone", "/usr/local/bin/rclone"}


def trusted_program(path):
    """Allow only installed root-owned executables at fixed, reviewed locations."""
    path = Path(path)
    try:
        info = path.lstat()
        parents = [parent.lstat() for parent in path.parents]
    except FileNotFoundError:
        return False
    return (stat.S_ISREG(info.st_mode) and info.st_uid == 0 and not info.st_mode & 0o022
            and bool(info.st_mode & 0o111) and all(stat.S_ISDIR(parent.st_mode) and
                parent.st_uid == 0 and not parent.st_mode & 0o022 for parent in parents))


def execute(args, environment, timeout):
    """Bound the process group, discard all output, and allow graceful lock cleanup."""
    with subprocess.Popen(args, env=environment, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                          stderr=subprocess.DEVNULL, start_new_session=True) as process:
        try:
            return process.wait(timeout=timeout)
        except (subprocess.TimeoutExpired, KeyboardInterrupt):
            try:
                os.killpg(process.pid, signal.SIGINT)
                process.wait(timeout=15)
            except ProcessLookupError:
                process.wait()
            except subprocess.TimeoutExpired:
                try:
                    os.killpg(process.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                process.wait()
            return None


def version(args, environment):
    """Read only the installed executable version, not repository contents."""
    return subprocess.run(args, env=environment, stdin=subprocess.DEVNULL, capture_output=True,
                          text=True, timeout=15, check=True).stdout.strip()


def base_environment(home):
    """Do not inherit backend overrides, password commands, or repair confirmations."""
    return {"HOME": str(home), "PATH": "/usr/bin:/bin", "LC_ALL": "C"}


def local_repository_allowed(repository, allow_remote, mountinfo=None):
    """Require remote consent for nonlocal/ambiguous mounts before accessing the path."""
    if allow_remote:
        return True
    path = Path(repository)
    if mountinfo is None:
        mountinfo = Path("/proc/self/mountinfo").read_text(encoding="utf-8")
    if not local_files.local_tree_allowed(path, mountinfo):
        return False
    return not any(part.is_symlink() for part in reversed((path, *path.parents)))


@dataclass(frozen=True)
class VerificationOptions:
    """Bounded execution, backend access and local executable verification controls."""

    mode: str
    allow_remote: bool
    program_check: object
    local_check: object
    version_query: object
    runtime_home: Path
    timeout: int
    run: object


def restic_command(config, home, password, options):
    """Use explicit validated repository arguments and the selected vault password."""
    target, repository, _, _, program, _, _ = backup_config.restic_settings(config, str(home))
    if target == "local" and not options.local_check(repository, options.allow_remote):
        return None
    environment = base_environment(home)
    environment["RESTIC_PASSWORD"] = borgmatic_config.single_line(password)
    if not options.program_check("/usr/bin/restic"):
        return None
    args = ["/usr/bin/restic", "--no-cache", "--repo", repository]
    if target != "local":
        if not options.allow_remote or program not in RCLONE_PROGRAMS or not options.program_check(program):
            return None
        rclone_config = home / ".config/rclone/rclone.conf"
        if not local_files.private_metadata(rclone_config, 0o600):
            return None
        environment["RCLONE_CONFIG"] = str(rclone_config)
        args.extend(["-o", "rclone.program=" + program])
    if options.mode == "access":
        args.extend(["snapshots", "--json"])
    else:
        args.append("check")
        if options.mode == "data":
            args.append("--read-data")
    return args, environment


def borg_command(config, home, context, password, options):
    """Use Borg's installed major-version CLI without repair or key changes."""
    settings = borgmatic_config.settings(config, str(home), context)
    if not options.local_check(settings["mount"], options.allow_remote) or not options.program_check("/usr/bin/borg"):
        return None
    environment = base_environment(options.runtime_home)
    installed = options.version_query(["/usr/bin/borg", "--version"], environment)
    match = re.fullmatch(r"borg ([12])\.[0-9][A-Za-z0-9.+-]*", installed)
    if not match:
        return None
    action = ["list"] if options.mode == "access" else ["check"]
    if options.mode == "data":
        action.append("--verify-data")
    repository = settings["mount"]
    if match[1] == "1":
        args = ["/usr/bin/borg", *action, repository]
    else:
        args = ["/usr/bin/borg", "--repo", repository, *(["repo-list"] if options.mode == "access" else action)]
    environment["BORG_PASSPHRASE"] = borgmatic_config.single_line(password)
    return args, environment


def verify(configured, secrets, mode, allow_remote=False, timeout=300, *,
           username=None, home=None, uid=None, run=execute, program_check=trusted_program, version_query=version,
           local_check=local_repository_allowed):
    """Return fixed status labels; a failed check is not automatically proof of corruption."""
    row = {"setting": "backup-" + mode, "status": "unknown"}
    if mode not in MODES or not isinstance(timeout, int) or isinstance(timeout, bool) or not 1 <= timeout <= 86400:
        return row
    config = configured.get("backup")
    if not isinstance(config, dict):
        return row
    if config.get("enabled") is False:
        row["status"] = "not-managed"
        return row
    if config.get("enabled") is not True or not isinstance(secrets, dict):
        return row
    uid = os.geteuid() if uid is None else uid
    username = pwd.getpwuid(uid).pw_name if username is None else username
    home = Path(pwd.getpwuid(uid).pw_dir) if home is None else home
    credentials = secrets.get("backup_secrets")
    if not isinstance(credentials, dict):
        return row
    options = VerificationOptions(mode, allow_remote, program_check, local_check, version_query, home, timeout, run)
    try:
        backend = config.get("backend", "borgmatic")
        if backend == "restic":
            if configured.get("username") != username or configured.get("homedir") != str(home):
                return row
            command = restic_command(config, home, credentials.get("restic_password"), options)
        elif backend == "borgmatic":
            if uid != 0:
                return row
            context = {key: configured[key] for key in borgmatic_config.CONTEXT if key in configured}
            command = borg_command(config, configured.get("homedir"), context, credentials.get("borgmatic_passphrase"), options)
        else:
            return row
        if command is not None:
            args, environment = command
            code = options.run(args, environment, options.timeout)
            row["status"] = "verified" if code == 0 else "timed-out" if code is None else "verification-failed"
    except (OSError, ValueError, TypeError, KeyError, subprocess.SubprocessError):
        pass
    return row
