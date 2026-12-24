# Tasmoadmin

**Purpose:** Web-based administration interface for Tasmota-based smart devices.

**Enable and configure:** Add `docker.tasmoadmin`. Options: `image` (default `ghcr.io/tasmoadmin/tasmoadmin:latest`) and `port` (8016).

**Secrets:** No deployment secret is injected. Device addresses and authentication details are configured in TasmoAdmin and stored in its persistent data.

**Optional configuration and integrations:** Ensure the host can reach the Tasmota devices on the relevant LAN/VLAN. Do not expose the administration UI to untrusted networks.

**Persistent data:** `~/.docker/tasmoadmin/data/`.

**Maintenance:** Back up the data directory, including device inventory and application settings. Verify device reachability and application compatibility after upgrades.

## Populate with the service wizard

Run `./scripts/docker/tasmoadmin.py` for an interactive preview. Add `--write` to
persist the reviewed host configuration and supported encrypted secrets. The
wizard retains existing values by default and never prints generated secrets.
See the [wizard guide](../docker-config-wizards.md) for all options.

## Complete host configuration

Add this mapping to the existing `docker` dictionary in `group_data/@local.py`. Values below show supported options and defaults; keep other service entries intact.

```python
docker = {
    "tasmoadmin": {
        "image": "ghcr.io/tasmoadmin/tasmoadmin:latest",  # Container image/tag; pin a version for reproducible upgrades.
        "port": 8016,  # Host web interface port.
    },
}
```

## Encrypted secrets

Store this object at `hosts.<inventory-host>.docker.tasmoadmin` in `secrets.json.gpg`. Replace placeholders; never commit live credentials.

```json
{}
```

No deployment secrets are consumed by this task; configure application accounts through its UI.

## Operations and maintenance

- Add or remove only this service key under `docker`; retirement retains application data.
- Persistent state stays under `~/.docker/tasmoadmin/` on host-directory bind mounts. Back up the entire service directory and encrypted vault; use consistent database dumps where applicable.
- Status: `systemctl --user status tasmoadmin.service`; logs: `journalctl --user -u tasmoadmin.service`.
- Containers: `docker compose -f ~/.docker/tasmoadmin/docker-compose.yml ps`.
- Review upstream release notes before upgrades or database migrations. Back up first and test restores periodically.
- Publish web interfaces through a trusted HTTPS reverse proxy or VPN; do not expose internal database/cache ports.

See [Docker lifecycle](../docker.md) and [Secrets management](../secrets.md).
