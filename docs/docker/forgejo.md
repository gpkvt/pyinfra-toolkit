# Forgejo

**Purpose:** Self-hosted Git forge for repositories, issues, pull requests and CI integrations.

**Enable and configure:** Add `docker.forgejo`. Options: `image` (default `codeberg.org/forgejo/forgejo:17`), `port` (8027), `ssh_port` (2222), `ssh_server` (default `False`) and `domain` (default `forgejo.21x9.org`). The HTTP interface is loopback-bound. The SSH host port is published for Git transport; the container SSH server option is separately configurable.

**Secrets:** No mandatory deployment secret is injected by this task. Create and manage administrator credentials, OAuth secrets, runner tokens and application secrets through Forgejo's supported UI/configuration. Do not put these in `@local.py`.

**Optional configuration and integrations:** Set the public hostname and reverse-proxy URL consistently. Enable the container SSH server only if you intend to use it; verify advertised clone URLs and firewall policy after changing SSH settings.

**Persistent data:** `~/.docker/forgejo/data/`.

**Maintenance:** Back up the complete data directory and any external runner configuration. Before upgrading across major Forgejo releases, read the release notes and backup/restore guidance. Keep SSH host keys and repository data together in backups.

## Populate with the service wizard

Run `./scripts/docker/forgejo.py` for an interactive preview. Add `--write` to
persist the reviewed host configuration and supported encrypted secrets. The
wizard retains existing values by default and never prints generated secrets.
See the [wizard guide](../docker-config-wizards.md) for all options.

## Complete host configuration

Add this mapping to the existing `docker` dictionary in `group_data/@local.py`. All supported task options and defaults are listed below. Keep unrelated service entries intact.

```python
docker = {
    "forgejo": {
        "image": "codeberg.org/forgejo/forgejo:17",  # Container image/tag; pin a version for reproducible upgrades.
        "port": 8027,  # Host web interface port.
        "ssh_port": 2222,  # Host SSH port for Git transport.
        "ssh_server": False,  # Enable the Forgejo container SSH server.
        "domain": "forgejo.21x9.org",  # Public hostname or URL; align it with the reverse proxy and application URL.
    },
}
```

## Encrypted secrets

Store the following object under `hosts.<inventory-host>.docker.forgejo` in `secrets.json.gpg`. Replace all placeholders; never commit live credentials.

```json
{}
```

This task does not consume deployment secrets from the vault. Configure administrator accounts and optional credentials through the application's own UI.

## Operations and maintenance

- Enable or retire this service by adding or removing only its key under `docker`. Retirement preserves its data.
- Persistent state belongs under `~/.docker/forgejo/` and uses host-directory bind mounts. Back up the entire service directory and encrypted vault; use consistent database dumps for database-backed services.
- Check status with `systemctl --user status forgejo.service` and logs with `journalctl --user -u forgejo.service`.
- Inspect containers with `docker compose -f ~/.docker/forgejo/docker-compose.yml ps`.
- Review upstream release notes before upgrades or database migrations. Back up first and test restores periodically.
- Publish web interfaces through a trusted HTTPS reverse proxy or VPN; do not expose internal database/cache ports.

See [Docker lifecycle](../docker.md) and [Secrets management](../secrets.md).
