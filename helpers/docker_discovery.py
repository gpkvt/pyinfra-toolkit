"""Discover owned local Compose projects and image references for upstream freshness."""

import json
import os
import re
import stat

from helpers.local_files import regular_bytes


# This identifies the same generated service shape as tasks/docker_cleanup.py.
START = re.compile(r"ExecStart=/usr/bin/docker compose -f docker-compose\.yml(?: -f docker-compose\.sablier\.yml)? up (?:--no-start|-d)")
STOP = re.compile(r"ExecStop=/usr/bin/docker compose -f docker-compose\.yml(?: -f docker-compose\.sablier\.yml)? (?:down|stop [a-zA-Z0-9_-]+(?: [a-zA-Z0-9_-]+)*)")
LIST_FORMAT = "\t".join((
    '{{json (.Label "com.docker.compose.project.working_dir")}}',
    '{{json (.Label "com.docker.compose.service")}}',
    '{{json (.Label "sablier.enable")}}',
    '{{json (.Label "sablier.group")}}',
    '{{json .State}}',
    '{{json .ID}}',
))


def managed_unit(raw, project):
    """Recognize the cleanup ownership signature, not arbitrary similarly named units."""
    if raw is None:
        return None
    lines = raw.decode("utf-8").splitlines()
    if not {f"WorkingDirectory={project}", "Type=oneshot", "RemainAfterExit=yes"} <= set(lines):
        return None
    start = [line for line in lines if line.startswith("ExecStart=")]
    stop = [line for line in lines if line.startswith("ExecStop=")]
    if len(start) != 1 or len(stop) != 1 or not START.fullmatch(start[0]) or not STOP.fullmatch(stop[0]):
        return None
    return start[0], stop[0]


def managed_units(home):
    """Discover only verified generated units under the selected account's home."""
    directory = home / ".config/systemd/user"
    if directory.is_symlink() or any(parent.is_symlink() for parent in directory.parents):
        raise ValueError("Unsafe Docker unit directory")
    try:
        paths = sorted(directory.iterdir())
    except FileNotFoundError:
        return {}
    result = {}
    for path in paths:
        if path.suffix != ".service" or not re.fullmatch(r"[a-z0-9_-]+", path.stem) or path.is_symlink():
            continue
        if not stat.S_ISREG(path.lstat().st_mode):
            continue
        unit = managed_unit(regular_bytes(path), home / ".docker" / path.stem)
        if unit is not None:
            result[path.stem] = unit
    return result


def file_metadata(path, mode):
    """Check managed file presence and metadata without reading Compose or private env values."""
    if path.is_symlink() or any(parent.is_symlink() for parent in path.parents):
        raise ValueError("Unsafe Docker project path")
    try:
        info = path.lstat()
    except FileNotFoundError:
        return False
    if not stat.S_ISREG(info.st_mode):
        raise ValueError("Nonregular Docker project file")
    return info.st_uid == os.getuid() and stat.S_IMODE(info.st_mode) == mode


def container_rows(query):
    """Inspect only selected public label/state columns on the standard local Docker socket."""
    output = query("docker", "--host=unix:///var/run/docker.sock", "ps", "--all", "--no-trunc", "--filter",
                   "label=com.docker.compose.project.working_dir", "--format", LIST_FORMAT)
    result = {}
    for line in output.splitlines():
        if not line.strip():
            continue
        row = [json.loads(value) for value in line.split("\t")]
        if len(row) != 6 or not all(isinstance(value, str) for value in row):
            raise ValueError("Invalid local Docker response")
        directory, service, enabled, group, state, identity = row
        if not re.fullmatch(r"[0-9a-f]{64}", identity):
            raise ValueError("Invalid local container identity")
        if not directory or not service or state not in {"created", "running", "paused", "restarting", "removing", "exited", "dead"}:
            raise ValueError("Incomplete local Docker response")
        result.setdefault(directory, []).append((service, enabled, group, identity))
    return result


DOCKER = ("docker", "--host=unix:///var/run/docker.sock")
IMAGE_FORMAT = "\t".join(("{{json .Id}}", "{{json .Config.Image}}", "{{json .Image}}"))


def image_reference(value):
    """Normalize Docker Hub aliases and implicit latest without accepting CLI options."""
    if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:/@+-]*", value):
        raise ValueError("Invalid image reference")
    first = value.split("/", 1)[0]
    if "/" not in value:
        value = "docker.io/library/" + value
    elif "." not in first and ":" not in first and first != "localhost":
        value = "docker.io/" + value
    if value.startswith("index.docker.io/"):
        value = "docker.io/" + value.removeprefix("index.docker.io/")
    if "/" in value and value.split("/", 1)[0] in {"docker.io", "registry-1.docker.io"}:
        value = "docker.io/" + value.split("/", 1)[1]
        if value.count("/") == 1:
            value = "docker.io/library/" + value.split("/", 1)[1]
    if "@" not in value and ":" not in value.rsplit("/", 1)[-1]:
        value += ":latest"
    return value


def simple_template(repository, relative, values):
    """Read a fixed literal template; substitute only known single-line variables."""
    if repository is None:
        return None
    raw = regular_bytes(repository / relative)
    if raw is None:
        return None
    text = raw.decode("utf-8")
    if any(not isinstance(value, str) or not value.strip() or not value.isprintable() for value in values.values()):
        raise ValueError("Invalid infrastructure template value")
    for key, value in values.items():
        text = text.replace("{{ " + key + " }}", value)
    if "{{" in text or "{%" in text or "{#" in text:
        return None
    return text
