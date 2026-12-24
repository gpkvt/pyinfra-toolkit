# Nocodb

**Purpose:** No-code database interface for creating applications and collaborating on structured data.

**Enable and configure:** Add `docker.nocodb`. Options: `image` (default `nocodb/nocodb:latest`), `port` (8019) and `domain` (default `https://nocodb.21x9.org`; include the scheme).

**Secrets:** No deployment secret is currently injected by the task. Configure NocoDB user accounts, database connection credentials and integration tokens in the application; keep external credentials in the vault if referenced by other managed tasks.

**Optional configuration and integrations:** Configure external database connections in the NocoDB UI. Ensure the public URL and reverse-proxy URL agree, especially for redirects and callbacks.

**Persistent data:** `~/.docker/nocodb/data/`.

**Maintenance:** Back up the data directory and any external databases that NocoDB connects to (those databases are not backed up by this service). Review upstream migration notes before upgrades.

## Populate with the service wizard

Run `./scripts/docker/nocodb.py` for an interactive preview. Add `--write` to
persist the reviewed host configuration and supported encrypted secrets. The
wizard retains existing values by default and never prints generated secrets.
See the [wizard guide](../docker-config-wizards.md) for all options.

## Complete host configuration

Add this mapping to the existing `docker` dictionary in `group_data/@local.py`. Values below show supported options and defaults; keep other service entries intact.

```python
docker = {
    "nocodb": {
        "image": "nocodb/nocodb:latest",  # Container image/tag; pin a version for reproducible upgrades.
        "port": 8019,  # Host web interface port.
        "domain": "https://nocodb.21x9.org",  # Public hostname or URL; align it with the reverse proxy and application URL.
    },
}
```

## Encrypted secrets

Store this object at `hosts.<inventory-host>.docker.nocodb` in `secrets.json.gpg`. Replace placeholders; never commit live credentials.

```json
{}
```

No deployment secrets are consumed by this task; configure application accounts through its UI.

## Operations and maintenance

- Add or remove only this service key under `docker`; retirement retains application data.
- Persistent state stays under `~/.docker/nocodb/` on host-directory bind mounts. Back up the entire service directory and encrypted vault; use consistent database dumps where applicable.
- Status: `systemctl --user status nocodb.service`; logs: `journalctl --user -u nocodb.service`.
- Containers: `docker compose -f ~/.docker/nocodb/docker-compose.yml ps`.
- Review upstream release notes before upgrades or database migrations. Back up first and test restores periodically.
- Publish web interfaces through a trusted HTTPS reverse proxy or VPN; do not expose internal database/cache ports.

See [Docker lifecycle](../docker.md) and [Secrets management](../secrets.md).
