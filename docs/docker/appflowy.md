# Appflowy

**Purpose:** Self-hosted collaborative workspace and knowledge platform. The deployed stack includes Cloud, GoTrue, PostgreSQL/pgvector, Redis, MinIO-compatible storage (Silo), AI, Worker, Search, Web, Admin and Nginx components.

**Enable and configure:** Add `docker.appflowy`. Options: `port` (default `8026`), `domain` (default `appflowy.21x9.org`), `admin_email` (initial administrator email; default `admin@appflowy.21x9.org`) and `app_services` (Compose services to start; defaults to `["nginx"]`). Nginx binds to loopback; configure the existing reverse proxy for the public hostname.

**Required secrets:** `secrets.docker.appflowy.postgres_password`, `admin_password`, `jwt_secret`, `minio_access_key` and `minio_secret_key`. The task validates URL-safe values: PostgreSQL password and JWT secret are at least 32 characters, administrator password at least 16, MinIO access key exactly 20 and MinIO secret key at least 32. These values are embedded in connection URLs or service authentication. The rendered `.env` is written with mode `0600`; secret values are not included in Compose diffs. Change the initial administrator password after first sign-in.

**Optional configuration and integrations:** Configure external DNS and HTTPS for the chosen domain. Review AppFlowy's commercial self-hosted license before deployment. Redis queue data is ephemeral; pending queue state may not survive Redis replacement. Homepage receives a normal link only, not an authenticated widget/exporter.

**Persistent data:** `~/.docker/appflowy/postgres/`, `minio/`, `search/`, plus the private `.env` and generated `nginx.conf` under `~/.docker/appflowy/`. Redis is intentionally not persisted.

**Maintenance:** Back up PostgreSQL, MinIO and Search state together with the private environment file. Treat Redis as transient. AppFlowy services follow their `latest` images, and database migrations run on start, so back up before deploying and check AppFlowy's release notes. PostgreSQL stays on version 16, which AppFlowy supports. File storage uses Silo, a maintained MinIO fork, instead of the discontinued MinIO release that AppFlowy ships; it reads the existing files in `minio/`. The MCP service for AI apps is not deployed.

## Populate with the service wizard

Run `./scripts/docker/appflowy.py` for an interactive preview. Add `--write` to
persist the reviewed host configuration and supported encrypted secrets. The
wizard retains existing values by default and never prints generated secrets.
See the [wizard guide](../docker-config-wizards.md) for all options.

## Complete host configuration

Add this mapping to the existing `docker` dictionary in `group_data/@local.py`. All supported task options and defaults are listed below. Keep unrelated service entries intact.

```python
docker = {
    "appflowy": {
        "port": 8026,  # Host web interface port.
        "domain": "appflowy.21x9.org",  # Public hostname or URL; align it with the reverse proxy and application URL.
        "admin_email": "admin@appflowy.21x9.org",  # Initial administrator email used during first-time setup.
        "app_services": [  # Compose application services to start.
            "nginx"
        ],
    },
}
```

## Encrypted secrets

Store the following object under `hosts.<inventory-host>.docker.appflowy` in `secrets.json.gpg`. Replace all placeholders; never commit live credentials.

```json
{
  "postgres_password": "REPLACE_WITH_AT_LEAST_32_URL_SAFE_CHARACTERS",
  "admin_password": "REPLACE_WITH_AT_LEAST_16_URL_SAFE_CHARACTERS",
  "jwt_secret": "REPLACE_WITH_AT_LEAST_32_URL_SAFE_CHARACTERS",
  "minio_access_key": "REPLACE_WITH_EXACTLY_20_URL_SAFE_CHARACTERS",
  "minio_secret_key": "REPLACE_WITH_AT_LEAST_32_URL_SAFE_CHARACTERS"
}
```

### Generate values

Run commands locally and paste their output into the matching field in `gpg-vault edit`. Commands do not edit the vault automatically.

- postgres_password: `openssl rand -hex 32`
- admin_password: `openssl rand -hex 24`
- jwt_secret: `openssl rand -hex 32`
- minio_access_key: `openssl rand -hex 10`
- minio_secret_key: `openssl rand -hex 32` (64 URL-safe characters).

API tokens and account names must be obtained from their issuing application.

## Operations and maintenance

- Enable or retire this service by adding or removing only its key under `docker`. Retirement preserves its data.
- Persistent state belongs under `~/.docker/appflowy/` and uses host-directory bind mounts. Back up the entire service directory and encrypted vault; use consistent database dumps for database-backed services.
- Check status with `systemctl --user status appflowy.service` and logs with `journalctl --user -u appflowy.service`.
- Inspect containers with `docker compose -f ~/.docker/appflowy/docker-compose.yml ps`.
- Review upstream release notes before upgrades or database migrations. Back up first and test restores periodically.
- Publish web interfaces through a trusted HTTPS reverse proxy or VPN; do not expose internal database/cache ports.

See [Docker lifecycle](../docker.md) and [Secrets management](../secrets.md).
