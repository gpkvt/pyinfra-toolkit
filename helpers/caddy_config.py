"""Pure Caddy route and certificate planning for deployment and upstream freshness reports."""

import ipaddress
import re
from copy import deepcopy

from helpers.homepage_config import homepage_api_exclusions


def build_sablier_caddy_config(caddy_config, docker_config, options, owners=None):  # pylint: disable=R0914
    """Wrap only configured Docker reverse proxies in Sablier routes."""
    result = deepcopy(caddy_config)
    if not options.get("enabled", False):
        return result

    duration = options.get("default_duration", "60m")
    timeout = options.get("blocking_timeout", "15m")
    default_strategy = options.get("strategy", "dynamic")
    default_theme = options.get("default_theme", "ghost")
    refresh_frequency = options.get("refresh_frequency", "5s")

    homepage_exclusions = homepage_api_exclusions(options.get("homepage_services", []))

    def wrap_routes(service, port, service_options):
        sablier_options = service_options.get("sablier", {})
        if service == "mdmesh" or not sablier_options.get("enabled", True):
            return
        group = sablier_options.get("group", service)
        strategy = sablier_options.get("strategy", default_strategy)
        sablier_route = {
            "group": group,
            "session_duration": sablier_options.get("session_duration", duration),
        }
        if strategy == "dynamic":
            sablier_route["dynamic"] = {
                "display_name": sablier_options.get(
                    "display_name", service.replace("-", " ").title()
                ),
                "theme": sablier_options.get("theme", default_theme),
                "show_details": str(sablier_options.get("show_details", True)).lower(),
                "refresh_frequency": sablier_options.get(
                    "refresh_frequency", refresh_frequency
                ),
            }
        elif strategy == "blocking":
            sablier_route["blocking"] = {
                "timeout": sablier_options.get("blocking_timeout", timeout),
            }
        else:
            raise ValueError(f"Unsupported Sablier strategy for {service}: {strategy}")

        for address, directives in result.items():
            upstream = directives.get("reverse_proxy")
            if owners is not None:
                if owners.get(address) != service or not upstream or "route" in directives:
                    continue
            elif upstream != f"127.0.0.1:{int(port)}":
                continue
            hostname = address.split(":", 1)[0].strip("[]").lower()
            api_paths = homepage_exclusions.get(hostname, [])
            route = {}
            if api_paths:
                route["@homepage_api"] = {"path": " ".join(api_paths)}
                route["handle @homepage_api"] = {
                    "reverse_proxy": upstream,
                }
            route["sablier http://127.0.0.1:10000"] = deepcopy(sablier_route)
            route["reverse_proxy"] = upstream
            directives.pop("reverse_proxy")
            directives["route"] = route

    for service, service_options in docker_config.items():
        if owners is not None:
            if service in owners.values():
                wrap_routes(service, None, service_options)
            continue
        # The primary published port and any additional *_port entries are
        # defined alongside each service in group_data/@local.py.
        ports = [
            value
            for key, value in service_options.items()
            if (key == "port" or key.endswith("_port")) and value is not None
        ]
        for port in ports:
            wrap_routes(service, port, service_options)
    return result


_DOMAIN_PATTERN = re.compile(
    r"^(?:\*\.)?[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?"
    r"(?:\.[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)+$"
)


def normalize_domain(name, setting, allow_wildcard=True):
    """Normalize and validate a DNS name used by certificate configuration."""
    if not isinstance(name, str):
        raise ValueError(f"{setting} entries must be strings")
    normalized = name.strip().lower().rstrip(".")
    if not _DOMAIN_PATTERN.fullmatch(normalized):
        raise ValueError(f"Invalid domain in {setting}: {name!r}")
    if not allow_wildcard and normalized.startswith("*."):
        raise ValueError(f"Wildcard domains are not allowed in {setting}: {name!r}")
    return normalized


def wildcard_covers(hostname, wildcard):
    """Return whether a wildcard certificate covers exactly one DNS label."""
    if not wildcard.startswith("*."):
        return False
    suffix = wildcard[2:]
    return hostname.endswith("." + suffix) and hostname.count(".") == suffix.count(".") + 1


def build_domains_file(certificates):
    """Validate certificate definitions and return one domains.txt line per certificate."""
    if not isinstance(certificates, list):
        raise ValueError(
            "Certificate definitions must be a list of certificate name lists; "
            f"got {type(certificates).__name__}: {certificates!r}"
        )
    seen = set()
    lines = []
    for index, names in enumerate(certificates, start=1):
        if not isinstance(names, (list, tuple)) or not names:
            raise ValueError(
                f"Certificate definition {index} must be a non-empty list of domain names; "
                f"got {type(names).__name__}: {names!r}"
            )
        normalized = []
        for name in names:
            name = normalize_domain(name, "certificate definitions")
            if name in seen:
                raise ValueError(f"Domain appears in more than one certificate definition: {name}")
            seen.add(name)
            normalized.append(name)
        lines.append(" ".join(normalized))
    return lines


def build_dehydrated_certificates(  # pylint: disable=R0912,R0914,R0915,R1702
    hostnames, eligible_zones, blacklist=None, wildcards=None, auto_enabled=True,
):
    """Build wildcard and allowlisted hostname-derived certificate definitions.

    IP addresses are only grouping and blacklist keys. Their address classes and
    DNS resolution do not affect eligibility, supporting NAT and split-horizon DNS.
    """
    if not isinstance(auto_enabled, bool):
        raise ValueError("dehydrated_auto_domains must be a boolean")
    if not isinstance(eligible_zones, list):
        raise ValueError("dehydrated_zones must be a list of DNS zones")
    zones = [
        normalize_domain(zone, "dehydrated_zones", allow_wildcard=False)
        for zone in eligible_zones
    ]
    if len(set(zones)) != len(zones):
        raise ValueError("dehydrated_zones contains duplicate zones")

    blocked_ips = set()
    blocked_names = set()
    if blacklist is None:
        blacklist = []
    if not isinstance(blacklist, list):
        raise ValueError("dehydrated_blacklist must be a list")
    for entry in blacklist:
        if not isinstance(entry, str) or not entry.strip():
            raise ValueError("dehydrated_blacklist entries must be non-empty strings")
        try:
            blocked_ips.add(str(ipaddress.ip_address(entry.strip())))
        except ValueError:
            blocked_names.add(normalize_domain(entry, "dehydrated_blacklist"))

    if auto_enabled and not isinstance(hostnames, dict):
        raise ValueError("hostnames must be a mapping of IP addresses to hostname lists")
    normalized_hosts = []
    if auto_enabled:
        # An IP blacklist excludes every name associated with that IP, even if
        # the same name is also listed against another address.
        for address, names in hostnames.items():
            try:
                normalized_ip = str(ipaddress.ip_address(address))
            except (ValueError, TypeError):
                raise ValueError(f"Invalid IP address in hostnames: {address!r}") from None
            normalized_hosts.append((address, normalized_ip, names))
            if normalized_ip in blocked_ips:
                if not isinstance(names, list):
                    raise ValueError(f"hostnames[{address!r}] must be a list of hostnames")
                for name in names:
                    if isinstance(name, str) and _DOMAIN_PATTERN.fullmatch(name.strip().lower().rstrip(".")):
                        blocked_names.add(name.strip().lower().rstrip("."))

    if wildcards is None:
        wildcards = []
    wildcard_lines = build_domains_file(wildcards)
    explicit_names = [
        normalize_domain(name, "dehydrated_wildcards")
        for certificate in wildcards
        for name in certificate
    ]
    wildcard_names = [name for name in explicit_names if name.startswith("*.")]
    if any(
        not any(name.startswith("*.") for name in certificate)
        for certificate in wildcards
    ):
        raise ValueError("Each dehydrated_wildcards certificate must contain a wildcard name")
    for name in explicit_names:
        if not any(name == zone or name.endswith("." + zone) for zone in zones):
            raise ValueError(f"Explicit certificate name {name!r} is outside the configured dehydrated_zones")
    for wildcard in wildcard_names:
        if any(
            blocked in explicit_names or wildcard_covers(blocked, wildcard)
            for blocked in blocked_names
        ):
            raise ValueError(
                f"Wildcard {wildcard!r} overlaps a hostname in dehydrated_blacklist"
            )

    certificates = [line.split() for line in wildcard_lines]
    if not auto_enabled:
        return certificates

    seen = set(explicit_names)
    for address, normalized_ip, names in normalized_hosts:
        if normalized_ip in blocked_ips:
            continue
        if not isinstance(names, list):
            raise ValueError(f"hostnames[{address!r}] must be a list of hostnames")

        certificate_names = []
        for raw_name in names:
            if not isinstance(raw_name, str) or not raw_name.strip():
                raise ValueError(f"hostnames[{address!r}] contains an invalid hostname")
            name = raw_name.strip().lower().rstrip(".")
            # Short aliases and localhost are valid /etc/hosts entries, not certificate names.
            if not _DOMAIN_PATTERN.fullmatch(name) or name.startswith("*."):
                continue
            if not any(name == zone or name.endswith("." + zone) for zone in zones):
                continue
            if name in blocked_names or any(wildcard_covers(name, item) for item in blocked_names):
                continue
            if any(wildcard_covers(name, wildcard) for wildcard in wildcard_names):
                continue
            if name in seen:
                continue
            seen.add(name)
            certificate_names.append(name)
        if certificate_names:
            certificates.append(certificate_names)
    return certificates


RELEASE_SOURCES = {
    "version": ("caddyserver/caddy", r"(?m)^FROM caddy:(\d+\.\d+\.\d+)-builder"),
    "sablier_plugin": ("sablierapp/sablier-caddy-plugin", r"sablier-caddy-plugin@(v?\d+\.\d+\.\d+)(?:\s|$)"),
    "dehydrated": ("dehydrated-io/dehydrated", r"dehydrated/v(\d+\.\d+\.\d+)/dehydrated"),
}
