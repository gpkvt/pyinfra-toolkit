"""Reconcile read-only MPD ACLs using Linux's POSIX ACL xattr ABI."""

import argparse
import errno
from dataclasses import dataclass
import os
import pwd
import stat
import struct
from pathlib import PurePosixPath


# Linux include/uapi/linux/posix_acl_xattr.h: version 2, little-endian entries.
OWNER, USER, GROUP_OBJ, GROUP, MASK, OTHER = 1, 2, 4, 8, 16, 32
UNDEFINED = 0xffffffff
ACCESS = "system.posix_acl_access"
DEFAULT = "system.posix_acl_default"
OPEN_DIR = os.O_PATH | os.O_DIRECTORY | os.O_NOFOLLOW


def base_acl(mode):
    """Construct the minimal access ACL represented by traditional mode bits."""
    return {(OWNER, UNDEFINED): (mode >> 6) & 7,
            (GROUP_OBJ, UNDEFINED): (mode >> 3) & 7,
            (OTHER, UNDEFINED): mode & 7}


def read_acl(path, attribute):
    """Read an ACL; distinguish an absent attribute from an unsupported filesystem."""
    try:
        raw = os.getxattr(path, attribute)
    except OSError as error:
        if error.errno == errno.ENODATA:
            return None
        raise
    if raw[:4] != struct.pack("<I", 2):
        raise ValueError("Unsupported POSIX ACL format")
    return {(tag, identifier): bits for tag, bits, identifier in struct.iter_unpack("<HHI", raw[4:])}


def encode_acl(entries):
    """Serialize an ACL in the kernel's required tag and numeric-ID order."""
    return struct.pack("<I", 2) + b"".join(
        struct.pack("<HHI", tag, bits, identifier)
        for (tag, identifier), bits in sorted(entries.items())
    )


def effective_access(entries, info, uid, groups):
    """Evaluate POSIX ACL owner, named user, matching groups and other precedence."""
    if info.st_uid == uid:
        return entries[OWNER, UNDEFINED]
    mask = entries.get((MASK, UNDEFINED), 7)
    if (USER, uid) in entries:
        return entries[USER, uid] & mask
    matching = [bits for (tag, identifier), bits in entries.items()
                if (tag == GROUP_OBJ and info.st_gid in groups) or (tag == GROUP and identifier in groups)]
    if matching:
        result = 0
        for bits in matching:
            result |= bits
        return result & mask
    return entries[OTHER, UNDEFINED]


def grant(entries, uid, needed):
    """Extend MPD's named entry without expanding other principals' effective rights."""
    updated = entries.copy()
    mask_key = (MASK, UNDEFINED)
    current_mask = entries.get(mask_key, entries[GROUP_OBJ, UNDEFINED])
    expanded = current_mask | needed
    for (tag, identifier), bits in entries.items():
        if tag in (USER, GROUP, GROUP_OBJ) and (tag, identifier) != (USER, uid):
            # A wider mask must not activate latent permissions for other principals.
            # Clear only bits that were masked before and would become effective now.
            updated[tag, identifier] = bits & ~(expanded & ~current_mask)
    updated[USER, uid] = updated.get((USER, uid), 0) | needed
    updated[mask_key] = expanded
    return updated


@dataclass(frozen=True)
class AclOptions:
    """Requested access, inheritance and write mode for one pinned inode."""

    needed: int
    inherit: bool
    apply: bool


def reconcile_entry(fd, uid, groups, options, *legacy):
    if legacy:
        options = AclOptions(options, *legacy)
    elif not isinstance(options, AclOptions):
        options = AclOptions(options, False, False)
    """Inspect an opened inode and modify only necessary access/default ACLs."""
    info = os.fstat(fd)
    # O_PATH descriptors pin the inode without opening device nodes or following symlinks.
    if not (stat.S_ISDIR(info.st_mode) or stat.S_ISREG(info.st_mode)):
        return False
    path = f"/proc/self/fd/{fd}"
    access = read_acl(path, ACCESS) or base_acl(info.st_mode)
    changes = {}
    effective = effective_access(access, info, uid, groups)
    if effective & options.needed != options.needed:
        if info.st_uid == uid:
            updated = access.copy()
            updated[OWNER, UNDEFINED] |= options.needed
        else:
            updated = grant(access, uid, options.needed | effective)
        changes[ACCESS] = updated
    if options.inherit:
        entries = read_acl(path, DEFAULT)
        if entries is None:
            entries = base_acl(info.st_mode)
            # A new default ACL replaces umask filtering. Do not introduce
            # group/other access that a creator's restrictive umask may have denied.
            entries[GROUP_OBJ, UNDEFINED] = 0
            entries[OTHER, UNDEFINED] = 0
        if entries.get((USER, uid), 0) & entries.get((MASK, UNDEFINED), 0) & 5 != 5:
            changes[DEFAULT] = grant(entries, uid, 5)
    if changes and stat.S_ISREG(info.st_mode) and info.st_nlink > 1:
        raise ValueError("Refusing to change an ACL on a multiply linked file")
    if options.apply:
        for attribute, entries in changes.items():
            os.setxattr(path, attribute, encode_acl(entries))
    return bool(changes)


def raise_walk_error(error):
    """Do not silently skip an unreadable directory."""
    raise error


def reconcile_library(directory, uid, groups, apply=False):
    """Traverse real directories and regular files only; check mode is read-only."""
    path = PurePosixPath(directory)
    if path.anchor != "/" or not path.name or ".." in path.parts:
        raise ValueError("ACL management requires a non-root absolute path without '..'")
    changed = False
    fd = os.open("/", OPEN_DIR)
    try:
        for index, part in enumerate(path.parts[1:], 1):
            next_fd = os.open(part, OPEN_DIR, dir_fd=fd)
            os.close(fd)
            fd = next_fd
            if index < len(path.parts) - 1:
                changed |= reconcile_entry(fd, uid, groups, 1, False, apply)
        for _, _, names, dir_fd in os.fwalk(".", dir_fd=fd, onerror=raise_walk_error):
            changed |= reconcile_entry(dir_fd, uid, groups, 5, True, apply)
            for name in names:
                file_fd = os.open(name, os.O_PATH | os.O_NOFOLLOW, dir_fd=dir_fd)
                try:
                    changed |= reconcile_entry(file_fd, uid, groups, 4, False, apply)
                finally:
                    os.close(file_fd)
    finally:
        os.close(fd)
    return changed


def main():
    """Controller invokes check before scheduling a mutation."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("check", "apply"))
    parser.add_argument("directory")
    args = parser.parse_args()
    try:
        account = pwd.getpwnam("mpd")
        groups = os.getgrouplist(account.pw_name, account.pw_gid)
        changed = reconcile_library(args.directory, account.pw_uid, groups, args.mode == "apply")
    except (OSError, ValueError, KeyError) as error:
        parser.exit(1, f"Cannot safely manage MPD library ACLs: {error}\n")
    print("needed" if changed else "current")


if __name__ == "__main__":
    main()
