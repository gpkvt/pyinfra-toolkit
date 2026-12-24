# Wallabag

**Purpose:** Read-it-later service for saving web articles and reading them later.

**Enable and configure:** Add `docker.wallabag`. Options: `image` (default `wallabag/wallabag:latest`), `port` (8017) and `domain` (default `https://wallabag.21x9.org`).

**Secrets:** No deployment secret is injected by the task. Configure the initial account and any OAuth/API integrations in Wallabag.

**Optional configuration and integrations:** Set the public HTTPS URL consistently with the reverse proxy. Browser/mobile clients can use the Wallabag application endpoints; restrict account creation and access according to the application's settings.

**Persistent data:** `~/.docker/wallabag/data/` and `images/` (host bind mounts).

**Maintenance:** Back up both data and images directories. Preserve the full application data set when restoring, and review upstream release notes before changing the image.

## Complete host configuration

Add this mapping to the existing `docker` dictionary in `group_data/@local.py`. Values below show supported options and defaults; keep other service entries intact.

```python
docker = {
    "wallabag": {
        "image": "wallabag/wallabag:latest"  # Container image/tag; pin a version for reproducible upgrades.,
        "port": 8017  # Host web interface port.,
        "domain": "https://wallabag.21x9.org"  # Public hostname or URL; keep it aligned with reverse-proxy and application URLs.
    }
}
```

## Encrypted secrets

Store this object at `hosts.<inventory-host>.docker.wallabag` in `secrets.json.gpg`. Replace placeholders; never commit live credentials.

```json
{
  "image": "wallabag/wallabag:latest",
  "port": 8017,
  "domain": "https://wallabag.example.com"
}
```

### Generate values

Run commands locally and paste their output into `gpg-vault edit`.

- image: `openssl rand -hex 32`
- port: `openssl rand -hex 32`
- domain: `openssl rand -hex 32`

## Operations and maintenance

- Add or remove only this service key under `docker`; retirement retains application data.
- Persistent state stays under `~/.docker/wallabag/` on host-directory bind mounts. Back up the entire service directory and encrypted vault; use consistent database dumps where applicable.
- Status: `systemctl --user status wallabag.service`; logs: `journalctl --user -u wallabag.service`.
- Containers: `docker compose -f ~/.docker/wallabag/docker-compose.yml ps`.
- Review upstream release notes before upgrades or database migrations. Back up first and test restores periodically.
- Publish web interfaces through a trusted HTTPS reverse proxy or VPN; do not expose internal database/cache ports.

See [Docker lifecycle](../docker.md) and [Secrets management](../secrets.md).
