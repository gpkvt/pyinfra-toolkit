# Paperless

**Purpose:** Document management and OCR platform, with PostgreSQL, Valkey, Gotenberg and Tika supporting services.

**Enable and configure:** Add `docker.paperless`. Options: `image` (default `ghcr.io/paperless-ngx/paperless-ngx:latest`), `postgres_image`, `port` (8022), `domain` (`paperless.21x9.org`), `uid` and `gid` (both default to 1000). Set UID/GID to the host account that should own imported and stored documents. The task creates `~/Paperless` as a symlink to the consume directory. Without `postgres_image`, new installations use PostgreSQL 18 and existing databases keep their major version; see [PostgreSQL major versions](../docker.md#postgresql-major-versions). Gotenberg 8 and Tika 3 are the newest lines Paperless-ngx supports; it cannot read the responses of Tika 4.

**Required secrets:** `postgres_password` and `secret_key` under `secrets.docker.paperless`. Use a strong persistent secret key; changing it can invalidate sessions and other cryptographic state.

**Optional configuration and integrations:** Drop documents into `~/Paperless` (the symlink to `consume/`) for import. Configure OCR languages and application settings in Paperless. The task uses the configured host timezone.

**Persistent data:** `~/.docker/paperless/postgres/`, `data/`, `media/`, `consume/` and `export/`.

**Maintenance:** Back up database, data, media, consume and export directories. Keep the UID/GID consistent across restores. Use Paperless's documented backup/restore procedure and avoid modifying files while an import is processing.

## Populate with the service wizard

Run `./scripts/docker/paperless.py` for an interactive preview. Add `--write` to
persist the reviewed host configuration and supported encrypted secrets. The
wizard retains existing values by default and never prints generated secrets.
See the [wizard guide](../docker-config-wizards.md) for all options.

## Complete host configuration

Add this mapping to the existing `docker` dictionary in `group_data/@local.py`. Values below show supported options and defaults; keep other service entries intact.

```python
docker = {
    "paperless": {
        "image": "ghcr.io/paperless-ngx/paperless-ngx:latest",  # Container image/tag.
        "postgres_image": "postgres:18-alpine",  # Optional; leave out to match the existing database.
        "port": 8022,  # Host web interface port.
        "domain": "paperless.21x9.org",  # Public hostname or URL; align it with the reverse proxy and application URL.
        "uid": 1000,  # Host UID used for Paperless file ownership.
        "gid": 1000,  # Host GID used for Paperless file ownership.
    },
}
```

## Encrypted secrets

Store this object at `hosts.<inventory-host>.docker.paperless` in `secrets.json.gpg`. Replace placeholders; never commit live credentials.

```json
{
  "postgres_password": "REPLACE_WITH_URL_SAFE_PASSWORD",
  "secret_key": "REPLACE_WITH_RANDOM_SECRET"
}
```

### Generate values

Run commands locally and paste their output into `gpg-vault edit`.

- postgres_password: `openssl rand -hex 32`
- secret_key: `openssl rand -hex 32`

## Operations and maintenance

- Add or remove only this service key under `docker`; retirement retains application data.
- Persistent state stays under `~/.docker/paperless/` on host-directory bind mounts. Back up the entire service directory and encrypted vault; use consistent database dumps where applicable.
- Status: `systemctl --user status paperless.service`; logs: `journalctl --user -u paperless.service`.
- Containers: `docker compose -f ~/.docker/paperless/docker-compose.yml ps`.
- Review upstream release notes before upgrades or database migrations. Back up first and test restores periodically.
- Publish web interfaces through a trusted HTTPS reverse proxy or VPN; do not expose internal database/cache ports.

See [Docker lifecycle](../docker.md) and [Secrets management](../secrets.md).
