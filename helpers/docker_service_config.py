"""Pure Compose template inputs and private environment rendering shared with deployment."""

import ipaddress
import json
import re

ENV_KEYS = {
    "firefly-iii": {"DATABASE_PASSWORD": "database_password", "MYSQL_ROOT_PASSWORD": "mysql_root_password",
                   "APP_KEY": "app_key", "STATIC_CRON_TOKEN": "cron_token"},
    "huginn": {"HUGINN_POSTGRES_PASSWORD": "postgres_password", "HUGINN_APP_SECRET_TOKEN": "app_secret_token",
               "HUGINN_SEED_PASSWORD": "seed_password", "HUGINN_INVITATION_CODE": "invitation_code"},
    "linkwarden": {"POSTGRES_PASSWORD": "postgres_password", "NEXTAUTH_SECRET": "nextauth_secret",
                   "MEILI_MASTER_KEY": "meili_master_key"},
    "mdmesh": {"DB_PASSWORD": "database_password", "HASH_SECRET": "hash_secret", "ADMIN_PASSWORD": "admin_password"},
    "nextcloud": {"POSTGRES_PASSWORD": "postgres_password", "NEXTCLOUD_ADMIN_USER": "admin_user",
                  "NEXTCLOUD_ADMIN_PASSWORD": "admin_password", "ONLYOFFICE_JWT_SECRET": "onlyoffice_jwt_secret"},
    "miniflux": {"POSTGRES_PASSWORD": "postgres_password", "ADMIN_PASSWORD": "admin_password"},
    "minio": {"MINIO_ROOT_USER": "root_user", "MINIO_ROOT_PASSWORD": "root_password"},
    "grafana": {"GF_SECURITY_ADMIN_PASSWORD": "admin_password"},
    "redis": {"REDIS_PASSWORD": "password"},
    "rabbitmq": {"RABBITMQ_DEFAULT_USER": "username", "RABBITMQ_DEFAULT_PASS": "password"},
    "icinga": {"ICINGAWEB_ADMIN_PASSWORD": "web_admin_password", "ICINGAWEB_DB_PASSWORD": "database_password", "MARIADB_ROOT_PASSWORD": "database_root_password"},
    "postfix": {"RELAYHOST_USERNAME": "relayhost_username", "RELAYHOST_PASSWORD": "relayhost_password"},
    "mosquitto": {"MQTT_USERNAME": "username", "MQTT_PASSWORD": "password"},
    "paperless": {"POSTGRES_PASSWORD": "postgres_password", "PAPERLESS_SECRET_KEY": "secret_key"},
    "snipe-it": {"DATABASE_PASSWORD": "database_password", "MYSQL_ROOT_PASSWORD": "mysql_root_password", "APP_KEY": "app_key"},
    "timetagger": {"TIMETAGGER_CREDENTIALS": "credentials"},
}


def _homepage_environment(options, credentials):
    """Merge public Homepage environment defaults with encrypted overrides."""
    public = options.get("environment", {})
    private = credentials.get("environment", {})
    if not isinstance(public, dict) or not isinstance(private, dict):
        raise ValueError("Invalid Homepage environment")
    return {**public, **private}


def _validate_private_credentials(service, credentials):
    """Apply service-specific credential length and character policy."""
    if service == "grafana" and len(credentials["admin_password"]) < 16:
        raise ValueError("Grafana admin password must be at least 16 characters")
    if service == "icinga" and any(len(value) < 16 for value in credentials.values()):
        raise ValueError("Icinga passwords must be at least 16 characters")
    if service == "redis":
        password = credentials["password"]
        if len(password) < 16:
            raise ValueError("Redis password must be at least 16 characters")
        if not re.fullmatch(r"[A-Za-z0-9_-]+", password):
            raise ValueError("Redis password must be URL-safe (letters, digits, underscore or hyphen)")
    if service == "mosquitto":
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", credentials["username"]):
            raise ValueError("Mosquitto username must be 1-64 letters, digits, underscore or hyphen")
        password = credentials["password"]
        if len(password) < 20 or any(char in password for char in ("\n", "\r", "\x00")):
            raise ValueError("Mosquitto password must be at least 20 characters without control characters")
    if service == "rabbitmq":
        if not credentials["username"].isalnum():
            raise ValueError("RabbitMQ username must be alphanumeric (letters and digits only)")
        if len(credentials["password"]) < 16:
            raise ValueError("RabbitMQ password must be at least 16 characters")


def _mapped_environment(service, credentials, version):
    """Map validated encrypted credentials to the service's Compose variable names."""
    result = {name: credentials[key] for name, key in ENV_KEYS[service].items()}
    if service == "mdmesh":
        if not isinstance(version, str) or not re.fullmatch(r"\d+\.\d+\.\d+", version):
            return None
        result.update({name: version for name in
                      ("SERVER_VERSION", "WEB_VERSION", "SUPERVISOR_VERSION", "CURRENT_VERSION")})
    return result


def _special_environment(service, options, credentials):
    """Handle services whose credential layout is not a simple ENV_KEYS mapping."""
    handlers = {
        "homepage": lambda: _homepage_environment(options, credentials),
        "vaultwarden": lambda: {"ADMIN_TOKEN": credentials["admin_token"]}
            if credentials.get("admin_token") else {},
        "postfix": lambda: {} if not credentials else None,
    }
    handler = handlers.get(service)
    return handler() if handler else None


def private_environment(service, options, credentials, version=None):
    """Select the same vault-backed variables as deployment; never interpolate or log values."""
    if credentials is None:
        return None
    if not isinstance(credentials, dict):
        raise ValueError("Invalid Docker credential mapping")
    special = _special_environment(service, options, credentials)
    if special is not None:
        return special
    if service not in ENV_KEYS or (service == "redis" and not options.get("password_enabled", True)):
        return {}
    keys = ENV_KEYS[service]
    if any(not isinstance(credentials.get(key), str) or not credentials[key] for key in keys.values()):
        raise ValueError("Missing or invalid Docker vault credential")
    _validate_private_credentials(service, credentials)
    return _mapped_environment(service, credentials, version)


"""Pure Compose template inputs and private environment rendering shared with deployment."""

import ipaddress
import json
import re

ENV_KEYS = {
    "firefly-iii": {"DATABASE_PASSWORD": "database_password", "MYSQL_ROOT_PASSWORD": "mysql_root_password",
                   "APP_KEY": "app_key", "STATIC_CRON_TOKEN": "cron_token"},
    "huginn": {"HUGINN_POSTGRES_PASSWORD": "postgres_password", "HUGINN_APP_SECRET_TOKEN": "app_secret_token",
               "HUGINN_SEED_PASSWORD": "seed_password", "HUGINN_INVITATION_CODE": "invitation_code"},
    "linkwarden": {"POSTGRES_PASSWORD": "postgres_password", "NEXTAUTH_SECRET": "nextauth_secret",
                   "MEILI_MASTER_KEY": "meili_master_key"},
    "mdmesh": {"DB_PASSWORD": "database_password", "HASH_SECRET": "hash_secret", "ADMIN_PASSWORD": "admin_password"},
    "nextcloud": {"POSTGRES_PASSWORD": "postgres_password", "NEXTCLOUD_ADMIN_USER": "admin_user",
                  "NEXTCLOUD_ADMIN_PASSWORD": "admin_password", "ONLYOFFICE_JWT_SECRET": "onlyoffice_jwt_secret"},
    "miniflux": {"POSTGRES_PASSWORD": "postgres_password", "ADMIN_PASSWORD": "admin_password"},
    "minio": {"MINIO_ROOT_USER": "root_user", "MINIO_ROOT_PASSWORD": "root_password"},
    "grafana": {"GF_SECURITY_ADMIN_PASSWORD": "admin_password"},
    "redis": {"REDIS_PASSWORD": "password"},
    "rabbitmq": {"RABBITMQ_DEFAULT_USER": "username", "RABBITMQ_DEFAULT_PASS": "password"},
    "icinga": {"ICINGAWEB_ADMIN_PASSWORD": "web_admin_password", "ICINGAWEB_DB_PASSWORD": "database_password", "MARIADB_ROOT_PASSWORD": "database_root_password"},
    "postfix": {"RELAYHOST_USERNAME": "relayhost_username", "RELAYHOST_PASSWORD": "relayhost_password"},
    "mosquitto": {"MQTT_USERNAME": "username", "MQTT_PASSWORD": "password"},
    "paperless": {"POSTGRES_PASSWORD": "postgres_password", "PAPERLESS_SECRET_KEY": "secret_key"},
    "snipe-it": {"DATABASE_PASSWORD": "database_password", "MYSQL_ROOT_PASSWORD": "mysql_root_password", "APP_KEY": "app_key"},
    "timetagger": {"TIMETAGGER_CREDENTIALS": "credentials"},
}


def _homepage_environment(options, credentials):
    """Merge public Homepage environment defaults with encrypted overrides."""
    public = options.get("environment", {})
    private = credentials.get("environment", {})
    if not isinstance(public, dict) or not isinstance(private, dict):
        raise ValueError("Invalid Homepage environment")
    return {**public, **private}


def _validate_private_credentials(service, credentials):
    """Apply service-specific credential length and character policy."""
    if service == "grafana" and len(credentials["admin_password"]) < 16:
        raise ValueError("Grafana admin password must be at least 16 characters")
    if service == "icinga" and any(len(value) < 16 for value in credentials.values()):
        raise ValueError("Icinga passwords must be at least 16 characters")
    if service == "redis":
        password = credentials["password"]
        if len(password) < 16:
            raise ValueError("Redis password must be at least 16 characters")
        if not re.fullmatch(r"[A-Za-z0-9_-]+", password):
            raise ValueError("Redis password must be URL-safe (letters, digits, underscore or hyphen)")
    if service == "mosquitto":
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", credentials["username"]):
            raise ValueError("Mosquitto username must be 1-64 letters, digits, underscore or hyphen")
        password = credentials["password"]
        if len(password) < 20 or any(char in password for char in ("\n", "\r", "\x00")):
            raise ValueError("Mosquitto password must be at least 20 characters without control characters")
    if service == "rabbitmq":
        if not credentials["username"].isalnum():
            raise ValueError("RabbitMQ username must be alphanumeric (letters and digits only)")
        if len(credentials["password"]) < 16:
            raise ValueError("RabbitMQ password must be at least 16 characters")


def _mapped_environment(service, credentials, version):
    """Map validated encrypted credentials to the service's Compose variable names."""
    result = {name: credentials[key] for name, key in ENV_KEYS[service].items()}
    if service == "mdmesh":
        if not isinstance(version, str) or not re.fullmatch(r"\d+\.\d+\.\d+", version):
            return None
        result.update({name: version for name in
                      ("SERVER_VERSION", "WEB_VERSION", "SUPERVISOR_VERSION", "CURRENT_VERSION")})
    return result


def private_environment(service, options, credentials, version=None):
    """Select the same vault-backed variables as deployment; never interpolate or log values."""
    if credentials is None:
        return None
    if not isinstance(credentials, dict):
        raise ValueError("Invalid Docker credential mapping")
    if service == "homepage":
        return _homepage_environment(options, credentials)
    if service == "vaultwarden":
        return {"ADMIN_TOKEN": credentials["admin_token"]} if credentials.get("admin_token") else {}
    if service == "postfix" and not credentials:
        return {}
    if service not in ENV_KEYS:
        return None
    if service == "redis" and not options.get("password_enabled", True):
        return {}
    keys = ENV_KEYS[service]
    if any(not isinstance(credentials.get(key), str) or not credentials[key] for key in keys.values()):
        raise ValueError("Missing or invalid Docker vault credential")
    _validate_private_credentials(service, credentials)
    return _mapped_environment(service, credentials, version)def env_text(service, values):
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


def checked_options(result):
    """Reject unresolved template values before rendering."""
    if any(value is None for value in result.values()):
        raise ValueError("Unresolved Docker template option")
    return result


def adguard_home_options(options):
    """Read the explicit adguard_home template options."""
    return checked_options({
        "image": options.get("image", "adguard/adguardhome:v0.107.80"),
    })


def appflowy_options(options):
    """Read the explicit appflowy template options."""
    return checked_options({
        "port": options.get("port", 8026),
    })


def firefly_iii_options(options, timezone="UTC"):
    """Read the explicit firefly-iii template options."""
    if not isinstance(timezone, str):
        raise ValueError("Unresolved Docker timezone")
    return checked_options({
        "image": options.get("image", "fireflyiii/core:latest"),
        "port": options.get("port", 8023),
        "domain": options.get("domain", "firefly.21x9.org"),
        "fints_image": options.get("fints_image", "docker.io/benkl/firefly-iii-fints-importer:latest"),
        "fints_port": options.get("fints_port", 8024),
        "fints_bank_sync": options.get("fints_bank_sync", "off"),
        "fints_domain": options.get("fints_domain", "fints.21x9.org"),
        "timezone": timezone,
    })


def forgejo_options(options):
    """Read the explicit forgejo template options."""
    return checked_options({
        "image": options.get("image", "codeberg.org/forgejo/forgejo:17"),
        "port": options.get("port", 8027),
        "ssh_port": options.get("ssh_port", 2222),
        "ssh_server": options.get("ssh_server", False),
        "domain": options.get("domain", "forgejo.21x9.org"),
    })


def grav_options(options):
    """Read the explicit grav template options."""
    return checked_options({
        "image": options.get("image", "getgrav/grav:1.7"),
        "port": options.get("port", 8080),
        "channel": options.get("channel", "stable"),
        "setup": options.get("setup", True),
        "scheduler": options.get("scheduler", True),
        "fix_permissions": options.get("fix_permissions", True),
    })


def homeassistant_options(options):
    """Read the explicit homeassistant template options."""
    return checked_options({
        "image": options.get("image", "ghcr.io/home-assistant/home-assistant:stable"),
    })


def homepage_options(options, credentials=None):
    """Read the explicit homepage template options."""
    if credentials is None:
        return None
    return checked_options({
        "image": options.get("image", "ghcr.io/gethomepage/homepage:latest"),
        "port": options.get("port", 8020),
        "domain": options.get("domain", "homepage.21x9.org"),
        "environment_keys": sorted(private_environment("homepage", options, credentials)),
    })


def huginn_options(options):
    """Read the explicit huginn template options."""
    enabled = options.get("enable_smokescreen", True)
    if not isinstance(enabled, bool):
        raise ValueError("Invalid Huginn proxy policy")
    return checked_options({
        "image": options.get("image", "ghcr.io/huginn/huginn-single-process:latest"),
        "postgres_image": options.get("postgres_image", "postgres:16-alpine"),
        "port": options.get("port", 8028),
        "domain": options.get("domain", None),
        "seed_username": options.get("seed_username", "admin"),
        "enable_smokescreen": "true" if enabled else "false",
    })


def linkwarden_options(options):
    """Read the explicit linkwarden template options."""
    return checked_options({
        "image": options.get("image", "ghcr.io/linkwarden/linkwarden:latest"),
        "port": options.get("port", 8021),
        "domain": options.get("domain", "linkwarden.21x9.org"),
    })


def mdmesh_options(options, version=None):
    """Read the explicit mdmesh template options."""
    return checked_options({
        "version": version if version is not None else options.get("version", "latest"),
        "image_owner": options.get("image_owner", "mdmesh-app"),
        "domain": options.get("domain", None),
        "port": options.get("port", 8030),
        "trusted_proxies": options.get("trusted_proxies", ["127.0.0.1/32", "::1/128"]),
        "github_repo": options.get("github_repo", "MDMesh-app/MDMesh"),
    })


def grafana_options(options):
    """Read Grafana Compose options."""
    return checked_options({
        "image": options.get("image", "grafana/grafana:latest"),
        "port": options.get("port", 8031),
        "admin_user": options.get("admin_user", "admin"),
    })


def prometheus_options(options):
    """Read Prometheus Compose options."""
    return checked_options({
        "image": options.get("image", "prom/prometheus:latest"),
        "port": options.get("port", 9090),
        "retention": options.get("retention", "15d"),
    })


def redis_options(options):
    """Read Redis Compose options."""
    password = options.get("password_enabled", True)
    if not isinstance(password, bool):
        raise ValueError("Redis password_enabled must be boolean")
    return checked_options({
        "image": options.get("image", "redis:7-alpine"),
        "port": options.get("port", 6379),
        "password_enabled": password,
    })


def rabbitmq_options(options):
    """Read RabbitMQ Compose options."""
    return checked_options({
        "image": options.get("image", "rabbitmq:4-management"),
        "amqp_port": options.get("amqp_port", 5672),
        "management_port": options.get("management_port", 15672),
    })


def icinga_options(options):
    """Read explicit Icinga 2 and Icinga Web 2 Compose options."""
    result = {
        "icinga_image": options.get("icinga_image", "icinga/icinga2:latest"),
        "web_image": options.get("web_image", "icinga/icingaweb2:latest"),
        "database_image": options.get("database_image", "mariadb:11"),
        "api_port": options.get("api_port", 5665),
        "web_port": options.get("web_port", 8032),
    }
    for key in ("icinga_image", "web_image", "database_image"):
        if not isinstance(result[key], str) or not re.fullmatch(r"[A-Za-z0-9./:_@-]+", result[key]):
            raise ValueError(f"Invalid Icinga image reference for {key}")
    for key in ("api_port", "web_port"):
        if isinstance(result[key], bool) or not isinstance(result[key], int) or not 1 <= result[key] <= 65535:
            raise ValueError(f"Icinga {key} must be a valid TCP port")
    return checked_options(result)


def munin_options(options):
    """Read explicit Munin Compose options."""
    result = {
        "image": options.get("image", "dockurr/munin:latest"),
        "port": options.get("port", 8033),
        "nodes": options.get("nodes", ""),
        "timezone": options.get("timezone", "UTC"),
    }
    if not isinstance(result["image"], str) or not re.fullmatch(r"[A-Za-z0-9./:_@-]+", result["image"]):
        raise ValueError("Invalid Munin image reference")
    if isinstance(result["port"], bool) or not isinstance(result["port"], int) or not 1 <= result["port"] <= 65535:
        raise ValueError("Munin port must be a valid TCP port")
    if not isinstance(result["nodes"], str) or (result["nodes"] and not re.fullmatch(
        r"[A-Za-z0-9_.-]+:[A-Za-z0-9.:_-]+(?:,[A-Za-z0-9_.-]+:[A-Za-z0-9.:_-]+)*", result["nodes"]
    )):
        raise ValueError("Munin nodes must be comma-separated name:address[:port] entries")
    if not isinstance(result["timezone"], str) or not re.fullmatch(r"[A-Za-z0-9_+-]+(?:/[A-Za-z0-9_+-]+)*", result["timezone"]):
        raise ValueError("Munin timezone must be an IANA timezone name")
    return checked_options(result)


def postfix_options(options):
    """Read explicit Postfix relay Compose options."""
    relayhost = options.get("relayhost", "")
    if not isinstance(relayhost, str) or (relayhost and not re.fullmatch(r"(?:[A-Za-z0-9.-]+(?::[0-9]{1,5})?|\[[0-9a-fA-F:]+\](?::[0-9]{1,5})?)", relayhost)):
        raise ValueError("Postfix relayhost must be a hostname or host:port without spaces or shell separators")
    hostname = options.get("hostname", "mailrelay.example.invalid")
    domains = options.get("allowed_sender_domains", "example.invalid")
    networks = options.get("mynetworks", "127.0.0.0/8,10.0.0.0/8,172.16.0.0/12,192.168.0.0/16")
    image = options.get("image", "ghcr.io/bokysan/postfix:latest")
    port = options.get("port", 1587)
    if not isinstance(hostname, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9.-]*", hostname):
        raise ValueError("Postfix hostname must be a valid DNS hostname")
    if not isinstance(domains, str) or not re.fullmatch(r"[A-Za-z0-9.-]+(?: [A-Za-z0-9.-]+)*", domains):
        raise ValueError("Postfix sender domains must be space-separated DNS domains")
    if not isinstance(networks, str) or not re.fullmatch(r"[A-Za-z0-9.:/,-]+", networks):
        raise ValueError("Postfix mynetworks must be a comma-separated CIDR list")
    try:
        for network in networks.split(","):
            ipaddress.ip_network(network.strip(), strict=False)
    except ValueError as error:
        raise ValueError("Postfix mynetworks contains an invalid IP address or CIDR") from error
    if not isinstance(image, str) or not re.fullmatch(r"[A-Za-z0-9./:_@-]+", image):
        raise ValueError("Invalid Postfix image reference")
    if isinstance(port, bool) or not isinstance(port, int) or not 1 <= port <= 65535:
        raise ValueError("Postfix port must be a valid TCP port")
    return checked_options({
        "image": image,
        "port": port,
        "hostname": hostname,
        "relayhost": relayhost,
        "allowed_sender_domains": domains,
        "mynetworks": networks,
    })


def _loopback_address(value, service):
    """Validate a host publish address as an actual loopback IP."""
    if not isinstance(value, str):
        raise ValueError(f"{service} listen_address must be a loopback IPv4 or IPv6 address")
    try:
        address = ipaddress.ip_address(value)
    except (TypeError, ValueError) as error:
        raise ValueError(f"{service} listen_address must be a loopback IPv4 or IPv6 address") from error
    if not address.is_loopback:
        raise ValueError(f"{service} listen_address must be loopback-only")
    return f"[{address}]" if address.version == 6 else str(address)


def mosquitto_options(options):
    """Read Mosquitto MQTT service options."""
    result = {
        "image": options.get("image", "eclipse-mosquitto:2"),
        "port": options.get("port", 1883),
        "listen_address": options.get("listen_address", "127.0.0.1"),
    }
    if not isinstance(result["image"], str) or not re.fullmatch(r"[A-Za-z0-9./:_@-]+", result["image"]):
        raise ValueError("Invalid Mosquitto image reference")
    if isinstance(result["port"], bool) or not isinstance(result["port"], int) or not 1 <= result["port"] <= 65535:
        raise ValueError("Mosquitto port must be a valid TCP port")
    result["listen_address"] = _loopback_address(result["listen_address"], "Mosquitto")
    return checked_options(result)


def dnscrypt_options(options):
    """Read DNSCrypt Proxy service options."""
    result = {
        "image": options.get("image", "klutchell/dnscrypt-proxy:latest"),
        "port": options.get("port", 5353),
        "listen_address": options.get("listen_address", "127.0.0.1"),
        "timezone": options.get("timezone", "UTC"),
    }
    if not isinstance(result["image"], str) or not re.fullmatch(r"[A-Za-z0-9./:_@-]+", result["image"]):
        raise ValueError("Invalid DNSCrypt Proxy image reference")
    if isinstance(result["port"], bool) or not isinstance(result["port"], int) or not 1 <= result["port"] <= 65535:
        raise ValueError("DNSCrypt Proxy port must be a valid TCP/UDP port")
    result["listen_address"] = _loopback_address(result["listen_address"], "DNSCrypt Proxy")
    return checked_options(result)


def minio_options(options):
    """Read explicit MinIO Compose options and reject unsafe port/image values."""
    result = {
        "image": options.get("image", "quay.io/minio/minio:RELEASE.2025-09-06T17-38-46Z"),
        "api_port": options.get("api_port", 9000),
        "console_port": options.get("console_port", 9001),
    }
    if not isinstance(result["image"], str) or not re.fullmatch(r"[A-Za-z0-9./:_@-]+", result["image"]):
        raise ValueError("Invalid MinIO image reference")
    for key in ("api_port", "console_port"):
        if isinstance(result[key], bool) or not isinstance(result[key], int) or not 1 <= result[key] <= 65535:
            raise ValueError(f"MinIO {key} must be a valid TCP port")
    if result["api_port"] == result["console_port"]:
        raise ValueError("MinIO API and console host ports must be different")
    return checked_options(result)


def miniflux_options(options, credentials=None):
    """Read the explicit miniflux template options."""
    if credentials is None:
        return None
    if not credentials.get("admin_username", ""):
        raise ValueError("Missing Miniflux administrator identity")
    return checked_options({
        "postgres_version": options.get("postgres_version", None),
        "port": options.get("port", 8081),
        "admin_username": credentials["admin_username"],
    })


def nextcloud_options(options):
    """Read explicit Nextcloud and ONLYOFFICE Compose options."""
    return checked_options({
        "image": options.get("image", "nextcloud:apache"),
        "postgres_image": options.get("postgres_image", "postgres:17-alpine"),
        "onlyoffice_image": options.get("onlyoffice_image", "onlyoffice/documentserver:latest"),
        "port": options.get("port", 8029),
        "onlyoffice_port": options.get("onlyoffice_port", 8090),
        "domain": options.get("domain", "cloud.example.com"),
    })


def nocodb_options(options):
    """Read the explicit nocodb template options."""
    return checked_options({
        "image": options.get("image", "nocodb/nocodb:latest"),
        "port": options.get("port", 8019),
        "domain": options.get("domain", "https://nocodb.21x9.org"),
    })


def paperless_options(options, timezone="UTC"):
    """Read the explicit paperless template options."""
    if not isinstance(timezone, str):
        raise ValueError("Unresolved Docker timezone")
    return checked_options({
        "image": options.get("image", "ghcr.io/paperless-ngx/paperless-ngx:latest"),
        "port": options.get("port", 8022),
        "domain": options.get("domain", "paperless.21x9.org"),
        "uid": int(options.get("uid", 1000)),
        "gid": int(options.get("gid", 1000)),
        "timezone": timezone,
    })


def portainer_options(options):
    """Read the explicit portainer template options."""
    return checked_options({
        "image": options.get("image", "portainer/portainer-ce:lts"),
        "port": options.get("port", 9002),
    })


def snipe_it_options(options, timezone="UTC"):
    """Read the explicit snipe-it template options."""
    if not isinstance(timezone, str):
        raise ValueError("Unresolved Docker timezone")
    return checked_options({
        "image": options.get("image", "snipe/snipe-it:latest"),
        "port": options.get("port", 8025),
        "domain": options.get("domain", "snipeit.21x9.org"),
        "timezone": timezone,
    })


def tasmoadmin_options(options):
    """Read the explicit tasmoadmin template options."""
    return checked_options({
        "image": options.get("image", "ghcr.io/tasmoadmin/tasmoadmin:latest"),
        "port": options.get("port", 8016),
    })


def timetagger_options(options):
    """Read the explicit timetagger template options."""
    return checked_options({
        "port": options.get("port", 8082),
        "rfp_compatibility": options.get("rfp_compatibility", False),
    })


def vaultwarden_options(options):
    """Read the explicit vaultwarden template options."""
    return checked_options({
        "image": options.get("image", "vaultwarden/server:latest"),
        "port": options.get("port", 8018),
        "domain": options.get("domain", "https://vaultwarden.21x9.org"),
    })


def wallabag_options(options):
    """Read the explicit wallabag template options."""
    return checked_options({
        "image": options.get("image", "wallabag/wallabag:latest"),
        "port": options.get("port", 8017),
        "domain": options.get("domain", "https://wallabag.21x9.org"),
    })


def wg_easy_options(options):
    """Read the explicit wg-easy template options."""
    return checked_options({
        "image": options.get("image", "ghcr.io/wg-easy/wg-easy:15"),
        "ui_port": options.get("ui_port", 51821),
    })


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
