# Prometheus

Prometheus collects and queries time-series metrics. The task deploys a basic scrape config for Prometheus itself; add reviewed targets and exporters as required.

## Complete host configuration

\`\`\`python
docker = {
    "prometheus": {
        "image": "prom/prometheus:latest",  # Prometheus image and release tag.
        "port": 9090,  # Loopback metrics/query host port.
        "retention": "15d",  # Prometheus TSDB retention duration.
    },
}
\`\`\`

## Operations and maintenance

- Query/UI: http://127.0.0.1:9090; keep it behind trusted HTTPS proxy/VPN.
- Scrape configuration: ~/.docker/prometheus/config/prometheus.yml. The task manages this file from files/docker/prometheus/prometheus.yml; edit the tracked source and redeploy.
- Time-series data: ~/.docker/prometheus/data/ (host bind mount).
- Status/logs: systemctl --user status prometheus.service and journalctl --user -u prometheus.service.
- Do not expose unauthenticated metrics publicly. Back up data consistently and test restore.

Setup wizard: ./scripts/docker/prometheus.py. Review its preview, use --write to save host configuration, then run a pyinfra dry run before deployment.
