"""Read-only evidence for managed Compose projects, never reconcile or wake containers."""

import hmac
import json
import os
from pathlib import Path
import re
import stat

from helpers import docker_config, docker_runtime_drift, docker_service_config
from helpers.storage_drift import regular_bytes, unit_state_current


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


def projects_current(desired, sablier, home, query, repository=None, timezone="UTC", secrets=None):
    """Combine verified project ownership, artifacts and selected local runtime policy."""
    if not isinstance(desired, dict) or not isinstance(sablier, dict):
        raise ValueError("Invalid Docker mapping")
    if not all(isinstance(name, str) and re.fullmatch(r"[A-Za-z0-9_.-]+", name)
               and name not in {".", ".."} and isinstance(options, dict) for name, options in desired.items()):
        raise ValueError("Invalid Docker project configuration")
    units = managed_units(home)
    if set(units) - set(desired):
        return False
    policies = {}
    runtime = {}
    unknown = bool(set(desired) - docker_config.managed_service_names())
    for name in sorted(set(desired) & docker_config.managed_service_names()):
        options = desired[name]
        if name == "mdmesh" and not options.get("domain"):
            continue
        path = home / ".config/systemd/user" / (name + ".service")
        if name not in units:
            # A foreign or ambiguous unit is not proof of missing toolkit state.
            if path.exists() or path.is_symlink():
                unknown = True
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
        credentials = None if secrets is None else secrets.get(name, {})
        _, _, stop_dependencies = docker_config.sablier_policy(name, options, sablier)
        unknown |= not stop_dependencies and "app_services" not in options
        try:
            artifacts = service_artifacts_current(name, options, home, repository, timezone, credentials, enabled, group, selected)
            if artifacts is False:
                return False
            unknown |= artifacts is None
            template = read_template(repository, f"templates/docker/{name}/docker-compose.yml.j2")
            expected_services = docker_service_config.service_names(template) if template is not None else None
            if template is not None:
                env_template = read_template(repository, "templates/docker/appflowy/.env.j2") if name == "appflowy" else None
                policy = docker_runtime_drift.expected_policy(name, options, timezone, credentials, home, template, env_template)
                if policy is not None:
                    runtime[name] = policy
        except (OSError, ValueError, TypeError, KeyError):
            expected_services = None
        unknown |= expected_services is None or name not in runtime
        policies[name] = enabled, group, selected, expected_services
    if not policies:
        return None
    containers = container_rows(query)
    identities = {}
    for name, (enabled, group, selected, expected_services) in policies.items():
        rows = containers.get(str(home / ".docker" / name), [])
        if not rows:
            return False
        observed_services = {service for service, _, _, _ in rows}
        if expected_services is not None and set(expected_services) != observed_services:
            return False
        if enabled and selected is not None and not set(selected) <= observed_services:
            return False
        for service, label, actual_group, identity in rows:
            if identity in identities:
                raise ValueError("Duplicate local container identity")
            identities[identity] = (name, service)
            if enabled and (selected is None or service in selected) and (label != "true" or actual_group != group):
                return False
            if (not enabled or selected is not None and service not in selected) and label == "true":
                return False
    images = images_current(identities, desired, query)
    if images is False:
        return False
    actual = docker_runtime_drift.container_policies(identities, runtime, query, secrets is not None)
    if actual is False:
        return False
    complete_runtime = all(name in runtime and service in runtime[name][0]
                           for name, service in identities.values())
    return True if not unknown and images is True and actual is True and complete_runtime else None


# Explicit image settings passed through by these deployment tasks. Defaults
# and dynamically resolved image versions are intentionally not inferred here.
IMAGE_OPTIONS = {
    "adguard_home": {"adguard-home": "image"},
    "forgejo": {"forgejo": "image"},
    "grav": {"grav": "image"},
    "homepage": {"homepage": "image"},
    "homeassistant": {"homeassistant": "image"},
    "huginn": {"web": "image", "threaded": "image", "db": "postgres_image"},
    "linkwarden": {"linkwarden": "image"},
    "nocodb": {"nocodb": "image"},
    "paperless": {"webserver": "image"},
    "portainer": {"portainer": "image"},
    "snipe-it": {"app": "image"},
    "tasmoadmin": {"tasmoadmin": "image"},
    "vaultwarden": {"vaultwarden": "image"},
    "wallabag": {"wallabag": "image"},
    "wg-easy": {"wg-easy": "image"},
    "firefly-iii": {"app": "image", "fints": "fints_image"},
}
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


def images_current(identities, desired, query):
    """Inspect only image references/IDs; compare the local image, never pull or start."""
    if not identities:
        return None
    raw = query(*DOCKER, "inspect", "--type", "container", "--format", IMAGE_FORMAT, "--", *sorted(identities))
    references = {}
    seen = set()
    for line in raw.splitlines():
        identity, reference, image_id = (json.loads(value) for value in line.split("\t"))
        if identity not in identities or identity in seen or not isinstance(image_id, str) or not re.fullmatch(r"sha256:[0-9a-f]{64}", image_id):
            raise ValueError("Unexpected local image evidence")
        seen.add(identity)
        normalized = image_reference(reference)
        project, service = identities[identity]
        key = IMAGE_OPTIONS.get(project, {}).get(service)
        if key and key in desired[project] and normalized != image_reference(desired[project][key]):
            return False
        references.setdefault(reference, set()).add(image_id)
    if seen != set(identities):
        return None
    ordered = sorted(references)
    current = query(*DOCKER, "image", "inspect", "--format", "{{.Id}}", "--", *ordered).splitlines()
    if len(current) != len(ordered) or any(not re.fullmatch(r"sha256:[0-9a-f]{64}", value) for value in current):
        return None
    return all(references[reference] == {image_id} for reference, image_id in zip(ordered, current, strict=True))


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


def provider_current(options, home, repository, query):
    """Compare saved Sablier provider/session policy and the local infrastructure container."""
    if not isinstance(options, dict) or options.get("enabled", False) is not True:
        return None
    strategy = options.get("provider_strategy", "pause")
    version = options.get("version", "latest")
    duration = options.get("default_duration", "15m")
    if strategy not in ("stop", "pause") or not isinstance(version, str) or not version.strip() or not isinstance(duration, str):
        return None
    project = home / ".docker/sablier"
    unknown = False
    for filename, template, values in (
        ("sablier.yaml", "templates/sablier/sablier.yaml.j2", {"provider_strategy": strategy, "default_duration": duration}),
        ("docker-compose.yml", "templates/docker/sablier/docker-compose.yml.j2", {"sablier_version": version.strip(), "homedir": str(home)}),
    ):
        path = project / filename
        if not file_metadata(path, 0o640):
            return False
        expected = simple_template(repository, template, values)
        if expected is not None and regular_bytes(path).decode("utf-8").splitlines() != expected.splitlines():
            return False
        unknown |= expected is None
    rows = query(*DOCKER, "ps", "--all", "--filter", "label=com.docker.compose.project.working_dir=" + str(project),
                 "--filter", "label=com.docker.compose.service=sablier", "--format", "{{.State}}").splitlines()
    if not rows:
        return False
    if len(rows) != 1 or rows[0] not in {"running", "paused", "created", "exited", "dead", "restarting", "removing"}:
        return None
    if rows[0] in {"created", "exited", "dead"}:
        return False
    # Provider infrastructure must run, unlike the on-demand application containers.
    return None if unknown or rows[0] != "running" else True


def power_policy_current(configured, root, repository, query):
    """Check battery policy files and explicit monitor lifecycle, never execute a power event."""
    if not isinstance(configured.get("docker"), dict) or not configured["docker"]:
        return None
    if configured.get("docker_power_monitor", True) is not True:
        return None
    names = configured.get("docker_power_save", [])
    if not isinstance(names, list) or not all(isinstance(name, str) and len(name) <= 255 and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*", name) for name in names) or len(names) != len(set(names)):
        return None
    sablier = configured.get("docker_sablier", {})
    if not isinstance(sablier, dict) or not isinstance(sablier.get("enabled", False), bool):
        return None
    raw = regular_bytes(root / "etc/docker/battery-containers.conf")
    expected = ["BATTERY_CONTAINERS=(", *names, ")"]
    if raw is None or [line.strip() for line in raw.decode("utf-8").splitlines() if line.strip() and not line.lstrip().startswith("#")] != expected:
        return False
    unknown = repository is None
    for name, relative in (
        ("docker-power-manager", "usr/local/sbin/docker-power-manager"),
        ("docker-power-monitor", "usr/local/sbin/docker-power-monitor"),
        ("docker-power-monitor.service", "etc/systemd/system/docker-power-monitor.service"),
    ):
        actual = regular_bytes(root / relative)
        if actual is None:
            return False
        desired = regular_bytes(repository / "files/docker-battery-saver" / name) if repository is not None else None
        if desired is not None and actual != desired:
            return False
        unknown |= desired is None
    lifecycle = unit_state_current("docker-power-monitor.service", not sablier.get("enabled", False), query) if root == Path("/") else None
    if lifecycle is False:
        return False
    return None if unknown or lifecycle is None else True


def read_template(repository, relative):
    """Read only fixed trusted repository templates; no target or remote includes."""
    if repository is None:
        return None
    raw = regular_bytes(repository / relative)
    return raw.decode("utf-8") if raw is not None else None


def service_artifacts_current(name, options, home, repository, timezone, credentials, enabled, group, selected):
    """Compare exact generated Compose and selected private dotenv without executing Compose."""
    if repository is None:
        return None
    directory = home / ".docker" / name
    template = read_template(repository, f"templates/docker/{name}/docker-compose.yml.j2")
    if template is None:
        return None
    variables = docker_service_config.compose_options(name, options, timezone, credentials)
    unknown = variables is None
    if variables is not None:
        rendered = docker_service_config.render_compose(template, {**variables, "homedir": str(home)})
        if rendered is None:
            unknown = True
        elif regular_bytes(directory / "docker-compose.yml") != rendered.encode():
            return False
    if enabled:
        if selected is None:
            selected = docker_service_config.service_names(template)
        source = read_template(repository, "templates/docker/sablier-override.yml.j2")
        if not source or not selected:
            unknown = True
        else:
            rendered = docker_service_config.render_compose(source, {"sablier_services": sorted(selected), "sablier_group": group})
            if rendered is None:
                unknown = True
            elif regular_bytes(directory / "docker-compose.sablier.yml") != rendered.encode():
                return False
    if name not in docker_service_config.PRIVATE_SERVICES:
        return None if unknown else True
    env = directory / ".env"
    if (name not in {"homepage", "vaultwarden"} or env.exists() or env.is_symlink()) and not file_metadata(env, 0o600):
        return False
    if credentials is None:
        return None  # No private file contents are opened without explicit vault data.
    version = options.get("version")
    if name == "mdmesh" and (version is None or version == "latest"):
        # The release is resolved only by deployment; saved evidence cannot prove latest.
        raw = regular_bytes(env)
        matches = re.findall(rb"^CURRENT_VERSION='(\d+\.\d+\.\d+)'$", raw or b"", flags=re.MULTILINE)
        if len(matches) != 1:
            return None
        version = matches[0].decode("ascii")
        unknown = True
    if name == "appflowy":
        source = read_template(repository, "templates/docker/appflowy/.env.j2")
        if source is None:
            return None
        expected = docker_service_config.appflowy_env(source, options, credentials)
    else:
        values = docker_service_config.private_environment(name, options, credentials, version)
        if values is None:
            return None
        expected = docker_service_config.env_text(name, values)
    if not expected:
        if env.exists() or env.is_symlink():
            return False
    else:
        if not file_metadata(env, 0o600):
            return False
        actual = regular_bytes(env)
        if actual is None or not hmac.compare_digest(actual, expected.encode()):
            return False
    return None if unknown else True
