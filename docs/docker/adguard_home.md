# Adguard Home

**Purpose:** Network-wide DNS resolver, filtering and DNS rewrites for LAN and WireGuard clients.

**Enable and configure:** Add `docker.adguard_home = {}`. Optional `image` defaults to `adguard/adguardhome:v0.107.80`; `web_port` defaults to `3000`. It uses host networking so DNS listens directly on TCP/UDP 53. The task reconciles the web UI address to `127.0.0.1:<web_port>` after initial setup.

**Secrets:** No deployment secret is required. DNS allowlists, upstream resolvers, filters and administrator credentials are configured in AdGuard Home itself and persisted in its configuration directory; they are not generated from inventory.

**Optional configuration and integrations:** Configure DNS rewrites and upstreams in the AdGuard UI. If remote clients need DNS, create narrowly scoped firewall rules and client access policies. Do not expose an unrestricted recursive resolver to the Internet.

**Persistent data:** `~/.docker/adguard_home/conf/` and `~/.docker/adguard_home/work/`.

**Maintenance:** Back up both directories, especially `conf/AdGuardHome.yaml`. Review upstream release notes before changing the image tag. Host networking means port 53 and the setup/UI ports must be checked against existing host listeners.

## Populate with the service wizard

Run `./scripts/docker/adguard_home.py` for an interactive preview. Add `--write` to
persist the reviewed host configuration and supported encrypted secrets. The
wizard retains existing values by default and never prints generated secrets.
See the [wizard guide](../docker-config-wizards.md) for all options.

## Complete host configuration

Add this mapping to the existing `docker` dictionary in `group_data/@local.py`. All supported task options and defaults are listed below. Keep unrelated service entries intact.

```python
docker = {
    "adguard_home": {
        "image": "adguard/adguardhome:v0.107.80",  # Container image/tag; pin a version for reproducible upgrades.
        "web_port": 3000,  # Loopback-only AdGuard web UI port.
    },
}
```

## Encrypted secrets

Store the following object under `hosts.<inventory-host>.docker.adguard_home` in `secrets.json.gpg`. Replace all placeholders; never commit live credentials.

```json
{}
```

This task does not consume deployment secrets from the vault. Configure administrator accounts and optional credentials through the application's own UI.

## Operations and maintenance

- Enable or retire this service by adding or removing only its key under `docker`. Retirement preserves its data.
- Persistent state belongs under `~/.docker/adguard_home/` and uses host-directory bind mounts. Back up the entire service directory and encrypted vault; use consistent database dumps for database-backed services.
- Check status with `systemctl --user status adguard_home.service` and logs with `journalctl --user -u adguard_home.service`.
- Inspect containers with `docker compose -f ~/.docker/adguard_home/docker-compose.yml ps`.
- Review upstream release notes before upgrades or database migrations. Back up first and test restores periodically.
- Publish web interfaces through a trusted HTTPS reverse proxy or VPN; do not expose internal database/cache ports.

See [Docker lifecycle](../docker.md) and [Secrets management](../secrets.md).
