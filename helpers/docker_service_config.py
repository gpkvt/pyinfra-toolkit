"""Pure Compose template inputs and private environment rendering shared with deployment."""

import json
import re

DEFAULTS = {
    "adguard_home": {"image": "adguard/adguardhome:v0.107.80"},
    "appflowy": {"port": 8026},
    "firefly-iii": {"image": "fireflyiii/core:latest", "port": 8023, "domain": "firefly.21x9.org",
                   "fints_image": "docker.io/benkl/firefly-iii-fints-importer:latest", "fints_port": 8024,
                   "fints_bank_sync": "off", "fints_domain": "fints.21x9.org"},
    "forgejo": {"image": "codeberg.org/forgejo/forgejo:17", "port": 8027, "ssh_port": 2222,
                "ssh_server": False, "domain": "forgejo.21x9.org"},
    "grav": {"image": "getgrav/grav:1.7", "port": 8080, "channel": "stable", "setup": True,
             "scheduler": True, "fix_permissions": True},
    "homeassistant": {"image": "ghcr.io/home-assistant/home-assistant:stable"},
    "homepage": {"image": "ghcr.io/gethomepage/homepage:latest", "port": 8020, "domain": "homepage.21x9.org"},
    "huginn": {"image": "ghcr.io/huginn/huginn-single-process:latest", "postgres_image": "postgres:16-alpine",
               "port": 8028, "domain": None, "seed_username": "admin"},
    "linkwarden": {"image": "ghcr.io/linkwarden/linkwarden:latest", "port": 8021, "domain": "linkwarden.21x9.org"},
    "mdmesh": {"version": "latest", "image_owner": "mdmesh-app", "domain": None, "port": 8030,
               "trusted_proxies": ["127.0.0.1/32", "::1/128"], "github_repo": "MDMesh-app/MDMesh"},
    "miniflux": {"postgres_version": None, "port": 8080},
    "nocodb": {"image": "nocodb/nocodb:latest", "port": 8019, "domain": "https://nocodb.21x9.org"},
    "paperless": {"image": "ghcr.io/paperless-ngx/paperless-ngx:latest", "port": 8022,
                  "domain": "paperless.21x9.org", "uid": 1000, "gid": 1000},
    "portainer": {"image": "portainer/portainer-ce:lts", "port": 9000},
    "snipe-it": {"image": "snipe/snipe-it:latest", "port": 8025, "domain": "snipeit.21x9.org"},
    "tasmoadmin": {"image": "ghcr.io/tasmoadmin/tasmoadmin:latest", "port": 8016},
    "timetagger": {"port": 8080, "rfp_compatibility": False},
    "vaultwarden": {"image": "vaultwarden/server:latest", "port": 8018, "domain": "https://vaultwarden.21x9.org"},
    "wallabag": {"image": "wallabag/wallabag:latest", "port": 8017, "domain": "https://wallabag.21x9.org"},
    "wg-easy": {"image": "ghcr.io/wg-easy/wg-easy:15", "ui_port": 51821},
}

ENV_KEYS = {
    "firefly-iii": {"DATABASE_PASSWORD": "database_password", "MYSQL_ROOT_PASSWORD": "mysql_root_password",
                   "APP_KEY": "app_key", "STATIC_CRON_TOKEN": "cron_token"},
    "huginn": {"HUGINN_POSTGRES_PASSWORD": "postgres_password", "HUGINN_APP_SECRET_TOKEN": "app_secret_token",
               "HUGINN_SEED_PASSWORD": "seed_password", "HUGINN_INVITATION_CODE": "invitation_code"},
    "linkwarden": {"POSTGRES_PASSWORD": "postgres_password", "NEXTAUTH_SECRET": "nextauth_secret",
                   "MEILI_MASTER_KEY": "meili_master_key"},
    "mdmesh": {"DB_PASSWORD": "database_password", "HASH_SECRET": "hash_secret", "ADMIN_PASSWORD": "admin_password"},
    "miniflux": {"POSTGRES_PASSWORD": "postgres_password", "ADMIN_PASSWORD": "admin_password"},
    "paperless": {"POSTGRES_PASSWORD": "postgres_password", "PAPERLESS_SECRET_KEY": "secret_key"},
    "snipe-it": {"DATABASE_PASSWORD": "database_password", "MYSQL_ROOT_PASSWORD": "mysql_root_password", "APP_KEY": "app_key"},
    "timetagger": {"TIMETAGGER_CREDENTIALS": "credentials"},
}
PRIVATE_SERVICES = frozenset(ENV_KEYS) | {"appflowy", "homepage", "vaultwarden"}


def private_environment(service, options, credentials, version=None):
    """Select the same vault-backed variables as deployment; never interpolate or log values."""
    if credentials is None:
        return None
    if not isinstance(credentials, dict):
        raise ValueError("Invalid Docker credential mapping")
    if service == "homepage":
        public = options.get("environment", {})
        private = credentials.get("environment", {})
        if not isinstance(public, dict) or not isinstance(private, dict):
            raise ValueError("Invalid Homepage environment")
        return {**public, **private}
    if service == "vaultwarden":
        return {"ADMIN_TOKEN": credentials["admin_token"]} if credentials.get("admin_token") else {}
    if service not in ENV_KEYS:
        return None
    keys = ENV_KEYS[service]
    if any(not isinstance(credentials.get(key), str) or not credentials[key] for key in keys.values()):
        raise ValueError("Missing or invalid Docker vault credential")
    result = {name: credentials[key] for name, key in keys.items()}
    if service == "mdmesh":
        if not isinstance(version, str) or not re.fullmatch(r"\d+\.\d+\.\d+", version):
            return None
        result.update({name: version for name in ("SERVER_VERSION", "WEB_VERSION", "SUPERVISOR_VERSION", "CURRENT_VERSION")})
    return result


def env_text(service, values):
    """Encode the shared literal Compose dotenv format without evaluating values."""
    if not isinstance(values, dict):
        raise ValueError(f"Private environment for {service!r} must be a dictionary")
    if any(not isinstance(key, str) or not re.fullmatch(r"[A-Z][A-Z0-9_]*", key) or key.startswith("COMPOSE_") for key in values):
        raise ValueError("Invalid private environment variable name")
    lines = []
    for key, value in sorted(values.items()):
        if not isinstance(value, str) or any(character in value for character in ("\n", "\r", "\x00", "'", "\\")):
            raise ValueError(f"Private environment value for {key} must be a single-line string without quotes or backslashes")
        lines.append(f"{key}='{value}'")
    return "\n".join(lines) + "\n" if lines else ""


def compose_options(service, options, timezone="UTC", credentials=None, version=None):
    """Resolve the same explicit values/defaults used by service task modules."""
    if service not in DEFAULTS or not isinstance(options, dict):
        raise ValueError("Unsupported Docker service")
    result = {key: options.get(key, default) for key, default in DEFAULTS[service].items()}
    if service in {"firefly-iii", "paperless", "snipe-it"}:
        if not isinstance(timezone, str):
            raise ValueError("Unresolved Docker timezone")
        result["timezone"] = timezone
    if service == "paperless":
        result.update({key: int(result[key]) for key in ("uid", "gid")})
    if service == "huginn":
        enabled = options.get("enable_smokescreen", True)
        if not isinstance(enabled, bool):
            raise ValueError("Invalid Huginn proxy policy")
        result["enable_smokescreen"] = "true" if enabled else "false"
    if service == "miniflux":
        if credentials is None:
            return None
        result["admin_username"] = credentials.get("admin_username", "")
        if not result["admin_username"]:
            raise ValueError("Missing Miniflux administrator identity")
    if service == "homepage":
        if credentials is None:
            return None
        result["environment_keys"] = sorted(private_environment(service, options, credentials))
    if service == "mdmesh" and version is not None:
        result["version"] = version
    if any(value is None for value in result.values()):
        raise ValueError("Unresolved Docker template option")
    return result


def appflowy_env(template, options, credentials):
    """Render the existing AppFlowy dotenv template without recursive substitution."""
    if not isinstance(credentials, dict):
        raise ValueError("Missing AppFlowy vault credentials")
    values = {"admin_email": options.get("admin_email", "admin@appflowy.21x9.org"),
              **{key: credentials[key] for key in ("postgres_password", "admin_password", "jwt_secret",
                                                   "minio_access_key", "minio_secret_key")}}
    domain = options.get("domain", "appflowy.21x9.org")
    if not isinstance(domain, str) or not domain or not domain.isprintable() or any(
        not isinstance(value, str) or not value or not value.isprintable() for value in values.values()
    ):
        raise ValueError("Invalid AppFlowy environment")
    return re.sub(r"\{\{ ([a-z_]+)( \| tojson)? \}\}",
                  lambda match: json.dumps(values[match[1]]) if match[2] else domain
                  if match[1] == "domain" else values[match[1]], template)


def render_compose(template, variables):
    """Use pyinfra's strict, trailing-newline Jinja semantics in a loader-free sandbox."""
    try:
        from jinja2 import StrictUndefined, TemplateError  # pylint: disable=import-outside-toplevel
        from jinja2.sandbox import SandboxedEnvironment  # pylint: disable=import-outside-toplevel
    except ImportError:
        return None
    try:
        return SandboxedEnvironment(undefined=StrictUndefined, keep_trailing_newline=True).from_string(template).render(**variables)
    except TemplateError:
        raise ValueError("Cannot safely render Docker Compose template") from None


def service_names(template):
    """Read the statically declared service names, excluding other top-level mappings."""
    names = []
    services = False
    for line in template.splitlines():
        if line == "services:":
            services = True
            continue
        if not services or not line.strip() or line.lstrip().startswith("#"):
            continue
        if not line.startswith(" "):
            if line.startswith("{%"):
                raise ValueError("Dynamic Compose service declarations are unsupported")
            break
        match = re.fullmatch(r"  ([A-Za-z0-9_-]+):\s*", line)
        if match:
            names.append(match[1])
    if not names or len(names) != len(set(names)):
        raise ValueError("Invalid Compose service declarations")
    return names
