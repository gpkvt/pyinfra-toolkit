# Miniflux

**Purpose:** Lightweight RSS/Atom feed reader with PostgreSQL.

**Enable and configure:** Add `docker.miniflux`. `postgres_version` is mandatory and must be a positive PostgreSQL major version; `port` defaults to 8080. Choose the database major version deliberately before the first deployment.

**Required secrets:** `postgres_password`, `admin_username` and `admin_password` under `secrets.docker.miniflux`. The PostgreSQL password must be URL-safe. Administrator identity is stored in the vault and injected through the private environment file.

**Optional configuration and integrations:** There are no additional task-managed integrations. Configure feeds, categories and application preferences in Miniflux itself.

**Persistent data:** PostgreSQL database state is stored at `~/.docker/miniflux/db/`.

**Maintenance:** Back up PostgreSQL with a consistent dump. Do not change `postgres_version` without following PostgreSQL's major-upgrade procedure. Keep administrator credentials stable through restores.

## Populate with the service wizard

Run `./scripts/docker/miniflux.py` for an interactive preview. Add `--write` to
persist the reviewed host configuration and supported encrypted secrets. The
wizard retains existing values by default and never prints generated secrets.
See the [wizard guide](../docker-config-wizards.md) for all options.

## Complete host configuration

Add this mapping to the existing `docker` dictionary in `group_data/@local.py`. Values below show supported options and defaults; keep other service entries intact.

```python
docker = {
    "miniflux": {
        "postgres_version": 12,  # Required PostgreSQL major version; match the existing database.
        "port": 8080,  # Host web interface port.
    },
}
```

`postgres_version` is mandatory. Set it to the major version already used by the existing database; do not change it during a routine upgrade.

## Encrypted secrets

Store this object at `hosts.<inventory-host>.docker.miniflux` in `secrets.json.gpg`. Replace placeholders; never commit live credentials.

```json
{
  "admin_username": "admin@example.com",
  "admin_password": "REPLACE_WITH_PASSWORD",
  "postgres_password": "REPLACE_WITH_PASSWORD"
}
```

### Generate values

Run commands locally and paste their output into `gpg-vault edit`.

- admin_username: `printf '%s' 'admin@example.com'`
- admin_password: `openssl rand -hex 24`
- postgres_password: `openssl rand -hex 32`

## Operations and maintenance

- Add or remove only this service key under `docker`; retirement retains application data.
- Persistent state stays under `~/.docker/miniflux/` on host-directory bind mounts. Back up the entire service directory and encrypted vault; use consistent database dumps where applicable.
- Status: `systemctl --user status miniflux.service`; logs: `journalctl --user -u miniflux.service`.
- Containers: `docker compose -f ~/.docker/miniflux/docker-compose.yml ps`.
- Review upstream release notes before upgrades or database migrations. Back up first and test restores periodically.
- Publish web interfaces through a trusted HTTPS reverse proxy or VPN; do not expose internal database/cache ports.

See [Docker lifecycle](../docker.md) and [Secrets management](../secrets.md).
