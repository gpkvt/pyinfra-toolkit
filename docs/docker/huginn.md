# Huginn

**Purpose:** Event-driven automation platform built from agents that monitor, transform and act on events; includes web and threaded worker services with PostgreSQL.

**Enable and configure:** Add `docker.huginn` and set the required public `domain`. Options: `image` (default `ghcr.io/huginn/huginn-single-process:latest`), `postgres_image` (default `postgres:16-alpine`), `port` (8028), `seed_username` (default `admin`) and `enable_smokescreen` (default `True`). The PostgreSQL major version is configurable; changing it requires a database migration, not merely an image pull.

**Required secrets:** `postgres_password`, `app_secret_token`, `seed_password` and `invitation_code` under `secrets.docker.huginn`. Values must be URL-safe single-line random strings; the app token must be at least 32 characters and the other values at least 16 characters. These secrets are needed before the service task can prepare deployment.

**Optional configuration and integrations:** Smokescreen is enabled by default to block outbound requests to private/link-local networks; disabling it changes the SSRF protection boundary. Review each agent's outbound destinations and credentials.

**Persistent data:** `~/.docker/huginn/postgres/` (PostgreSQL UID/GID 70:70); Compose and private environment files are in the same project directory.

**Maintenance:** Back up PostgreSQL with a consistent database dump and preserve the encrypted vault values. Export/review important agents before major upgrades. Pin both application and database images when reproducibility is required.

## Populate with the service wizard

Run `./scripts/docker/huginn.py` for an interactive preview. Add `--write` to
persist the reviewed host configuration and supported encrypted secrets. The
wizard retains existing values by default and never prints generated secrets.
See the [wizard guide](../docker-config-wizards.md) for all options.

## Complete host configuration

Add this mapping to the existing `docker` dictionary in `group_data/@local.py`. Values below show supported options and defaults; the example domain is a placeholder hostname to replace; keep other service entries intact.

```python
docker = {
    "huginn": {
        "image": "ghcr.io/huginn/huginn-single-process:latest",  # Container image/tag; pin a version for reproducible upgrades.
        "postgres_image": "postgres:16-alpine",  # PostgreSQL image/tag; major changes require a database migration.
        "port": 8028,  # Host web interface port.
        "domain": "automation.example.com",  # Public hostname or URL; align it with the reverse proxy and application URL.
        "seed_username": "admin",  # Initial administrator login for a fresh database.
        "enable_smokescreen": True,  # Enable outbound-request filtering for SSRF protection.
    },
}
```

## Encrypted secrets

Store this object at `hosts.<inventory-host>.docker.huginn` in `secrets.json.gpg`. Replace placeholders; never commit live credentials.

```json
{
  "postgres_password": "REPLACE_WITH_AT_LEAST_16_URL_SAFE_RANDOM_CHARACTERS",
  "app_secret_token": "REPLACE_WITH_AT_LEAST_32_URL_SAFE_RANDOM_CHARACTERS",
  "seed_password": "REPLACE_WITH_AT_LEAST_16_URL_SAFE_RANDOM_CHARACTERS",
  "invitation_code": "REPLACE_WITH_AT_LEAST_16_URL_SAFE_RANDOM_CHARACTERS"
}
```

### Generate values

Run commands locally and paste their output into `gpg-vault edit`. Commands do not edit the vault automatically.

- postgres_password: `openssl rand -hex 32`
- app_secret_token: `openssl rand -hex 32`
- seed_password: `openssl rand -hex 24`
- invitation_code: `openssl rand -hex 16`

Obtain externally issued API tokens and account names from their issuing application.

## Operations and maintenance

- Add or remove only this service key under `docker`; retirement retains application data.
- Persistent state stays under `~/.docker/huginn/` on host-directory bind mounts. Back up the entire service directory and encrypted vault; use consistent database dumps where applicable.
- Status: `systemctl --user status huginn.service`; logs: `journalctl --user -u huginn.service`.
- Containers: `docker compose -f ~/.docker/huginn/docker-compose.yml ps`.
- Review upstream release notes before upgrades or database migrations. Back up first and test restores periodically.
- Publish web interfaces through a trusted HTTPS reverse proxy or VPN; do not expose internal database/cache ports.

See [Docker lifecycle](../docker.md) and [Secrets management](../secrets.md).
