"""Resolve explicitly configured Docker HTTP endpoints and infrastructure settings."""

import ipaddress
import re
from copy import deepcopy
from urllib.parse import urlsplit


_HTTP_PORTS = {
    "adguard_home": ("web_port", 3000),
    "appflowy": ("port", 8026),
    "firefly-iii": ("port", 8023),
    "forgejo": ("port", 8027),
    "grav": ("port", 8080),
    "homepage": ("port", 8020),
    "huginn": ("port", 8028),
    "linkwarden": ("port", 8021),
    "mdmesh": ("port", 8030),
    "miniflux": ("port", 8081),
    "nocodb": ("port", 8019),
    "paperless": ("port", 8022),
    "portainer": ("port", 9002),
    "snipe-it": ("port", 8025),
    "tasmoadmin": ("port", 8016),
    "timetagger": ("port", 8082),
    "vaultwarden": ("port", 8018),
    "wallabag": ("port", 8017),
    "wg-easy": ("ui_port", 51821),
}


def endpoint_hostname(value):
    """Extract a DNS hostname from a hostname or HTTP(S) URL."""
    if not isinstance(value, str) or not value.strip():
        raise ValueError("Docker endpoint domain must be a non-empty string")
    parsed = urlsplit(value if "://" in value else "//" + value)
    name = parsed.hostname
    if parsed.scheme not in ("", "http", "https") or any(
        (parsed.username, parsed.password, parsed.query, parsed.fragment)
    ):
        raise ValueError(f"Invalid Docker endpoint domain: {value!r}")
    if (
        not name or not re.fullmatch(r"[a-z0-9](?:[a-z0-9.-]*[a-z0-9])?", name)
        or any(not part or part.startswith("-") or part.endswith("-") for part in name.split("."))
    ):
        raise ValueError(f"Invalid Docker endpoint domain: {value!r}")
    return name


def resolve_docker_config(data):  # pylint: disable=R0912,R0914,R0915
    """Return independent host, Caddy, certificate and route-owner mappings."""
    manual_hosts = deepcopy(data.get("hostnames", {"127.0.0.1": ["localhost"]}))
    if not isinstance(manual_hosts, dict):
        raise ValueError("hostnames must be a mapping of IP addresses to lists of hostnames")
    for address, names in manual_hosts.items():
        if not isinstance(names, list) or any(
            not isinstance(name, str) or not name.strip() for name in names
        ):
            raise ValueError(f"Invalid hostnames for {address}: expected a list of non-empty strings")
    sites = deepcopy(data.get("caddy_config", {}))
    if not isinstance(sites, dict):
        raise ValueError("caddy_config must be a mapping")
    cert_hosts = deepcopy(manual_hosts)
    generated_hosts = {}
    owners = {}
    seen = set()
    excluded = set()
    used_http_ports = {}
    defaults = data.get("docker_caddy_defaults", {})
    if not isinstance(defaults, dict):
        raise ValueError("docker_caddy_defaults must be a mapping")
    address = str(ipaddress.ip_address(data.get("docker_hostname_ip", "127.0.0.1")))
    for service, settings in sorted(data.get("docker", {}).items()):
        if service not in _HTTP_PORTS:
            continue
        port_key, default_port = _HTTP_PORTS[service]
        endpoints = [("", port_key, default_port)]
        if service == "firefly-iii":
            endpoints.append(("fints_", "fints_port", 8024))
        for prefix, key, fallback in endpoints:
            if not settings.get(prefix + "domain"):
                continue
            name = endpoint_hostname(settings[prefix + "domain"])
            if name in seen:
                raise ValueError(f"Duplicate Docker domain: {name}")
            seen.add(name)
            hostname_enabled = settings.get(prefix + "hostname", settings.get("hostname", True))
            cert_enabled = settings.get(prefix + "dehydrated", settings.get("dehydrated", True))
            caddy = settings.get(prefix + "caddy", settings.get("caddy", True))
            if not isinstance(hostname_enabled, bool) or not isinstance(cert_enabled, bool):
                raise ValueError(f"Invalid hostname/dehydrated switch for {service}")
            if not isinstance(caddy, (bool, dict)):
                raise ValueError(f"Invalid Caddy override for {service}")
            for manual_ip, names in manual_hosts.items():
                if name in [item.lower().rstrip(".") for item in names] and (
                    hostname_enabled or manual_ip != address
                ):
                    raise ValueError(f"Docker domain {name} also configured in hostnames")
            if hostname_enabled:
                generated_hosts.setdefault(address, []).append(name)
            if cert_enabled:
                cert_hosts.setdefault(address, []).append(name)
            else:
                excluded.add(name)
            port = settings.get(key, fallback)
            if isinstance(port, bool) or not isinstance(port, int) or not 1 <= port <= 65535:
                raise ValueError(f"Invalid HTTP port for {service}: {port!r}")
            if port in used_http_ports:
                raise ValueError(
                    f"Docker HTTP port {port} is shared by {used_http_ports[port]} and {service}"
                )
            used_http_ports[port] = service
            if caddy is False:
                continue
            if any(name == str(site).split(":", maxsplit=1)[0].lower() or name == str(site).lower()
                   for site in sites):
                raise ValueError(f"Docker domain {name} also configured in caddy_config")
            directives = {**deepcopy(defaults), "reverse_proxy": f"127.0.0.1:{port}"}
            if isinstance(caddy, dict):
                if settings.get(prefix + "caddy_replace", settings.get("caddy_replace", False)):
                    directives = deepcopy(caddy)
                else:
                    directives.update(deepcopy(caddy))
            sites[name] = directives
            owners[name] = service
    for site in data.get("caddy_config", {}):
        try:
            name = endpoint_hostname(site)
        except ValueError:
            continue
        if "." in name and name not in excluded and not any(name in names for names in cert_hosts.values()):
            cert_hosts.setdefault("127.0.0.1", []).append(name)
    return manual_hosts, generated_hosts, sites, cert_hosts, owners


def managed_service_names():
    """Names of configured application projects (excluding infrastructure)."""
    return frozenset(_HTTP_PORTS) | {"homeassistant"}


def sablier_policy(service, service_options, global_options):
    """Resolve the same per-project lifecycle policy used by deployment."""
    options = service_options.get("sablier", {})
    enabled = (
        bool(global_options.get("enabled", False))
        and options.get("enabled", True)
        and service not in {"homeassistant", "mdmesh"}
    )
    group = options.get("group", service)
    stop_dependencies = options.get("stop_dependencies", global_options.get("stop_dependencies", True))
    return enabled, group, stop_dependencies
