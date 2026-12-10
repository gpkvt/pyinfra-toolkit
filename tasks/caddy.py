# pylint: disable=C0301, E0401, C0116, E1101
"""Deploy Caddy, its Sablier module and Dehydrated in Docker."""

import builtins
import ipaddress
import json
import re
import shlex
from copy import deepcopy

from pyinfra import host
from pyinfra.api import deploy
from pyinfra.facts.server import Command
from pyinfra.operations import files, server

from common import command_output_text, compose_configuration_matches, deployment_uid, initialize
from helpers.homepage_config import homepage_api_exclusions
from helpers.docker_config import resolve_docker_config

_RELEASE_LOOKUP = """
import json
import sys
import urllib.request
from concurrent.futures import ThreadPoolExecutor

def fetch(url):
    request = urllib.request.Request(url, headers={"User-Agent": "pyinfra"})
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            return json.load(response)["tag_name"]
    except (OSError, ValueError, KeyError, TypeError):
        return None

urls = json.loads(sys.argv[1])
with ThreadPoolExecutor(max_workers=len(urls)) as executor:
    print(json.dumps(dict(zip(urls, executor.map(fetch, urls.values()), strict=True))))
"""

_RELEASE_SOURCES = {
    "version": ("caddyserver/caddy", r"(?m)^FROM caddy:(\d+\.\d+\.\d+)-builder"),
    "sablier_plugin": ("sablierapp/sablier-caddy-plugin", r"sablier-caddy-plugin@(v?\d+\.\d+\.\d+)(?:\s|$)"),
    "dehydrated": ("dehydrated-io/dehydrated", r"dehydrated/v(\d+\.\d+\.\d+)/dehydrated"),
}


def resolve_caddy_versions(config):
    """Fetch unpinned releases concurrently and read fallback versions once."""
    versions = {}
    urls = {}
    for key, (repository, _) in _RELEASE_SOURCES.items():
        value = config.get(key, "latest")
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"caddy_versions.{key} must be a non-empty string")
        value = value.strip()
        if value == "latest":
            urls[key] = f"https://api.github.com/repos/{repository}/releases/latest"
        else:
            versions[key] = value
    if not urls:
        return versions

    query = shlex.join(("python3", "-c", _RELEASE_LOOKUP, json.dumps(urls)))
    output = command_output_text(host.get_fact(
        Command, query + " 2>/dev/null || true", _sudo=False,
    ))
    try:
        tags = json.loads(output)
    except ValueError:
        tags = {}
    if not isinstance(tags, dict):
        tags = {}
    existing = None
    for key in urls:
        tag = tags.get(key)
        if not isinstance(tag, str) or not re.fullmatch(r"v?\d+\.\d+\.\d+", tag):
            if existing is None:
                existing = read_deployed_caddy_dockerfile()
            match = re.search(_RELEASE_SOURCES[key][1], existing)
            if not match:
                raise ValueError(f"Unable to resolve stable release for caddy_versions.{key}: {tag!r}")
            tag = match.group(1)
        versions[key] = tag if key == "sablier_plugin" else tag.removeprefix("v")
    return versions


def read_deployed_caddy_dockerfile():
    """Read the deployed Dockerfile for stable tags when GitHub is unavailable."""
    homedir = host.data.get("homedir", f"/home/{host.data.get('username', 'root')}")
    dockerfile = shlex.quote(f"{homedir}/.docker/caddy/build/Dockerfile")
    return command_output_text(host.get_fact(
        Command, f"cat {dockerfile} 2>/dev/null || true", _sudo=False,
    ))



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
    if auto_enabled:
        # An IP blacklist excludes every name associated with that IP, even if
        # the same name is also listed against another address.
        for address, names in hostnames.items():
            try:
                normalized_ip = str(ipaddress.ip_address(address))
            except (ValueError, TypeError):
                raise ValueError(f"Invalid IP address in hostnames: {address!r}") from None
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
    for address, names in hostnames.items():
        try:
            normalized_ip = str(ipaddress.ip_address(address))
        except (ValueError, TypeError):
            raise ValueError(f"Invalid IP address in hostnames: {address!r}") from None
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

if not hasattr(__import__("builtins"), "homedir"):
    initialize(host)


@deploy("Configure Caddy Docker container")
def configure_caddy():  # pylint: disable=R0914
    docker_config = host.data.get("docker", {})
    _, _, sites, cert_hosts, owners = resolve_docker_config(host.data)
    api_token = builtins.secrets.get("dehydrated", {}).get("hetzner_api_token")
    certificates = build_dehydrated_certificates(
        cert_hosts,
        host.data.get("dehydrated_zones", []),
        blacklist=host.data.get("dehydrated_blacklist", []),
        wildcards=host.data.get("dehydrated_wildcards", []),
        auto_enabled=host.data.get("dehydrated_auto_domains", True),
    )
    domain_lines = build_domains_file(certificates)
    if domain_lines and not api_token:
        raise ValueError("secrets.dehydrated.hetzner_api_token is required for DNS-01 certificates")
    caddy_versions = resolve_caddy_versions(host.data.get("caddy_versions", {}))
    caddy_version = caddy_versions["version"]
    plugin_version = caddy_versions["sablier_plugin"]
    dehydrated_version = caddy_versions["dehydrated"]
    image = f"pyinfra/caddy-sablier:{caddy_version}"
    sablier_options = host.data.get("docker_sablier", {})
    username = host.data.get("username", "root")
    usergroup = host.data.get("usergroup", "root")
    homedir = host.data.get("homedir", f"/home/{username}")
    uid = deployment_uid(host, username)
    gid = command_output_text(host.get_fact(Command, f"id -g {shlex.quote(usergroup)}")).strip()

    root = f"{homedir}/.docker/caddy"
    build_dir = f"{root}/build"
    for path in (root, build_dir, f"{root}/config-files", f"{root}/dehydrated", f"{root}/data", f"{root}/config"):
        files.directory(
            name=f"Create Caddy directory {path}",
            path=path, user=username, group=usergroup, mode="750",
        )

    caddy_conf = build_sablier_caddy_config(
        sites, docker_config, {
            **sablier_options,
            "homepage_services": host.data.get("docker", {}).get("homepage", {}).get("services", []),
        }, owners=owners,
    )
    files.template(
        name="Deploy Caddyfile",
        src="templates/Caddyfile.j2",
        dest=f"{root}/config-files/Caddyfile",
        user=username, group=usergroup, mode="640",
        caddy_conf=caddy_conf or {"http://127.0.0.1:80": {"respond": "\"Not configured\" 404"}}, _sudo=False,
    )
    domains_file = files.template(
        name="Deploy Dehydrated certificate definitions",
        src="templates/caddy/domains.txt.j2",
        dest=f"{root}/config-files/domains.txt",
        user=username, group=usergroup, mode="640",
        domain_lines=domain_lines, _sudo=False,
    )
    dehydrated_config = files.template(
        name="Deploy Dehydrated configuration",
        src="templates/dehydrated_config.j2",
        dest=f"{root}/config-files/dehydrated.conf",
        user=username, group=usergroup, mode="640", _sudo=False,
        caddy_container=True,
    )
    env_file = files.template(
        name="Deploy Hetzner DNS API environment",
        src="templates/caddy/hetzner.env.j2",
        dest=f"{root}/hetzner.env",
        user=username, group=usergroup, mode="600",
        api_token=api_token or "", _sudo=False,
    )
    dockerfile = files.template(
        name="Deploy Caddy Dockerfile",
        src="templates/caddy/Dockerfile.j2",
        dest=f"{build_dir}/Dockerfile",
        user=username, group=usergroup, mode="640",
        caddy_version=caddy_version,
        sablier_plugin_version=plugin_version,
        dehydrated_version=dehydrated_version,
        _sudo=False,
    )
    entrypoint = files.put(
        name="Deploy Caddy container entrypoint",
        src="files/caddy/entrypoint.sh",
        dest=f"{build_dir}/entrypoint.sh",
        user=username, group=usergroup, mode="750", _sudo=False,
    )
    hook = files.put(
        name="Deploy Hetzner DNS challenge hook",
        src="files/dehydrated_hook.sh",
        dest=f"{build_dir}/hook.sh",
        user=username, group=usergroup, mode="750", _sudo=False,
    )
    renew_script = files.put(
        name="Deploy Dehydrated renewal script",
        src="files/caddy/renew.sh",
        dest=f"{build_dir}/renew.sh",
        user=username, group=usergroup, mode="750", _sudo=False,
    )
    compose = files.template(
        name="Deploy Caddy Docker Compose configuration",
        src="templates/docker/caddy/docker-compose.yml.j2",
        dest=f"{root}/docker-compose.yml",
        user=username, group=usergroup, mode="640",
        homedir=homedir, uid=uid, gid=gid, image=image, _sudo=False,
    )

    renewal_service = files.template(
        name="Deploy Caddy certificate renewal service",
        src="templates/caddy/dehydrated-renew.service.j2",
        dest=f"{homedir}/.config/systemd/user/caddy-renew.service",
        user=username, group=usergroup, mode="644", uid=uid, gid=gid, _sudo=False,
    )
    renewal_timer = files.template(
        name="Deploy Caddy certificate renewal timer",
        src="templates/caddy/dehydrated-renew.timer.j2",
        dest=f"{homedir}/.config/systemd/user/caddy-renew.timer",
        user=username, group=usergroup, mode="644", _sudo=False,
    )
    current_uid = deployment_uid(host)
    if not uid.isdigit():
        raise RuntimeError(f"Unable to determine UID for systemd user {username!r}")
    if current_uid == uid:
        systemctl_user = (
            f"env XDG_RUNTIME_DIR=/run/user/{uid} "
            f"DBUS_SESSION_BUS_ADDRESS=unix:path=/run/user/{uid}/bus "
            "systemctl --user"
        )
    elif current_uid == "0":
        systemctl_user = (
            f"runuser -u {shlex.quote(username)} -- env "
            f"XDG_RUNTIME_DIR=/run/user/{uid} "
            f"DBUS_SESSION_BUS_ADDRESS=unix:path=/run/user/{uid}/bus "
            "systemctl --user"
        )
    else:
        raise RuntimeError(
            f"Cannot manage systemd user {username!r} (UID {uid}) "
            f"from unprivileged UID {current_uid}"
        )
    def renewal_timer_active():
        return command_output_text(host.get_fact(
            Command,
            f"{systemctl_user} is-active caddy-renew.timer || true",
            _sudo=False,
        )).strip() == "active"
    server.shell(
        name="Enable daily Caddy certificate renewal",
        commands=[
            f"{systemctl_user} daemon-reload",
            f"{systemctl_user} enable --now caddy-renew.timer",
        ],
        _sudo=False,
        _if=lambda: (
            renewal_service.did_change() or renewal_timer.did_change()
            or not renewal_timer_active()
        ),
    )

    def build_changed():
        return (
            dockerfile.did_change() or entrypoint.did_change()
            or hook.did_change() or renew_script.did_change()
        )
    def image_present():
        return command_output_text(host.get_fact(
            Command,
            f"docker image inspect {shlex.quote(image)} >/dev/null 2>&1 && echo present || echo absent",
        )).strip() == "present"
    build_image = server.shell(
        name="Build Caddy image with Sablier plugin and Dehydrated",
        commands=[f"docker build --tag {shlex.quote(image)} {shlex.quote(build_dir)}"],
        _sudo=False, _if=lambda: build_changed() or not image_present(),
    )

    def container_running():
        return command_output_text(host.get_fact(
            Command, "docker inspect -f '{{.State.Running}}' caddy 2>/dev/null || true"
        )).strip() == "true"

    def container_healthy():
        return command_output_text(host.get_fact(
            Command, "docker inspect -f '{{.State.Health.Status}}' caddy 2>/dev/null || true"
        )).strip() == "healthy"
    def recreate():
        return (
            compose.did_change() or build_changed() or build_image.did_change()
            or domains_file.did_change() or dehydrated_config.did_change()
            or env_file.did_change()
            or not container_running() or not container_healthy()
            or not compose_configuration_matches(
                host, f"docker compose -f {shlex.quote(root + '/docker-compose.yml')}"
            )
        )
    start_caddy = server.shell(
        name="Start Caddy and Dehydrated containers",
        commands=[
            f"docker compose -f {shlex.quote(root + '/docker-compose.yml')} up -d --force-recreate"
        ],
        _sudo=False, _if=recreate,
    )
    server.shell(
        name="Wait for Caddy container health",
        commands=[
            "for attempt in $(seq 1 60); do "
            "status=$(docker inspect -f '{{.State.Health.Status}}' caddy 2>/dev/null || true); "
            "if [ \"$status\" = healthy ]; then exit 0; fi; "
            "sleep 5; "
            "done; "
            "docker logs caddy; "
            "echo 'Caddy did not become healthy within 5 minutes' >&2; exit 1"
        ],
        _sudo=False, _if=start_caddy.did_change,
    )
    # Track the last Caddyfile that was successfully validated and reloaded.
    # This survives pyinfra runs, so a skipped/failed reload is retried even
    # when files.template reports no change on the next deployment.
    def caddyfile_loaded():
        return command_output_text(host.get_fact(
            Command,
            "docker exec --user "
            + f"{uid}:{gid} caddy sh -ec "
            + "'current=$(sha256sum /etc/pyinfra-caddy/Caddyfile | cut -d \" \" -f1); "
            + "previous=$(cat /config/.pyinfra-caddyfile.sha256 2>/dev/null || true); "
            + "[ \"$current\" = \"$previous\" ] && printf match || printf drift'",
        )).strip() == "match"
    server.shell(
        name="Validate and reload Caddy when deployed configuration is unacknowledged",
        commands=[
            f"docker exec --user {uid}:{gid} caddy sh -ec "
            + "'caddy validate --config /etc/pyinfra-caddy/Caddyfile "
            + "&& caddy reload --config /etc/pyinfra-caddy/Caddyfile "
            + "&& sha256sum /etc/pyinfra-caddy/Caddyfile | cut -d \" \" -f1 "
            + "> /config/.pyinfra-caddyfile.sha256.tmp "
            + "&& mv /config/.pyinfra-caddyfile.sha256.tmp "
            + "/config/.pyinfra-caddyfile.sha256'"
        ],
        _sudo=False,
        _if=lambda: not caddyfile_loaded(),
    )



if host.data.get("caddy_enabled", True) and (
    resolve_docker_config(host.data)[2]
    or command_output_text(host.get_fact(
        Command, "docker inspect caddy >/dev/null 2>&1 && echo present || true", _sudo=False,
    )).strip() == "present"
):
    configure_caddy()
