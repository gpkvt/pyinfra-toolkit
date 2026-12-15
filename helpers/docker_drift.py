"""Read-only evidence for managed Compose projects, never reconcile or wake containers."""

import json
import os
import re
import stat

from helpers import docker_config
from helpers.storage_drift import regular_bytes


# This identifies the same generated service shape as tasks/docker_cleanup.py.
START = re.compile(r"ExecStart=/usr/bin/docker compose -f docker-compose\.yml(?: -f docker-compose\.sablier\.yml)? up (?:--no-start|-d)")
STOP = re.compile(r"ExecStop=/usr/bin/docker compose -f docker-compose\.yml(?: -f docker-compose\.sablier\.yml)? (?:down|stop [a-zA-Z0-9_-]+(?: [a-zA-Z0-9_-]+)*)")
LIST_FORMAT = "\t".join((
    '{{json (.Label "com.docker.compose.project.working_dir")}}',
    '{{json (.Label "com.docker.compose.service")}}',
    '{{json (.Label "sablier.enable")}}',
    '{{json (.Label "sablier.group")}}',
    '{{json .State}}',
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
    output = query("docker", "--host=unix:///var/run/docker.sock", "ps", "--all", "--filter",
                   "label=com.docker.compose.project.working_dir", "--format", LIST_FORMAT)
    result = {}
    for line in output.splitlines():
        if not line.strip():
            continue
        row = [json.loads(value) for value in line.split("\t")]
        if len(row) != 5 or not all(isinstance(value, str) for value in row):
            raise ValueError("Invalid local Docker response")
        directory, service, enabled, group, state = row
        if not directory or not service or state not in {"created", "running", "paused", "restarting", "removing", "exited", "dead"}:
            raise ValueError("Incomplete local Docker response")
        result.setdefault(directory, []).append((service, enabled, group))
    return result


def project_policy(name, options, sablier, unit, home):
    """Compare saved unit mode, optional explicit stop services, and override metadata."""
    if not isinstance(options.get("sablier", {}), dict):
        raise ValueError("Invalid Docker Sablier configuration")
    enabled, group, stop_dependencies = docker_config.sablier_policy(name, options, sablier)
    if not isinstance(enabled, bool) or not isinstance(stop_dependencies, bool):
        raise ValueError("Invalid Docker lifecycle policy")
    if enabled and (not isinstance(group, str) or not group.strip()):
        raise ValueError("Invalid Docker Sablier group")
    prefix = "/usr/bin/docker compose -f docker-compose.yml"
    if enabled:
        prefix += " -f docker-compose.sablier.yml"
    expected_start = "ExecStart=" + prefix + (" up --no-start" if enabled else " up -d")
    if unit[0] != expected_start:
        return False, enabled, group
    stop = "ExecStop=" + prefix + (" down" if stop_dependencies else " stop ")
    if stop_dependencies and unit[1] != stop or not stop_dependencies and not unit[1].startswith(stop):
        return False, enabled, group
    if not stop_dependencies and "app_services" in options:
        services = options["app_services"]
        if not isinstance(services, (list, tuple)) or not services or not all(isinstance(item, str) for item in services):
            raise ValueError("Invalid Docker application services")
        if unit[1] != stop + " ".join(services):
            return False, enabled, group
    override = home / ".docker" / name / "docker-compose.sablier.yml"
    if enabled and not file_metadata(override, 0o640):
        return False, enabled, group
    if not enabled and (override.exists() or override.is_symlink()):
        return False, enabled, group
    return True, enabled, group


def projects_current(desired, sablier, home, query):
    """Detect verified ownership/configuration drift; matching partial evidence stays unknown."""
    if not isinstance(desired, dict) or not isinstance(sablier, dict):
        raise ValueError("Invalid Docker mapping")
    if not all(isinstance(name, str) and re.fullmatch(r"[A-Za-z0-9_.-]+", name)
               and name not in {".", ".."} and isinstance(options, dict) for name, options in desired.items()):
        raise ValueError("Invalid Docker project configuration")
    units = managed_units(home)
    if set(units) - set(desired):
        return False
    policies = {}
    for name in sorted(set(desired) & docker_config.managed_service_names()):
        options = desired[name]
        if name == "mdmesh" and not options.get("domain"):
            continue
        path = home / ".config/systemd/user" / (name + ".service")
        if name not in units:
            # A foreign or ambiguous unit is not proof of missing toolkit state.
            if path.exists() or path.is_symlink():
                continue
            return False
        if not file_metadata(path, 0o644) or not file_metadata(home / ".docker" / name / "docker-compose.yml", 0o640):
            return False
        current, enabled, group = project_policy(name, options, sablier, units[name], home)
        if not current:
            return False
        selected = options.get("sablier_services") if enabled else None
        if selected is not None and (not isinstance(selected, (list, tuple)) or not selected
                                     or not all(isinstance(item, str) and item for item in selected)):
            raise ValueError("Invalid Docker Sablier service selection")
        policies[name] = enabled, group, selected
    if not policies:
        return None
    containers = container_rows(query)
    for name, (enabled, group, selected) in policies.items():
        rows = containers.get(str(home / ".docker" / name), [])
        if not rows:
            return False
        if enabled and selected is not None and not set(selected) <= {service for service, _, _ in rows}:
            return False
        for service, label, actual_group in rows:
            if enabled and (selected is None or service in selected) and (label != "true" or actual_group != group):
                return False
            if (not enabled or selected is not None and service not in selected) and label == "true":
                return False
    # Presence and labels do not establish equivalence of generated Compose,
    # image content, mounts, ports or secret-backed environment.
    return None
