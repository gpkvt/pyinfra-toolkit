# Prometheus

**Purpose:** Metrics collection and querying. Enable with `docker.prometheus`. The task deploys a basic scrape configuration monitoring Prometheus itself; add reviewed targets and exporters as needed.

## Host configuration

Add this mapping to the existing `docker` dictionary in `group_data/@local.py`. Every option has an inline comment.

```python
docker = {
    "prometheus": {
        "image": "prom/prometheus:latest",  # Prometheus image tag.
        "port": 9090,  # Loopback host port for query/UI.
        "retention": "15d",  # Time-series retention duration (Prometheus duration syntax).
    },
}
```

## Configuration and storage

The task installs a basic scrape config at `~/.docker/prometheus/config/prometheus.yml`; it monitors Prometheus itself on its internal service address. Edit the deployed config to add targets, then maintain it through the repository's managed source `files/docker/prometheus/prometheus.yml` to avoid pyinfra reverting manual edits. Time-series data is stored in `~/.docker/prometheus/data/` using a host bind mount.

Prometheus binds to `127.0.0.1:9090`. Keep the UI behind trusted HTTPS reverse proxy or VPN; do not expose an unauthenticated metrics endpoint publicly. Status/logs: `systemctl --user status prometheus.service`, `journalctl --user -u prometheus.service`. Back up data consistently and test restore.

See [Docker lifecycle](../docker.md), [service catalog](../docker-services.md) and [secrets](../secrets.md).
