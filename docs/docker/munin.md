# Munin

Munin collects host and network metrics from Munin Node agents and displays historical graphs. This task deploys the [dockurr Munin master image](https://github.com/dockur/munin); it does not install Munin Node on monitored systems.

## Enable and configure

Add to the local host data under `docker`:

```python
"munin": {
    "image": "dockurr/munin:latest",  # Munin master image/tag.
    "port": 8033,  # Loopback HTTP port.
    "nodes": "server:192.0.2.10,nas:192.0.2.20",  # Node name:address list; empty uses the image defaults.
    "timezone": "UTC",  # IANA timezone for graph and cron scheduling.
},
```

The `nodes` setting uses comma-separated `name:address[:port]` entries. Install/configure Munin Node on each target and restrict its TCP/4949 listener to the Munin master address.

## Endpoint and storage

- Web UI: `http://127.0.0.1:8033` by default.
- Persistent state: `~/.docker/munin/data/`, `log/`, `config/` and `plugins/`.

All state is stored in host bind mounts. The service is loopback-only by default and should be published only through a trusted reverse proxy/VPN. Review custom node/plugin configuration and keep node agents restricted to trusted sources.
