"""Reconcile selected persistent editor assignments without exposing environment contents."""

import json
import os
from pathlib import Path
import re
import stat
import sys
import tempfile

NAMES = {"EDITOR", "VISUAL"}
VALUE = re.compile(r"[a-zA-Z0-9_.+-]+")
ASSIGNMENT = re.compile(r"[ \t]*(?:export[ \t]+)?(EDITOR|VISUAL)[ \t]*=")
SELECTED_PREFIX = re.compile(r"[ \t]*(?:export[ \t]+)?(EDITOR|VISUAL)(?=[ \t=]|$)")


def validate(desired):
    """Only permit explicitly selected literal editor commands."""
    if not isinstance(desired, dict) or set(desired) - NAMES:
        raise ValueError("Invalid editor selection")
    for name, value in desired.items():
        if not isinstance(value, str) or not VALUE.fullmatch(value):
            raise ValueError(f"Invalid {name}")


def _assignment_positions(lines, desired):
    """Index selected assignments and reject malformed selected names."""
    positions = {name: [] for name in desired}
    for index, line in enumerate(lines):
        match = ASSIGNMENT.match(line)
        if match and match[1] in desired:
            positions[match[1]].append(index)
        elif not match:
            prefix = SELECTED_PREFIX.match(line.rstrip("\r\n"))
            if prefix and prefix[1] in desired:
                raise ValueError("Malformed selected editor assignment")
    return positions


def _stage_assignment_updates(lines, desired, positions):
    """Stage selected assignment replacements and duplicate removal."""
    updates, additions = {}, []
    for name, value in desired.items():
        indexes = positions[name]
        if not indexes:
            additions.append(f"{name}={value}\n")
            continue
        last = indexes[-1]
        if len(indexes) == 1:
            raw = lines[last].strip()
            key, _, saved = raw.partition("=")
            saved = saved.strip()
            if key.strip() == name and saved in (value, f'"{value}"', f"'{value}'"):
                continue
        for index in indexes[:-1]:
            updates[index] = ""
        ending = "\r\n" if lines[last].endswith("\r\n") else "\n" if lines[last].endswith("\n") else ""
        updates[last] = f"{name}={value}{ending}"
    return updates, additions


def _render_environment(lines, updates, additions):
    """Render staged edits while preserving all unrelated original lines."""
    result = "".join(updates.get(index, line) for index, line in enumerate(lines))
    if additions:
        if result and not result.endswith("\n"):
            result += "\n"
        result += "".join(additions)
    return result


def merge(text, desired):
    """Keep unrelated lines verbatim and collapse selected assignments to one."""
    validate(desired)
    if re.search(r"\r(?!\n)|\x00", text):
        raise ValueError("Unsupported environment line endings or NUL")
    parts = text.split("\n")
    lines = [part + "\n" for part in parts[:-1]] + ([parts[-1]] if parts[-1] else [])
    positions = _assignment_positions(lines, desired)
    updates, additions = _stage_assignment_updates(lines, desired, positions)
    return _render_environment(lines, updates, additions)


def safe_info(path, directory=False, missing=False):
    """Refuse symlinks, special files, hardlinks and untrusted writable paths."""
    if any(parent.is_symlink() for parent in path.parents):
        raise ValueError("Unsafe environment ancestor")
    try:
        info = path.lstat()
    except FileNotFoundError:
        if missing:
            return None
        raise
    kind = stat.S_ISDIR if directory else stat.S_ISREG
    if (not kind(info.st_mode) or info.st_uid != os.geteuid()
            or info.st_mode & 0o022 or (not directory and info.st_nlink != 1)):
        raise ValueError("Unsafe environment path")
    return info


def reconcile(path, desired, apply=False):
    """Plan or atomically apply selected edits, preserving ownership and metadata."""
    validate(desired)
    if not desired:
        return False
    safe_info(path.parent, directory=True)
    info = safe_info(path, missing=True)
    original = path.read_bytes() if info else b""
    updated = merge(original.decode("utf-8"), desired).encode("utf-8")
    if original == updated:
        return False
    if apply:
        with tempfile.NamedTemporaryFile(dir=path.parent, prefix=".pyinfra-editors-", delete=False) as handle:
            temporary = Path(handle.name)
            try:
                handle.write(updated)
                handle.flush()
                if info:
                    os.fchown(handle.fileno(), info.st_uid, info.st_gid)
                os.fchmod(handle.fileno(), stat.S_IMODE(info.st_mode) if info else 0o644)
                if info:
                    for key in os.listxattr(path, follow_symlinks=False):
                        os.setxattr(temporary, key, os.getxattr(path, key, follow_symlinks=False), follow_symlinks=False)
                os.fsync(handle.fileno())
                current = safe_info(path, missing=True)
                if info is None:
                    os.link(temporary, path)
                elif (current is None or current.st_ino != info.st_ino or current.st_dev != info.st_dev
                      or current.st_ctime_ns != info.st_ctime_ns or path.read_bytes() != original):
                    raise ValueError("Environment changed during deployment")
                else:
                    os.replace(temporary, path)
            finally:
                temporary.unlink(missing_ok=True)
    return True


def main():
    """Private status/apply protocol; never print environment values or errors."""
    try:
        mode, filename = sys.argv[1:]
        if mode not in {"status", "apply"}:
            raise ValueError("Unsupported mode")
        changed = reconcile(Path(filename), json.load(sys.stdin), apply=mode == "apply")
        print("needed" if changed else "current")
    except (OSError, ValueError, TypeError):
        print("invalid")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
