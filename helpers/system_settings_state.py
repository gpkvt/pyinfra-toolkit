"""Track deployed sysctl parameters and udev rules so retired ones can be removed safely."""

import hashlib
import json
import re
from io import StringIO

import pyinfra
from pyinfra.facts.files import FileContents

STATE_DIRECTORY = "/var/lib/pyinfra-toolkit"
STATE_FILE = f"{STATE_DIRECTORY}/system-settings.json"
SYSCTL_FILE = "/etc/sysctl.d/99-local.conf"
UDEV_DIRECTORY = "/etc/udev/rules.d"
SYSCTL_KEY = re.compile(r"[a-zA-Z0-9_.-]+")
UDEV_FILENAME = re.compile(r"[0-9]{2}-[a-zA-Z0-9_.-]+\.rules")


def text(lines):
    """Return file text from a FileContents fact; a missing file has no text."""
    return "\n".join(lines) + "\n" if lines else ""


def digest(content):
    """Identify deployed rule content without storing the rules themselves."""
    return hashlib.sha256(content.encode()).hexdigest()


def sysctl_value(value):
    """Return a configured or persisted value in one comparable form."""
    items = value if isinstance(value, list) else [value]
    return " ".join(" ".join(str(item) for item in items).split())


def parse(content):
    """Read the recorded state, refusing anything that could name another file."""
    if not content.strip():
        return {"sysctl": {}, "udev": {}}
    try:
        state = json.loads(content)
        sysctl, udev = state["sysctl"], state["udev"]
        valid = (
            all(SYSCTL_KEY.fullmatch(key) and isinstance(value, str) for key, value in sysctl.items())
            and all(UDEV_FILENAME.fullmatch(name) and isinstance(value, str) for name, value in udev.items())
        )
    except (ValueError, KeyError, TypeError, AttributeError):
        valid = False
    if not valid:
        raise ValueError(f"Invalid {STATE_FILE}; review it, or delete it to stop tracking deployed settings")
    return {"sysctl": sysctl, "udev": udev}


def render(state):
    """Return stable state file content."""
    return json.dumps(state, indent=2, sort_keys=True) + "\n"


def _assignment(line):
    """Return the key and comparable value of one active sysctl line."""
    key, separator, value = line.partition("=")
    if not separator or line.lstrip().startswith(("#", ";")):
        return None, None
    return key.strip(), sysctl_value(value)


def reconcile_sysctl(content, desired, recorded):
    """Return updated file text and retired keys kept because their value was edited.

    Each configured key ends up with exactly one assignment. Of the retired keys,
    only assignments that still hold the deployed value are removed.
    """
    lines = content.splitlines()
    assignments = [_assignment(line) for line in lines]
    current = {
        key for key, value in desired.items()
        if [found for name, found in assignments if name == key] == [value]
    }
    result, edited = [], []
    for line, (key, value) in zip(lines, assignments):
        if key in desired and key not in current:
            continue
        if key in recorded and key not in desired:
            if value == recorded[key]:
                continue
            edited.append(key)
        result.append(line)
    result.extend(f"{key} = {value}" for key, value in desired.items() if key not in current)
    if result == lines:
        return content, edited
    return text(result), edited


def read_deployed_settings(host_module):
    """Return recorded settings; an absent record means nothing was deployed."""
    return parse(text(host_module.get_fact(FileContents, path=STATE_FILE, _sudo=True)))


def persist_sysctl(desired, recorded, host_module, files_module):
    """Persist configured parameters and remove retired ones, preserving other lines."""
    if not desired and not recorded:
        return
    lines = host_module.get_fact(FileContents, path=SYSCTL_FILE, _sudo=True)
    content = text(lines)
    updated, edited = reconcile_sysctl(content, desired, recorded)
    for key in edited:
        pyinfra.logger.warning(
            "Keeping retired sysctl %s in %s: its value was changed on the target", key, SYSCTL_FILE,
        )
    if updated == content:
        return
    if not updated:
        files_module.file(
            name="Remove empty sysctl configuration", path=SYSCTL_FILE, present=False, _sudo=True,
        )
        return
    # Keep the ownership and permissions of an existing file.
    metadata = {"user": "root", "group": "root", "mode": "644"} if lines is None else {}
    files_module.put(
        name="Persist sysctl parameters", src=StringIO(updated), dest=SYSCTL_FILE, _sudo=True, **metadata,
    )


def remove_retired_udev(desired, recorded, host_module, files_module):
    """Delete unedited rule files that are no longer configured and return the operations."""
    operations = []
    for filename in sorted(recorded.keys() - desired.keys()):
        path = f"{UDEV_DIRECTORY}/{filename}"
        lines = host_module.get_fact(FileContents, path=path, _sudo=True)
        if lines is None:
            continue
        if digest(text(lines)) != recorded[filename]:
            pyinfra.logger.warning("Keeping retired udev rules %s: the file was changed on the target", path)
            continue
        operations.append(files_module.file(
            name=f"Remove retired udev rules: {filename}", path=path, present=False, _sudo=True,
        ))
    return operations


def record_deployed_settings(deployed, recorded, files_module):
    """Update the record when it changed, or remove it when nothing is deployed."""
    if deployed == recorded:
        return
    if not any(deployed.values()):
        files_module.file(
            name="Remove record of deployed sysctl parameters and udev rules",
            path=STATE_FILE, present=False, _sudo=True,
        )
        return
    files_module.directory(
        name="Create pyinfra-toolkit state directory",
        path=STATE_DIRECTORY, user="root", group="root", mode="755", _sudo=True,
    )
    files_module.put(
        name="Record deployed sysctl parameters and udev rules",
        src=StringIO(render(deployed)), dest=STATE_FILE, user="root", group="root", mode="644", _sudo=True,
    )
