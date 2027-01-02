# Nextcloud

**Purpose:** Personal cloud for files, calendar, contacts and collaboration, with ONLYOFFICE Document Server for browser-based document editing. The stack includes PostgreSQL and Redis/Valkey-compatible cache.

**Enable and configure:** Add `docker.nextcloud`. Options: `image` (default `nextcloud:apache`), `postgres_image`, `onlyoffice_image` (`onlyoffice/documentserver:latest`), `port` (8029), `onlyoffice_port` (8090) and `domain` (default `cloud.example.com`). Route both interfaces through trusted HTTPS reverse-proxy hostnames as required; set the Nextcloud public domain consistently. Without `postgres_image`, new installations use PostgreSQL 18 and existing databases keep their major version; see [PostgreSQL major versions](../docker.md#postgresql-major-versions).

**Required secrets:** `postgres_password`, `admin_user`, `admin_password` and `onlyoffice_jwt_secret` under `secrets.docker.nextcloud`. Use strong random values and keep the JWT secret identical in both sides of the ONLYOFFICE integration.

**Optional configuration and integrations:** The ONLYOFFICE connector must be installed/enabled in Nextcloud and configured with the Document Server URL and matching JWT secret after deployment; the Compose task does not complete this one-time application setup automatically. Redis cache storage is ephemeral.

**Persistent data:** `~/.docker/nextcloud/postgres/` and `data/`; Redis cache is not persisted.

**Maintenance:** Back up PostgreSQL and the complete Nextcloud data directory together. Use Nextcloud's maintenance mode or another documented consistent backup procedure. Follow Nextcloud upgrade paths and app compatibility requirements; upgrade ONLYOFFICE separately and verify connector compatibility.

## Populate with the service wizard

Run `./scripts/docker/nextcloud.py` for an interactive preview. Add `--write` to
persist the reviewed host configuration and supported encrypted secrets. The
wizard retains existing values by default and never prints generated secrets.
See the [wizard guide](../docker-config-wizards.md) for all options.

## Complete host configuration

Add this mapping to the existing `docker` dictionary in `group_data/@local.py`. Values below show supported options and defaults; keep other service entries intact.

```python
docker = {
    "nextcloud": {
        "image": "nextcloud:apache",  # Container image/tag.
        "postgres_image": "postgres:18-alpine",  # Optional; leave out to match the existing database.
        "onlyoffice_image": "onlyoffice/documentserver:latest",  # ONLYOFFICE Document Server image/tag.
        "port": 8029,  # Host web interface port.
        "onlyoffice_port": 8090,  # Host port for ONLYOFFICE Document Server.
        "domain": "cloud.example.com",  # Public hostname or URL; align it with the reverse proxy and application URL.
    },
}
```

## Encrypted secrets

Store this object at `hosts.<inventory-host>.docker.nextcloud` in `secrets.json.gpg`. Replace placeholders; never commit live credentials.

```json
{
  "postgres_password": "REPLACE_WITH_URL_SAFE_PASSWORD",
  "admin_user": "REPLACE_WITH_ADMIN_USERNAME",
  "admin_password": "REPLACE_WITH_STRONG_ADMIN_PASSWORD",
  "onlyoffice_jwt_secret": "REPLACE_WITH_STRONG_RANDOM_JWT_SECRET"
}
```

### Generate values

Run commands locally and paste their output into `gpg-vault edit`.

- postgres_password: `openssl rand -hex 32`
- admin_user: `printf '%s' admin`
- admin_password: `openssl rand -hex 24`
- onlyoffice_jwt_secret: `openssl rand -hex 32`

## Operations and maintenance

- Add or remove only this service key under `docker`; retirement retains application data.
- Persistent state stays under `~/.docker/nextcloud/` on host-directory bind mounts. Back up the entire service directory and encrypted vault; use consistent database dumps where applicable.
- Status: `systemctl --user status nextcloud.service`; logs: `journalctl --user -u nextcloud.service`.
- Containers: `docker compose -f ~/.docker/nextcloud/docker-compose.yml ps`.
- Review upstream release notes before upgrades or database migrations. Back up first and test restores periodically.
- Publish web interfaces through a trusted HTTPS reverse proxy or VPN; do not expose internal database/cache ports.

See [Docker lifecycle](../docker.md) and [Secrets management](../secrets.md).
