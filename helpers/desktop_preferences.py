"""Parse and merge portable freedesktop user preferences without executing shell syntax."""

import json
import os
from pathlib import Path, PurePosixPath
import re
import stat
import sys
import tempfile

MIME = r"[A-Za-z0-9][A-Za-z0-9!#$&^_.+-]*/[A-Za-z0-9][A-Za-z0-9!#$&^_.+-]*"
DESKTOP_ID = r"[A-Za-z0-9_.+-]+\.desktop"
DIRECTORIES = frozenset({"DESKTOP", "DOWNLOAD", "TEMPLATES", "PUBLICSHARE", "DOCUMENTS", "MUSIC", "PICTURES", "VIDEOS"})


def valid_relative(value):
    """Accept only portable paths that cannot expand shell variables or escape home."""
    return isinstance(value, str) and bool(value) and value.isprintable() and not any(char in value for char in '$`"\\') and (
        value == "." or not PurePosixPath(value).is_absolute() and ".." not in PurePosixPath(value).parts and str(PurePosixPath(value)) == value
    )


def validate(defaults, directories):
    """Validate complete desired settings before scheduling operations."""
    if not isinstance(defaults, dict) or not all(
        isinstance(key, str) and re.fullmatch(MIME, key) and isinstance(value, list) and bool(value) and
        all(isinstance(item, str) and re.fullmatch(DESKTOP_ID, item) for item in value)
        for key, value in defaults.items()
    ):
        raise ValueError("Invalid desktop MIME defaults")
    if not isinstance(directories, dict) or not directories.keys() <= DIRECTORIES or not all(valid_relative(value) for value in directories.values()):
        raise ValueError("Invalid desktop user directory preferences")


def default_section(lines):
    """Find the only default-applications section and reject ambiguity."""
    indices = [index for index, line in enumerate(lines) if line.strip() == "[Default Applications]"]
    if len(indices) > 1:
        raise ValueError("Duplicate Default Applications sections")
    if not indices:
        return None, None
    start = indices[0] + 1
    end = next((index for index in range(start, len(lines)) if lines[index].strip().startswith("[")), len(lines))
    return start, end


def mime_entries(lines):
    """Locate default MIME keys without interpreting other INI sections."""
    start, end = default_section(lines)
    entries = {}
    if start is not None:
        for index in range(start, end):
            key, separator, raw = lines[index].partition("=")
            key = key.strip()
            if separator and re.fullmatch(MIME, key):
                if key in entries:
                    raise ValueError("Duplicate MIME default")
                entries[key] = (index, raw.strip().removesuffix(";").split(";"))
    return entries


def discover_mime(lines):
    """Import only valid application IDs, not arbitrary values or other associations."""
    return {key: values for key, (_, values) in mime_entries(lines).items()
            if values and all(re.fullmatch(DESKTOP_ID, value) for value in values)}


def merge_mime(lines, desired):
    """Modify only explicitly selected MIME keys while retaining all unrelated lines."""
    validate(desired, {})
    if not desired:
        return list(lines)
    updated = list(lines)
    entries = mime_entries(lines)
    _, end = default_section(lines)
    if end is None:
        if updated and updated[-1]:
            updated.append("")
        updated.append("[Default Applications]")
        end = len(updated)
    additions = []
    for key, values in sorted(desired.items()):
        line = f"{key}={';'.join(values)};"
        if key in entries:
            index, previous = entries[key]
            if previous != values:
                updated[index] = line
        else:
            additions.append(line)
    updated[end:end] = additions
    return updated


def directory_entries(lines):
    """Locate standardized XDG assignments without sourcing the file."""
    entries = {}
    for index, line in enumerate(lines):
        match = re.fullmatch(r"\s*XDG_([A-Z]+)_DIR\s*=\s*(.*)", line)
        if not match or match[1] not in DIRECTORIES:
            continue
        key, value = match.groups()
        if key in entries:
            raise ValueError("Duplicate XDG directory setting")
        entries[key] = (index, value)
    return entries


def discover_directories(lines):
    """Import portable home-relative directories only."""
    values = {}
    for key, (_, raw) in directory_entries(lines).items():
        match = re.fullmatch(r'"\$HOME(?:/(.*))?"', raw)
        if match:
            value = match[1] or "."
            if valid_relative(value):
                values[key] = value
    return values


def merge_directories(lines, desired):
    """Replace selected assignments and preserve comments and other directories."""
    validate({}, desired)
    updated = list(lines)
    entries = directory_entries(lines)
    for key, value in sorted(desired.items()):
        suffix = "" if value == "." else f"/{value}"
        raw = f'"$HOME{suffix}"'
        line = f"XDG_{key}_DIR={raw}"
        if key in entries:
            index, previous = entries[key]
            if raw != previous:
                updated[index] = line
        else:
            updated.append(line)
    return updated


LAUNCHER_MARKER = "# Managed by pyinfra-toolkit"
LAUNCHER_KEYS = frozenset({"Type", "Name", "GenericName", "Comment", "Exec", "TryExec", "Icon", "Path",
                           "Terminal", "NoDisplay", "StartupNotify", "StartupWMClass", "Categories",
                           "MimeType", "Keywords", "OnlyShowIn", "NotShowIn"})
LAUNCHER_BOOLEANS = {"Terminal", "NoDisplay", "StartupNotify"}
LAUNCHER_SECRET = re.compile(r"(?i)(?:password|passwd|passphrase|secret|token|credential|api[_-]?key|private[_-]?key)\s*=|"
                             r"--(?:password|passwd|passphrase|secret|token|credential|api[-_]?key)(?:\s|=)|"
                             r"[a-z][a-z0-9+.-]*://[^/\s@]+:[^/\s@]+@|-----BEGIN [^-]*PRIVATE KEY-----")


def launcher_id(value):
    """Require a local basename rather than a path or option."""
    if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.+-]{0,119}\.desktop", value):
        raise ValueError("Invalid desktop launcher ID")
    return value


def launcher_key(key, autostart=False):
    """Recognize application fields and localized labels only."""
    return isinstance(key, str) and (key in LAUNCHER_KEYS or (autostart and key == "Hidden") or bool(re.fullmatch(
        r"(?:Name|GenericName|Comment|Keywords)\[[A-Za-z0-9_@.-]+\]", key)))


def validate_launchers(settings, *, autostart=False):
    """Accept reviewed application definitions, never executable configuration at import time."""
    if not isinstance(settings, dict):
        raise ValueError("desktop.launchers must be a mapping")
    for identity, entry in settings.items():
        launcher_id(identity)
        if not isinstance(entry, dict) or not all(launcher_key(key, autostart) for key in entry):
            raise ValueError("Unsupported desktop launcher field")
        mask = autostart and entry.get("Hidden") == "true" and entry.keys() <= {"Type", "Hidden"}
        if entry.get("Type", "Application") != "Application" or (not mask and (not entry.get("Name") or not entry.get("Exec"))):
            raise ValueError("Desktop entry requires Name and Exec for Type Application, except a hidden autostart mask")
        if autostart and "OnlyShowIn" in entry and "NotShowIn" in entry:
            raise ValueError("Autostart cannot specify both OnlyShowIn and NotShowIn")
        for key, value in entry.items():
            if not isinstance(value, str) or not value.isprintable() or LAUNCHER_SECRET.search(value):
                raise ValueError("Invalid or potentially sensitive desktop launcher value")
            if (key in LAUNCHER_BOOLEANS or key == "Hidden") and value not in {"true", "false"}:
                raise ValueError("Desktop launcher boolean must be true or false")
        if "%" in re.sub(r"%%|%[fFuUick]", "", entry.get("Exec", "")):
            raise ValueError("Unsupported desktop launcher Exec field code")
    return settings


def parse_launcher(content, *, autostart=False):
    """Read a simple desktop entry without evaluating its command or interpolation."""
    result = {}
    section = False
    for line in content.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if stripped == "[Desktop Entry]" and not section:
            section = True
            continue
        key, separator, value = line.partition("=")
        if not section or not separator or key in result or not launcher_key(key, autostart):
            raise ValueError("Unsupported or ambiguous desktop launcher structure")
        result[key] = value
    validate_launchers({"selected.desktop": result}, autostart=autostart)
    return {"Type": "Application", **result}


def launcher_text(entry, *, autostart=False):
    """Render deterministic, non-executable desktop entry content."""
    validate_launchers({"selected.desktop": entry}, autostart=autostart)
    fields = {"Type": "Application", **entry}
    return LAUNCHER_MARKER + "\n[Desktop Entry]\n" + "".join(f"{key}={value}\n" for key, value in sorted(fields.items()))


def launcher_metadata(path, directory=False):
    """Reject nonregular, foreign-owned or multiply linked configuration."""
    try:
        info = path.lstat()
    except FileNotFoundError:
        return None
    correct = stat.S_ISDIR(info.st_mode) if directory else stat.S_ISREG(info.st_mode)
    if not correct or info.st_uid != os.getuid() or (not directory and info.st_nlink != 1):
        raise ValueError("Unsafe desktop launcher path")
    if directory and info.st_mode & 0o022:
        raise ValueError("Unsafe writable launcher directory")
    return info


def read_launcher(path):
    """Read a regular, user-owned launcher, rejecting links and oversized data."""
    for parent in path.parents:
        if parent.is_symlink():
            raise ValueError("Unsafe launcher ancestor")
    info = launcher_metadata(path)
    if info is None:
        return None, None
    if info.st_size > 65536:
        raise ValueError("Desktop launcher is too large")
    return info, path.read_bytes()


def launcher_plan(directory, settings, *, autostart=False):
    """Compare all selected launchers before any write, refusing unmanaged conflicts."""
    validate_launchers(settings, autostart=autostart)
    if not settings:
        return []
    for parent in (directory, directory.parent, directory.parent.parent):
        launcher_metadata(parent, directory=True)
    changes = []
    for identity, entry in sorted(settings.items()):
        path = directory / identity
        info, original = read_launcher(path)
        wanted = launcher_text(entry, autostart=autostart).encode("utf-8")
        if original is not None:
            current = original.decode("utf-8")
            if parse_launcher(current, autostart=autostart) == {"Type": "Application", **entry}:
                continue
            if not current.startswith(LAUNCHER_MARKER + "\n"):
                raise ValueError("Refusing to overwrite an unmanaged desktop launcher")
        changes.append((path, info, original, wanted))
    return changes


def reconcile_launchers(directory, settings, apply=False, *, autostart=False):
    """Create or update only selected files as their owner; preview never writes."""
    changes = launcher_plan(directory, settings, autostart=autostart)
    if not apply or not changes:
        return bool(changes)
    directory.mkdir(mode=0o755, parents=True, exist_ok=True)
    launcher_metadata(directory, directory=True)
    for path, info, original, wanted in changes:
        with tempfile.NamedTemporaryFile(dir=directory, prefix=".pyinfra-launcher-", delete=False) as handle:
            temporary = Path(handle.name)
            try:
                os.fchmod(handle.fileno(), stat.S_IMODE(info.st_mode) if info else 0o644)
                if info and os.fstat(handle.fileno()).st_gid != info.st_gid:
                    os.fchown(handle.fileno(), -1, info.st_gid)
                handle.write(wanted)
                handle.flush()
                os.fsync(handle.fileno())
                current, content = read_launcher(path)
                if content != original or (info and (current is None or current.st_ino != info.st_ino)):
                    raise ValueError("Desktop launcher changed during deployment")
                if info is None:
                    os.link(temporary, path)
                else:
                    os.replace(temporary, path)
            finally:
                temporary.unlink(missing_ok=True)
    return True


def launcher_main():
    """Private target status/apply protocol; report no launcher contents."""
    try:
        mode, directory, *scope = sys.argv[1:]
        if mode not in {"status", "apply"} or scope not in ([], ["autostart"]):
            raise ValueError("Invalid launcher mode")
        changed = reconcile_launchers(Path(directory), json.load(sys.stdin), apply=mode == "apply", autostart=bool(scope))
        print("needed" if changed else "current")
    except (OSError, ValueError, TypeError, KeyError):
        print("Cannot safely manage selected desktop launchers; review files privately.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(launcher_main())
