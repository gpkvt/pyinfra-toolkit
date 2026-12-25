#!/usr/bin/env python3
"""Shared interactive configuration and encrypted-secret editor for Docker services."""

import argparse
import ast
import base64
import fcntl
import getpass
import ipaddress
import json
import os
import pprint
import re
import secrets as random_secrets
import shutil
import stat
import subprocess
import sys
import tempfile
from contextlib import ExitStack
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
MAX_CONFIG_SIZE = 4 * 1024 * 1024
SECRET_CONFIG_KEY = re.compile(r"(password|passphrase|secret|token|api[_-]?key|access[_-]?key|private[_-]?key|client[_-]?secret|authorization|credential|(?:^|[_-])key$)", re.IGNORECASE)
HOST_PATTERN = re.compile(r"(?:@local|[A-Za-z0-9_.-]{1,128})\Z")


def option(default, description):
    """Describe one public host-data option and its default."""
    return {"default": default, "description": description}


# Keep defaults and descriptions aligned with docs/docker/<service>.md and
# group_data/@local.py.example. Nested objects are entered as JSON.
CONFIG = {
    "adguard_home": {
        "image": option("adguard/adguardhome:v0.107.80", "Container image and release tag."),
        "web_port": option(3000, "Loopback-only AdGuard web interface port."),
    },
    "appflowy": {
        "port": option(8026, "Host web interface port."),
        "domain": option("appflowy.example.com", "Public application hostname."),
        "admin_email": option("admin@example.com", "Initial administrator email."),
        "app_services": option(["nginx"], "Compose application services to start."),
    },
    "firefly-iii": {
        "image": option("fireflyiii/core:latest", "Application image and release tag."),
        "port": option(8023, "Main web interface port."),
        "domain": option("finance.example.com", "Public application hostname."),
        "fints_image": option("docker.io/benkl/firefly-iii-fints-importer:latest", "FinTS importer image and release tag."),
        "fints_port": option(8024, "FinTS importer host port."),
        "fints_patch_tan": option(True, "Apply the documented TAN polling compatibility patch."),
        "fints_bank_sync": option("off", "Optional bank synchronization mode: off, booked or effective."),
        "fints_domain": option("fints.example.com", "Optional FinTS importer hostname."),
    },
    "forgejo": {
        "image": option("codeberg.org/forgejo/forgejo:17", "Container image and release tag."),
        "port": option(8027, "HTTP host port; container listens on 3000."),
        "ssh_port": option(2222, "SSH clone port published on the host."),
        "ssh_server": option(False, "Expose the container SSH server when enabled."),
        "domain": option("git.example.com", "Public URL used by the service and reverse proxy."),
    },
    "grav": {
        "image": option("getgrav/grav:1.7", "Container image and release tag."),
        "port": option(8080, "Web interface host port."),
        "channel": option("stable", "Grav release channel."),
        "setup": option(True, "Run the initial setup behavior."),
        "scheduler": option(True, "Enable Grav's scheduler."),
        "fix_permissions": option(True, "Allow the container to repair content permissions."),
    },
    "homeassistant": {
        "image": option("ghcr.io/home-assistant/home-assistant:stable", "Official image or pinned release tag."),
    },
    "homepage": {
        "image": option("ghcr.io/gethomepage/homepage:latest", "Container image and release tag."),
        "port": option(8020, "Loopback web interface port."),
        "domain": option("homepage.example.com", "Public dashboard hostname."),
        "environment": option({}, "Non-secret environment defaults; encrypted values override matching keys."),
        "settings": option({}, "Optional settings.yaml content."),
        "services": option([], "Optional services.yaml groups; Homepage expects a list."),
        "bookmarks": option([], "Optional bookmarks.yaml groups; Homepage expects a list."),
        "widgets": option([], "Optional widgets.yaml entries; Homepage expects a list."),
        "docker": option({}, "Optional Docker widget configuration."),
        "kubernetes": option({}, "Optional Kubernetes widget configuration."),
        "proxmox": option({}, "Optional Proxmox widget configuration."),
        "glances": option({}, "Optional host Glances metrics service configuration."),
    },
    "huginn": {
        "image": option("ghcr.io/huginn/huginn-single-process:latest", "Web and worker image; pin for repeatable upgrades."),
        "postgres_image": option("postgres:16-alpine", "PostgreSQL image; major upgrades need a migration."),
        "port": option(8028, "Loopback HTTP host port."),
        "domain": option("automation.example.com", "Required public hostname used in application links."),
        "seed_username": option("admin", "Initial administrator login on a fresh database."),
        "enable_smokescreen": option(True, "Block outbound requests to private and link-local networks."),
    },
    "linkwarden": {
        "image": option("ghcr.io/linkwarden/linkwarden:latest", "Container image and release tag."),
        "port": option(8021, "Web interface host port."),
        "domain": option("links.example.com", "Public URL used for authentication callbacks."),
        "blacklist": option([], "Bookmark IDs excluded from Homepage bookmark synchronization."),
    },
    "mdmesh": {
        "version": option("latest", "Latest stable release or an explicit semantic version."),
        "image_owner": option("mdmesh-app", "Container registry namespace."),
        "domain": option("mdm.example.com", "Public HTTPS hostname; hostname only, without scheme or port."),
        "port": option(8030, "Local web-edge port; only bound to loopback."),
        "admin_email": option("admin@example.com", "Initial administrator account email."),
        "trusted_proxies": option(["127.0.0.1/32", "::1/128"], "Actual reverse-proxy source CIDRs."),
        "github_repo": option("MDMesh-app/MDMesh", "GitHub owner/repository used to resolve releases."),
    },
    "miniflux": {
        "postgres_version": option(12, "Required PostgreSQL major version; match the existing database."),
        "port": option(8080, "Web interface host port."),
    },
    "nextcloud": {
        "image": option("nextcloud:apache", "Nextcloud image and release tag."),
        "postgres_image": option("postgres:17-alpine", "PostgreSQL image; major upgrades require a migration."),
        "onlyoffice_image": option("onlyoffice/documentserver:latest", "ONLYOFFICE Document Server image and release tag."),
        "port": option(8029, "Nextcloud web interface host port."),
        "onlyoffice_port": option(8090, "ONLYOFFICE web interface host port."),
        "domain": option("cloud.example.com", "Public Nextcloud hostname."),
    },
    "nocodb": {
        "image": option("nocodb/nocodb:latest", "Container image and release tag."),
        "port": option(8019, "Web interface host port."),
        "domain": option("https://db.example.com", "Public URL, including scheme."),
    },
    "paperless": {
        "image": option("ghcr.io/paperless-ngx/paperless-ngx:latest", "Container image and release tag."),
        "port": option(8022, "Web interface host port."),
        "domain": option("docs.example.com", "Public application URL."),
        "uid": option(1000, "Host UID used for Paperless file ownership."),
        "gid": option(1000, "Host GID used for Paperless file ownership."),
    },
    "portainer": {
        "image": option("portainer/portainer-ce:lts", "Container image and release tag."),
        "port": option(9000, "HTTP interface host port."),
    },
    "snipe-it": {
        "image": option("snipe/snipe-it:latest", "Container image and release tag."),
        "port": option(8025, "Web interface host port."),
        "domain": option("assets.example.com", "Public application hostname."),
    },
    "tasmoadmin": {
        "image": option("ghcr.io/tasmoadmin/tasmoadmin:latest", "Container image and release tag."),
        "port": option(8016, "Web interface host port."),
    },
    "timetagger": {
        "port": option(8080, "Web interface host port."),
        "rfp_compatibility": option(False, "Opt-in experimental Firefox/Mullvad compatibility patch."),
    },
    "vaultwarden": {
        "image": option("vaultwarden/server:latest", "Container image and release tag."),
        "port": option(8018, "Web interface host port."),
        "domain": option("https://vault.example.com", "Public URL, including scheme."),
    },
    "wallabag": {
        "image": option("wallabag/wallabag:latest", "Container image and release tag."),
        "port": option(8017, "Web interface host port."),
        "domain": option("https://read.example.com", "Public URL, including scheme."),
    },
    "wg-easy": {
        "image": option("ghcr.io/wg-easy/wg-easy:15", "Container image and release tag."),
        "ui_port": option(51821, "Management UI host port; VPN UDP port is configured by the container."),
    },
    "grafana": {
        "image": option("grafana/grafana:latest", "Grafana image and release tag."),
        "port": option(8031, "Loopback dashboard host port."),
        "admin_user": option("admin", "Initial Grafana administrator username."),
    },
    "prometheus": {
        "image": option("prom/prometheus:latest", "Prometheus image and release tag."),
        "port": option(9090, "Loopback metrics/query host port."),
        "retention": option("15d", "Prometheus TSDB retention duration."),
    },
    "redis": {
        "image": option("redis:7-alpine", "Redis image and release tag."),
        "port": option(6379, "Loopback Redis protocol host port."),
        "password_enabled": option(True, "Require encrypted Redis password; disable only on isolated trusted networks."),
    },
    "rabbitmq": {
        "image": option("rabbitmq:4-management", "RabbitMQ image with management UI."),
        "amqp_port": option(5672, "Loopback AMQP host port."),
        "management_port": option(15672, "Loopback management UI host port."),
    },
    "icinga": {
        "icinga_image": option("icinga/icinga2:latest", "Icinga 2 core image and tag."),
        "web_image": option("icinga/icingaweb2:latest", "Icinga Web 2 image and tag."),
        "database_image": option("mariadb:11", "MariaDB image and major version."),
        "api_port": option(5665, "Loopback Icinga API host port."),
        "web_port": option(8032, "Loopback Icinga Web UI host port."),
    },
    "munin": {
        "image": option("dockurr/munin:latest", "Munin master image and tag."),
        "port": option(8033, "Loopback graph UI host port."),
        "nodes": option("", "Comma-separated monitored node name:address[:port] list."),
        "timezone": option("UTC", "IANA timezone for graphs and scheduling."),
    },
    "postfix": {
        "image": option("ghcr.io/bokysan/postfix:latest", "Postfix relay image and tag."),
        "port": option(1587, "Loopback SMTP host port mapped to container submission port 587."),
        "hostname": option("mailrelay.example.invalid", "Fully qualified relay hostname."),
        "relayhost": option("", "Optional upstream SMTP host:port; empty attempts direct delivery."),
        "allowed_sender_domains": option("example.invalid", "Space-separated allowed sender domains."),
        "mynetworks": option("127.0.0.0/8,10.0.0.0/8,172.16.0.0/12,192.168.0.0/16", "Trusted source CIDRs; narrow to the actual relay clients."),
    },
    "mosquitto": {
        "image": option("eclipse-mosquitto:2", "Official Mosquitto image and tag."),
        "port": option(1883, "Loopback MQTT TCP host port."),
        "listen_address": option("127.0.0.1", "Host bind address; only loopback IPv4/IPv6 is accepted."),
    },
    "dnscrypt_proxy": {
        "image": option("klutchell/dnscrypt-proxy:latest", "DNSCrypt Proxy multi-architecture image and tag."),
        "port": option(5353, "Loopback resolver TCP/UDP host port; container listens on 5053."),
        "listen_address": option("127.0.0.1", "Host bind address; only loopback IPv4/IPv6 is accepted."),
        "timezone": option("UTC", "IANA timezone for resolver container."),
    },
    "dropbear": {
        "image": option("tozd/dropbear:alpine-322", "Dropbear image and release tag."),
        "port": option(2222, "Loopback SSH TCP host port mapped to container port 22."),
        "listen_address": option("127.0.0.1", "Host bind address; only loopback IPv4/IPv6 is accepted."),
        "authorized_keys": option([], "List of authorized SSH public-key lines; password authentication is disabled."),
    },
    "fail2ban": {
        "image": option("ghcr.io/crazy-max/fail2ban:latest", "Fail2ban image and tag."),
        "ignoreip": option("127.0.0.1/8 ::1", "Trusted source IPs/CIDRs excluded from bans; add administrator access sources."),
        "sshd_enabled": option(False, "Enable SSH jail only if host /var/log/auth.log exists and trusted admin IPs are added to ignoreip."),
        "maxretry": option(5, "Failed SSH logins allowed within findtime before ban."),
        "findtime": option("10m", "Fail2ban failure-counting window."),
        "bantime": option("1h", "Fail2ban ban duration."),
    },

}


def secret(path, kind="hex", size=32, required=True, prompt=None, default=None):
    """Describe one encrypted value, including safe generation behavior."""
    return {"path": path.split("."), "kind": kind, "size": size, "required": required,
            "prompt": prompt or path, "default": default}


SECRETS = {
    "appflowy": [
        secret("postgres_password", size=32),
        secret("admin_password", size=16),
        secret("jwt_secret", size=32),
        secret("minio_access_key", size=10),
        secret("minio_secret_key", size=32),
    ],
    "firefly-iii": [
        secret("database_password", size=32),
        secret("mysql_root_password", size=32),
        secret("app_key", kind="laravel"),
        secret("cron_token", size=16),
    ],
    "huginn": [
        secret("postgres_password", size=32),
        secret("app_secret_token", size=32),
        secret("seed_password", size=24),
        secret("invitation_code", size=16),
    ],
    "linkwarden": [
        secret("postgres_password", size=32),
        secret("nextauth_secret", kind="urlsafe", size=48),
        secret("meili_master_key", size=32),
    ],
    "mdmesh": [
        secret("database_password", size=32),
        secret("hash_secret", size=32),
        secret("admin_password", size=32),
    ],
    "miniflux": [
        secret("admin_username", kind="text", required=True, default="admin@example.com"),
        secret("admin_password", size=24),
        secret("postgres_password", size=32),
    ],
    "nextcloud": [
        secret("postgres_password", size=32),
        secret("admin_user", kind="text", required=True, default="admin"),
        secret("admin_password", size=24),
        secret("onlyoffice_jwt_secret", size=32),
    ],
    "paperless": [
        secret("postgres_password", size=32),
        secret("secret_key", size=32),
    ],
    "snipe-it": [
        secret("database_password", size=32),
        secret("mysql_root_password", size=32),
        secret("app_key", kind="laravel"),
    ],
    "timetagger": [
        secret("credentials", kind="timetagger", prompt="TimeTagger username and password"),
    ],
    "vaultwarden": [
        secret("admin_token", kind="external", required=False,
               prompt="Argon2id PHC hash (not the plaintext admin token)"),
    ],
    "grafana": [secret("admin_password", size=24)],
    "redis": [secret("password", kind="urlsafe", size=32)],
    "rabbitmq": [
        secret("username", kind="text", required=True, default="worker"),
        secret("password", size=24),
    ],
    "icinga": [
        secret("web_admin_password", size=24),
        secret("database_password", size=32),
        secret("database_root_password", size=32),
    ],
    "postfix": [
        secret("relayhost_username", kind="external", required=False),
        secret("relayhost_password", kind="external", required=False),
    ],
    "mosquitto": [
        secret("username", kind="text", required=True, default="mqtt_client"),
        secret("password", kind="urlsafe", size=32),
    ],
    "homepage": [
        secret("environment.HOMEPAGE_VAR_MINIFLUX_API_KEY", kind="external", required=False),
        secret("environment.HOMEPAGE_VAR_FORGEJO_API_KEY", kind="external", required=False),
        secret("environment.HOMEPAGE_VAR_PORTAINER_API_KEY", kind="external", required=False),
        secret("environment.HOMEPAGE_VAR_PAPERLESS_API_KEY", kind="external", required=False),
        secret("environment.HOMEPAGE_VAR_LINKWARDEN_API_KEY", kind="external", required=False),
        secret("environment.HOMEPAGE_VAR_OPENWEATHERMAP_API_KEY", kind="external", required=False),
        secret("environment.HOMEPAGE_VAR_PROXMOX_TOKEN_ID", kind="external", required=False),
        secret("environment.HOMEPAGE_VAR_PROXMOX_TOKEN_SECRET", kind="external", required=False),
    ],
}


class ConfigError(Exception):
    """Safe diagnostic that never includes configuration or secret values."""


def safe_read(path, private=False):
    """Read an owned regular file without following links or special files."""
    path = Path(path)
    try:
        info = path.lstat()
    except FileNotFoundError:
        return None
    unsafe = (
        not stat.S_ISREG(info.st_mode),
        info.st_uid != os.getuid(),
        info.st_nlink != 1,
        private and bool(info.st_mode & 0o077),
        info.st_size > MAX_CONFIG_SIZE,
    )
    if any(unsafe):
        raise ConfigError(f"Refusing unsafe file: {path}")
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
    descriptor = os.open(path, flags)
    with os.fdopen(descriptor, "rb") as handle:
        current = os.fstat(handle.fileno())
        if (not stat.S_ISREG(current.st_mode) or current.st_ino != info.st_ino
                or current.st_dev != info.st_dev or current.st_nlink != 1):
            raise ConfigError(f"File changed while opening: {path}")
        data = handle.read(MAX_CONFIG_SIZE + 1)
    if len(data) > MAX_CONFIG_SIZE:
        raise ConfigError(f"File is too large: {path}")
    return data


def atomic_write(path, data, mode):
    """Atomically replace one owned regular file while retaining its permissions."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    existing = safe_read(path, private=False)
    if path.exists() and existing is None:
        raise ConfigError(f"Unable to read existing file: {path}")
    descriptor, temporary = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
    try:
        os.fchmod(descriptor, mode)
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
        directory = os.open(path.parent, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
        try:
            os.fsync(directory)
        finally:
            os.close(directory)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def line_offsets(source):
    """Return UTF-8 byte offsets for AST line/column positions."""
    offsets = [0]
    for line in source.splitlines(keepends=True):
        offsets.append(offsets[-1] + len(line.encode("utf-8")))
    return offsets


def ast_offset(node, offsets, end=False):
    """Translate a Python AST location into a byte offset."""
    line = node.end_lineno if end else node.lineno
    column = node.end_col_offset if end else node.col_offset
    return offsets[line - 1] + column


def render_service(config, descriptions):
    """Render a service dictionary with an inline explanation for every option."""
    lines = ["{"]
    for key, value in config.items():
        rendered = pprint.pformat(value, width=76, sort_dicts=False).splitlines()
        lines.append("    " + repr(key) + ": " + rendered[0])
        lines.extend("        " + line for line in rendered[1:])
        lines[-1] += ",  # " + descriptions.get(key, "Existing custom option retained.")
    lines.append("}")
    return "\n".join(lines)


def render_service_entry(service, config, descriptions, indent):
    """Render one complete docker.<service> dictionary entry."""
    rendered = render_service(config, descriptions).splitlines()
    lines = [indent + repr(service) + ": " + rendered[0]]
    lines.extend(indent + "    " + line for line in rendered[1:-1])
    lines.append(indent + "    " + rendered[-1] + ",")
    return "\n".join(lines)


def update_config_source(source, service, config):
    """Update only the selected service AST node, preserving unrelated source/comments."""
    try:
        tree = ast.parse(source)
    except SyntaxError as error:
        raise ConfigError("The host configuration contains invalid Python syntax") from error

    assignments = []
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(isinstance(target, ast.Name) and target.id == "docker"
                                                for target in node.targets):
            assignments.append((node, node.value))
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name) and node.target.id == "docker":
            assignments.append((node, node.value))
    if len(assignments) > 1:
        raise ConfigError("Multiple top-level docker assignments found; resolve them manually")
    descriptions = {key: value["description"] for key, value in CONFIG[service].items()}
    if not assignments:
        block = "docker = {\n" + render_service_entry(service, config, descriptions, "    ") + "\n}\n"
        return source.rstrip() + "\n\n" + block

    assignment, docker_node = assignments[0]
    if not isinstance(docker_node, ast.Dict):
        raise ConfigError("The top-level docker value must be a literal dictionary")
    try:
        docker_data = ast.literal_eval(docker_node)
    except (ValueError, TypeError, SyntaxError) as error:
        raise ConfigError("The top-level docker value must contain literal values only") from error
    if not isinstance(docker_data, dict):
        raise ConfigError("The top-level docker value must be a dictionary")
    keys = []
    for key_node in docker_node.keys:
        if not isinstance(key_node, ast.Constant) or not isinstance(key_node.value, str):
            raise ConfigError("Docker service keys must be literal strings")
        keys.append(key_node.value)
    if len(keys) != len(set(keys)):
        raise ConfigError("Duplicate Docker service keys found; resolve them manually")

    offsets = line_offsets(source)
    raw = source.encode("utf-8")
    if service in keys:
        if docker_data.get(service) == config:
            return source
        value_node = docker_node.values[keys.index(service)]
        if not isinstance(value_node, ast.Dict) or not isinstance(docker_data.get(service), dict):
            raise ConfigError(f"docker.{service} must be a literal dictionary")
        start = ast_offset(value_node, offsets)
        end = ast_offset(value_node, offsets, end=True)
        replacement = render_service(config, descriptions).encode("utf-8")
        return (raw[:start] + replacement + raw[end:]).decode("utf-8")

    close = ast_offset(docker_node, offsets, end=True) - 1
    indent = " " * (assignment.col_offset + 4)
    if docker_node.values:
        last_value = docker_node.values[-1]
        last_end = ast_offset(last_value, offsets, end=True)
        line_end = raw.find(b"\n", last_end, close)
        if line_end < 0:
            line_end = close
        segment = raw[last_end:line_end].split(b"#", 1)[0]
        if b"," not in segment:
            raw = raw[:last_end] + b"," + raw[last_end:]
            close += 1
    entry = render_service_entry(service, config, descriptions, indent).encode("utf-8")
    insertion = b"\n" + entry + b"\n" + (b" " * assignment.col_offset)
    return (raw[:close] + insertion + raw[close:]).decode("utf-8")


def nested_get(mapping, path):
    """Return a nested value without creating missing mappings."""
    value = mapping
    for part in path:
        if not isinstance(value, dict):
            raise ConfigError("Existing secret structure conflicts with the selected service")
        if part not in value:
            return None
        value = value[part]
    return value


def nested_set(mapping, path, value):
    """Set one nested secret while preserving unrelated values."""
    current = mapping
    for part in path[:-1]:
        child = current.get(part)
        if child is None:
            child = {}
            current[part] = child
        if not isinstance(child, dict):
            raise ConfigError("Existing secret structure conflicts with the selected service")
        current = child
    current[path[-1]] = value


def nested_delete(mapping, path):
    """Remove one placeholder value without touching sibling secrets."""
    current = mapping
    for part in path[:-1]:
        current = current.get(part)
        if not isinstance(current, dict):
            return
    current.pop(path[-1], None)


def is_placeholder(value):
    """Recognize tracked example values so they are never mistaken for credentials."""
    return isinstance(value, str) and value.startswith(("REPLACE_", "YOUR_", "CHANGE_ME"))


def parse_secrets(data):
    """Parse strict JSON and reject duplicate keys."""
    def unique_pairs(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ConfigError("The encrypted vault contains duplicate JSON keys")
            result[key] = value
        return result

    try:
        value = json.loads(data, object_pairs_hook=unique_pairs)
    except (json.JSONDecodeError, UnicodeDecodeError) as error:
        raise ConfigError("The encrypted vault is not valid JSON") from error
    if not isinstance(value, dict):
        raise ConfigError("The encrypted vault root must be a JSON object")
    return value


def secret_scope(document, host):
    """Select the host-specific or legacy flat secret mapping without mixing formats."""
    modern = not document or "hosts" in document or "shared" in document
    if modern:
        if set(document) - {"hosts", "shared"}:
            raise ConfigError("Refusing to mix legacy flat secrets with shared/hosts vault format")
        hosts = document.setdefault("hosts", {})
        if not isinstance(hosts, dict):
            raise ConfigError("The encrypted vault hosts section must be an object")
        host_data = hosts.setdefault(host, {})
    else:
        host_data = document
    if not isinstance(host_data, dict):
        raise ConfigError("The selected host secret scope must be an object")
    docker = host_data.setdefault("docker", {})
    if not isinstance(docker, dict):
        raise ConfigError("The selected host docker secret scope must be an object")
    return docker


def generate_value(spec):
    """Generate only values whose formats are defined by the service contract."""
    kind = spec["kind"]
    if kind == "hex":
        return random_secrets.token_hex(spec["size"])
    if kind == "urlsafe":
        return random_secrets.token_urlsafe(spec["size"])
    if kind == "laravel":
        return "base64:" + base64.b64encode(random_secrets.token_bytes(32)).decode("ascii")
    raise ConfigError("This secret must be supplied by its issuing application")


def validate_secret(service, path, value):
    """Validate generated or manually entered values without echoing them."""
    if not isinstance(value, str) or not value or any(char in value for char in ("\n", "\r", "\x00")):
        raise ConfigError(f"Invalid value for secrets.docker.{service}.{'.'.join(path)}")
    if any(char in value for char in ("'", '"', "\\")):
        raise ConfigError(f"Unsupported characters in secrets.docker.{service}.{path[-1]}")
    name = path[-1]
    if service == "appflowy":
        minimum = {"postgres_password": 32, "admin_password": 16, "jwt_secret": 32,
                   "minio_access_key": 20, "minio_secret_key": 32}[name]
        exact = name == "minio_access_key"
        if not re.fullmatch(r"[A-Za-z0-9_-]+", value) or len(value) < minimum or (exact and len(value) != minimum):
            raise ConfigError(f"Invalid format or length for secrets.docker.{service}.{name}")
    elif service == "huginn":
        minimum = 32 if name == "app_secret_token" else 16
        if not re.fullmatch(r"[A-Za-z0-9_-]+", value) or len(value) < minimum:
            raise ConfigError(f"Invalid format or length for secrets.docker.{service}.{name}")
    elif service == "mdmesh":
        if len(value) < 32 or any(char in value for char in ("'", '"', "\\")):
            raise ConfigError(f"Invalid format or length for secrets.docker.{service}.{name}")
    elif service == "miniflux" and name == "postgres_password":
        if not re.fullmatch(r"[A-Za-z0-9_-]+", value):
            raise ConfigError("Miniflux PostgreSQL password must be URL-safe")
    elif service == "linkwarden" and name == "postgres_password":
        if not re.fullmatch(r"[A-Za-z0-9_-]+", value):
            raise ConfigError("Linkwarden PostgreSQL password must be URL-safe")
    elif service == "firefly-iii" and name == "cron_token" and len(value) != 32:
        raise ConfigError("Firefly III cron_token must be exactly 32 characters")
    elif service == "vaultwarden" and name == "admin_token" and not value.startswith("$argon2id$"):
        raise ConfigError("Vaultwarden admin_token must be an Argon2id PHC hash")
    elif service == "grafana" and name == "admin_password" and len(value) < 16:
        raise ConfigError("Grafana admin_password must be at least 16 characters")
    elif service == "redis" and name == "password":
        if len(value) < 16 or not re.fullmatch(r"[A-Za-z0-9_-]+", value):
            raise ConfigError("Redis password must be at least 16 URL-safe characters")
    elif service == "rabbitmq":
        if name == "username" and not re.fullmatch(r"[A-Za-z0-9]+", value):
            raise ConfigError("RabbitMQ username must be alphanumeric")
        if name == "password" and len(value) < 16:
            raise ConfigError("RabbitMQ password must be at least 16 characters")
    elif service == "icinga" and len(value) < 16:
        raise ConfigError(f"Icinga {name} must be at least 16 characters")
    elif service == "mosquitto":
        if name == "username" and not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", value):
            raise ConfigError("Mosquitto username must be 1-64 letters, digits, underscore or hyphen")
        if name == "password" and len(value) < 20:
            raise ConfigError("Mosquitto password must be at least 20 characters")
    elif service == "timetagger" and name == "credentials":
        username, separator, password_hash = value.partition(":")
        if not separator or not username or not password_hash.startswith(("$2a$", "$2b$", "$2y$")):
            raise ConfigError("TimeTagger credentials must be username:bcrypt-hash")
        if any(char in value for char in ("'", '"', "\\")):
            raise ConfigError("TimeTagger credentials contain unsupported characters")


def reject_plaintext_credentials(value, path):
    """Reject credential-like keys from public host-data configuration objects."""
    if isinstance(value, dict):
        for key, child in value.items():
            safe_homepage_reference = (
                isinstance(child, str)
                and re.fullmatch(r"\{\{HOMEPAGE_(?:VAR|FILE)_[A-Z0-9_]+\}\}", child)
            )
            if SECRET_CONFIG_KEY.search(str(key)) and not safe_homepage_reference:
                raise ConfigError(
                    f"{path}.{key} resembles a credential; store it in encrypted secrets instead"
                )
            reject_plaintext_credentials(child, f"{path}.{key}")
    elif isinstance(value, list):
        for index, child in enumerate(value):
            reject_plaintext_credentials(child, f"{path}[{index}]")


def validate_config_option(key, expected, value):
    """Reject values whose Python type or constrained numeric range conflicts with the task."""
    if isinstance(expected, bool):
        valid = isinstance(value, bool)
    elif isinstance(expected, int):
        valid = isinstance(value, int) and not isinstance(value, bool)
    elif isinstance(expected, str):
        valid = isinstance(value, str) and (bool(value) or expected == "")
    elif isinstance(expected, list):
        valid = isinstance(value, list)
    elif isinstance(expected, dict):
        valid = isinstance(value, dict)
    else:
        valid = type(value) is type(expected)
    if not valid:
        raise ConfigError(f"{key} has the wrong value type")
    if key.endswith("port") or key in ("port", "web_port", "ui_port"):
        if not 1 <= value <= 65535:
            raise ConfigError(f"{key} must be a TCP/UDP port between 1 and 65535")
    if key == "postgres_version" and value < 1:
        raise ConfigError("postgres_version must be a positive major version")
    if key in ("uid", "gid") and value < 0:
        raise ConfigError(f"{key} must not be negative")
    if key == "listen_address":
        try:
            if not ipaddress.ip_address(value).is_loopback:
                raise ConfigError("listen_address must be loopback-only")
        except ValueError as error:
            raise ConfigError("listen_address must be a loopback IPv4 or IPv6 address") from error
    if key == "ignoreip":
        if not re.fullmatch(r"[A-Za-z0-9.:/ ]+", value):
            raise ConfigError("ignoreip must contain only IP addresses/CIDRs separated by spaces")
        try:
            for network in value.split():
                ipaddress.ip_network(network, strict=False)
        except ValueError as error:
            raise ConfigError("ignoreip contains an invalid IP address or CIDR") from error
    if key == "mynetworks":
        if not re.fullmatch(r"[A-Za-z0-9.:/,-]+", value):
            raise ConfigError("mynetworks must be a comma-separated IP/CIDR list")
        try:
            for network in value.split(","):
                ipaddress.ip_network(network.strip(), strict=False)
        except ValueError as error:
            raise ConfigError("mynetworks contains an invalid IP address or CIDR") from error
    if key == "authorized_keys" and (not value or any(
        not isinstance(item, str) or not re.fullmatch(
            r"(?:ssh-ed25519|ssh-rsa|ecdsa-sha2-nistp(?:256|384|521)|sk-ssh-ed25519@openssh.com|sk-ecdsa-sha2-nistp256@openssh.com) [A-Za-z0-9+/]+={0,3}(?: [^\\r\\n]+)?",
            item,
        ) or len(item.split()[1]) < 20 for item in value
    )):
        raise ConfigError("authorized_keys must contain valid SSH public-key lines")
    if key == "fints_bank_sync" and value not in ("off", "booked", "effective"):
        raise ConfigError("fints_bank_sync must be off, booked or effective")
    if isinstance(value, (dict, list)):
        reject_plaintext_credentials(value, f"docker.{key}")


def prompt_config(service, existing):
    """Prompt for all public options, retaining existing values on blank input."""
    result = dict(existing)
    for key, details in CONFIG[service].items():
        expected = details["default"]
        default = existing.get(key, expected)
        if key in existing:
            validate_config_option(key, expected, default)
        shown = ("existing value hidden" if key in existing else json.dumps(default, ensure_ascii=False))
        if isinstance(expected, bool):
            answer = input(f"{key} [{str(default).lower()}] (true/false, Enter keeps): ").strip().lower()
            if not answer:
                value = default
            elif answer in ("true", "yes", "y", "1"):
                value = True
            elif answer in ("false", "no", "n", "0"):
                value = False
            else:
                raise ConfigError(f"{key} must be true or false")
        elif isinstance(expected, (dict, list)):
            answer = input(f"{key} JSON [{shown}] (Enter keeps): ").strip()
            if not answer:
                value = default
            else:
                try:
                    value = json.loads(answer)
                except json.JSONDecodeError as error:
                    raise ConfigError(f"{key} must be valid JSON") from error
        elif isinstance(expected, int) and not isinstance(expected, bool):
            answer = input(f"{key} [{default if key not in existing else 'existing value hidden'}] (Enter keeps): ").strip()
            if not answer:
                value = default
            else:
                try:
                    value = int(answer)
                except ValueError as error:
                    raise ConfigError(f"{key} must be an integer") from error
        else:
            answer = input(f"{key} [{shown}] (Enter keeps): ").strip()
            value = answer if answer else default
        validate_config_option(key, expected, value)
        result[key] = value
    return result


def prompt_timetagger(existing, revealed=None):
    """Create a bcrypt hash; retain plaintext only for an explicitly requested reveal."""
    current = existing
    if current and input("Keep existing TimeTagger credentials? [Y/n] ").strip().lower() not in ("n", "no"):
        validate_secret("timetagger", ["credentials"], current)
        return current
    username = input("TimeTagger username: ").strip()
    if username.startswith("-") or not re.fullmatch(r"[A-Za-z0-9_.@+-]+", username):
        raise ConfigError("TimeTagger username must use letters, digits, dot, underscore, at-sign or hyphen")
    password = getpass.getpass("TimeTagger password (hidden): ")
    if not password:
        raise ConfigError("TimeTagger password must not be empty")
    program = shutil.which("htpasswd")
    if not program:
        raise ConfigError("Install apache2-utils (htpasswd) to generate TimeTagger bcrypt credentials")
    result = subprocess.run([program, "-niB", "-C", "12", username], input=password + "\n",
                            text=True, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, check=False, timeout=30)
    if result.returncode:
        raise ConfigError("htpasswd could not generate the TimeTagger credential")
    value = result.stdout.rstrip("\n")
    validate_secret("timetagger", ["credentials"], value)
    if revealed is not None:
        revealed["credentials.password"] = password
    return value


def prompt_secrets(service, docker_scope, revealed=None, config=None):
    """Collect credentials; optionally retain changed values for an explicit post-write reveal."""
    specs = SECRETS.get(service, [])
    if not specs:
        return {}, 0
    existing = docker_scope.get(service, {})
    if not isinstance(existing, dict):
        raise ConfigError(f"Existing secrets.docker.{service} must be an object")
    updated = dict(existing)
    changed_paths = set()
    for spec in specs:
        path = spec["path"]
        if service == "redis" and config is not None and not config.get("password_enabled", True):
            continue
        current = nested_get(updated, path)
        if is_placeholder(current):
            nested_delete(updated, path)
            changed_paths.add(tuple(path))
            current = None
        label = ".".join(path)
        if spec["kind"] == "timetagger":
            value = prompt_timetagger(current, revealed)
        elif spec["kind"] == "text":
            default = current if current is not None else spec.get("default", "")
            answer = input(f"{label} [{default}] (Enter keeps): ").strip()
            value = answer or default
        elif spec["kind"] == "external":
            if current is not None and input(f"Keep existing {label}? [Y/n] ").strip().lower() not in ("n", "no"):
                validate_secret(service, path, current)
                continue
            value = getpass.getpass(f"{label} (hidden; blank skips): ")
            if not value:
                if spec["required"]:
                    raise ConfigError(f"A value is required for {label}")
                continue
        else:
            if current is not None:
                if input(f"Keep existing {label}? [Y/n] ").strip().lower() not in ("n", "no"):
                    validate_secret(service, path, current)
                    continue
                if input(f"Generate a new {label}? [Y/n] ").strip().lower() in ("n", "no"):
                    value = getpass.getpass(f"{label} (hidden): ")
                else:
                    value = generate_value(spec)
            else:
                value = generate_value(spec)
        validate_secret(service, path, value)
        if current != value:
            nested_set(updated, path, value)
            changed_paths.add(tuple(path))
            if revealed is not None and spec["kind"] != "timetagger":
                revealed[label] = value
    if service == "postfix":
        has_user = bool(updated.get("relayhost_username"))
        has_password = bool(updated.get("relayhost_password"))
        if has_user != has_password:
            raise ConfigError("Postfix upstream SMTP authentication requires both relayhost_username and relayhost_password")
    return updated, len(changed_paths)


def decrypt_vault(vault, plaintext_path):
    """Decrypt to a private temporary path; never capture plaintext in process output."""
    result = subprocess.run(["gpg", "--quiet", "--decrypt", "--output", str(plaintext_path), str(vault)],
                            stdin=None, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)
    if result.returncode:
        raise ConfigError("GPG could not decrypt the vault; check the passphrase and GPG agent")


def encrypt_vault(plaintext_path, encrypted_path):
    """Encrypt using the same symmetric AES-256 format as gpg-vault."""
    result = subprocess.run(["gpg", "--quiet", "--symmetric", "--armor", "--cipher-algo", "AES256",
                             "--output", str(encrypted_path), str(plaintext_path)],
                            stdin=None, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)
    if result.returncode:
        raise ConfigError("GPG could not encrypt the updated vault")


def load_vault(vault, temporary):
    """Load modern or legacy vault data in private memory and report its source."""
    plaintext = vault.with_suffix("") if vault.name.endswith(".gpg") else vault.parent / "secrets.json"
    marker = ROOT / ".pyinfra-remote-inventory"
    if marker.exists() or marker.is_symlink():
        raise ConfigError("Remote-only inventory: use scripts/config-backup.py run --publish to edit configuration")
    encrypted = safe_read(vault, private=True)
    plain = safe_read(plaintext, private=True)
    if encrypted is not None and plain is not None:
        raise ConfigError("Both encrypted and plaintext secrets files exist; resolve this before editing")
    if encrypted is not None:
        decrypted = temporary / "decrypted.json"
        decrypt_vault(vault, decrypted)
        payload = safe_read(decrypted, private=True)
        source = "encrypted"
    elif plain is not None:
        payload = plain
        source = "plaintext"
    else:
        payload = b"{}"
        source = "new"
    return parse_secrets(payload), source, plaintext


def save_vault(document, vault, source, plaintext, temporary):
    """Encrypt a staged JSON document and atomically replace the vault."""
    payload = (json.dumps(document, indent=4, ensure_ascii=False) + "\n").encode("utf-8")
    plain_stage = temporary / "updated.json"
    plain_stage.write_bytes(payload)
    plain_stage.chmod(0o600)
    encrypted_stage = temporary / "updated.json.gpg"
    encrypt_vault(plain_stage, encrypted_stage)
    encrypted_data = safe_read(encrypted_stage, private=True)
    if not encrypted_data:
        raise ConfigError("GPG produced an empty encrypted vault")
    atomic_write(vault, encrypted_data, 0o600)
    if source == "plaintext":
        plaintext.unlink()


def lock_vault_directory(vault):
    """Coordinate with gpg-vault using its directory flock convention."""
    descriptor = os.open(vault.parent, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | getattr(os, "O_NOFOLLOW", 0))
    try:
        fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError as error:
        os.close(descriptor)
        raise ConfigError("Another vault writer is active; retry after it finishes") from error
    return descriptor


def build_parser(service):
    """Create a service-specific CLI while sharing the safe implementation."""
    parser = argparse.ArgumentParser(description=f"Populate {service} host configuration and encrypted secrets.")
    parser.add_argument("--host", default="@local", help="Exact inventory host name for encrypted secrets (default: @local).")
    parser.add_argument("--config", type=Path, help="Host data Python file (default: group_data/<host>.py).")
    parser.add_argument("--vault", type=Path, default=ROOT / "secrets.json.gpg", help="Encrypted vault path.")
    parser.add_argument("--write", action="store_true", help="Persist changes; default behavior is preview only.")
    parser.add_argument("--show-secrets", action="store_true",
                        help="Print newly entered/generated secret values after a successful write (terminal only).")
    parser.add_argument("--dry-run", action="store_true", help="Explicitly select the default read-only preview.")
    return parser


def main(service, argv=None):
    """Run one service wizard with preview-by-default and explicit write confirmation."""
    parser = build_parser(service)
    args = parser.parse_args(argv)
    if not HOST_PATTERN.fullmatch(args.host):
        parser.error("--host must be @local or a simple inventory hostname")
    if args.write and args.dry_run:
        parser.error("--write and --dry-run are mutually exclusive")
    if args.show_secrets and not args.write:
        parser.error("--show-secrets requires --write")
    if args.show_secrets and not sys.stdout.isatty():
        parser.error("--show-secrets requires an interactive terminal; refusing to write secrets to redirected output")
    if not sys.stdin.isatty():
        parser.error("Interactive terminal input is required")
    marker = ROOT / ".pyinfra-remote-inventory"
    if marker.exists() or marker.is_symlink():
        parser.error("Remote-only inventory: use scripts/config-backup.py run --publish to edit configuration")
    if SECRETS.get(service) and not shutil.which("gpg"):
        parser.error("GPG is required to manage this service's encrypted secrets")

    config_path = Path(os.path.abspath(args.config or ROOT / "group_data" / f"{args.host}.py"))
    vault = Path(os.path.abspath(args.vault))
    try:
        with ExitStack() as cleanup:
            config_bytes = safe_read(config_path)
            if config_bytes is None:
                raise ConfigError(f"Host data file does not exist: {config_path}")
            config_source = config_bytes.decode("utf-8")
            tree = ast.parse(config_source)
            docker_nodes = [
                node.value for node in tree.body
                if (isinstance(node, ast.Assign) and any(
                    isinstance(target, ast.Name) and target.id == "docker" for target in node.targets
                )) or (isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name)
                       and node.target.id == "docker")
            ]
            if len(docker_nodes) > 1:
                raise ConfigError("Multiple top-level docker assignments found; resolve them manually")
            try:
                current_docker = ast.literal_eval(docker_nodes[0]) if docker_nodes else {}
            except (ValueError, TypeError, SyntaxError) as error:
                raise ConfigError("The host data docker assignment must contain literal values only") from error
            if not isinstance(current_docker, dict):
                raise ConfigError("The host data docker assignment must be a dictionary")
            current_service = current_docker.get(service, {})
            if not isinstance(current_service, dict):
                raise ConfigError(f"docker.{service} must be a dictionary")
            updated_config = prompt_config(service, current_service)
            updated_source = update_config_source(config_source, service, updated_config)
            config_changed = updated_source != config_source

            secret_changed = 0
            revealed_secrets = {}
            updated_secrets = None
            vault_source = None
            plaintext = None
            temporary = None
            manage_secrets = bool(SECRETS.get(service)) and not (service == "redis" and not updated_config.get("password_enabled", True))
            if manage_secrets:
                if not vault.parent.is_dir():
                    raise ConfigError(f"Vault directory does not exist: {vault.parent}")
                lock_fd = lock_vault_directory(vault)
                cleanup.callback(os.close, lock_fd)
                temporary = Path(cleanup.enter_context(
                    tempfile.TemporaryDirectory(prefix="pyinfra-docker-wizard-")
                ))
                os.chmod(temporary, 0o700)
                document, vault_source, plaintext = load_vault(vault, temporary)
                docker_scope = secret_scope(document, args.host)
                updated_service, secret_changed = prompt_secrets(
                    service, docker_scope, revealed_secrets if args.show_secrets else None, updated_config
                )
                if updated_service != docker_scope.get(service, {}):
                    docker_scope[service] = updated_service
                updated_secrets = document

            vault_changed = secret_changed > 0 or vault_source == "plaintext"
            print(f"Service: {service}")
            print(f"Host data: {'will be updated' if config_changed else 'unchanged'}")
            vault_status = "plaintext vault conversion required" if vault_source == "plaintext" else (
                f"{secret_changed} value(s) prepared" if secret_changed else "unchanged"
            )
            print(f"Encrypted secrets: {vault_status}")
            if not args.write:
                print("Preview only; no files were changed. Re-run with --write to apply.")
                return 0
            if not config_changed and not vault_changed:
                print("No changes required.")
                return 0
            confirmation = input(f"Type {service!r} to write the configuration and encrypted secrets: ")
            if confirmation != service:
                print("Cancelled; no files were changed.")
                return 1

            # Detect edits made while the wizard was collecting values. Do this
            # before replacing either file so a stale preview cannot clobber work.
            if safe_read(config_path) != config_bytes:
                raise ConfigError("Host data changed while the wizard was open; rerun and review the current file")
            if vault_changed and updated_secrets is not None:
                # Vault changes are committed first. A later host-data write failure
                # leaves unused credentials in the vault, never a config without secrets.
                save_vault(updated_secrets, vault, vault_source, plaintext, temporary)
            if config_changed:
                mode = stat.S_IMODE(config_path.stat().st_mode)
                atomic_write(config_path, updated_source.encode("utf-8"), mode)
            print("Configuration updated. Review the diff and run a pyinfra dry-run before deployment.")
            if args.show_secrets:
                if revealed_secrets:
                    print("New or replaced secret values (store securely; terminal output may be logged):")
                    for label, value in revealed_secrets.items():
                        print(f"  {label}: {value}")
                else:
                    print("No new or replaced secret values to display.")
            return 0
    except (ConfigError, OSError, UnicodeError, SyntaxError, ValueError, subprocess.SubprocessError) as error:
        print(f"ERROR: {error}", file=sys.stderr)
        return 2
