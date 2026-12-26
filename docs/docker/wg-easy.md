# Wg Easy

**Purpose:** Web-based management UI for WireGuard VPN peers and configuration.

**Enable and configure:** For server hosts, set `server.wg_easy.enabled = True` to enable this service through the Server role; the role adds `wg-easy` to the normal Docker service dispatcher. Existing service-specific options remain under `docker["wg-easy"]`: `image` (default `ghcr.io/wg-easy/wg-easy:15`) and `ui_port` (default 51821). Alternatively, the service can still be enabled directly by adding `docker["wg-easy"]`. The UI is loopback-bound; WireGuard listens on UDP 51820. WG-Easy v15 asks for the public endpoint during its initial setup wizard rather than using the legacy `WG_HOST` environment variable.

**Secrets:** No separate deployment secret is injected by this task. WG-Easy manages its own VPN keys and peer credentials in its persistent state. Protect access to the UI and the host data directory.

**Optional configuration and integrations:** Configure the public VPN endpoint and allowed client networks in the WG-Easy setup/UI. Open UDP 51820 only where VPN clients must connect; keep the management UI behind a trusted HTTPS reverse proxy or VPN. This service is distinct from the repository's host WireGuard interface configuration.

**Persistent data:** `~/.docker/wg-easy/`.

**Maintenance:** Back up the complete data directory, including server keys and peer configurations. Keep a secure offline copy of recovery material. After upgrades, verify existing peer profiles and client connectivity before removing old backups.

## Populate with the service wizard

Run `./scripts/docker/wg-easy.py` for an interactive preview. Add `--write` to
persist the reviewed host configuration and supported encrypted secrets. The
wizard retains existing values by default and never prints generated secrets.
See the [wizard guide](../docker-config-wizards.md) for all options.

## Complete host configuration

When enabled through the Server role, configure optional service overrides in the existing `docker` dictionary in `group_data/@local.py`. Values below show supported options and defaults; keep other service entries intact. The role flag is documented in [Server role configuration](../server-examples.md#wg-easy-vpn-management).

```python
docker = {
    "wg-easy": {
        "image": "ghcr.io/wg-easy/wg-easy:15",  # Container image/tag; pin a version for reproducible upgrades.
        "ui_port": 51821,  # WG-Easy management UI port.
    },
}
```

## Operations and maintenance

- Add or remove only this service key under `docker`; retirement retains application data.
- Persistent state stays under `~/.docker/wg-easy/` on host-directory bind mounts. Back up the entire service directory and encrypted vault; use consistent database dumps where applicable.
- Status: `systemctl --user status wg-easy.service`; logs: `journalctl --user -u wg-easy.service`.
- Containers: `docker compose -f ~/.docker/wg-easy/docker-compose.yml ps`.
- Review upstream release notes before upgrades or database migrations. Back up first and test restores periodically.
- Publish web interfaces through a trusted HTTPS reverse proxy or VPN; do not expose internal database/cache ports.

See [Docker lifecycle](../docker.md) and [Secrets management](../secrets.md).
