# Homeassistant

**Purpose:** Home automation platform for integrations, devices, dashboards and automations.

**Enable and configure:** Add `docker.homeassistant = {}`. Optional `image` defaults to `ghcr.io/home-assistant/home-assistant:stable`. It uses host networking for LAN discovery and listens on TCP 8123; this is not a loopback-only published port.

**Secrets:** No deployment secret is required. Integration tokens, passwords and other credentials are stored in Home Assistant's own configuration and should be protected by the host directory's permissions and backups.

**Optional configuration and integrations:** Hardware integrations that require USB, D-Bus or other host devices need additional explicit host configuration; this task does not grant those devices automatically. Review firewall access to TCP 8123 and restrict it to trusted networks. Home Assistant is intentionally outside Sablier so automations remain available independently of UI visits.

**Persistent data:** `~/.docker/homeassistant/config/`.

**Maintenance:** Back up the complete configuration directory, including `configuration.yaml`, `.storage`, database and secrets. For upgrades, read Home Assistant breaking changes and integration notices; do not jump across multiple major releases without checking migrations.

## Populate with the service wizard

Run `./scripts/docker/homeassistant.py` for an interactive preview. Add `--write` to
persist the reviewed host configuration and supported encrypted secrets. The
wizard retains existing values by default and never prints generated secrets.
See the [wizard guide](../docker-config-wizards.md) for all options.

## Complete host configuration

Add this mapping to the existing `docker` dictionary in `group_data/@local.py`. Values below show supported options and defaults; keep other service entries intact.

```python
docker = {
    "homeassistant": {
        "image": "ghcr.io/home-assistant/home-assistant:stable",  # Container image/tag; pin a version for reproducible upgrades.
    },
}
```

## Encrypted secrets

Store this object at `hosts.<inventory-host>.docker.homeassistant` in `secrets.json.gpg`. Replace placeholders; never commit live credentials.

```json
{}
```

This task does not consume deployment secrets from the vault. Configure administrator accounts and optional credentials in the application UI.

## Operations and maintenance

- Add or remove only this service key under `docker`; retirement retains application data.
- Persistent state stays under `~/.docker/homeassistant/` on host-directory bind mounts. Back up the entire service directory and encrypted vault; use consistent database dumps where applicable.
- Status: `systemctl --user status homeassistant.service`; logs: `journalctl --user -u homeassistant.service`.
- Containers: `docker compose -f ~/.docker/homeassistant/docker-compose.yml ps`.
- Review upstream release notes before upgrades or database migrations. Back up first and test restores periodically.
- Publish web interfaces through a trusted HTTPS reverse proxy or VPN; do not expose internal database/cache ports.

See [Docker lifecycle](../docker.md) and [Secrets management](../secrets.md).
