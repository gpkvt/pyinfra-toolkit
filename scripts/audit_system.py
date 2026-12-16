"""Run a root-managed audit without sudo, GPG prompts or root desktop queries."""

import json
import os
from pathlib import Path
import pwd
import stat
import subprocess
import sys

from audit_protocol import validate_rows
from helpers import config_drift


SYSTEM_PATH = "/usr/sbin:/usr/bin:/sbin:/bin"
MAX_CREDENTIAL_BYTES = 16 * 1024 * 1024
CREDENTIAL_NAME = "pyinfra-audit"
USER_CREDENTIAL_KEYS = ("docker", "rclone_crypt_secrets")
SYSTEM_RETRY_REASONS = {"permission-denied", "incomplete-evidence", "user-pass-failed"}


def trusted_path(path):
    """Refuse symlinks and user-writable paths for administrator-provisioned inputs."""
    path = path.absolute()
    if ".." in path.parts:
        raise ValueError("Unsafe system audit path")
    for part in (path, *path.parents):
        info = part.lstat()
        if info.st_uid != 0 or info.st_mode & 0o022 or stat.S_ISLNK(info.st_mode):
            raise ValueError("System audit paths must be root-owned and not user-writable")
    return path


def decrypt_credentials(path):
    """Read a machine-encrypted systemd credential without a password or terminal."""
    path = trusted_path(path)
    info = path.stat()
    if not stat.S_ISREG(info.st_mode) or info.st_mode & 0o077 or info.st_size > MAX_CREDENTIAL_BYTES:
        raise ValueError("Invalid private encrypted audit credential")
    result = subprocess.run(
        ["/usr/bin/systemd-creds", "decrypt", "--name=" + CREDENTIAL_NAME, str(path), "-"],
        stdin=subprocess.DEVNULL, capture_output=True, check=True, timeout=30,
        env={"PATH": SYSTEM_PATH, "LC_ALL": "C"},
    )
    if len(result.stdout) > MAX_CREDENTIAL_BYTES:
        raise ValueError("Oversized audit credential")
    document = json.loads(result.stdout)
    if not isinstance(document, dict):
        raise ValueError("Invalid audit credential")
    return document


def user_credentials(secrets):
    """Send only credentials used by the configured account's own comparisons."""
    if secrets is None:
        return None
    selected = {key: secrets[key] for key in USER_CREDENTIAL_KEYS if key in secrets}
    backup = secrets.get("backup_secrets", {})
    if isinstance(backup, dict) and isinstance(backup.get("restic_password"), str):
        selected["backup_secrets"] = {"restic_password": backup["restic_password"]}
    return selected


def read_user_credentials():
    """Read the isolated user child's credential pipe, never a terminal or argv."""
    if sys.stdin.isatty():
        raise ValueError("User audit credentials require a pipe")
    data = sys.stdin.buffer.read(MAX_CREDENTIAL_BYTES + 1)
    if len(data) > MAX_CREDENTIAL_BYTES:
        raise ValueError("Oversized audit credential")
    secrets = json.loads(data)
    if secrets is not None and (not isinstance(secrets, dict) or user_credentials(secrets) != secrets):
        raise ValueError("Invalid user audit credential")
    return secrets


def user_pass(paths, account, secrets, deep, timeout, repository, script):
    """Drop uid, gid and supplementary groups before executing any desktop checks."""
    runtime = f"/run/user/{account.pw_uid}"
    environment = {
        "PATH": SYSTEM_PATH, "LC_ALL": "C", "HOME": account.pw_dir,
        "USER": account.pw_name, "LOGNAME": account.pw_name,
        "XDG_RUNTIME_DIR": runtime, "DBUS_SESSION_BUS_ADDRESS": f"unix:path={runtime}/bus",
        "PYTHONDONTWRITEBYTECODE": "1",
    }
    command = [sys.executable, "-E", "-s", "-B", str(script),
               "--drift", "--json", "--explain", "--user-credential-stdin"]
    for path in paths:
        command.extend(("--inventory", str(path)))
    if deep:
        command.append("--deep")
    payload = json.dumps(user_credentials(secrets)).encode()
    if len(payload) > MAX_CREDENTIAL_BYTES:
        raise ValueError("Oversized user audit credential")
    result = subprocess.run(command, input=payload, capture_output=True, check=True, timeout=timeout,
                            cwd=repository, env=environment, user=account.pw_uid, group=account.pw_gid,
                            extra_groups=os.getgrouplist(account.pw_name, account.pw_gid))
    return validate_rows(json.loads(result.stdout), True, config_drift.FIELDS)


def fallback_rows(configured):
    """Keep independent system checks possible if the unprivileged process fails."""
    return [
        {"setting": field, "status": "unknown", "reason": "user-pass-failed"}
        if field in configured else {"setting": field, "status": "not-declared"}
        for field in config_drift.FIELDS
    ]


def selected_fields(rows, configured):
    """Retry only fixed system fields; never run user MPD or user Restic as root."""
    selected = {row["setting"] for row in rows if row["setting"] in config_drift.PRIVILEGED_FIELDS
                and row["status"] == "unknown" and row.get("reason") in SYSTEM_RETRY_REASONS}
    mpd = configured.get("mpd", {})
    server = mpd.get("server", {}) if isinstance(mpd, dict) else {}
    if not isinstance(server, dict) or server.get("mode", "system") != "system":
        selected.discard("mpd")
    backup = configured.get("backup")
    if not isinstance(backup, dict) or backup.get("backend", "borgmatic") != "borgmatic":
        selected.discard("backup")
    return selected


def merge_system_pass(paths, rows, configured, account, secrets, deep, repository):
    """Keep independent user evidence on failure; merge only validated system results."""
    selected = selected_fields(rows, configured)
    if not selected:
        return rows
    try:
        system_rows = config_drift.audit(paths, home=Path(account.pw_dir), username=account.pw_name,
                                         secrets=secrets, repository=repository, deep=deep,
                                         reasons=True, privileged_fields=sorted(selected))
        validate_rows(system_rows, True, selected)
    except (OSError, ValueError, TypeError, KeyError, subprocess.SubprocessError):
        return [{**row, "reason": "privileged-pass-failed"} if row["setting"] in selected else row for row in rows]
    replacements = {row["setting"]: row for row in system_rows}
    merged = config_drift.context_rows([replacements.get(row["setting"], row) for row in rows], configured)
    for row in merged:
        if row["status"] != "unknown":
            row.pop("reason", None)
    return merged


def system_audit(paths, account_name, secrets, deep, timeout, repository, script):
    """Use a fixed root-owned installation and the inventory's actual non-root account."""
    if os.geteuid() != 0:
        raise ValueError("System audit requires an administrator-managed root invocation")
    repository = trusted_path(repository)
    script = trusted_path(script)
    if not repository.is_dir() or not script.is_file() or script.parent.parent != repository:
        raise ValueError("System audit must use the installed checkout")
    trusted_path(Path(sys.executable).absolute().parent)
    trusted_path(Path(sys.executable).resolve())
    paths = [trusted_path(path) for path in paths]
    if not all(path.is_file() for path in paths):
        raise ValueError("System audit requires regular inventory files")
    configured = config_drift.declarations(paths)
    account = pwd.getpwnam(account_name)
    if (account.pw_uid <= 0 or account.pw_name != configured.get("username")
            or account.pw_dir != configured.get("homedir")):
        raise ValueError("System audit account must match the configured non-root account and home")
    os.environ["PATH"] = SYSTEM_PATH
    try:
        rows = user_pass(paths, account, secrets, deep, timeout, repository, script)
    except (OSError, ValueError, TypeError, KeyError, subprocess.SubprocessError):
        rows = fallback_rows(configured)
    return merge_system_pass(paths, rows, configured, account, secrets, deep, repository)
