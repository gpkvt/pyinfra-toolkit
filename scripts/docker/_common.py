#!/usr/bin/env python3
"""Shared interactive configuration and encrypted-secret editor for Docker services."""

import argparse
from dataclasses import dataclass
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
try:
    from scripts.docker._service_config import CONFIG as EXTRA_CONFIG, SECRETS as EXTRA_SECRETS
except ImportError:
    from _service_config import CONFIG as EXTRA_CONFIG, SECRETS as EXTRA_SECRETS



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
        "port": option(8081, "Web interface host port."),
    },
    "minio": {
        "image": option("quay.io/minio/minio:RELEASE.2025-09-06T17-38-46Z", "MinIO image and pinned release tag."),
        "api_port": option(9000, "Loopback-only S3 API port."),
        "console_port": option(9001, "Loopback-only MinIO console port."),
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
        "port": option(9002, "HTTP interface host port."),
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
        "port": option(8082, "Web interface host port."),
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

}
CONFIG.update(EXTRA_CONFIG)


def secret(path, *legacy, **options):
    """Describe one encrypted value, including safe generation behavior."""
    values = {"kind": "hex", "size": 32, "required": True, "prompt": None, "default": None}
    if len(legacy) > len(values):
        raise ConfigError("Invalid secret schema options")
    values.update(dict(zip(values, legacy)))
    values.update(options)
    return {"path": path.split("."), "kind": values["kind"], "size": values["size"],
            "required": values["required"], "prompt": values["prompt"] or path,
            "default": values["default"]}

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
    "minio": [
        secret("root_user", kind="text", required=True, default="minio-admin"),
        secret("root_password", size=32),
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
SECRETS.update(EXTRA_SECRETS)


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


def _docker_assignments(tree):
    """Find top-level literal docker assignment nodes."""
    return [
        (node, node.value) for node in tree.body
        if (isinstance(node, ast.Assign) and any(
            isinstance(target, ast.Name) and target.id == "docker" for target in node.targets
        )) or (isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name)
               and node.target.id == "docker")
    ]


def _validate_docker_mapping(docker_node):
    """Validate the top-level docker mapping and return its literal keys/data."""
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
    return docker_data, keys


@dataclass(frozen=True)
class DockerEditContext:
    """Selected service, literal values and option comments for one source edit."""

    service: str
    config: dict
    descriptions: dict
    keys: list


def _replace_docker_service(source, docker_node, context):
    """Replace one existing service dictionary by byte offsets."""
    raw = source.encode("utf-8")
    value_node = docker_node.values[context.keys.index(context.service)]
    if not isinstance(value_node, ast.Dict):
        raise ConfigError(f"docker.{context.service} must be a literal dictionary")
    offsets = line_offsets(source)
    start, end = ast_offset(value_node, offsets), ast_offset(value_node, offsets, end=True)
    replacement = render_service(context.config, context.descriptions).encode("utf-8")
    return (raw[:start] + replacement + raw[end:]).decode("utf-8")


def _append_docker_service(source, assignment, docker_node, context):
    """Insert a new service entry while retaining source comments and layout."""
    offsets = line_offsets(source)
    raw = source.encode("utf-8")
    close = ast_offset(docker_node, offsets, end=True) - 1
    indent = " " * (assignment.col_offset + 4)
    if docker_node.values:
        last_end = ast_offset(docker_node.values[-1], offsets, end=True)
        line_end = raw.find(b"\n", last_end, close)
        if line_end < 0:
            line_end = close
        segment = raw[last_end:line_end].split(b"#", 1)[0]
        if b"," not in segment:
            raw = raw[:last_end] + b"," + raw[last_end:]
            close += 1
    entry = render_service_entry(context.service, context.config, context.descriptions, indent).encode("utf-8")
    insertion = b"\n" + entry + b"\n" + (b" " * assignment.col_offset)
    return (raw[:close] + insertion + raw[close:]).decode("utf-8")#!/usr/bin/env python3
"""Shared interactive configuration and encrypted-secret editor for Docker services."""

import argparse
from dataclasses import dataclass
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
try:
    from scripts.docker._service_config import CONFIG as EXTRA_CONFIG, SECRETS as EXTRA_SECRETS
except ImportError:
    from _service_config import CONFIG as EXTRA_CONFIG, SECRETS as EXTRA_SECRETS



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
        "port": option(8081, "Web interface host port."),
    },
    "minio": {
        "image": option("quay.io/minio/minio:RELEASE.2025-09-06T17-38-46Z", "MinIO image and pinned release tag."),
        "api_port": option(9000, "Loopback-only S3 API port."),
        "console_port": option(9001, "Loopback-only MinIO console port."),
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
        "port": option(9002, "HTTP interface host port."),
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
        "port": option(8082, "Web interface host port."),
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

}
CONFIG.update(EXTRA_CONFIG)


def secret(path, *legacy, **options):
    """Describe one encrypted value, including safe generation behavior."""
    values = {"kind": "hex", "size": 32, "required": True, "prompt": None, "default": None}
    if len(legacy) > len(values):
        raise ConfigError("Invalid secret schema options")
    values.update(dict(zip(values, legacy)))
    values.update(options)
    return {"path": path.split("."), "kind": values["kind"], "size": values["size"],
            "required": values["required"], "prompt": values["prompt"] or path,
            "default": values["default"]}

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
    "minio": [
        secret("root_user", kind="text", required=True, default="minio-admin"),
        secret("root_password", size=32),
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
SECRETS.update(EXTRA_SECRETS)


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


def _docker_assignments(tree):
    """Find top-level literal docker assignment nodes."""
    return [
        (node, node.value) for node in tree.body
        if (isinstance(node, ast.Assign) and any(
            isinstance(target, ast.Name) and target.id == "docker" for target in node.targets
        )) or (isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name)
               and node.target.id == "docker")
    ]


def _validate_docker_mapping(docker_node):
    """Validate the top-level docker mapping and return its literal keys/data."""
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
    return docker_data, keys


@dataclass(frozen=True)
class DockerEditContext:
    """Selected service, literal values and option comments for one source edit."""

    service: str
    config: dict
    descriptions: dict
    keys: list


def _replace_docker_service(source, docker_node, context):
    """Replace only the selected dictionary value, preserving source comments."""
    key_node, value_node = next(
        (key, value) for key, value in zip(docker_node.keys, docker_node.values)
        if isinstance(key, ast.Constant) and key.value == context.service
    )
    if has_source_comments(ast.get_source_segment(source, value_node)):
        raise ConfigError(f"docker.{context.service} contains comments; use the external editor")
    replacement = render_service(context.config, context.descriptions)
    return replace_node(source, value_node, replacement)


def _append_docker_service(source, assignment, docker_node, context):
    """Append one complete service entry to a literal docker mapping."""
    rendered = render_service_entry(context.service, context.config, context.descriptions, "    ")
    offset = ast_offset(assignment, line_offsets(source), end=True)
    source = source[:offset] + "\n" + rendered + source[offset:]
    return source


def update_config_source(source, service, config):
    """Update only the selected service AST node, preserving unrelated source/comments."""
    try:
        tree = ast.parse(source)
    except SyntaxError as error:
        raise ConfigError("The host configuration contains invalid Python syntax") from error
    assignments = _docker_assignments(tree)
    if len(assignments) > 1:
        raise ConfigError("Multiple top-level docker assignments found; resolve them manually")
    descriptions = {key: value["description"] for key, value in CONFIG[service].items()}
    if not assignments:
        block = "docker = {\n" + render_service_entry(service, config, descriptions, "    ") + "\n}\n"
        return source.rstrip() + "\n\n" + block
    assignment, docker_node = assignments[0]
    docker_data, keys = _validate_docker_mapping(docker_node)
    if service in keys:
        if docker_data.get(service) == config:
            return source
        if not isinstance(docker_data.get(service), dict):
            raise ConfigError(f"docker.{service} must be a literal dictionary")
        return _replace_docker_service(source, docker_node, DockerEditContext(service, config, descriptions, keys))
    return _append_docker_service(source, assignment, docker_node, DockerEditContext(service, config, descriptions, keys))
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


def _validate_appflowy_secret(name, value):
    """Validate AppFlowy key alphabet and per-secret length policy."""
    minimums = {"postgres_password": 32, "admin_password": 16, "jwt_secret": 32,
                "minio_access_key": 20, "minio_secret_key": 32}
    minimum = minimums[name]
    exact = name == "minio_access_key"
    if not re.fullmatch(r"[A-Za-z0-9_-]+", value) or len(value) < minimum or (exact and len(value) != minimum):
        raise ConfigError(f"Invalid format or length for secrets.docker.appflowy.{name}")


def _validate_huginn_secret(name, value):
    """Validate Huginn token and password minimum lengths."""
    minimum = 32 if name == "app_secret_token" else 16
    if not re.fullmatch(r"[A-Za-z0-9_-]+", value) or len(value) < minimum:
        raise ConfigError(f"Invalid format or length for secrets.docker.huginn.{name}")


def _validate_minimum_secret(service, name, value, minimum):
    """Require a service-specific minimum credential length."""
    if len(value) < minimum:
        raise ConfigError(f"{service} {name} must be at least {minimum} characters")


def _validate_mdmesh_secret(name, value):
    """Require MDMesh credentials to have the original minimum length."""
    if len(value) < 32:
        raise ConfigError(f"Invalid format or length for secrets.docker.mdmesh.{name}")


def _validate_firefly_secret(name, value):
    """Require Firefly III cron tokens to be exactly 32 characters."""
    if name == "cron_token" and len(value) != 32:
        raise ConfigError("Firefly III cron_token must be exactly 32 characters")


def _validate_urlsafe_database_secret(service, value):
    """Require URL-safe database passwords for service connection strings."""
    if not re.fullmatch(r"[A-Za-z0-9_-]+", value):
        raise ConfigError(f"{service} PostgreSQL password must be URL-safe")


def _validate_rabbitmq_secret(name, value):
    """Validate RabbitMQ username and password constraints."""
    if name == "username" and not re.fullmatch(r"[A-Za-z0-9]+", value):
        raise ConfigError("RabbitMQ username must be alphanumeric")
    if name == "password":
        _validate_minimum_secret("RabbitMQ", name, value, 16)


def _validate_mosquitto_secret(name, value):
    """Validate Mosquitto username and password constraints."""
    if name == "username" and not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", value):
        raise ConfigError("Mosquitto username must be 1-64 letters, digits, underscore or hyphen")
    if name == "password":
        _validate_minimum_secret("Mosquitto", name, value, 20)


def _validate_timetagger_secret(value):
    """Require TimeTagger's username and bcrypt credential format."""
    username, separator, password_hash = value.partition(":")
    if not separator or not username or not password_hash.startswith(("$2a$", "$2b$", "$2y$")):
        raise ConfigError("TimeTagger credentials must be username:bcrypt-hash")
    if any(char in value for char in ("'", '"', "\\\\")):
        raise ConfigError("TimeTagger credentials contain unsupported characters")


def _validate_service_secret(service, name, value):
    """Apply service-specific secret policy without revealing the credential."""
    validators = {
        "appflowy": lambda: _validate_appflowy_secret(name, value),
        "huginn": lambda: _validate_huginn_secret(name, value),
        "mdmesh": lambda: _validate_mdmesh_secret(name, value),
        "miniflux": lambda: _validate_urlsafe_database_secret("Miniflux", value)
            if name == "postgres_password" else None,
        "linkwarden": lambda: _validate_urlsafe_database_secret("Linkwarden", value)
            if name == "postgres_password" else None,
        "firefly-iii": lambda: _validate_firefly_secret(name, value),
        "vaultwarden": lambda: _validate_vaultwarden_secret(name, value),
        "grafana": lambda: _validate_minimum_secret("Grafana", name, value, 16)
            if name == "admin_password" else None,
        "redis": lambda: _validate_redis_secret(name, value),
        "rabbitmq": lambda: _validate_rabbitmq_secret(name, value),
        "icinga": lambda: _validate_minimum_secret("Icinga", name, value, 16),
        "mosquitto": lambda: _validate_mosquitto_secret(name, value),
        "timetagger": lambda: _validate_timetagger_secret(value) if name == "credentials" else None,
    }
    validator = validators.get(service)
    if validator:
        validator()


def _validate_vaultwarden_secret(name, value):
    """Require the admin token to be an Argon2id PHC hash."""
    if name == "admin_token" and not value.startswith("$argon2id$"):
        raise ConfigError("Vaultwarden admin_token must be an Argon2id PHC hash")


def _validate_redis_secret(name, value):
    """Require a URL-safe Redis password with adequate entropy length."""
    if name == "password" and (len(value) < 16 or not re.fullmatch(r"[A-Za-z0-9_-]+", value)):
        raise ConfigError("Redis password must be at least 16 URL-safe characters")


def validate_secret(service, path, value):
    """Validate generated or manually entered values without echoing them."""
    if not isinstance(value, str) or not value or any(char in value for char in ("\n", "\r", "\x00")):
        raise ConfigError(f"Invalid value for secrets.docker.{service}.{'.'.join(path)}")
    if any(char in value for char in ("'", '"', "\\\\")):
        raise ConfigError(f"Unsupported characters in secrets.docker.{service}.{path[-1]}")
    _validate_service_secret(service, path[-1], value)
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


def _validate_config_type(key, expected, value):
    """Check that a configured option retains its declared Python type."""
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


def _validate_network_option(key, value):
    """Validate IP address, CIDR and loopback-specific configuration fields."""
    if key == "listen_address":
        try:
            if not ipaddress.ip_address(value).is_loopback:
                raise ConfigError("listen_address must be loopback-only")
        except ValueError as error:
            raise ConfigError("listen_address must be a loopback IPv4 or IPv6 address") from error
    if key not in {"ignoreip", "mynetworks"}:
        return
    pattern = r"[A-Za-z0-9.:/ ]+" if key == "ignoreip" else r"[A-Za-z0-9.:/,-]+"
    message = ("ignoreip must contain only IP addresses/CIDRs separated by spaces"
               if key == "ignoreip" else "mynetworks must be a comma-separated IP/CIDR list")
    if not re.fullmatch(pattern, value):
        raise ConfigError(message)
    try:
        networks = value.split() if key == "ignoreip" else value.split(",")
        for network in networks:
            ipaddress.ip_network(network.strip(), strict=False)
    except ValueError as error:
        label = "ignoreip" if key == "ignoreip" else "mynetworks"
        raise ConfigError(f"{label} contains an invalid IP address or CIDR") from error


def _validate_config_special(key, value):
    """Validate task-specific numeric and enumerated configuration values."""
    if key.endswith("port") or key in ("port", "web_port", "ui_port"):
        if not 1 <= value <= 65535:
            raise ConfigError(f"{key} must be a TCP/UDP port between 1 and 65535")
    if key == "postgres_version" and value < 1:
        raise ConfigError("postgres_version must be a positive major version")
    if key in ("uid", "gid") and value < 0:
        raise ConfigError(f"{key} must not be negative")
    if key == "fints_bank_sync" and value not in ("off", "booked", "effective"):
        raise ConfigError("fints_bank_sync must be off, booked or effective")


def validate_config_option(key, expected, value):
    """Reject values whose Python type or constrained numeric range conflicts with the task."""
    _validate_config_type(key, expected, value)
    _validate_config_special(key, value)
    _validate_network_option(key, value)
    if isinstance(value, (dict, list)):
        reject_plaintext_credentials(value, f"docker.{key}")

def _prompt_boolean(key, default):
    """Prompt for a boolean option and reject ambiguous answers."""
    answer = input(f"{key} [{str(default).lower()}] (true/false, Enter keeps): ").strip().lower()
    if not answer:
        return default
    if answer in ("true", "yes", "y", "1"):
        return True
    if answer in ("false", "no", "n", "0"):
        return False
    raise ConfigError(f"{key} must be true or false")


def _prompt_json(key, default, shown):
    """Prompt for structured JSON while retaining the existing value on blank."""
    answer = input(f"{key} JSON [{shown}] (Enter keeps): ").strip()
    if not answer:
        return default
    try:
        return json.loads(answer)
    except json.JSONDecodeError as error:
        raise ConfigError(f"{key} must be valid JSON") from error


def _prompt_integer(key, default, existing):
    """Prompt for an integer option without displaying existing sensitive values."""
    display = default if not existing else "existing value hidden"
    answer = input(f"{key} [{display}] (Enter keeps): ").strip()
    if not answer:
        return default
    try:
        return int(answer)
    except ValueError as error:
        raise ConfigError(f"{key} must be an integer") from error


def _prompt_string(key, default, shown):
    """Prompt for a string option and preserve the current value on blank."""
    answer = input(f"{key} [{shown}] (Enter keeps): ").strip()
    return answer if answer else default


def _prompt_config_value(key, expected, default, existing, shown):
    """Choose the appropriate safe prompt for a declared config value."""
    if isinstance(expected, bool):
        return _prompt_boolean(key, default)
    if isinstance(expected, (dict, list)):
        return _prompt_json(key, default, shown)
    if isinstance(expected, int) and not isinstance(expected, bool):
        return _prompt_integer(key, default, key in existing)
    return _prompt_string(key, default, shown)


def prompt_config(service, existing):
    """Prompt for all public options, retaining existing values on blank input."""
    result = dict(existing)
    for key, details in CONFIG[service].items():
        expected = details["default"]
        default = existing.get(key, expected)
        if key in existing:
            validate_config_option(key, expected, default)
        shown = "existing value hidden" if key in existing else json.dumps(default, ensure_ascii=False)
        value = _prompt_config_value(key, expected, default, existing, shown)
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


def _prompt_secret_value(service, spec, current, revealed):
    """Prompt/generate one secret and indicate when an existing value is retained."""
    path = spec["path"]
    label = ".".join(path)
    kind = spec["kind"]
    if kind == "timetagger":
        return prompt_timetagger(current, revealed), False
    if kind == "text":
        default = current if current is not None else spec.get("default", "")
        answer = input(f"{label} [{default}] (Enter keeps): ").strip()
        return answer or default, False
    if kind == "external":
        if current is not None and input(f"Keep existing {label}? [Y/n] ").strip().lower() not in ("n", "no"):
            validate_secret(service, path, current)
            return current, True
        value = getpass.getpass(f"{label} (hidden; blank skips): ")
        if not value:
            if spec["required"]:
                raise ConfigError(f"A value is required for {label}")
            return None, True
        return value, False
    if current is not None:
        if input(f"Keep existing {label}? [Y/n] ").strip().lower() not in ("n", "no"):
            validate_secret(service, path, current)
            return current, True
        if input(f"Generate a new {label}? [Y/n] ").strip().lower() in ("n", "no"):
            return getpass.getpass(f"{label} (hidden): "), False
    return generate_value(spec), False


def _validate_postfix_secrets(updated):
    """Require both credentials whenever Postfix SMTP relay auth is configured."""
    has_user = bool(updated.get("relayhost_username"))
    has_password = bool(updated.get("relayhost_password"))
    if has_user != has_password:
        raise ConfigError("Postfix upstream SMTP authentication requires both relayhost_username and relayhost_password")


def prompt_secrets(service, docker_scope, revealed=None, config=None):
    """Collect credentials; optionally retain changed values for an explicit post-write reveal."""
    specs = SECRETS.get(service, [])
    if not specs:
        return {}, 0
    existing = docker_scope.get(service, {})
    if not isinstance(existing, dict):
        raise ConfigError(f"Existing secrets.docker.{service} must be an object")
    updated, changed_paths = dict(existing), set()
    for spec in specs:
        path = spec["path"]
        if service == "redis" and config is not None and not config.get("password_enabled", True):
            continue
        current = nested_get(updated, path)
        if is_placeholder(current):
            nested_delete(updated, path)
            changed_paths.add(tuple(path))
            current = None
        value, retained = _prompt_secret_value(service, spec, current, revealed)
        if retained:
            continue
        validate_secret(service, path, value)
        if current != value:
            nested_set(updated, path, value)
            changed_paths.add(tuple(path))
            if revealed is not None and spec["kind"] != "timetagger":
                revealed[".".join(path)] = value
    if service == "postfix":
        _validate_postfix_secrets(updated)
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


def _validate_wizard_args(service, args, parser):
    """Reject unsafe or unsupported wizard execution modes before reading files."""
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


def _read_service_config(config_path, service):
    """Read and validate the existing host-data docker mapping without executing it."""
    config_bytes = safe_read(config_path)
    if config_bytes is None:
        raise ConfigError(f"Host data file does not exist: {config_path}")
    config_source = config_bytes.decode("utf-8")
    assignments = _docker_assignments(ast.parse(config_source))
    if len(assignments) > 1:
        raise ConfigError("Multiple top-level docker assignments found; resolve them manually")
    try:
        current_docker = ast.literal_eval(assignments[0][1]) if assignments else {}
    except (ValueError, TypeError, SyntaxError) as error:
        raise ConfigError("The host data docker assignment must contain literal values only") from error
    if not isinstance(current_docker, dict):
        raise ConfigError("The host data docker assignment must be a dictionary")
    current_service = current_docker.get(service, {})
    if not isinstance(current_service, dict):
        raise ConfigError(f"docker.{service} must be a dictionary")
    return config_bytes, config_source, current_service


def _prepare_vault_state(service, args, vault, updated_config, cleanup):
    """Load locked encrypted secrets and stage the requested changes privately."""
    state = {"changed": False, "document": None, "source": None, "plaintext": None,
             "temporary": None, "count": 0, "revealed": {}}
    manage_secrets = bool(SECRETS.get(service)) and not (
        service == "redis" and not updated_config.get("password_enabled", True))
    if not manage_secrets:
        return state
    if not vault.parent.is_dir():
        raise ConfigError(f"Vault directory does not exist: {vault.parent}")
    lock_fd = lock_vault_directory(vault)
    cleanup.callback(os.close, lock_fd)
    temporary = Path(cleanup.enter_context(tempfile.TemporaryDirectory(prefix="pyinfra-docker-wizard-")))
    os.chmod(temporary, 0o700)
    document, source, plaintext = load_vault(vault, temporary)
    docker_scope = secret_scope(document, args.host)
    updated_service, count = prompt_secrets(
        service, docker_scope, state["revealed"] if args.show_secrets else None, updated_config)
    if updated_service != docker_scope.get(service, {}):
        docker_scope[service] = updated_service
    state.update({
        "changed": count > 0 or source == "plaintext",
        "document": document,
        "source": source,
        "plaintext": plaintext,
        "temporary": temporary,
        "count": count,
    })
    return state


def _show_wizard_preview(service, config_changed, vault_state):
    """Summarize pending changes without exposing any secret contents."""
    print(f"Service: {service}")
    print(f"Host data: {'will be updated' if config_changed else 'unchanged'}")
    if vault_state["source"] == "plaintext":
        status = "plaintext vault conversion required"
    elif vault_state["count"]:
        status = f"{vault_state['count']} value(s) prepared"
    else:
        status = "unchanged"
    print(f"Encrypted secrets: {status}")


def _confirm_wizard_write(service):
    """Require the service name as explicit confirmation before writes."""
    confirmation = input(f"Type {service!r} to write the configuration and encrypted secrets: ")
    if confirmation == service:
        return True
    print("Cancelled; no files were changed.")
    return False


def _commit_wizard_changes(context):
    """Recheck stale inputs, then commit encrypted vault before host configuration."""
    if safe_read(context["config_path"]) != context["config_bytes"]:
        raise ConfigError("Host data changed while the wizard was open; rerun and review the current file")
    vault_state = context["vault_state"]
    if vault_state["changed"] and vault_state["document"] is not None:
        save_vault(vault_state["document"], context["vault"], vault_state["source"],
                   vault_state["plaintext"], vault_state["temporary"])
    if context["config_changed"]:
        mode = stat.S_IMODE(context["config_path"].stat().st_mode)
        atomic_write(context["config_path"], context["updated_source"].encode("utf-8"), mode)


def _show_secret_reveal(revealed):
    """Display newly created values only after the user explicitly opted in."""
    if revealed:
        print("New or replaced secret values (store securely; terminal output may be logged):")
        for label, value in revealed.items():
            print(f"  {label}: {value}")
    else:
        print("No new or replaced secret values to display.")


def _run_wizard(service, args):
    """Collect, preview and safely commit one service's config and secret changes."""
    config_path = Path(os.path.abspath(args.config or ROOT / "group_data" / f"{args.host}.py"))
    vault = Path(os.path.abspath(args.vault))
    with ExitStack() as cleanup:
        config_bytes, config_source, current_service = _read_service_config(config_path, service)
        updated_config = prompt_config(service, current_service)
        updated_source = update_config_source(config_source, service, updated_config)
        config_changed = updated_source != config_source
        vault_state = _prepare_vault_state(service, args, vault, updated_config, cleanup)
        _show_wizard_preview(service, config_changed, vault_state)
        if not args.write:
            print("Preview only; no files were changed. Re-run with --write to apply.")
            return 0
        if not config_changed and not vault_state["changed"]:
            print("No changes required.")
            return 0
        if not _confirm_wizard_write(service):
            return 1
        context = {
            "config_path": config_path, "config_bytes": config_bytes,
            "updated_source": updated_source, "config_changed": config_changed,
            "vault": vault, "vault_state": vault_state,
        }
        _commit_wizard_changes(context)
        print("Configuration updated. Review the diff and run a pyinfra dry-run before deployment.")
        if args.show_secrets:
            _show_secret_reveal(vault_state["revealed"])
        return 0


def main(service, argv=None):
    """Run one service wizard with preview-by-default and explicit write confirmation."""
    parser = build_parser(service)
    args = parser.parse_args(argv)
    _validate_wizard_args(service, args, parser)
    try:
        return _run_wizard(service, args)
    except (ConfigError, OSError, UnicodeError, SyntaxError, ValueError, subprocess.SubprocessError) as error:
        print(f"ERROR: {error}", file=sys.stderr)
        return 2
