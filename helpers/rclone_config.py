"""Safely seed a Proton Drive section without replacing refreshed credentials."""

import configparser
import grp
import os
from pathlib import Path
import stat
import sys
import tempfile


def private_stat(path, directory=False):
    """Refuse links, unexpected file types and foreign ownership."""
    try:
        info = path.lstat()
    except FileNotFoundError:
        return None
    valid = stat.S_ISDIR(info.st_mode) if directory else stat.S_ISREG(info.st_mode)
    if not valid or info.st_uid != os.getuid() or (not directory and info.st_nlink != 1):
        raise ValueError("Unsafe rclone path")
    return info


def inspect_config(path, remote, group_id):
    """Return original bytes and whether the section or permissions need changes."""
    parent = path.parent
    if parent.parent.is_symlink():
        raise ValueError("Unsafe configuration directory")
    folder = private_stat(parent, directory=True)
    info = private_stat(path)
    original = path.read_bytes() if info else b""
    parser = configparser.ConfigParser(interpolation=None)
    parser.read_string(original.decode("utf-8"))
    if parser.defaults():
        raise ValueError("Unsupported default section")
    exists = parser.has_section(remote)
    if exists and parser.get(remote, "type", fallback="") != "protondrive":
        raise ValueError("Remote exists with a different backend")
    permissions = (
        folder is not None and stat.S_IMODE(folder.st_mode) == 0o700 and folder.st_gid == group_id
        and info is not None and stat.S_IMODE(info.st_mode) == 0o600 and info.st_gid == group_id
    )
    return original, exists, permissions, info


def seed_config(path, remote, group_id, payload):
    """Append a missing section atomically, retaining every existing byte."""
    original, exists, permissions, info = inspect_config(path, remote, group_id)
    if exists and permissions:
        return
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    private_stat(path.parent, directory=True)
    os.chown(path.parent, -1, group_id)
    path.parent.chmod(0o700)
    if exists:
        private_stat(path)
        os.chown(path, -1, group_id)
        path.chmod(0o600)
        return
    with tempfile.NamedTemporaryFile(dir=path.parent, prefix=".rclone-", delete=False) as handle:
        temporary = Path(handle.name)
        try:
            os.fchown(handle.fileno(), -1, group_id)
            os.fchmod(handle.fileno(), 0o600)
            handle.write(original + (b"\n\n" if original else b"") + payload)
            handle.flush()
            os.fsync(handle.fileno())
            if info is None:
                # Do not overwrite a file created since inspection.
                os.link(temporary, path)
            else:
                current = private_stat(path)
                if current is None or (
                    current.st_ino, current.st_dev, current.st_size, current.st_mtime_ns
                ) != (info.st_ino, info.st_dev, info.st_size, info.st_mtime_ns):
                    raise ValueError("Configuration changed during deployment")
                os.replace(temporary, path)
        finally:
            temporary.unlink(missing_ok=True)


def main():
    """Expose only fixed status/error messages; never print configuration data."""
    mode, filename, remote, group = sys.argv[1:]
    try:
        path = Path(filename)
        group_id = grp.getgrnam(group).gr_gid
        if mode == "status":
            _, exists, permissions, _ = inspect_config(path, remote, group_id)
            print("current" if exists and permissions else "needed")
        elif mode == "apply":
            seed_config(path, remote, group_id, sys.stdin.buffer.read())
        else:
            raise ValueError("Invalid mode")
    except (OSError, ValueError, KeyError, configparser.Error):
        if mode == "status":
            print("invalid")
        else:
            print("Cannot safely configure Proton Drive; inspect rclone configuration privately.", file=sys.stderr)
            return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
