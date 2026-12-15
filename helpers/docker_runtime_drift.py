"""Compare supported immutable runtime fields without running or waking containers."""

from decimal import Decimal
import hmac
import json
from pathlib import PurePosixPath
import re
import shlex

from helpers import docker_service_config


PUBLIC_FORMAT = "\t".join(("{{json .Id}}", "{{json .Mounts}}", "{{json .HostConfig.PortBindings}}",
                            "{{json .HostConfig.RestartPolicy}}", "{{json .HostConfig.NetworkMode}}",
                            "{{json .HostConfig.Privileged}}", "{{json .HostConfig.ReadonlyRootfs}}",
                            "{{json .HostConfig.CapAdd}}", "{{json .HostConfig.CapDrop}}"))
PRIVATE_FORMAT = PUBLIC_FORMAT + "\t" + "\t".join(("{{json .Config.Env}}", "{{json .Config.Cmd}}",
                                                     "{{json .Config.Entrypoint}}", "{{json .Config.Healthcheck}}", "{{json .Image}}"))
IMAGE_POLICY_FORMAT = "\t".join(("{{json .Id}}", "{{json .Config.Cmd}}", "{{json .Config.Entrypoint}}", "{{json .Config.Healthcheck}}"))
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


VARIABLE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
DURATION = re.compile(r"(\d+(?:\.\d+)?|\.\d+)(ns|us|µs|μs|ms|s|m|h)")
DURATION_UNITS = {"ns": 1, "us": 1000, "µs": 1000, "μs": 1000, "ms": 1000000,
                  "s": 1000000000, "m": 60000000000, "h": 3600000000000}


def closing_brace(value, start):
    """Locate a balanced Compose expression without evaluating its content."""
    depth = 1
    for index in range(start, len(value)):
        if value[index] == "{":
            depth += 1
        elif value[index] == "}":
            depth -= 1
            if depth == 0:
                return index
    raise ValueError("Unbalanced Compose variable")


def variable_value(expression, variables, depth):
    """Apply unset/empty operators without exposing required-variable messages."""
    match = VARIABLE.match(expression)
    if not match:
        raise ValueError("Unsupported Compose expression")
    key = match[0]
    suffix = expression[match.end():]
    present = key in variables
    value = variables.get(key, "")
    if not isinstance(value, str):
        raise ValueError("Invalid Compose variable")
    if not suffix:
        if not present:
            raise ValueError("Unresolved Compose variable")
        return value
    operator = next((candidate for candidate in (":-", ":?", ":+", "-", "?", "+")
                     if suffix.startswith(candidate)), None)
    if operator is None:
        raise ValueError("Unsupported Compose expression")
    selected = present and (bool(value) or not operator.startswith(":"))
    if operator.endswith("?"):
        if not selected:
            raise ValueError("Required Compose variable is unresolved")
        return value
    if operator.endswith("-") and selected:
        return value
    if operator.endswith("+") and not selected:
        return ""
    return expand_checked(suffix[len(operator):], variables, depth + 1)


def expand_checked(value, variables, depth=0):
    """Expand literal Compose expressions without rescanning inserted values."""
    if depth > 16 or len(value) > 65536:
        raise ValueError("Compose interpolation exceeds inspection limits")
    result = []
    position = 0
    while position < len(value):
        if value[position] != "$":
            result.append(value[position])
            position += 1
            continue
        if value.startswith("$$", position):
            result.append("$")
            position += 2
        elif value.startswith("$" + "{", position):
            end = closing_brace(value, position + 2)
            result.append(variable_value(value[position + 2:end], variables, depth))
            position = end + 1
        else:
            match = VARIABLE.match(value, position + 1)
            if match:
                result.append(variable_value(match[0], variables, depth))
                position = match.end()
            else:
                result.append("$")
                position += 1
    return "".join(result)


def expand(value, variables):
    """Return unknown for unresolved or unsupported Compose expressions."""
    try:
        return expand_checked(value, variables)
    except ValueError:
        return None


def generated_dotenv(text):
    """Parse only the generated AppFlowy dotenv grammar in memory."""
    values = {}
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        key, separator, raw = line.partition("=")
        if not separator or not VARIABLE.fullmatch(key) or key in values:
            raise ValueError("Unsupported generated dotenv entry")
        if raw.startswith('"'):
            value = json.loads(raw)
            if not isinstance(value, str) or "\\" in raw or "$" in value:
                raise ValueError("Ambiguous generated dotenv scalar")
        elif raw.startswith("'"):
            if not raw.endswith("'") or "'" in raw[1:-1] or "\\" in raw:
                raise ValueError("Ambiguous generated dotenv scalar")
            value = raw[1:-1]
        else:
            value = expand_checked(re.split(r"\s+#", raw, maxsplit=1)[0].rstrip(), values)
        values[key] = value
    return values


def process_vector(value, variables):
    """Normalize Compose's string/list command syntax without running a shell."""
    if value is None:
        return None
    if isinstance(value, str):
        value = expand(value, variables)
        return shlex.split(value) if value is not None else None
    if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
        return None
    result = [expand(item, variables) for item in value]
    return None if None in result else result


def duration_ns(value):
    """Normalize a nonnegative Compose duration to Docker's nanoseconds."""
    if value in ("0", 0):
        return 0
    if not isinstance(value, str) or len(value) > 80:
        return None
    position = 0
    total = Decimal(0)
    for match in DURATION.finditer(value):
        if match.start() != position:
            return None
        total += Decimal(match[1]) * DURATION_UNITS[match[2]]
        position = match.end()
    if not position or position != len(value) or total != int(total) or total > 2**63 - 1:
        return None
    return int(total)


def health_policy_current(wanted, actual, inherited, variables):
    """Compare explicit healthcheck overrides and available image defaults."""
    if wanted is None:
        return actual == inherited
    if not isinstance(wanted, dict):
        return None
    if wanted.get("disable") is True or wanted.get("test") == ["NONE"]:
        return isinstance(actual, dict) and actual.get("Test") == ["NONE"]
    if not isinstance(actual, dict):
        return False
    expected = dict(inherited or {})
    unknown = bool(set(wanted) - {"test", "disable", "interval", "timeout", "retries", "start_period", "start_interval"})
    if "test" in wanted:
        test = wanted["test"]
        if isinstance(test, str):
            value = expand(test, variables)
            expected["Test"] = ["CMD-SHELL", value] if value is not None else None
        elif isinstance(test, list):
            expected["Test"] = process_vector(test, variables)
        else:
            expected["Test"] = None
    for name, field in (("interval", "Interval"), ("timeout", "Timeout"),
                        ("start_period", "StartPeriod"), ("start_interval", "StartInterval")):
        if name in wanted:
            expected[field] = duration_ns(wanted[name])
    if "retries" in wanted:
        count = wanted["retries"]
        expected["Retries"] = count if isinstance(count, int) and not isinstance(count, bool) and count >= 0 else None
    for field in ("Test", "Interval", "Timeout", "Retries", "StartPeriod", "StartInterval"):
        value = expected.get(field, [] if field == "Test" else 0)
        if value is None:
            unknown = True
        elif actual.get(field, [] if field == "Test" else 0) != value:
            return False
    return None if unknown else True


def process_policy_current(policy, actual, inherited, variables):
    """Compare immutable command, entrypoint and healthcheck configuration."""
    if variables is None:
        variables = {}
    command, entrypoint, health = actual
    image_command, image_entrypoint, image_health = inherited
    results = []
    for key, observed, default in (("entrypoint", entrypoint, image_entrypoint),
                                   ("command", command, image_command)):
        if policy.get(key) is None:
            expected = [] if key == "command" and policy.get("entrypoint") is not None else default
        else:
            expected = process_vector(policy[key], variables)
            if expected is None:
                results.append(None)
                continue
        results.append((observed or []) == (expected or []))
    results.append(health_policy_current(policy.get("healthcheck"), health, image_health, variables))
    return False if False in results else None if None in results else True


def image_policies(ids, query):
    """Batch read only the image defaults needed for opted-in comparisons."""
    if not ids:
        return {}
    if any(not isinstance(value, str) or not re.fullmatch(r"sha256:[0-9a-f]{64}", value) for value in ids):
        raise ValueError("Invalid local image identity")
    rows = query(*DOCKER, "image", "inspect", "--format", IMAGE_POLICY_FORMAT, "--", *sorted(ids))
    result = {}
    for row in rows.splitlines():
        identity, command, entrypoint, health = (json.loads(value) for value in row.split("\t"))
        if identity not in ids or identity in result:
            raise ValueError("Unexpected local image policy")
        result[identity] = (command, entrypoint, health)
    return result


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
    if env:
        results.append(environment_match(policy.get("environment", {}), env[0], variables) if variables is not None else None)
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
    rows = [[json.loads(value) for value in line.split("\t")] for line in output.splitlines()]
    if any(len(fields) != (14 if credentials else 9) for fields in rows):
        return None
    if any(fields[0] not in selected for fields in rows):
        return None
    defaults = image_policies({fields[-1] for fields in rows}, query) if credentials else {}
    for fields in rows:
        identity = fields[0]
        if identity not in selected or identity in seen:
            return None
        seen.add(identity)
        project, service = selected[identity]
        services, variables = policies[project]
        result = runtime_fields_current(services[service], fields[1:10] if credentials else fields[1:], variables if credentials else None)
        if result is False:
            return False
        unknown |= result is None
        if credentials:
            inherited = defaults.get(fields[-1])
            process = process_policy_current(services[service], fields[10:13], inherited, variables) if inherited is not None else None
            if process is False:
                return False
            unknown |= process is None
    return None if unknown or seen != set(selected) else True


def expected_policy(name, options, timezone, credentials, home, template, env_template=None):
    """Build selected runtime policy from exactly the trusted deployment template."""
    variables = docker_service_config.compose_options(name, options, timezone, credentials)
    if variables is None:
        return None
    rendered = docker_service_config.render_compose(template, {**variables, "homedir": str(home)})
    policies = service_policies(rendered)
    if policies is None:
        return None
    environment = None
    if credentials is not None and name == "appflowy" and env_template is not None:
        environment = generated_dotenv(docker_service_config.appflowy_env(env_template, options, credentials))
    elif credentials is not None and name != "appflowy":
        environment = docker_service_config.private_environment(name, options, credentials, options.get("version"))
        if name not in docker_service_config.PRIVATE_SERVICES:
            environment = {}
    return policies, environment
