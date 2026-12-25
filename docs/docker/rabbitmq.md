# RabbitMQ

RabbitMQ provides an AMQP message broker and management UI.

## Complete host configuration

\`\`\`python
docker = {
    "rabbitmq": {
        "image": "rabbitmq:4-management",  # RabbitMQ image with management UI.
        "amqp_port": 5672,  # Loopback AMQP host port.
        "management_port": 15672,  # Loopback management UI host port.
    },
}
\`\`\`

## Encrypted secrets

Store username and password at hosts.<inventory-host>.docker.rabbitmq in the encrypted vault:

\`\`\`json
{
    "username": "REPLACE_WITH_ALPHANUMERIC_USERNAME",
    "password": "REPLACE_WITH_AT_LEAST_16_RANDOM_CHARACTERS"
}
\`\`\`

## Operations and maintenance

- AMQP: 127.0.0.1:5672; management UI: http://127.0.0.1:15672.
- Persistent broker state: ~/.docker/rabbitmq/data/.
- Status/logs: systemctl --user status rabbitmq.service and journalctl --user -u rabbitmq.service.
- Publish the UI only through trusted HTTPS proxy/VPN. Create separate application users, vhosts and permissions rather than sharing bootstrap credentials.
- Back up broker state and encrypted vault; use explicit image tags for predictable upgrades.

Setup wizard: ./scripts/docker/rabbitmq.py. Review its preview, use --write to save host configuration/vault, then run a pyinfra dry run before deployment.
