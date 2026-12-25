# RabbitMQ

**Purpose:** AMQP message broker with the management console. Enable with `docker.rabbitmq`. Broker state is stored in `~/.docker/rabbitmq/data/`.

## Host configuration

Add this mapping to the existing `docker` dictionary in `group_data/@local.py`. Every option has an inline comment.

```python
docker = {
    "rabbitmq": {
        "image": "rabbitmq:4-management",  # RabbitMQ image with management plugin.
        "amqp_port": 5672,  # Loopback host port for AMQP clients.
        "management_port": 15672,  # Loopback host port for management UI.
    },
}
```

## Encrypted secrets

Store `username` and `password` at `hosts.<inventory-host>.docker.rabbitmq` in the encrypted vault. The username must be alphanumeric; use a strong password of at least 16 characters. The credentials are injected through the private mode-0600 service .env file.

## Access and operations

AMQP binds to `127.0.0.1:5672`; management UI binds to `127.0.0.1:15672`. Publish the UI only through a trusted HTTPS reverse proxy or VPN. Status/logs: `systemctl --user status rabbitmq.service`, `journalctl --user -u rabbitmq.service`. Back up `~/.docker/rabbitmq/data/` and encrypted secrets. Create separate application users, vhosts and permissions rather than sharing the bootstrap account.

See [Docker lifecycle](../docker.md), [service catalog](../docker-services.md) and [secrets](../secrets.md).
