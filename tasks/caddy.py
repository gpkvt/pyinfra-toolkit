# pylint: disable=C0301, E0401, C0116, E1101
"""Deploy Caddy, its Sablier module and Dehydrated in Docker."""

import builtins
import json
import re
import shlex

from pyinfra import host
from pyinfra.api import deploy
from pyinfra.facts.server import Command
from pyinfra.operations import files, server

from common import command_output_text, compose_configuration_matches, deployment_uid, initialize
from helpers.caddy_config import build_dehydrated_certificates, build_domains_file, build_sablier_caddy_config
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
