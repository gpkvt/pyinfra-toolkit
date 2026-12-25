# Grafana

**Purpose:** Monitoring dashboards and visualization. Enable with `docker.grafana`; data and dashboards persist in `~/.docker/grafana/data/`.

## Host configuration

Add this mapping to the existing `docker` dictionary in `group_data/@local.py`. Every option has an inline comment.

```python
docker = {
    "grafana": {
        "image": "grafana/grafana:latest",  # Grafana image tag; pin a reviewed version for reproducible upgrades.
        "port": 8031,  # Loopback host port for the dashboard.
        "admin_user": "admin",  # Initial admin username; set a unique encrypted admin_password.
    },
}
```

## Encrypted secrets

Store `admin_password` at `hosts.<inventory-host>.docker.grafana` in the encrypted vault. Use a strong random password. The task injects it through the private service .env file; it is not stored in Compose.

## Access and operations

Grafana binds to `127.0.0.1:8031`; publish through a trusted HTTPS reverse proxy or VPN. Sign in with the configured initial admin username and password, then rotate credentials and provision least-privilege users. Status/logs: `systemctl --user status grafana.service`, `journalctl --user -u grafana.service`. Back up `~/.docker/grafana/data/` and the encrypted vault.

See [Docker lifecycle](../docker.md), [service catalog](../docker-services.md) and [secrets](../secrets.md).
