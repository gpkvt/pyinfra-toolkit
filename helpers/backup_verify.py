"""Explicit operational repository verification, never used by deployment."""

from dataclasses import dataclass, field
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


@dataclass
class VerificationAdapters:
    """Isolated process and trust-boundary interfaces for one verification run."""

    run: object = execute
    program_check: object = trusted_program
    version_query: object = version
    local_check: object = local_repository_allowed


@dataclass
class VerificationOptions:
    """Optional controls and injectable isolated interfaces for one verification run."""

    allow_remote: bool = False
    timeout: int = 300
    username: str | None = None
    home: Path | None = None
    uid: int | None = None
    adapters: VerificationAdapters = field(default_factory=VerificationAdapters)

    @property
    def run(self):
        return self.adapters.run

    @property
    def program_check(self):
        return self.adapters.program_check

    @property
    def version_query(self):
        return self.adapters.version_query

    @property
    def local_check(self):
        return self.adapters.local_check


@dataclass
class VerificationRequest:
    """Validated context passed to the backend-specific command builders."""

    config: dict
    home: Path
    password: str
    mode: str
    context: dict | None
    options: VerificationOptions


def restic_command(request):
    """Use explicit validated repository arguments and the selected vault password."""
    options = request.options
    target, repository, _, _, program, _, _ = backup_config.restic_settings(
        request.config, str(request.home))
    if target == "local" and not options.local_check(repository, options.allow_remote):
        return None
    environment = base_environment(request.home)
    environment["RESTIC_PASSWORD"] = borgmatic_config.single_line(request.password)
    if not options.program_check("/usr/bin/restic"):
        return None
    args = ["/usr/bin/restic", "--no-cache", "--repo", repository]
    if target != "local":
        if not options.allow_remote or program not in RCLONE_PROGRAMS or not options.program_check(program):
            return None
        rclone_config = request.home / ".config/rclone/rclone.conf"
        if not local_files.private_metadata(rclone_config, 0o600):
            return None
        environment["RCLONE_CONFIG"] = str(rclone_config)
        args.extend(["-o", "rclone.program=" + program])
    args.extend(["snapshots", "--json"] if request.mode == "access" else ["check"])
    if request.mode == "data":
        args.append("--read-data")
    return args, environment


def borg_command(request):
    """Use Borg's installed major-version CLI without repair or key changes."""
    options = request.options
    settings = borgmatic_config.settings(request.config, str(request.home), request.context)
    if not options.local_check(settings["mount"], options.allow_remote) or not options.program_check("/usr/bin/borg"):
        return None
    environment = base_environment(options.home or request.home)
    installed = options.version_query(["/usr/bin/borg", "--version"], environment)
    match = re.fullmatch(r"borg ([12])\.[0-9][A-Za-z0-9.+-]*", installed)
    if not match:
        return None
    action = ["list"] if request.mode == "access" else ["check"]
    if request.mode == "data":
        action.append("--verify-data")
    repository = settings["mount"]
    if match[1] == "1":
        args = ["/usr/bin/borg", *action, repository]
    else:
        args = ["/usr/bin/borg", "--repo", repository, *(["repo-list"] if request.mode == "access" else action)]
    environment["BORG_PASSPHRASE"] = borgmatic_config.single_line(request.password)
    return args, environment


def _verification_identity(options):
    """Resolve the selected account's home, UID and username."""
    uid = os.geteuid() if options.uid is None else options.uid
    username = pwd.getpwuid(uid).pw_name if options.username is None else options.username
    home = Path(pwd.getpwuid(uid).pw_dir) if options.home is None else options.home
    return uid, username, home


def _verification_request(configured, credentials, mode, options):
    """Validate managed backup selection and assemble a backend request."""
    config = configured.get("backup")
    if not isinstance(config, dict) or config.get("enabled") is False:
        return None
    if config.get("enabled") is not True or not isinstance(credentials, dict):
        return None
    uid, username, home = _verification_identity(options)
    backend = config.get("backend", "borgmatic")
    if backend == "restic":
        if configured.get("username") != username or configured.get("homedir") != str(home):
            return None
        password = credentials.get("restic_password")
        context = None
    elif backend == "borgmatic":
        if uid != 0:
            return None
        context = {key: configured[key] for key in borgmatic_config.CONTEXT if key in configured}
        password = credentials.get("borgmatic_passphrase")
    else:
        return None
    return VerificationRequest(config, home, password, mode, context, options)


def _verification_options(legacy, options, kwargs):
    """Normalize legacy verification arguments into one typed options object."""
    allow_remote = kwargs.pop("allow_remote", False)
    timeout = kwargs.pop("timeout", 300)
    if legacy:
        allow_remote = legacy[0]
    if len(legacy) > 1:
        timeout = legacy[1]
    if options is None:
        adapters = VerificationAdapters(
            kwargs.pop("run", execute), kwargs.pop("program_check", trusted_program),
            kwargs.pop("version_query", version), kwargs.pop("local_check", local_repository_allowed))
        options = VerificationOptions(
            allow_remote, timeout, kwargs.pop("username", None), kwargs.pop("home", None),
            kwargs.pop("uid", None), adapters)
    else:
        options.allow_remote = options.allow_remote or allow_remote
        if timeout != 300:
            options.timeout = timeout
    return options, bool(kwargs)


def verify(configured, secrets, mode, *legacy, options=None, **kwargs):
    """Return fixed status labels; a failed check is not automatically proof of corruption."""
    row = {"setting": "backup-" + mode, "status": "unknown"}
    options, invalid_options = _verification_options(legacy, options, kwargs)
    if invalid_options:
        return row
    if mode not in MODES or not isinstance(options.timeout, int) or isinstance(options.timeout, bool) or not 1 <= options.timeout <= 86400:
        return row
    if not isinstance(configured.get("backup"), dict):
        return row
    credentials = secrets.get("backup_secrets") if isinstance(secrets, dict) else None
    if not isinstance(credentials, dict):
        return row
    try:
        request = _verification_request(configured, credentials, mode, options)
        if request is None:
            return row
        builder = {"restic": restic_command, "borgmatic": borg_command}.get(
            request.config.get("backend", "borgmatic"))
        command = builder(request) if builder else None
        if command is not None:
            args, environment = command
            code = options.run(args, environment, options.timeout)
            row["status"] = "verified" if code == 0 else "timed-out" if code is None else "verification-failed"
    except (OSError, ValueError, TypeError, KeyError, subprocess.SubprocessError):
        pass
    return row
