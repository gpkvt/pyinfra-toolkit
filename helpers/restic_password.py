"""Provision a private Restic password without replacing existing credentials."""

import grp
import hmac
import os
from pathlib import Path
import stat
import sys
import tempfile


def private_stat(path, directory=False):
    """Reject links, unexpected types and foreign ownership."""
    try:
        info = path.lstat()
    except FileNotFoundError:
        return None
    valid = stat.S_ISDIR(info.st_mode) if directory else stat.S_ISREG(info.st_mode)
    if not valid or info.st_uid != os.getuid() or (not directory and info.st_nlink != 1):
        raise ValueError("Unsafe credential path")
    return info


def inspect_password(path, group_id, payload):
    """Compare contents privately and report only a fixed status."""
    if path.parent.parent.is_symlink():
        raise ValueError("Unsafe configuration directory")
    folder = private_stat(path.parent, directory=True)
    info = private_stat(path)
    if info is not None and payload is not None and not hmac.compare_digest(
        path.read_bytes().removesuffix(b"\n"), payload.removesuffix(b"\n")
    ):
        return "mismatch"
    if payload is None and (info is None or not path.read_bytes().strip()):
        return "missing"
    folder_matches = (
        folder is not None and stat.S_IMODE(folder.st_mode) == 0o700
        and folder.st_gid == group_id
    )
    file_matches = (
        info is not None and stat.S_IMODE(info.st_mode) == 0o600
        and info.st_gid == group_id
    )
    if folder_matches and file_matches:
        return "current"
    return "needed"


def apply_password(path, group_id, payload):
    """Create atomically or repair permissions without rewriting a matching file."""
    status = inspect_password(path, group_id, payload)
    if status in ("missing", "mismatch"):
        raise ValueError("Missing or different password")
    if status == "current":
        return
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    private_stat(path.parent, directory=True)
    os.chown(path.parent, -1, group_id)
    path.parent.chmod(0o700)
    if private_stat(path) is not None:
        if inspect_password(path, group_id, payload) in ("missing", "mismatch"):
            raise ValueError("Existing password differs")
        os.chown(path, -1, group_id)
        path.chmod(0o600)
        return
    if payload is None:
        raise ValueError("Missing password")
    with tempfile.NamedTemporaryFile(dir=path.parent, prefix=".password-", delete=False) as handle:
        temporary = Path(handle.name)
        try:
            os.fchown(handle.fileno(), -1, group_id)
            os.fchmod(handle.fileno(), 0o600)
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
            os.link(temporary, path)
        finally:
            temporary.unlink(missing_ok=True)


def main():
    """Never include secret data in output or error messages."""
    mode, filename, group = sys.argv[1:]
    try:
        path = Path(filename)
        group_id = grp.getgrnam(group).gr_gid
        manual = mode in ("manual-status", "manual-apply")
        payload = None if manual else sys.stdin.buffer.read()
        if payload is not None:
            if (
                not payload.endswith(b"\n") or not payload[:-1].strip()
                or b"\n" in payload[:-1] or b"\r" in payload or b"\0" in payload
            ):
                raise ValueError("Invalid password")
        if mode in ("status", "manual-status"):
            print(inspect_password(path, group_id, payload))
        elif mode in ("apply", "manual-apply"):
            apply_password(path, group_id, payload)
        else:
            raise ValueError("Invalid mode")
    except (OSError, ValueError, KeyError):
        if mode in ("status", "manual-status"):
            print("invalid")
        else:
            print("Cannot safely provision Restic password; verify vault and file privately.", file=sys.stderr)
            return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
