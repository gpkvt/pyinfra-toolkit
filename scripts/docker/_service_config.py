"""Shared option and secret schemas for the expanded Docker service wizard catalog."""

from dataclasses import dataclass


def option(default, description):
    """Describe a public host-data option with its default and operator guidance."""
    return {"default": default, "description": description}


@dataclass(frozen=True)
class SecretOptions:
    """Generation, validation and prompt behavior for one encrypted secret."""

    kind: str = "hex"
    size: int = 32
    required: bool = True
    prompt: str | None = None
    default: str | None = None


def secret(path, options=None, **legacy_options):
    """Describe encrypted secret generation and prompt behavior."""
    if options is None and legacy_options:
        options = SecretOptions(**legacy_options)
    options = SecretOptions() if options is None else options
    return {"path": path.split("."), "kind": options.kind, "size": options.size,
            "required": options.required, "prompt": options.prompt or path,
            "default": options.default}


CONFIG = {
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
        "image": option("redis:alpine", "Redis image and release tag."),
        "port": option(6379, "Loopback Redis protocol host port."),
        "password_enabled": option(True, "Require encrypted Redis password; disable only on isolated trusted networks."),
    },
    "rabbitmq": {
        "image": option("rabbitmq:management", "RabbitMQ image with management UI."),
        "amqp_port": option(5672, "Loopback AMQP host port."),
        "management_port": option(15672, "Loopback management UI host port."),
    },
    "icinga": {
        "icinga_image": option("icinga/icinga2:latest", "Icinga 2 core image and tag."),
        "web_image": option("icinga/icingaweb2:latest", "Icinga Web 2 image and tag."),
        "database_image": option("mariadb:lts", "MariaDB image and major version."),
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
        "image": option("eclipse-mosquitto:latest", "Official Mosquitto image and tag."),
        "port": option(1883, "Loopback MQTT TCP host port."),
        "listen_address": option("127.0.0.1", "Host bind address; only loopback IPv4/IPv6 is accepted."),
    },
    "dnscrypt_proxy": {
        "image": option("klutchell/dnscrypt-proxy:latest", "DNSCrypt Proxy multi-architecture image and tag."),
        "port": option(5353, "Loopback resolver TCP/UDP host port; container listens on 5053."),
        "listen_address": option("127.0.0.1", "Host bind address; only loopback IPv4/IPv6 is accepted."),
        "timezone": option("UTC", "IANA timezone for resolver container."),
    },


}

SECRETS = {
    "grafana": [secret("admin_password", SecretOptions(size=24))],
    "redis": [secret("password", SecretOptions(kind="urlsafe", size=32))],
    "rabbitmq": [
        secret("username", SecretOptions(kind="text", required=True, default="worker")),
        secret("password", SecretOptions(size=24)),
    ],
    "icinga": [
        secret("web_admin_password", SecretOptions(size=24)),
        secret("database_password", SecretOptions(size=32)),
        secret("database_root_password", SecretOptions(size=32)),
    ],
    "postfix": [
        secret("relayhost_username", SecretOptions(kind="external", required=False)),
        secret("relayhost_password", SecretOptions(kind="external", required=False)),
    ],
    "mosquitto": [
        secret("username", SecretOptions(kind="text", required=True, default="mqtt_client")),
        secret("password", kind="urlsafe", size=32),
    ],

}
