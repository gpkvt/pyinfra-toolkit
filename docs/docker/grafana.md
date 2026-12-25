# Grafana

Grafana provides monitoring dashboards and visualization. Enable it by adding docker.grafana to host data.

## Complete host configuration

\`\`\`python
docker = {
    "grafana": {
        "image": "grafana/grafana:latest",  # Grafana image and release tag.
        "port": 8031,  # Loopback dashboard host port.
        "admin_user": "admin",  # Initial Grafana administrator username.
    },
}
\`\`\`

## Encrypted secrets

Store admin_password at hosts.<inventory-host>.docker.grafana in the encrypted vault:

\`\`\`json
{
    "admin_password": "REPLACE_WITH_STRONG_RANDOM_PASSWORD"
}
\`\`\`

The password is injected through a private mode-0600 Compose .env file, never into the Compose template or plaintext host data.

## Operations and maintenance

- Dashboard: http://127.0.0.1:8031 by default; use a trusted reverse proxy/VPN for remote access.
- Persistent dashboards and state: ~/.docker/grafana/data/.
- Status/logs: systemctl --user status grafana.service and journalctl --user -u grafana.service.
- Back up data and encrypted secrets together; pin a reviewed image tag for controlled upgrades.

Setup wizard: ./scripts/docker/grafana.py. Review its preview, use --write to save host configuration/vault, then run a pyinfra dry run before deployment.
