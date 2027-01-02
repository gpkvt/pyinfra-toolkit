# Linkwarden

**Purpose:** Self-hosted bookmark and web-page archiving/reading service, backed by PostgreSQL and Meilisearch.

**Enable and configure:** Add `docker.linkwarden`. Options: `image` (default `ghcr.io/linkwarden/linkwarden:latest`), `port` (8021), `domain` (`linkwarden.21x9.org`) and `blacklist` (bookmark IDs excluded from Homepage bookmark synchronization).

**Required secrets:** `postgres_password`, `nextauth_secret` and `meili_master_key` under `secrets.docker.linkwarden`. The PostgreSQL password must be URL-safe. Keep all three stable; changing authentication or search keys can affect sessions and encrypted/indexed application state.

**Optional configuration and integrations:** Homepage bookmark synchronization is a separate opt-in workflow; use the encrypted Homepage/Linkwarden API credential and optional `blacklist` for exclusions. The service uses a public hostname for authentication callbacks, so keep the configured domain aligned with reverse-proxy HTTPS.

**Persistent data:** `~/.docker/linkwarden/postgres/`, `data/` and `meili/`.

**Maintenance:** Back up the PostgreSQL database and Linkwarden file storage together; include Meilisearch data if retaining the existing index is important (it can otherwise require reindexing). Preserve the vault keys across restore. PostgreSQL 16 and Meilisearch 1.13.3 are the versions Linkwarden ships with.

## Populate with the service wizard

Run `./scripts/docker/linkwarden.py` for an interactive preview. Add `--write` to
persist the reviewed host configuration and supported encrypted secrets. The
wizard retains existing values by default and never prints generated secrets.
See the [wizard guide](../docker-config-wizards.md) for all options.

## Complete host configuration

Add this mapping to the existing `docker` dictionary in `group_data/@local.py`. Values below show supported options and defaults; keep other service entries intact.

```python
docker = {
    "linkwarden": {
        "image": "ghcr.io/linkwarden/linkwarden:latest",  # Container image/tag.
        "port": 8021,  # Host web interface port.
        "domain": "linkwarden.21x9.org",  # Public hostname or URL; align it with the reverse proxy and application URL.
        "blacklist": [],  # Bookmark IDs excluded from Homepage bookmark synchronization.
    },
}
```

## Encrypted secrets

Store this object at `hosts.<inventory-host>.docker.linkwarden` in `secrets.json.gpg`. Replace placeholders; never commit live credentials.

```json
{
  "postgres_password": "REPLACE_WITH_URL_SAFE_PASSWORD",
  "nextauth_secret": "REPLACE_WITH_RANDOM_SECRET",
  "meili_master_key": "REPLACE_WITH_RANDOM_SECRET"
}
```

### Generate values

Run commands locally and paste their output into `gpg-vault edit`. Commands do not edit the vault automatically.

- postgres_password: `openssl rand -hex 32`
- nextauth_secret: `openssl rand -base64 48`
- meili_master_key: `openssl rand -hex 32`

Obtain externally issued API tokens and account names from their issuing application.

## Operations and maintenance

- Add or remove only this service key under `docker`; retirement retains application data.
- Persistent state stays under `~/.docker/linkwarden/` on host-directory bind mounts. Back up the entire service directory and encrypted vault; use consistent database dumps where applicable.
- Status: `systemctl --user status linkwarden.service`; logs: `journalctl --user -u linkwarden.service`.
- Containers: `docker compose -f ~/.docker/linkwarden/docker-compose.yml ps`.
- Review upstream release notes before upgrades or database migrations. Back up first and test restores periodically.
- Publish web interfaces through a trusted HTTPS reverse proxy or VPN; do not expose internal database/cache ports.

See [Docker lifecycle](../docker.md) and [Secrets management](../secrets.md).
