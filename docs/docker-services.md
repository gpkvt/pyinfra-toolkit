# Docker service reference

This page is the operator guide for each service dispatched by `tasks/docker_container.py`. It explains what each application does, how to enable it, which options belong in the ignored `group_data/@local.py`, which credentials belong in the encrypted vault, and where its state lives.

For a service-specific Compose definition, inspect `tasks/docker/<service>.py`, `helpers/docker_service_config.py` and `templates/docker/<service>/`. The checked-in `group_data/@local.py.example` is the authoritative commented configuration example; the real `@local.py` is machine-specific and must not be committed.

## Common configuration model

Enable a service by adding its mapping under `docker` in `group_data/@local.py` (or a shared group data file when the same settings intentionally apply to several hosts):

```python
docker = {
    "miniflux": {
        "postgres_version": 12,
        "port": 8080,
    },
}
```

The example above is illustrative: use the PostgreSQL major version intended for the deployment and keep it consistent with the existing database data. Every option in `@local.py.example` has an inline comment describing its purpose. Service settings are non-secret configuration: image tags, ports, domains, feature toggles and public integration settings.

Use the [Docker service configuration wizards](docker-config-wizards.md) to interactively populate public options and the supported encrypted values; preview is the default and `--write` is required to persist. Credentials are stored separately in `secrets.json.gpg`, scoped under `hosts.<inventory-host>.docker.<service>` (or under `shared.docker.<service>` only when the same secret is intentionally shared). Edit the encrypted file with `gpg-vault edit`; do not put passwords, API keys, signing keys, tokens or private keys in `@local.py`, Compose templates or tracked files. See [Secrets](secrets.md) for vault management and [Docker configuration examples](docker-examples.md) for complete examples.

To generate the encrypted JSON entries for a service, run its wizard from the repository root with `--write` (omit `--write` to preview first). For example:

```bash
./scripts/docker/nextcloud.py
./scripts/docker/nextcloud.py --write --show-secrets
```

The same command pattern is available for every service with wizard-managed secrets:

```bash
./scripts/docker/appflowy.py --write --show-secrets
./scripts/docker/firefly-iii.py --write --show-secrets
./scripts/docker/huginn.py --write --show-secrets
./scripts/docker/linkwarden.py --write --show-secrets
./scripts/docker/mdmesh.py --write --show-secrets
./scripts/docker/miniflux.py --write --show-secrets
./scripts/docker/nextcloud.py --write --show-secrets
./scripts/docker/paperless.py --write --show-secrets
./scripts/docker/snipe-it.py --write --show-secrets
./scripts/docker/timetagger.py --write --show-secrets
./scripts/docker/vaultwarden.py --write --show-secrets
./scripts/docker/homepage.py --write --show-secrets
```

Each wizard prompts for service settings and secrets, generates supported random values, validates service-specific formats, and writes the JSON directly into `secrets.json.gpg` under the selected host's `docker.<service>` scope. With `--show-secrets`, each command prints only newly generated or entered values after a successful encrypted write; existing values accepted unchanged are not printed. This is opt-in and requires a terminal so credentials cannot be redirected accidentally. Terminal scrollback and session recording may still retain them. Without that flag, credentials are never printed. The wizard never creates a plaintext secrets JSON file. The default run is read-only preview; `--write` still requires typing the exact service name to confirm. Use `--host NAME`, `--config PATH` and `--vault PATH` when the defaults do not match the target inventory host or file locations. External API keys that must be issued by another application are prompted for; the wizard cannot generate those.

Per-service hostname, Caddy and certificate discovery can be overridden with `hostname`, `caddy`, `caddy_replace` and `dehydrated`; see [consolidated Docker endpoints](docker.md#consolidated-docker-endpoints). Sablier behavior can be overridden per service with `sablier` where supported. A service key is an opt-in deployment gate. Removing a key retires its managed Compose project and user systemd unit, but **does not delete its data directory**. An empty `docker = {}` mapping retires all previously managed application services. See [Docker deployment and lifecycle](docker.md#removing-configured-services) before removing or renaming keys.

## Shared lifecycle and maintenance

- **Compose and systemd:** Each project is rendered to `~/.docker/<service>/docker-compose.yml`; the corresponding user unit is `~/.config/systemd/user/<service>.service`. The shared helper compares rendered configuration and container state before reconciling. An unchanged deployment should not rewrite files, pull images or restart services.
- **Image updates:** The common deployment helper checks registry digests and reconciles an image when an update is detected. For predictable rollbacks, set explicit image tags (or digests) where the service exposes an `image` option. Database major-version changes are migrations, not routine image updates; take and verify a database backup and follow the upstream migration guide first.
- **Application upgrades:** Updating a container image does not necessarily perform application-specific migrations, plugin upgrades or schema maintenance. Read the upstream release notes before changing a major version and complete any required in-app steps.
- **Backups:** Back up the entire service directory under `~/.docker/<service>/`, including database directories and application uploads/configuration. For databases, prefer a database-consistent dump or a documented quiesced backup in addition to filesystem backups. Keep the encrypted vault backed up separately; a data backup without its credentials may not be restorable. Test restores periodically.
- **Logs and status:** Use `systemctl --user status <service>`, `journalctl --user -u <service>` and `docker compose -f ~/.docker/<service>/docker-compose.yml ps` / `logs` as the configured deployment user. Do not paste logs containing tokens, session data or personal information into public reports.
- **Reverse proxy and network:** Web endpoints normally bind to loopback and should be published through the configured trusted HTTPS reverse proxy or a VPN. Review the service's entry below for host-network services and additional public ports. Do not open firewall ports merely because a container exposes them internally.
- **Sablier:** On-demand startup is optional and configured globally with `docker_sablier` or per service with `docker.<service>.sablier`. Services that must remain available for background jobs, device check-ins or network infrastructure should not be paused/stopped. **Sablier is disabled only for MDMesh itself**; the global setting and Sablier support for other eligible services are unaffected.
- **Retirement:** Removing a service key stops/removes only the pyinfra-managed Compose containers and generated unit. The host data directory, Compose file and private `.env` are retained. Archive or delete data manually only after a separately reviewed backup and retention decision.

## Service sites

Each application has its own operator page with its purpose, complete host configuration, encrypted secret JSON, secret-generation commands where applicable, persistent paths and maintenance guidance.

- [AdGuard Home](docker/adguard_home.md)
- [AppFlowy](docker/appflowy.md)
- [Firefly III](docker/firefly-iii.md)
- [Forgejo](docker/forgejo.md)
- [Grav](docker/grav.md)
- [Home Assistant](docker/homeassistant.md)
- [Homepage](docker/homepage.md)
- [Huginn](docker/huginn.md)
- [Linkwarden](docker/linkwarden.md)
- [MDMesh](docker/mdmesh.md)
- [Miniflux](docker/miniflux.md)
- [Nextcloud + ONLYOFFICE](docker/nextcloud.md)
- [NocoDB](docker/nocodb.md)
- [Paperless-ngx](docker/paperless.md)
- [Portainer](docker/portainer.md)
- [Snipe-IT](docker/snipe-it.md)
- [TasmoAdmin](docker/tasmoadmin.md)
- [TimeTagger](docker/timetagger.md)
- [Vaultwarden](docker/vaultwarden.md)
- [Wallabag](docker/wallabag.md)
- [WG-Easy](docker/wg-easy.md)

## Shared lifecycle and maintenance

- Compose projects live under `~/.docker/<service>/`; user systemd units live under `~/.config/systemd/user/`.
- An unchanged deployment should not rewrite files, pull images or restart services.
- Review upstream release notes before changing image tags. Database major-version changes require a migration and a verified backup.
- Back up the entire service directory and encrypted vault. Use database-consistent dumps where applicable and test restores periodically.
- Use `systemctl --user status <service>.service`, `journalctl --user -u <service>.service` and `docker compose -f ~/.docker/<service>/docker-compose.yml ps` for operations.
- Web interfaces should normally be published through a trusted HTTPS reverse proxy or VPN. Review host-network and public UDP exceptions on the individual service page.
- Sablier is optional; keep background jobs, device check-ins and network infrastructure available. **Only MDMesh itself is excluded from Sablier**; other eligible services can still use the global or per-service setting.
- Removing a service key retires only pyinfra-managed containers and generated units. Data directories, Compose files and private `.env` files are retained.

## Related references

- [Docker deployment, service lifecycle, storage and Sablier](docker.md)
- [Docker configuration examples](docker-examples.md)
- [Configuration reference](configuration.md)
- [Encrypted secrets and vault operations](secrets.md)
- [Task reference: Docker services](tasks.md#docker-services)
