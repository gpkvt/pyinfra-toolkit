"""Safe read-only local file and mount inspection for operational reports."""

import os
from pathlib import Path
import re
import stat

LOCAL_FILESYSTEMS = {"ext2", "ext3", "ext4", "xfs", "btrfs", "f2fs", "zfs", "tmpfs"}


def regular_bytes(path):
    """Distinguish a missing file from an unsafe or unreadable path."""
    if any(parent.is_symlink() for parent in path.parents) or path.is_symlink():
        raise ValueError("Unsafe storage configuration path")
    try:
        info = path.lstat()
    except FileNotFoundError:
        info = None
    if info is not None and not stat.S_ISREG(info.st_mode):
        raise ValueError("Not a regular storage configuration")
    return path.read_bytes() if info is not None else None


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


def _local_mounts(path, mountinfo):
    """Parse mountinfo entries and reject malformed or nested mount boundaries."""
    mounts = []
    for line in mountinfo.splitlines():
        fields = line.split()
        if len(fields) < 10 or "-" not in fields:
            raise ValueError("Malformed mountinfo")
        separator = fields.index("-")
        if separator < 6 or separator + 1 >= len(fields):
            raise ValueError("Malformed mountinfo")
        target = Path(re.sub(r"\\([0-7]{3})", lambda match: chr(int(match[1], 8)), fields[4]))
        if not target.is_absolute() or target != path and target.is_relative_to(path):
            raise ValueError("Unsafe mount boundary")
        if path.is_relative_to(target):
            mounts.append((len(target.parts), fields[separator + 1]))
    return mounts


def local_tree_allowed(path, mountinfo):
    """Refuse remote, automounted, ambiguous and nested mount trees before traversal."""
    if not path.is_absolute() or path == Path("/") or ".." in path.parts:
        return False
    try:
        mounts = _local_mounts(path, mountinfo)
    except ValueError:
        return False
    # Ancestor automounts or network mounts must not be crossed, even when a
    # deeper local mount is visible in the namespace.
    return bool(mounts) and all(kind in LOCAL_FILESYSTEMS for _, kind in mounts)
