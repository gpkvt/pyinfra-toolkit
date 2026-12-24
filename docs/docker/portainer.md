# Portainer

**Purpose:** Web UI for administering Docker containers, images, networks and related resources.

**Enable and configure:** Add `docker.portainer`. Options: `image` (default `portainer/portainer-ce:lts`) and `port` (9000).

**Secrets:** No deployment secret is injected. Set up the Portainer administrator account during first-run onboarding and manage credentials through Portainer.

**Optional configuration and integrations:** Portainer mounts the Docker socket and therefore has administrative control over the Docker host. Keep it restricted to loopback behind a trusted authenticated reverse proxy or VPN; do not expose it directly to the Internet.

**Persistent data:** `~/.docker/portainer/data/`.

**Maintenance:** Back up the data directory and preserve Portainer's encryption key/configuration if separately configured. Treat Portainer upgrades as privileged host-management changes and review release notes before applying them.

## Populate with the service wizard

Run `./scripts/docker/portainer.py` for an interactive preview. Add `--write` to
persist the reviewed host configuration and supported encrypted secrets. The
wizard retains existing values by default and never prints generated secrets.
See the [wizard guide](../docker-config-wizards.md) for all options.

## Complete host configuration

Add this mapping to the existing `docker` dictionary in `group_data/@local.py`. Values below show supported options and defaults; keep other service entries intact.

```python
docker = {
    "portainer": {
        "image": "portainer/portainer-ce:lts",  # Container image/tag; pin a version for reproducible upgrades.
        "port": 9000,  # Host web interface port.
    },
}
```

## Encrypted secrets

Store this object at `hosts.<inventory-host>.docker.portainer` in `secrets.json.gpg`. Replace placeholders; never commit live credentials.

```json
{}
```

No deployment secrets are consumed by this task; configure application accounts through its UI.

## Operations and maintenance

- Add or remove only this service key under `docker`; retirement retains application data.
- Persistent state stays under `~/.docker/portainer/` on host-directory bind mounts. Back up the entire service directory and encrypted vault; use consistent database dumps where applicable.
- Status: `systemctl --user status portainer.service`; logs: `journalctl --user -u portainer.service`.
- Containers: `docker compose -f ~/.docker/portainer/docker-compose.yml ps`.
- Review upstream release notes before upgrades or database migrations. Back up first and test restores periodically.
- Publish web interfaces through a trusted HTTPS reverse proxy or VPN; do not expose internal database/cache ports.

See [Docker lifecycle](../docker.md) and [Secrets management](../secrets.md).
