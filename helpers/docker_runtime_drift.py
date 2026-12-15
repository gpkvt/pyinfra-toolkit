"""Compare supported immutable runtime fields without running or waking containers."""

import hmac
import json
from pathlib import PurePosixPath
import re

from helpers import docker_service_config


PUBLIC_FORMAT = "\t".join(("{{json .Id}}", "{{json .Mounts}}", "{{json .HostConfig.PortBindings}}",
                            "{{json .HostConfig.RestartPolicy}}", "{{json .HostConfig.NetworkMode}}",
                            "{{json .HostConfig.Privileged}}", "{{json .HostConfig.ReadonlyRootfs}}",
                            "{{json .HostConfig.CapAdd}}", "{{json .HostConfig.CapDrop}}"))
PRIVATE_FORMAT = PUBLIC_FORMAT + "\t{{json .Config.Env}}"
DOCKER = ("docker", "--host=unix:///var/run/docker.sock")


def service_policies(rendered):
    """Parse only the trusted rendered template, never arbitrary target YAML."""
    if rendered is None:
        return None
    try:
        import yaml  # pylint: disable=import-outside-toplevel
    except ImportError:
        return None
    try:
        data = yaml.safe_load(rendered)
    except yaml.YAMLError:
        raise ValueError("Cannot parse trusted Compose policy") from None
    if not isinstance(data, dict) or not isinstance(data.get("services"), dict):
        return None
    if not all(isinstance(value, dict) for value in data["services"].values()):
        return None
    return data["services"]


def mounts_match(wanted, actual):
    """Compare exact declared bind mounts; ignore image-created anonymous volumes."""
    if not isinstance(wanted, list) or not isinstance(actual, list):
        return None
    expected = set()
    for entry in wanted:
        if not isinstance(entry, str):
            return None
        parts = entry.split(":")
        if (len(parts) not in (2, 3) or not all(item.startswith("/") for item in parts[:2])
                or len(parts) == 3 and parts[2] not in ("ro", "rw")):
            return None
        expected.add((str(PurePosixPath(parts[0])), str(PurePosixPath(parts[1])), len(parts) == 2 or parts[2] == "rw"))
    observed = set()
    for entry in actual:
        if not isinstance(entry, dict) or not isinstance(entry.get("Type"), str):
            return None
        if entry["Type"] == "bind":
            if not isinstance(entry.get("Source"), str) or not isinstance(entry.get("Destination"), str) or not isinstance(entry.get("RW"), bool):
                return None
            observed.add((str(PurePosixPath(entry["Source"])), str(PurePosixPath(entry["Destination"])), entry["RW"]))
    return observed == expected


def address(value):
    """Normalize Docker's representations of a wildcard bind."""
    return "*" if value in ("", "0.0.0.0", "::") else value


def ports_match(wanted, actual):
    """Compare selected static published ports from HostConfig, not live listeners."""
    if not isinstance(wanted, list) or actual is not None and not isinstance(actual, dict):
        return None
    expected = set()
    for entry in wanted:
        if not isinstance(entry, str):
            return None
        match = re.fullmatch(r"(?:(\d+(?:\.\d+){3}):)?(\d+):(\d+)(?:/(tcp|udp))?", entry)
        if not match:
            return None
        host, port, target, protocol = match.groups()
        expected.add((target + "/" + (protocol or "tcp"), address(host or ""), port))
    observed = set()
    for target, bindings in (actual or {}).items():
        if bindings is None:
            continue
        if not isinstance(bindings, list):
            return None
        for binding in bindings:
            if not isinstance(binding, dict) or not all(isinstance(binding.get(key), str) for key in ("HostIp", "HostPort")):
                return None
            observed.add((target, address(binding["HostIp"]), binding["HostPort"]))
    return expected == observed


def capabilities_match(wanted, actual):
    """Docker may expose the Linux CAP_ prefix in its immutable host configuration."""
    if not isinstance(wanted, list) or actual is not None and not isinstance(actual, list):
        return None
    if not all(isinstance(value, str) for value in [*wanted, *(actual or [])]):
        return None
    return {value.upper().removeprefix("CAP_") for value in wanted} == {
        value.upper().removeprefix("CAP_") for value in actual or []
    }


def expand(value, variables):
    """Resolve the narrow Compose interpolation syntax used by managed templates."""
    pattern = r"\$\$|\$\{([A-Za-z_][A-Za-z0-9_]*)(?:(:-|:\?|-|\?)([^{}]*))?\}"
    unresolved = False
    def replacement(match):
        nonlocal unresolved
        if match[0] == "$$":
            return "$"
        key, operator, argument = match.groups()
        if key in variables and (variables[key] or operator not in (":-", ":?")):
            return variables[key]
        if operator in (":-", "-"):
            return argument or ""
        unresolved = True
        return ""
    text = re.sub(pattern, replacement, value)
    if unresolved or re.search(r"\$\{?|\$[A-Za-z_]", re.sub(pattern, "", value)):
        return None
    return text


def environment_match(wanted, actual, variables):
    """Compare explicit environment entries, not image defaults; no values leave memory."""
    if not isinstance(actual, list):
        return None
    if isinstance(wanted, list):
        if not all(isinstance(item, str) and "=" in item for item in wanted):
            return None
        entries = [item.split("=", 1) for item in wanted]
    elif isinstance(wanted, dict):
        entries = list(wanted.items())
    else:
        return None
    observed = {}
    for value in actual:
        if not isinstance(value, str) or "=" not in value:
            return None
        key, content = value.split("=", 1)
        if key in observed:
            return None
        observed[key] = content
    unknown = False
    for key, value in entries:
        if not isinstance(key, str) or not isinstance(value, (str, int)) or isinstance(value, bool):
            unknown = True
            continue
        expected = expand(str(value), variables)
        if expected is None:
            unknown = True
        elif key not in observed or not hmac.compare_digest(observed[key].encode(), expected.encode()):
            return False
    return None if unknown else True


def runtime_fields_current(policy, row, variables=None):
    """Compare supported immutable fields, with mismatch precedence over unknown."""
    mounts, ports, restart, network, privileged, readonly, cap_add, cap_drop, *env = row
    if not isinstance(restart, dict) or not isinstance(network, str):
        return None
    expected_restart = policy.get("restart", "no")
    if expected_restart in ("no", "always", "unless-stopped", "on-failure"):
        if (restart.get("Name") or "no") != expected_restart:
            return False
        if expected_restart == "on-failure" and restart.get("MaximumRetryCount") != 0:
            return False
    if "network_mode" in policy and network != policy["network_mode"]:
        return False
    if "network_mode" not in policy and (network in ("host", "none") or network.startswith("container:")):
        return False
    if any(not isinstance(value, bool) for value in (privileged, readonly)):
        return None
    if privileged != policy.get("privileged", False) or readonly != policy.get("read_only", False):
        return False
    results = [mounts_match(policy.get("volumes", []), mounts), ports_match(policy.get("ports", []), ports),
               capabilities_match(policy.get("cap_add", []), cap_add), capabilities_match(policy.get("cap_drop", []), cap_drop)]
    if env and variables is not None:
        results.append(environment_match(policy.get("environment", {}), env[0], variables))
    return False if False in results else None if None in results else True


def container_policies(identities, policies, query, credentials=False):
    """Batch read only selected immutable fields for known project containers."""
    if not identities or not policies:
        return None
    selected = {identity: (project, service) for identity, (project, service) in identities.items()
                if project in policies and service in policies[project][0]}
    if not selected:
        return None
    output = query(*DOCKER, "inspect", "--type", "container", "--format",
                   PRIVATE_FORMAT if credentials else PUBLIC_FORMAT, "--", *sorted(selected))
    seen = set()
    unknown = False
    for line in output.splitlines():
        fields = [json.loads(value) for value in line.split("\t")]
        if len(fields) != (10 if credentials else 9):
            return None
        identity = fields[0]
        if identity not in selected or identity in seen:
            return None
        seen.add(identity)
        project, service = selected[identity]
        services, variables = policies[project]
        result = runtime_fields_current(services[service], fields[1:], variables if credentials else None)
        if result is False:
            return False
        unknown |= result is None
    return None if unknown or seen != set(selected) else True


def expected_policy(name, options, timezone, credentials, home, template):
    """Build selected runtime policy from exactly the trusted deployment template."""
    variables = docker_service_config.compose_options(name, options, timezone, credentials)
    if variables is None:
        return None
    rendered = docker_service_config.render_compose(template, {**variables, "homedir": str(home)})
    policies = service_policies(rendered)
    if policies is None:
        return None
    # AppFlowy's dotenv has chained Compose interpolation; the exact file is
    # compared separately. Do not guess its process environment from raw text.
    environment = None
    if credentials is not None and name != "appflowy":
        environment = docker_service_config.private_environment(name, options, credentials, options.get("version"))
        if name not in docker_service_config.PRIVATE_SERVICES:
            environment = {}
    return policies, environment
