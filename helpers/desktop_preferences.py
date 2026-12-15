"""Parse and merge portable freedesktop user preferences without executing shell syntax."""

import re
from pathlib import PurePosixPath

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
