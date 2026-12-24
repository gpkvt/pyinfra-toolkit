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

Credentials are stored separately in `secrets.json.gpg`, scoped under `hosts.<inventory-host>.docker.<service>` (or under `shared.docker.<service>` only when the same secret is intentionally shared). Edit the encrypted file with `gpg-vault edit`; do not put passwords, API keys, signing keys, tokens or private keys in `@local.py`, Compose templates or tracked files. See [Secrets](secrets.md) for vault management and [Docker configuration examples](docker-examples.md) for complete examples.

Per-service hostname, Caddy and certificate discovery can be overridden with `hostname`, `caddy`, `caddy_replace` and `dehydrated`; see [consolidated Docker endpoints](docker.md#consolidated-docker-endpoints). Sablier behavior can be overridden per service with `sablier` where supported. A service key is an opt-in deployment gate. Removing a key retires its managed Compose project and user systemd unit, but **does not delete its data directory**. An empty `docker = {}` mapping retires all previously managed application services. See [Docker deployment and lifecycle](docker.md#removing-configured-services) before removing or renaming keys.

## Shared lifecycle and maintenance

- **Compose and systemd:** Each project is rendered to `~/.docker/<service>/docker-compose.yml`; the corresponding user unit is `~/.config/systemd/user/<service>.service`. The shared helper compares rendered configuration and container state before reconciling. An unchanged deployment should not rewrite files, pull images or restart services.
- **Image updates:** The common deployment helper checks registry digests and reconciles an image when an update is detected. For predictable rollbacks, set explicit image tags (or digests) where the service exposes an `image` option. Database major-version changes are migrations, not routine image updates; take and verify a database backup and follow the upstream migration guide first.
- **Application upgrades:** Updating a container image does not necessarily perform application-specific migrations, plugin upgrades or schema maintenance. Read the upstream release notes before changing a major version and complete any required in-app steps.
- **Backups:** Back up the entire service directory under `~/.docker/<service>/`, including database directories and application uploads/configuration. For databases, prefer a database-consistent dump or a documented quiesced backup in addition to filesystem backups. Keep the encrypted vault backed up separately; a data backup without its credentials may not be restorable. Test restores periodically.
- **Logs and status:** Use `systemctl --user status <service>`, `journalctl --user -u <service>` and `docker compose -f ~/.docker/<service>/docker-compose.yml ps` / `logs` as the configured deployment user. Do not paste logs containing tokens, session data or personal information into public reports.
- **Reverse proxy and network:** Web endpoints normally bind to loopback and should be published through the configured trusted HTTPS reverse proxy or a VPN. Review the service's entry below for host-network services and additional public ports. Do not open firewall ports merely because a container exposes them internally.
- **Sablier:** On-demand startup is optional and configured globally with `docker_sablier` or per service with `docker.<service>.sablier`. Services that must remain available for background jobs, device check-ins or network infrastructure should not be paused/stopped. MDMesh explicitly disables Sablier.
- **Retirement:** Removing a service key stops/removes only the pyinfra-managed Compose containers and generated unit. The host data directory, Compose file and private `.env` are retained. Archive or delete data manually only after a separately reviewed backup and retention decision.

## Service catalog

### AdGuard Home {#adguard_home}

**Purpose:** Network-wide DNS resolver, filtering and DNS rewrites for LAN and WireGuard clients.

**Enable and configure:** Add `docker.adguard_home = {}`. Optional `image` defaults to `adguard/adguardhome:v0.107.80`; `web_port` defaults to `3000`. It uses host networking so DNS listens directly on TCP/UDP 53. The task reconciles the web UI address to `127.0.0.1:<web_port>` after initial setup.

**Secrets:** No deployment secret is required. DNS allowlists, upstream resolvers, filters and administrator credentials are configured in AdGuard Home itself and persisted in its configuration directory; they are not generated from inventory.

**Optional configuration and integrations:** Configure DNS rewrites and upstreams in the AdGuard UI. If remote clients need DNS, create narrowly scoped firewall rules and client access policies. Do not expose an unrestricted recursive resolver to the Internet.

**Persistent data:** `~/.docker/adguard_home/conf/` and `~/.docker/adguard_home/work/`.

**Maintenance:** Back up both directories, especially `conf/AdGuardHome.yaml`. Review upstream release notes before changing the image tag. Host networking means port 53 and the setup/UI ports must be checked against existing host listeners.

### AppFlowy {#appflowy}

**Purpose:** Self-hosted collaborative workspace and knowledge platform. The deployed stack includes Cloud, GoTrue, PostgreSQL/pgvector, Redis, MinIO, AI, Worker, Search, Web, Admin and Nginx components.

**Enable and configure:** Add `docker.appflowy`. Options: `port` (default `8026`), `domain` (default `appflowy.21x9.org`), `admin_email` (initial administrator email; default `admin@appflowy.21x9.org`) and `app_services` (Compose services to start; defaults to `["nginx"]`). Nginx binds to loopback; configure the existing reverse proxy for the public hostname.

**Required secrets:** `secrets.docker.appflowy.postgres_password`, `admin_password`, `jwt_secret`, `minio_access_key` and `minio_secret_key`. The task validates URL-safe values: PostgreSQL password and JWT secret are at least 32 characters, administrator password at least 16, MinIO access key exactly 20 and MinIO secret key at least 32. These values are embedded in connection URLs or service authentication. The rendered `.env` is written with mode `0600`; secret values are not included in Compose diffs. Change the initial administrator password after first sign-in.

**Optional configuration and integrations:** Configure external DNS and HTTPS for the chosen domain. Review AppFlowy's commercial self-hosted license before deployment. Redis queue data is ephemeral; pending queue state may not survive Redis replacement. Homepage receives a normal link only, not an authenticated widget/exporter.

**Persistent data:** `~/.docker/appflowy/postgres/`, `minio/`, `search/`, plus the private `.env` and generated `nginx.conf` under `~/.docker/appflowy/`. Redis is intentionally not persisted.

**Maintenance:** Back up PostgreSQL, MinIO and Search state together with the private environment file. Treat Redis as transient. Follow AppFlowy's release and migration guidance before changing the stack version.

### Firefly III {#firefly-iii}

**Purpose:** Personal finance manager with MariaDB, scheduled cron jobs and an optional FinTS importer UI.

**Enable and configure:** Add `docker["firefly-iii"]`. Options: `image` (default `fireflyiii/core:latest`), `port` (8023), `domain` (`firefly.21x9.org`), `fints_image` (default `docker.io/benkl/firefly-iii-fints-importer:latest`), `fints_port` (8024), `fints_domain` (`fints.21x9.org`), `fints_patch_tan` (default `True`) and `fints_bank_sync` (default `"off"`). The FinTS importer is a separate interface and should be protected at least as carefully as the finance application.

**Required secrets:** `database_password`, `mysql_root_password`, `app_key` and `cron_token` under `secrets.docker.firefly-iii`. The cron token must be exactly 32 characters. Use a Laravel-compatible application key; never replace the key casually after data has been created.

**Optional configuration and integrations:** The default TAN polling workaround applies a narrowly matched patch to the upstream importer source after deployment; set `fints_patch_tan = False` to stop applying it (recreating the container restores upstream source). `fints_bank_sync` supports `"off"`, `"booked"` and `"effective"`; the latter modes implement a specialized provisional transaction/balance workflow and are documented in the detailed [Firefly III integration notes](docker.md#service-configuration-and-operational-notes). Enable only after reviewing its balance semantics and confirming the bank supplies the required provisional net amount.

**Persistent data:** `~/.docker/firefly-iii/database/`, `upload/` and `fints/`; private environment file and Compose configuration also live in the service directory.

**Maintenance:** Back up the MariaDB database, uploads and FinTS importer configuration. Do not delete the importer directory to troubleshoot authentication; it contains bank connection configuration. Run imports only after reviewing the upstream importer release and the repository's documented patch behavior.

### Forgejo {#forgejo}

**Purpose:** Self-hosted Git forge for repositories, issues, pull requests and CI integrations.

**Enable and configure:** Add `docker.forgejo`. Options: `image` (default `codeberg.org/forgejo/forgejo:17`), `port` (8027), `ssh_port` (2222), `ssh_server` (default `False`) and `domain` (default `forgejo.21x9.org`). The HTTP interface is loopback-bound. The SSH host port is published for Git transport; the container SSH server option is separately configurable.

**Secrets:** No mandatory deployment secret is injected by this task. Create and manage administrator credentials, OAuth secrets, runner tokens and application secrets through Forgejo's supported UI/configuration. Do not put these in `@local.py`.

**Optional configuration and integrations:** Set the public hostname and reverse-proxy URL consistently. Enable the container SSH server only if you intend to use it; verify advertised clone URLs and firewall policy after changing SSH settings.

**Persistent data:** `~/.docker/forgejo/data/`.

**Maintenance:** Back up the complete data directory and any external runner configuration. Before upgrading across major Forgejo releases, read the release notes and backup/restore guidance. Keep SSH host keys and repository data together in backups.

### Grav {#grav}

**Purpose:** Flat-file content management system for websites.

**Enable and configure:** Add `docker.grav`. Options: `image` (default `getgrav/grav:1.7`), `port` (8080), `channel` (`"stable"`), `setup` (`True`), `scheduler` (`True`) and `fix_permissions` (`True`).

**Secrets:** No deployment secret is required. Manage Grav administrator accounts and plugin credentials inside Grav; store any external integration credentials in the vault rather than inventory.

**Optional configuration and integrations:** The setup, scheduler and permission-repair flags control upstream image startup behavior. Disable automatic permission repair only when you have a deliberate ownership policy and understand the image's expectations.

**Persistent data:** `~/.docker/grav/data/` (container-managed `www-data` ownership).

**Maintenance:** Back up the full data directory, including user content, themes, plugins and configuration. Grav is file-based, so restore the complete directory as a consistent unit. Review plugin compatibility before image upgrades.

### Home Assistant {#homeassistant}

**Purpose:** Home automation platform for integrations, devices, dashboards and automations.

**Enable and configure:** Add `docker.homeassistant = {}`. Optional `image` defaults to `ghcr.io/home-assistant/home-assistant:stable`. It uses host networking for LAN discovery and listens on TCP 8123; this is not a loopback-only published port.

**Secrets:** No deployment secret is required. Integration tokens, passwords and other credentials are stored in Home Assistant's own configuration and should be protected by the host directory's permissions and backups.

**Optional configuration and integrations:** Hardware integrations that require USB, D-Bus or other host devices need additional explicit host configuration; this task does not grant those devices automatically. Review firewall access to TCP 8123 and restrict it to trusted networks. Home Assistant is intentionally outside Sablier so automations remain available independently of UI visits.

**Persistent data:** `~/.docker/homeassistant/config/`.

**Maintenance:** Back up the complete configuration directory, including `configuration.yaml`, `.storage`, database and secrets. For upgrades, read Home Assistant breaking changes and integration notices; do not jump across multiple major releases without checking migrations.

### Homepage {#homepage}

**Purpose:** Customizable start page/dashboard aggregating links, service status and optional widgets.

**Enable and configure:** Add `docker.homepage`. Options: `image` (default `ghcr.io/gethomepage/homepage:latest`), `port` (8020), `domain` (`homepage.21x9.org`), plus optional `settings`, `services`, `bookmarks`, `widgets`, `docker`, `kubernetes`, `proxmox`, `environment` and `glances` mappings. Use `environment` only for non-secret defaults; encrypted `secrets.docker.homepage.environment` values override them. These are rendered into separate YAML files under `config/`. Glances can optionally be deployed as a host system service when its configuration is present.

**Secrets:** Optional API keys and widget credentials belong under `secrets.docker.homepage.environment`. Encrypted values override matching public environment values. Do not put API tokens in widget YAML or service definitions. Homepage does not receive Docker socket access from this task.

**Optional configuration and integrations:** Linkwarden bookmark synchronization can reuse the encrypted Linkwarden API credential. Custom icons/images are synchronized additively, preserving local-only files. Keep the dashboard behind a trusted reverse proxy, VPN or Homepage authentication because widgets may display sensitive infrastructure information.

**Persistent data:** `~/.docker/homepage/config/`, `public/icons/` and `public/images/`.

**Maintenance:** Back up the config directory and private environment values. Keep API keys scoped read-only where possible and rotate them through the source service. Review widget compatibility after Homepage upgrades.

### Huginn {#huginn}

**Purpose:** Event-driven automation platform built from agents that monitor, transform and act on events; includes web and threaded worker services with PostgreSQL.

**Enable and configure:** Add `docker.huginn` and set the required public `domain`. Options: `image` (default `ghcr.io/huginn/huginn-single-process:latest`), `postgres_image` (default `postgres:16-alpine`), `port` (8028), `seed_username` (default `admin`) and `enable_smokescreen` (default `True`). The PostgreSQL major version is configurable; changing it requires a database migration, not merely an image pull.

**Required secrets:** `postgres_password`, `app_secret_token`, `seed_password` and `invitation_code` under `secrets.docker.huginn`. Values must be URL-safe single-line random strings; the app token must be at least 32 characters and the other values at least 16 characters. These secrets are needed before the service task can prepare deployment.

**Optional configuration and integrations:** Smokescreen is enabled by default to block outbound requests to private/link-local networks; disabling it changes the SSRF protection boundary. Review each agent's outbound destinations and credentials.

**Persistent data:** `~/.docker/huginn/postgres/` (PostgreSQL UID/GID 70:70); Compose and private environment files are in the same project directory.

**Maintenance:** Back up PostgreSQL with a consistent database dump and preserve the encrypted vault values. Export/review important agents before major upgrades. Pin both application and database images when reproducibility is required.

### Linkwarden {#linkwarden}

**Purpose:** Self-hosted bookmark and web-page archiving/reading service, backed by PostgreSQL and Meilisearch.

**Enable and configure:** Add `docker.linkwarden`. Options: `image` (default `ghcr.io/linkwarden/linkwarden:latest`), `port` (8021), `domain` (`linkwarden.21x9.org`) and `blacklist` (bookmark IDs excluded from Homepage bookmark synchronization).

**Required secrets:** `postgres_password`, `nextauth_secret` and `meili_master_key` under `secrets.docker.linkwarden`. The PostgreSQL password must be URL-safe. Keep all three stable; changing authentication or search keys can affect sessions and encrypted/indexed application state.

**Optional configuration and integrations:** Homepage bookmark synchronization is a separate opt-in workflow; use the encrypted Homepage/Linkwarden API credential and optional `blacklist` for exclusions. The service uses a public hostname for authentication callbacks, so keep the configured domain aligned with reverse-proxy HTTPS.

**Persistent data:** `~/.docker/linkwarden/postgres/`, `data/` and `meili/`.

**Maintenance:** Back up the PostgreSQL database and Linkwarden file storage together; include Meilisearch data if retaining the existing index is important (it can otherwise require reindexing). Preserve the vault keys across restore.

### MDMesh {#mdmesh}

**Purpose:** Self-hosted Android mobile-device management (MDM). It manages Android endpoints only; it is not a Linux endpoint manager.

**Enable and configure:** Add `docker.mdmesh` with a valid public `domain`; without the domain the task is skipped. Options: `version` (default `"latest"`, or pin a semantic version), `domain` (hostname only, no scheme or port), `port` (8030), `admin_email` (default `admin@<domain>`), `trusted_proxies` (default loopback CIDRs), `image_owner` and `github_repo`. The web edge binds to loopback and should be published through the existing Caddy HTTPS proxy.

**Required secrets:** `database_password`, `hash_secret` and `admin_password` under `secrets.docker.mdmesh`. Each must be at least 32 characters and must not contain quotes, backslashes or line breaks. Change the initial administrator password after first sign-in.

**Optional configuration and integrations:** Set `trusted_proxies` only to the actual reverse-proxy source CIDRs. The supervisor mounts the Docker socket and can control host containers; treat it as privileged. Sablier is forcibly disabled because device check-ins and enrollment need an always-available endpoint. The task resolves the latest stable GitHub release when `version = "latest"`; pin a semantic version for controlled upgrades.

**Persistent data:** `~/.docker/mdmesh/postgres/`, `server/`, `caddy/data/`, `caddy/config/`, `backups/` and bootstrap assets under `bootstrap/`.

**Maintenance:** Back up PostgreSQL and all runtime directories together. Bootstrap SQL is downloaded from the same tagged release as the images; seeding occurs only for a confirmed fresh database. Inconsistent databases fail closed and are never overwritten. Review release notes and pin versions before planned upgrades.

### Miniflux {#miniflux}

**Purpose:** Lightweight RSS/Atom feed reader with PostgreSQL.

**Enable and configure:** Add `docker.miniflux`. `postgres_version` is mandatory and must be a positive PostgreSQL major version; `port` defaults to 8080. Choose the database major version deliberately before the first deployment.

**Required secrets:** `postgres_password`, `admin_username` and `admin_password` under `secrets.docker.miniflux`. The PostgreSQL password must be URL-safe. Administrator identity is stored in the vault and injected through the private environment file.

**Optional configuration and integrations:** There are no additional task-managed integrations. Configure feeds, categories and application preferences in Miniflux itself.

**Persistent data:** PostgreSQL database state is stored at `~/.docker/miniflux/db/`.

**Maintenance:** Back up PostgreSQL with a consistent dump. Do not change `postgres_version` without following PostgreSQL's major-upgrade procedure. Keep administrator credentials stable through restores.

### Nextcloud with ONLYOFFICE {#nextcloud}

**Purpose:** Personal cloud for files, calendar, contacts and collaboration, with ONLYOFFICE Document Server for browser-based document editing. The stack includes PostgreSQL and Redis/Valkey-compatible cache.

**Enable and configure:** Add `docker.nextcloud`. Options: `image` (default `nextcloud:apache`), `postgres_image` (`postgres:17-alpine`), `onlyoffice_image` (`onlyoffice/documentserver:latest`), `port` (8029), `onlyoffice_port` (8090) and `domain` (default `cloud.example.com`). Route both interfaces through trusted HTTPS reverse-proxy hostnames as required; set the Nextcloud public domain consistently.

**Required secrets:** `postgres_password`, `admin_user`, `admin_password` and `onlyoffice_jwt_secret` under `secrets.docker.nextcloud`. Use strong random values and keep the JWT secret identical in both sides of the ONLYOFFICE integration.

**Optional configuration and integrations:** The ONLYOFFICE connector must be installed/enabled in Nextcloud and configured with the Document Server URL and matching JWT secret after deployment; the Compose task does not complete this one-time application setup automatically. Redis cache storage is ephemeral.

**Persistent data:** `~/.docker/nextcloud/postgres/` and `data/`; Redis cache is not persisted.

**Maintenance:** Back up PostgreSQL and the complete Nextcloud data directory together. Use Nextcloud's maintenance mode or another documented consistent backup procedure. Follow Nextcloud upgrade paths and app compatibility requirements; upgrade ONLYOFFICE separately and verify connector compatibility.

### NocoDB {#nocodb}

**Purpose:** No-code database interface for creating applications and collaborating on structured data.

**Enable and configure:** Add `docker.nocodb`. Options: `image` (default `nocodb/nocodb:latest`), `port` (8019) and `domain` (default `https://nocodb.21x9.org`; include the scheme).

**Secrets:** No deployment secret is currently injected by the task. Configure NocoDB user accounts, database connection credentials and integration tokens in the application; keep external credentials in the vault if referenced by other managed tasks.

**Optional configuration and integrations:** Configure external database connections in the NocoDB UI. Ensure the public URL and reverse-proxy URL agree, especially for redirects and callbacks.

**Persistent data:** `~/.docker/nocodb/data/`.

**Maintenance:** Back up the data directory and any external databases that NocoDB connects to (those databases are not backed up by this service). Review upstream migration notes before upgrades.

### Paperless-ngx {#paperless}

**Purpose:** Document management and OCR platform, with PostgreSQL, Valkey, Gotenberg and Tika supporting services.

**Enable and configure:** Add `docker.paperless`. Options: `image` (default `ghcr.io/paperless-ngx/paperless-ngx:latest`), `port` (8022), `domain` (`paperless.21x9.org`), `uid` and `gid` (both default to 1000). Set UID/GID to the host account that should own imported and stored documents. The task creates `~/Paperless` as a symlink to the consume directory.

**Required secrets:** `postgres_password` and `secret_key` under `secrets.docker.paperless`. Use a strong persistent secret key; changing it can invalidate sessions and other cryptographic state.

**Optional configuration and integrations:** Drop documents into `~/Paperless` (the symlink to `consume/`) for import. Configure OCR languages and application settings in Paperless. The task uses the configured host timezone.

**Persistent data:** `~/.docker/paperless/postgres/`, `data/`, `media/`, `consume/` and `export/`.

**Maintenance:** Back up database, data, media, consume and export directories. Keep the UID/GID consistent across restores. Use Paperless's documented backup/restore procedure and avoid modifying files while an import is processing.

### Portainer {#portainer}

**Purpose:** Web UI for administering Docker containers, images, networks and related resources.

**Enable and configure:** Add `docker.portainer`. Options: `image` (default `portainer/portainer-ce:lts`) and `port` (9000).

**Secrets:** No deployment secret is injected. Set up the Portainer administrator account during first-run onboarding and manage credentials through Portainer.

**Optional configuration and integrations:** Portainer mounts the Docker socket and therefore has administrative control over the Docker host. Keep it restricted to loopback behind a trusted authenticated reverse proxy or VPN; do not expose it directly to the Internet.

**Persistent data:** `~/.docker/portainer/data/`.

**Maintenance:** Back up the data directory and preserve Portainer's encryption key/configuration if separately configured. Treat Portainer upgrades as privileged host-management changes and review release notes before applying them.

### Snipe-IT {#snipe-it}

**Purpose:** IT asset management for hardware, software, accessories, licenses and assignments; uses MariaDB.

**Enable and configure:** Add `docker["snipe-it"]`. Options: `image` (default `snipe/snipe-it:latest`), `port` (8025), `domain` (`snipeit.21x9.org`) and timezone from the host's `timezone` setting.

**Required secrets:** `database_password`, `mysql_root_password` and `app_key` under `secrets.docker.snipe-it`. Generate a Laravel-compatible application key and retain it across upgrades/restores.

**Optional configuration and integrations:** Set the public hostname and HTTPS reverse-proxy route to match `domain`. Configure mail, LDAP and other application integrations in Snipe-IT itself; their credentials must not be committed to host data.

**Persistent data:** `~/.docker/snipe-it/database/` and `storage/`.

**Maintenance:** Back up MariaDB and Snipe-IT storage together. Follow the upstream upgrade and migration instructions, and preserve the application key and database credentials when restoring.

### TasmoAdmin {#tasmoadmin}

**Purpose:** Web-based administration interface for Tasmota-based smart devices.

**Enable and configure:** Add `docker.tasmoadmin`. Options: `image` (default `ghcr.io/tasmoadmin/tasmoadmin:latest`) and `port` (8016).

**Secrets:** No deployment secret is injected. Device addresses and authentication details are configured in TasmoAdmin and stored in its persistent data.

**Optional configuration and integrations:** Ensure the host can reach the Tasmota devices on the relevant LAN/VLAN. Do not expose the administration UI to untrusted networks.

**Persistent data:** `~/.docker/tasmoadmin/data/`.

**Maintenance:** Back up the data directory, including device inventory and application settings. Verify device reachability and application compatibility after upgrades.

### TimeTagger {#timetagger}

**Purpose:** Self-hosted time tracking and timesheet application.

**Enable and configure:** Add `docker.timetagger`. Options: `port` (8080) and `rfp_compatibility` (default `False`). The compatibility flag deploys a local launcher patch for a specific Firefox/Mullvad compatibility issue; it is opt-in.

**Required secret:** `secrets.docker.timetagger.credentials` must be a single-line `username:bcrypt-hash` value. It is written to `~/.docker/timetagger/.env` with mode `0600` and excluded from Compose diffs.

**Optional configuration and integrations:** Enable `rfp_compatibility` only when the affected browser compatibility behavior is needed. The patch is deployed as a separate helper file and triggers service reconciliation when changed.

**Persistent data:** `~/.docker/timetagger/` (application data and private `.env`).

**Maintenance:** Back up the application data directory and preserve the credential hash in the vault. If disabling the compatibility patch, recreate/reconcile the container as documented so the upstream launcher is restored.

### Vaultwarden {#vaultwarden}

**Purpose:** Lightweight Bitwarden-compatible password manager server.

**Enable and configure:** Add `docker.vaultwarden`. Options: `image` (default `vaultwarden/server:latest`), `port` (8018) and `domain` (default `https://vaultwarden.21x9.org`).

**Optional secret:** `secrets.docker.vaultwarden.admin_token` is an optional Argon2 PHC hash for the administrative interface. Generate it using the upstream container's `/vaultwarden hash` command. The plaintext admin token must never be stored in inventory or the vault in place of the hash.

**Optional configuration and integrations:** Public signups and invitations are disabled by default. Keep the service behind HTTPS and verify WebSocket support in the reverse proxy for client synchronization. Enable administrative access only when needed and protect the admin endpoint.

**Persistent data:** `~/.docker/vaultwarden/`.

**Maintenance:** Back up the complete data directory and preserve the encryption/configuration keys. Verify backup restores before upgrading; client compatibility and database migrations should be checked against upstream release notes.

### Wallabag {#wallabag}

**Purpose:** Read-it-later service for saving web articles and reading them later.

**Enable and configure:** Add `docker.wallabag`. Options: `image` (default `wallabag/wallabag:latest`), `port` (8017) and `domain` (default `https://wallabag.21x9.org`).

**Secrets:** No deployment secret is injected by the task. Configure the initial account and any OAuth/API integrations in Wallabag.

**Optional configuration and integrations:** Set the public HTTPS URL consistently with the reverse proxy. Browser/mobile clients can use the Wallabag application endpoints; restrict account creation and access according to the application's settings.

**Persistent data:** `~/.docker/wallabag/data/` and `images/` (host bind mounts).

**Maintenance:** Back up both data and images directories. Preserve the full application data set when restoring, and review upstream release notes before changing the image.

### WG-Easy {#wg-easy}

**Purpose:** Web-based management UI for WireGuard VPN peers and configuration.

**Enable and configure:** Add `docker["wg-easy"]`. Options: `image` (default `ghcr.io/wg-easy/wg-easy:15`) and `ui_port` (default 51821). The UI is loopback-bound; WireGuard listens on UDP 51820. WG-Easy v15 asks for the public endpoint during its initial setup wizard rather than using the legacy `WG_HOST` environment variable.

**Secrets:** No separate deployment secret is injected by this task. WG-Easy manages its own VPN keys and peer credentials in its persistent state. Protect access to the UI and the host data directory.

**Optional configuration and integrations:** Configure the public VPN endpoint and allowed client networks in the WG-Easy setup/UI. Open UDP 51820 only where VPN clients must connect; keep the management UI behind a trusted HTTPS reverse proxy or VPN. This service is distinct from the repository's host WireGuard interface configuration.

**Persistent data:** `~/.docker/wg-easy/`.

**Maintenance:** Back up the complete data directory, including server keys and peer configurations. Keep a secure offline copy of recovery material. After upgrades, verify existing peer profiles and client connectivity before removing old backups.

## Related references

- [Docker deployment, service lifecycle, storage and Sablier](docker.md)
- [Docker configuration examples](docker-examples.md)
- [Configuration reference](configuration.md)
- [Encrypted secrets and vault operations](secrets.md)
- [Task reference: Docker services](tasks.md#docker-services)
