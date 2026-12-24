# Grav

**Purpose:** Flat-file content management system for websites.

**Enable and configure:** Add `docker.grav`. Options: `image` (default `getgrav/grav:1.7`), `port` (8080), `channel` (`"stable"`), `setup` (`True`), `scheduler` (`True`) and `fix_permissions` (`True`).

**Secrets:** No deployment secret is required. Manage Grav administrator accounts and plugin credentials inside Grav; store any external integration credentials in the vault rather than inventory.

**Optional configuration and integrations:** The setup, scheduler and permission-repair flags control upstream image startup behavior. Disable automatic permission repair only when you have a deliberate ownership policy and understand the image's expectations.

**Persistent data:** `~/.docker/grav/data/` (container-managed `www-data` ownership).

**Maintenance:** Back up the full data directory, including user content, themes, plugins and configuration. Grav is file-based, so restore the complete directory as a consistent unit. Review plugin compatibility before image upgrades.

## Populate with the service wizard

Run `./scripts/docker/grav.py` for an interactive preview. Add `--write` to
persist the reviewed host configuration and supported encrypted secrets. The
wizard retains existing values by default and never prints generated secrets.
See the [wizard guide](../docker-config-wizards.md) for all options.

## Complete host configuration

Add this mapping to the existing `docker` dictionary in `group_data/@local.py`. All supported task options and defaults are listed below. Keep unrelated service entries intact.

```python
docker = {
    "grav": {
        "image": "getgrav/grav:1.7",  # Container image/tag; pin a version for reproducible upgrades.
        "port": 8080,  # Host web interface port.
        "channel": "stable",  # Grav release channel.
        "setup": True,  # Run the image's initial setup behavior.
        "scheduler": True,  # Enable the Grav scheduler.
        "fix_permissions": True,  # Allow the image to repair content permissions.
    },
}
```

## Encrypted secrets

Store the following object under `hosts.<inventory-host>.docker.grav` in `secrets.json.gpg`. Replace all placeholders; never commit live credentials.

```json
{}
```

This task does not consume deployment secrets from the vault. Configure administrator accounts and optional credentials through the application's own UI.

## Operations and maintenance

- Enable or retire this service by adding or removing only its key under `docker`. Retirement preserves its data.
- Persistent state belongs under `~/.docker/grav/` and uses host-directory bind mounts. Back up the entire service directory and encrypted vault; use consistent database dumps for database-backed services.
- Check status with `systemctl --user status grav.service` and logs with `journalctl --user -u grav.service`.
- Inspect containers with `docker compose -f ~/.docker/grav/docker-compose.yml ps`.
- Review upstream release notes before upgrades or database migrations. Back up first and test restores periodically.
- Publish web interfaces through a trusted HTTPS reverse proxy or VPN; do not expose internal database/cache ports.

See [Docker lifecycle](../docker.md) and [Secrets management](../secrets.md).
