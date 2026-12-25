# Munin

Munin collects host/network metrics from Munin Node agents and displays historical graphs. This task deploys the Munin master UI; it does not install nodes on monitored systems.

## Complete host configuration

\`\`\`python
docker = {
    "munin": {
        "image": "dockurr/munin:latest",  # Munin master image and tag.
        "port": 8033,  # Loopback graph UI host port.
        "nodes": "server:192.0.2.10,nas:192.0.2.20",  # Comma-separated monitored node name:address[:port] list.
        "timezone": "UTC",  # IANA timezone for graphs and scheduling.
    },
}
\`\`\`

## Operations and maintenance

- Graph UI: http://127.0.0.1:8033.
- Node list is passed to the image as a comma-separated name:address[:port] value; an empty list leaves image defaults.
- Persistent state/config/log/plugin directories: ~/.docker/munin/data/, log/, config/ and plugins/.
- Install/configure Munin Node on each monitored target and restrict TCP/4949 to the master source.
- Keep the web UI behind a trusted reverse proxy/VPN and review the selected image's support status before production.

Setup wizard: ./scripts/docker/munin.py. Review its preview, use --write to save host configuration, then run a pyinfra dry run before deployment.
