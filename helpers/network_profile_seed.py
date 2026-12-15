"""Privately seed a new root-owned NetworkManager keyfile, never overwrite a conflict."""

import hmac
import os
from pathlib import Path
import stat
import sys
import tempfile


def inspect(path, payload):
    """Compare privately without changing the target, including permissions."""
    if path.parent.parent.is_symlink():
        raise ValueError("Unsafe NetworkManager configuration ancestor")
    parent = path.parent.lstat()
    if not stat.S_ISDIR(parent.st_mode) or parent.st_uid != os.getuid() or parent.st_mode & 0o022:
        raise ValueError("Unsafe NetworkManager configuration directory")
    try:
        info = path.lstat()
    except FileNotFoundError:
        return "needed"
    if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_nlink != 1 or stat.S_IMODE(info.st_mode) != 0o600:
        raise ValueError("Unsafe NetworkManager profile file")
    if not hmac.compare_digest(path.read_bytes(), payload):
        raise ValueError("Conflicting existing NetworkManager keyfile")
    return "current"


def seed(path, payload):
    """Create atomically, with a no-overwrite link and private permissions."""
    if inspect(path, payload) == "current":
        return
    with tempfile.NamedTemporaryFile(dir=path.parent, prefix=".pyinfra-network-", delete=False) as handle:
        temporary = Path(handle.name)
        try:
            os.fchmod(handle.fileno(), 0o600)
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
            os.link(temporary, path)
        finally:
            temporary.unlink(missing_ok=True)


def main():
    """Never include keyfile content or raw errors in logs."""
    mode, filename = sys.argv[1:]
    try:
        payload = sys.stdin.buffer.read()
        if not payload or b"\0" in payload:
            raise ValueError("Invalid profile payload")
        path = Path(filename)
        if mode == "status":
            print(inspect(path, payload))
        elif mode == "apply":
            seed(path, payload)
        else:
            raise ValueError("Invalid mode")
    except (OSError, ValueError):
        if mode == "status":
            print("invalid")
        else:
            print("Cannot safely create NetworkManager profile; inspect privately.", file=sys.stderr)
            return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
