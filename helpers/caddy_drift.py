"""Read-only comparison of generated Caddy routes and certificate definitions."""

import hashlib
import re

from helpers import caddy_config, docker_config, storage_drift

ROUTE_FIELDS = frozenset({"caddy_config", "docker_caddy_defaults", "docker_sablier", "docker_hostname_ip"})
CERT_FIELDS = frozenset({"dehydrated_auto_domains", "dehydrated_zones", "dehydrated_blacklist", "dehydrated_wildcards"})
CONTEXT = ROUTE_FIELDS | CERT_FIELDS | {"docker", "hostnames", "caddy_enabled"}


def directive_lines(directives):
    """Match the ordered content of the Caddyfile template, ignoring blank lines."""
    for key, value in directives.items():
        if isinstance(value, dict):
            yield f"{key} {{"
            yield from directive_lines(value)
            yield "}"
        elif isinstance(value, (list, tuple)):
            yield f"{key} {{"
            yield from map(str, value)
            yield "}"
        else:
            yield f"{key} {value}"


def normalized_lines(text):
    """Preserve ordering and inner whitespace, ignore template indentation."""
    return [line.strip() for line in text.splitlines() if line.strip()]


def current(field, configured, home, unknown):
    """Compare saved generated policy without touching the service or DNS."""
    data = {key: configured[key] for key in CONTEXT if key in configured}
    if any(value is unknown for value in data.values()) or data.get("caddy_enabled", True) is not True:
        return None
    if any(not isinstance(data.get(key, {}), dict) for key in ("docker", "hostnames", "caddy_config", "docker_caddy_defaults", "docker_sablier")):
        return None
    if any(not isinstance(options, dict) for options in data.get("docker", {}).values()):
        return None
    try:
        _, _, sites, cert_hosts, owners = docker_config.resolve_docker_config(data)
    except (AttributeError, TypeError, ValueError):
        return None
    path = home / ".docker/caddy"
    actual = storage_drift.regular_bytes(path / "config-files/Caddyfile")
    # Without desired routes, deployment only acts if the container exists.
    if not sites and actual is None:
        return None
    if actual is None:
        return False
    if field in CERT_FIELDS:
        certificates = caddy_config.build_dehydrated_certificates(
            cert_hosts, data.get("dehydrated_zones", []),
            blacklist=data.get("dehydrated_blacklist", []),
            wildcards=data.get("dehydrated_wildcards", []),
            auto_enabled=data.get("dehydrated_auto_domains", True),
        )
        expected = caddy_config.build_domains_file(certificates)
        raw = storage_drift.regular_bytes(path / "config-files/domains.txt")
        if raw is None or normalized_lines(raw.decode("utf-8")) != expected:
            return False
        return None  # Issuance, credentials and certificate contents remain unverified.
    docker = data.get("docker", {})
    options = {**data.get("docker_sablier", {}), "homepage_services": docker.get("homepage", {}).get("services", [])}
    try:
        routes = caddy_config.build_sablier_caddy_config(sites, docker, options, owners=owners)
        expected = normalized_lines("\n".join(directive_lines(routes))) if routes else ['http://127.0.0.1:80 {', 'respond "Not configured" 404', '}']
    except (AttributeError, TypeError, ValueError):
        return None
    if normalized_lines(actual.decode("utf-8")) != expected:
        return False
    marker = storage_drift.regular_bytes(path / "config/.pyinfra-caddyfile.sha256")
    if marker is not None and marker.strip() != hashlib.sha256(actual).hexdigest().encode():
        return False
    return None  # No container activation, provider/secret inspection or live config access.


def versions_current(desired, home):
    """Check pinned Caddy build inputs; unpinned latest requires remote release discovery."""
    if not isinstance(desired, dict) or any(key not in caddy_config.RELEASE_SOURCES for key in desired):
        return None
    raw = storage_drift.regular_bytes(home / ".docker/caddy/build/Dockerfile")
    if raw is None:
        return None
    text = raw.decode("utf-8")
    for key, (_, pattern) in caddy_config.RELEASE_SOURCES.items():
        value = desired.get(key, "latest")
        if not isinstance(value, str) or not value.strip():
            return None
        if value.strip() == "latest":
            continue
        match = re.search(pattern, text)
        if match is None or match.group(1) != value.strip():
            return False
    return None  # The running build and latest release are not established by the Dockerfile.
