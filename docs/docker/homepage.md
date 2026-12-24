# Homepage

**Purpose:** Customizable start page/dashboard aggregating links, service status and optional widgets.

**Enable and configure:** Add `docker.homepage`. Options: `image` (default `ghcr.io/gethomepage/homepage:latest`), `port` (8020), `domain` (`homepage.21x9.org`), plus optional `settings`, `services`, `bookmarks`, `widgets`, `docker`, `kubernetes`, `proxmox`, `environment` and `glances` mappings. Use `environment` only for non-secret defaults; encrypted `secrets.docker.homepage.environment` values override them. These are rendered into separate YAML files under `config/`. Glances can optionally be deployed as a host system service when its configuration is present.

**Secrets:** Optional API keys and widget credentials belong under `secrets.docker.homepage.environment`. Encrypted values override matching public environment values. Do not put API tokens in widget YAML or service definitions. Homepage does not receive Docker socket access from this task.

**Optional configuration and integrations:** Linkwarden bookmark synchronization can reuse the encrypted Linkwarden API credential. Custom icons/images are synchronized additively, preserving local-only files. Keep the dashboard behind a trusted reverse proxy, VPN or Homepage authentication because widgets may display sensitive infrastructure information.

**Persistent data:** `~/.docker/homepage/config/`, `public/icons/` and `public/images/`.

**Maintenance:** Back up the config directory and private environment values. Keep API keys scoped read-only where possible and rotate them through the source service. Review widget compatibility after Homepage upgrades.

## Populate with the service wizard

Run `./scripts/docker/homepage.py` for an interactive preview. Add `--write` to
persist the reviewed host configuration and supported encrypted secrets. The
wizard retains existing values by default and never prints generated secrets.
See the [wizard guide](../docker-config-wizards.md) for all options.

## Complete host configuration

Add this mapping to the existing `docker` dictionary in `group_data/@local.py`. Values below show supported options and defaults; keep other service entries intact.

```python
docker = {
    "homepage": {
        "image": "ghcr.io/gethomepage/homepage:latest",  # Container image/tag; pin a version for reproducible upgrades.
        "port": 8020,  # Host web interface port.
        "domain": "homepage.21x9.org",  # Public hostname or URL; align it with the reverse proxy and application URL.
        "environment": {},  # Non-secret environment defaults; encrypted vault values override matching keys.
        "settings": {},  # Homepage settings.yaml content.
        "services": {},  # Homepage services.yaml content.
        "bookmarks": {},  # Homepage bookmarks.yaml content.
        "widgets": {},  # Homepage widgets.yaml content.
        "docker": {},  # Homepage Docker integration configuration.
        "kubernetes": {},  # Homepage Kubernetes integration configuration.
        "proxmox": {},  # Homepage Proxmox integration configuration.
        "glances": {},  # Optional host Glances metrics service configuration.
    },
}
```

## Encrypted secrets

Store this object at `hosts.<inventory-host>.docker.homepage` in `secrets.json.gpg`. Replace placeholders; never commit live credentials.

```json
{
  "environment": {
    "HOMEPAGE_VAR_MINIFLUX_API_KEY": "REPLACE_WITH_MINIFLUX_API_KEY",
    "HOMEPAGE_VAR_FORGEJO_API_KEY": "REPLACE_WITH_FORGEJO_API_KEY",
    "HOMEPAGE_VAR_PORTAINER_API_KEY": "REPLACE_WITH_PORTAINER_API_KEY",
    "HOMEPAGE_VAR_PAPERLESS_API_KEY": "REPLACE_WITH_PAPERLESS_API_KEY",
    "HOMEPAGE_VAR_LINKWARDEN_API_KEY": "REPLACE_WITH_LINKWARDEN_API_KEY",
    "HOMEPAGE_VAR_OPENWEATHERMAP_API_KEY": "REPLACE_WITH_OPENWEATHERMAP_API_KEY"
  }
}
```

### Generate values

Run commands locally and paste their output into `gpg-vault edit`. Commands do not edit the vault automatically.

- HOMEPAGE_VAR_MINIFLUX_API_KEY: obtain this API token from its issuing application.
- HOMEPAGE_VAR_FORGEJO_API_KEY: obtain this API token from its issuing application.
- HOMEPAGE_VAR_PORTAINER_API_KEY: obtain this API token from its issuing application.
- HOMEPAGE_VAR_PAPERLESS_API_KEY: obtain this API token from its issuing application.
- HOMEPAGE_VAR_LINKWARDEN_API_KEY: obtain this API token from its issuing application.
- HOMEPAGE_VAR_OPENWEATHERMAP_API_KEY: obtain this API token from its issuing application.

Obtain externally issued API tokens and account names from their issuing application.

## Operations and maintenance

- Add or remove only this service key under `docker`; retirement retains application data.
- Persistent state stays under `~/.docker/homepage/` on host-directory bind mounts. Back up the entire service directory and encrypted vault; use consistent database dumps where applicable.
- Status: `systemctl --user status homepage.service`; logs: `journalctl --user -u homepage.service`.
- Containers: `docker compose -f ~/.docker/homepage/docker-compose.yml ps`.
- Review upstream release notes before upgrades or database migrations. Back up first and test restores periodically.
- Publish web interfaces through a trusted HTTPS reverse proxy or VPN; do not expose internal database/cache ports.

See [Docker lifecycle](../docker.md) and [Secrets management](../secrets.md).
