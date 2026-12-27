"""Strict Docker service secret and configuration validation."""

import base64
import ipaddress
import json
import re
import secrets as random_secrets

SECRET_CONFIG_KEY = re.compile(r"(password|passphrase|secret|token|api[_-]?key|access[_-]?key|private[_-]?key|client[_-]?secret|authorization|credential|(?:^|[_-])key$)", re.IGNORECASE)


class ConfigError(Exception):
    """Safe diagnostic that never includes configuration or secret values."""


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
