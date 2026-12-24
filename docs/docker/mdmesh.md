# Mdmesh

**Purpose:** Self-hosted Android mobile-device management (MDM). It manages Android endpoints only; it is not a Linux endpoint manager.

**Enable and configure:** Add `docker.mdmesh` with a valid public `domain`; without the domain the task is skipped. Options: `version` (default `"latest"`, or pin a semantic version), `domain` (hostname only, no scheme or port), `port` (8030), `admin_email` (default `admin@<domain>`), `trusted_proxies` (default loopback CIDRs), `image_owner` and `github_repo`. The web edge binds to loopback and should be published through the existing Caddy HTTPS proxy.

**Required secrets:** `database_password`, `hash_secret` and `admin_password` under `secrets.docker.mdmesh`. Each must be at least 32 characters and must not contain quotes, backslashes or line breaks. Change the initial administrator password after first sign-in.

**Optional configuration and integrations:** Set `trusted_proxies` only to the actual reverse-proxy source CIDRs. The supervisor mounts the Docker socket and can control host containers; treat it as privileged. Sablier is forcibly disabled because device check-ins and enrollment need an always-available endpoint. The task resolves the latest stable GitHub release when `version = "latest"`; pin a semantic version for controlled upgrades.

**Persistent data:** `~/.docker/mdmesh/postgres/`, `server/`, `caddy/data/`, `caddy/config/`, `backups/` and bootstrap assets under `bootstrap/`.

**Maintenance:** Back up PostgreSQL and all runtime directories together. Bootstrap SQL is downloaded from the same tagged release as the images; seeding occurs only for a confirmed fresh database. Inconsistent databases fail closed and are never overwritten. Review release notes and pin versions before planned upgrades.

## Populate with the service wizard

Run `./scripts/docker/mdmesh.py` for an interactive preview. Add `--write` to
persist the reviewed host configuration and supported encrypted secrets. The
wizard retains existing values by default and never prints generated secrets.
See the [wizard guide](../docker-config-wizards.md) for all options.

## Complete host configuration

Add this mapping to the existing `docker` dictionary in `group_data/@local.py`. Values below show supported options and defaults; the example domain is a placeholder hostname to replace; keep other service entries intact.

```python
docker = {
    "mdmesh": {
        "version": "latest",  # MDMesh release version; latest resolves stable, or pin a semantic version.
        "image_owner": "mdmesh-app",  # Container registry namespace for MDMesh images.
        "domain": "mdm.example.com",  # Public hostname or URL; align it with the reverse proxy and application URL.
        "port": 8030,  # Host web interface port.
        "admin_email": "admin@mdm.example.com",  # Initial administrator email used during first-time setup.
        "trusted_proxies": [  # Actual reverse-proxy source CIDRs trusted by MDMesh.
            "127.0.0.1/32",
            "::1/128"
        ],
        "github_repo": "MDMesh-app/MDMesh",  # GitHub owner/repository used to resolve MDMesh releases.
    },
}
```

## Encrypted secrets

Store this object at `hosts.<inventory-host>.docker.mdmesh` in `secrets.json.gpg`. Replace placeholders; never commit live credentials.

```json
{
  "database_password": "REPLACE_WITH_AT_LEAST_32_RANDOM_CHARACTERS",
  "hash_secret": "REPLACE_WITH_AT_LEAST_32_RANDOM_CHARACTERS",
  "admin_password": "REPLACE_WITH_AT_LEAST_32_RANDOM_CHARACTERS"
}
```

The task requires all three values in the encrypted vault before deployment. The initial administrator password is used only for first-time bootstrap; changing it later is managed by MDMesh.

### Generate values

- database_password: `openssl rand -hex 32`
- hash_secret: `openssl rand -hex 32`
- admin_password: `openssl rand -hex 32`

## Operations and maintenance

- Add or remove only this service key under `docker`; retirement retains application data.
- Persistent state stays under `~/.docker/mdmesh/` on host-directory bind mounts. Back up the entire service directory and encrypted vault; use consistent database dumps where applicable.
- Status: `systemctl --user status mdmesh.service`; logs: `journalctl --user -u mdmesh.service`.
- Containers: `docker compose -f ~/.docker/mdmesh/docker-compose.yml ps`.
- Review upstream release notes before upgrades or database migrations. Back up first and test restores periodically.
- Publish web interfaces through a trusted HTTPS reverse proxy or VPN; do not expose internal database/cache ports.

See [Docker lifecycle](../docker.md) and [Secrets management](../secrets.md).
