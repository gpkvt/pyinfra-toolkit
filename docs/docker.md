# Docker services

Deploy opt-in containerized applications through a shared Compose and systemd workflow. Persistent application data stays in the configured user's home directory.

- **~/.docker/:** Persistent host storage
- **127.0.0.1:** Default web binding where applicable
- **systemd:** User service lifecycle

## Service catalog

For purpose, per-service `@local.py` options, encrypted secrets, optional integrations, persistent paths and maintenance procedures, see the [Docker service reference](docker-services.md).

Open the [Docker configuration samples](docker-examples.md#applications) for a host-data example for each application.

The ports below are the documented defaults. Web interfaces generally bind to loopback and are intended to be published through the configured reverse proxy. AdGuard Home and Home Assistant use host networking. WG-Easy additionally publishes its WireGuard UDP endpoint. Default host ports are distinct across the listed services, including MinIO's API/console and Portainer. If a service was previously deployed with one of the old implicit defaults (Miniflux 8080, TimeTagger 8080 or Portainer 9000), the next deployment updates its Compose binding and generated Caddy route; explicit port overrides remain unchanged and persistent data is retained.

| Service | Default host endpoint | Persistent host data |
| --- | --- | --- |
| Grafana | `127.0.0.1:8031` | `grafana/data/` |
| Icinga 2 + Icinga Web 2 | Web `127.0.0.1:8032`, API `127.0.0.1:5665` | `icinga/icinga2/`, `icinga/icingaweb/`, `icinga/db/` |
| Munin | `127.0.0.1:8033` | `munin/data/`, `log/`, `config/`, `plugins/` |
| Mosquitto MQTT | `127.0.0.1:1883` | `mosquitto/config/`, `data/`, `log/` |
| DNSCrypt Proxy | TCP/UDP `127.0.0.1:5353` | Image-provided resolver config; no durable service data |
| Postfix relay | SMTP `127.0.0.1:1587` to container `:587` | `postfix/data/` |
| Prometheus | `127.0.0.1:9090` | `prometheus/config/`, `data/` |
| Redis | `127.0.0.1:6379` | `redis/data/` |
| RabbitMQ | AMQP `127.0.0.1:5672`, management `127.0.0.1:15672` | `rabbitmq/data/` |
| Huginn | `127.0.0.1:8028` | `huginn/postgres/` |
| Miniflux | `127.0.0.1:8081` | `miniflux/db/` |
| MinIO (Silo) | `127.0.0.1:9000` API, `127.0.0.1:9001` console | `minio/data/` |
| TimeTagger | `127.0.0.1:8082` | `timetagger/` |
| Grav | `127.0.0.1:8080` | `grav/data/` |
| Forgejo | Web `127.0.0.1:8027`, SSH `127.0.0.1:2222` | `forgejo/data/` |
| Portainer | `127.0.0.1:9002` | `portainer/data/` |
| TasmoAdmin | `127.0.0.1:8016` | `tasmoadmin/data/` |
| Wallabag | `127.0.0.1:8017` | `wallabag/data/`, `wallabag/images/` |
| Vaultwarden | `127.0.0.1:8018` | `vaultwarden/` |
| NocoDB | `127.0.0.1:8019` | `nocodb/data/` |
| Nextcloud + ONLYOFFICE | Nextcloud `127.0.0.1:8029`, ONLYOFFICE `127.0.0.1:8090` | `nextcloud/postgres/`, `data/` |
| Homepage | `127.0.0.1:8020` | `homepage/config/` |
| Linkwarden | `127.0.0.1:8021` | `linkwarden/postgres/`, `data/`, `meili/` |
| WG-Easy | UI `:51821`, WireGuard UDP `:51820` | `wg-easy/` |
| Paperless-ngx | `127.0.0.1:8022` | `paperless/postgres/`, `data/`, `media/`, `consume/`, `export/` |
| Firefly III | App `127.0.0.1:8023`, FinTS `:8024` | `firefly-iii/` |
| Snipe-IT | `127.0.0.1:8025` | `snipe-it/database/`, `storage/` |
| AppFlowy | `127.0.0.1:8026` | `appflowy/postgres/`, `minio/`, `search/` |
| MDMesh | `127.0.0.1:8030` | `mdmesh/postgres/`, `server/`, `caddy/`, `backups/` |
| Home Assistant | Host network, TCP `:8123` | `homeassistant/config/` |
| AdGuard Home | Host network; DNS TCP/UDP `:53`, setup `:3000` | `adguard_home/conf/`, `work/` |

All paths in the table are relative to `~/.docker/`. Services use host-directory bind mounts; Docker-managed named volumes are not used. Some supporting containers intentionally use ephemeral storage (for example, AppFlowy's Redis queue).

## Nextcloud with ONLYOFFICE

Enable with `docker = {"nextcloud": {}}`. The service deploys Nextcloud with PostgreSQL, Valkey-compatible Redis and ONLYOFFICE Document Server. Nextcloud binds to `127.0.0.1:8029`; ONLYOFFICE binds to `127.0.0.1:8090`. Route each through a trusted HTTPS reverse proxy before external use. Set `docker.nextcloud.domain` to the public Nextcloud hostname.

Required encrypted vault values under `hosts.<hostname>.docker.nextcloud`: `postgres_password`, `admin_user`, `admin_password` and `onlyoffice_jwt_secret`. Use strong random values. After deployment, install/enable the ONLYOFFICE connector in Nextcloud and configure its Document Server URL and matching JWT secret. The Compose task does not configure the Nextcloud app integration automatically.

Persistent host bind mounts are `~/.docker/nextcloud/postgres/` (PostgreSQL UID/GID 70) and `~/.docker/nextcloud/data/` (Nextcloud UID/GID 33). Redis/Valkey cache storage is ephemeral. Image overrides are `image`, `postgres_image` and `onlyoffice_image`; ports default to 8029 and 8090.

## Home Assistant

Add `"homeassistant": {}` to the host's `docker` mapping. The default image is `ghcr.io/home-assistant/home-assistant:stable`. Set `docker.homeassistant.image` to use another tag. Home Assistant stores its configuration and database in `~/.docker/homeassistant/config/`.

Open `http://<host>:8123` for onboarding. Host networking enables LAN discovery and exposes the UI directly on the host. Review existing listeners and allow TCP port 8123 only from trusted networks if a host firewall is enabled. Home Assistant stays outside Sablier so automations continue between UI visits. This setup uses standard container privileges and provides LAN discovery. Hardware integrations that require D-Bus or USB access need additional host configuration. See the [Home Assistant Container installation guide](https://www.home-assistant.io/installation/linux/).

## How deployment works

1. **Configure.** Add the service key below `docker` in host data. Secrets belong in the encrypted secrets file.
2. **Render.** Compose is written to `~/.docker/<service>/docker-compose.yml`; its user systemd unit is written under `~/.config/systemd/user/`.
3. **Reconcile.** Registry digests determine whether an image pull is necessary; updated images trigger service reconciliation.
4. **Operate.** systemd manages start, restart and stop. Registered assets can trigger a restart only when they actually change.

- Enable Docker services by setting `docker` to a truthy mapping. `tasks/docker.py` installs Docker and defines the shared deployment helper; `tasks/docker_container.py` dispatches configured service modules.
- Compose projects run as the configured user. Without Sablier, deployment uses `docker compose up -d`; with Sablier, it prepares containers using `docker compose up --no-start`.
- `stop_dependencies` controls whether stopping a systemd unit stops the complete Compose project or only its configured `app_services`.
- Image updates are digest-triggered, independently of configuration changes. Existing images are retained when a registry lookup is unavailable.
- Images use the newest version the application supports. Most follow a moving tag such as `latest`; an `image` option in host data replaces the default, so remove old explicit versions to receive updates.
- Service modules can register extra restart triggers for generated assets. Homepage, for example, is restarted when synchronized public icons change.
- The Compose dry-run comparison only treats planned **container** lifecycle changes as drift. Cosmetic network/image progress output does not restart an already-converged systemd service; real create/start/recreate actions still do.
- Sablier-managed containers may be deliberately paused, stopped or only created. They are not tested with a normal `docker compose up -d` planner (which would falsely start them); configuration changes, missing containers and Sablier label drift still trigger reconciliation.

### PostgreSQL major versions

PostgreSQL cannot open a database written by another major version. Huginn, Miniflux, Nextcloud and Paperless-ngx therefore keep the major version of an existing database and only receive its minor updates. New installations use PostgreSQL 18. A deployment stops if `postgres_image` or `postgres_version` names another major version than the existing database.

To move an existing database to PostgreSQL 18, run these commands on the target as the configured user. The example uses Nextcloud; the table lists the values for the other services.

| Service | Database user | Directory | Owner | Image |
| --- | --- | --- | --- | --- |
| Huginn | `huginn` | `postgres` | `70` | `postgres:18-alpine` |
| Miniflux | `miniflux` | `db` | `999` | `postgres:18` |
| Nextcloud | `nextcloud` | `postgres` | `70` | `postgres:18-alpine` |
| Paperless-ngx | `paperless` | `postgres` | `70` | `postgres:18-alpine` |

Stop the service and dump the database. Continue only if the dump ends with `PostgreSQL database cluster dump complete`. The dump contains private data.

```bash
cd ~/.docker/nextcloud
systemctl --user stop nextcloud
docker compose up -d --wait db
(umask 077; docker compose exec -T db pg_dumpall -U nextcloud > upgrade.sql)
tail -n 3 upgrade.sql
docker compose down
```

Keep the old database directory and load the dump into a new one. The message `role "nextcloud" already exists` is expected; any other error means the move failed.

```bash
sudo mv postgres postgres-old
sudo install -d -o 70 -g 70 -m 700 postgres
docker run -d --name pg-upgrade -e POSTGRES_USER=nextcloud -e POSTGRES_DB=postgres -e POSTGRES_PASSWORD="$(openssl rand -hex 16)" -e PGDATA=/var/lib/postgresql/data -v "$PWD/postgres:/var/lib/postgresql/data" postgres:18-alpine
until docker exec pg-upgrade pg_isready -h 127.0.0.1 -U nextcloud -d postgres; do sleep 1; done
docker exec -i pg-upgrade psql -q -U nextcloud -d postgres < upgrade.sql
docker stop pg-upgrade
docker rm pg-upgrade
```

Remove `postgres_image` or `postgres_version` from the host data and deploy the service. It then uses PostgreSQL 18. Check the application before you delete `postgres-old` and `upgrade.sql`. To go back, stop the service, restore `postgres-old` as `postgres` and deploy again.

### Removing configured services

Deleting a service key from `docker` stops and disables its previously deployed user systemd unit, removes its Compose containers and networks, and removes the obsolete unit. Cleanup also runs when `docker = {}`. Only units matching the generated pyinfra Compose unit format are considered; projects with conflicting container working-directory labels are rejected. Sablier-paused containers are unpaused before teardown. Services whose keys remain configured are not removed merely because prerequisites are missing.

The deployment output lists the actual removed container names (including dependencies) after successful teardown, and reports the retained project directory. Repeated deployments without retired services do not produce removal messages.

**Application data is retained.** Cleanup never removes `~/.docker/<service>/`, bind-mounted data, Compose files or `.env` files; it never uses volume removal, volume pruning, image pruning or recursive directory deletion. Re-adding a service key deploys it again using the retained directory. Review removed keys in a deployment preview and retain backups of application data.

## Storage and security

- **`~/.docker/<service>/`:** Compose files, environment files and persistent application data stay grouped per service.
- **Host bind mounts only:** Data is visible and backup-friendly on the host. No Docker-managed named volumes are used.
- **Encrypted secrets:** Passwords, API keys and signing secrets belong in `secrets.json.gpg`, not tracked host data.
- **Loopback by default:** Publish web interfaces through a trusted reverse proxy or VPN rather than exposing container ports publicly.

!!! warning "Before enabling a service"
    Check for existing listeners and reverse-proxy routes, configure strong secrets, and review the Compose template. Portainer, MDMesh's supervisor and other Docker-socket consumers can control the Docker host and must be treated as privileged components.

## Optional lifecycle integrations

### Sablier

Sablier can start or resume labelled application containers on demand. It is enabled separately with `docker_sablier.enabled`; the tracked example disables it. Dynamic mode serves a waiting page while a service starts. The default provider strategy is `pause`, which preserves memory usage while idle; `stop` releases memory but causes a cold start. Sablier and the Docker battery monitor are mutually exclusive.

### Docker Power

The optional battery monitor can stop configured containers to reduce power use. When Sablier is enabled, the monitor is disabled and containers it previously stopped are restored. See [Task reference](tasks.md#docker-services) for the task gates and implementation details.

## Service configuration and operational notes

The task reference explains Homepage widgets, Linkwarden bookmark synchronization, Caddy/Dehydrated integration, AdGuard setup, MDMesh bootstrap behavior, service secrets and per-service configuration.

??? info "Detailed service notes and integration configuration"
    **Service-specific notes**

    - **MDMesh runtime directories** are created only if missing, so container-managed ownership or permissions no longer create false changes on every pyinfra run.
    - **MDMesh** is an Android-only MDM (it does not manage Linux endpoints) and is optional: it is deployed only when `docker.mdmesh.domain` is configured; leave the key unset to skip it. It deploys the upstream PostgreSQL 14, server, web-edge and supervisor images at the resolved `docker.mdmesh.version` (defaults to `"latest"`; a semantic version can be pinned). The web edge binds only to `127.0.0.1:8030` by default; add the public hostname to `caddy_config`, for example `"mdm.example.com:443": {"reverse_proxy": "127.0.0.1:8030"}`, so the existing Caddy instance terminates HTTPS. Set `docker.mdmesh.domain` to the same hostname. All persistent data, including PostgreSQL, server state, Caddy state/configuration and supervisor backups, uses host bind mounts under `~/.docker/mdmesh/`; there are no Docker-managed named volumes. Store `database_password`, `hash_secret` and `admin_password` under `secrets.docker.mdmesh` in the encrypted secrets file; each must be at least 32 characters and must not contain quotes, backslashes or line breaks. The initial administrator is `admin_email` (default `admin@<domain>`) and must change the configured initial password at first sign-in. The task downloads the database seed and repair scripts from the same tagged MDMesh release, seeds only a fresh database, refuses an inconsistent database, and checks enrollment defaults before skipping the bootstrap operation on later runs. The supervisor mounts the Docker socket and can control host containers; treat it as a privileged component. Set `trusted_proxies` only to the actual CIDRs used by the existing reverse proxy. MDMesh's signed release/update mechanism is retained, but automatic updates are disabled; with `version: "latest"`, the task resolves the latest stable release on each deployment and reconciles the images and bootstrap assets together. Pin a semantic version when a fixed release is required. Sablier is forcibly disabled for MDMesh, even when the global integration or a per-service opt-in is enabled: Android devices need an always-available management endpoint, and Sablier's lazy-start preparation leaves its containers created but stopped.
    - **AppFlowy** deploys the current AppFlowy Self-Hosted Commercial Compose stack (Cloud, GoTrue, PostgreSQL/pgvector, Redis, MinIO-compatible storage (Silo), AI, Worker, Search, Web, Admin and Nginx). Nginx binds only to `127.0.0.1:8026` and Caddy publishes `appflowy.21x9.org`. PostgreSQL, MinIO and Search data use direct bind mounts under `~/.docker/appflowy/`; no Docker-managed named volumes are used. The task renders a private `~/.docker/appflowy/.env` (mode `0600`) from encrypted `secrets.docker.appflowy` values. Set `postgres_password`, `admin_password`, `jwt_secret`, `minio_access_key` and `minio_secret_key`; URL-interpolated secrets must use the documented URL-safe formats. Change the initial administrator password after first login. Cloud uses `APPFLOWY_REDIS_URI`, AI uses `AI_REDIS_URL`, Worker uses `APPFLOWY_WORKER_REDIS_URL`, and Search receives both `APPFLOWY_INDEXER_REDIS_URL` and `APPFLOWY_SEARCH_REDIS_URL`, mapped to the same Compose `redis` service endpoint rather than container-local `localhost`. Redis follows the upstream ephemeral configuration and has no persistent data mount or AOF; pending queue state may not survive Redis replacement. AppFlowy Self-Hosted Commercial is distributed under AppFlowy's commercial self-hosted license; review its terms before deployment. Homepage receives only a normal link, not an API widget or authenticated exporter.

    - **Paperless-ngx** runs with PostgreSQL, Valkey, Gotenberg and Tika. PostgreSQL data and Paperless data, media, consume and export directories are host bind mounts under `~/.docker/paperless/`; no Docker named volumes are used. The directories are created idempotently with PostgreSQL ownership `70:70` and Paperless ownership controlled by `docker.paperless.uid` / `gid` (defaults to `1000:1000`). Its web interface binds to `127.0.0.1:8022` and the supplied local Caddy configuration publishes `paperless.21x9.org`. Store `postgres_password` (URL-safe) and `secret_key` under `secrets.docker.paperless` in the encrypted secrets file. Generate a strong secret key and do not leave the example placeholders in place. The host import directory `~/Paperless` is a symlink to `~/.docker/paperless/consume`; place documents there to import them.

    - **Firefly III** runs with MariaDB, an Alpine cron container and the FinTS importer. The application binds to `127.0.0.1:8023` (`firefly.21x9.org`) and the importer UI to `127.0.0.1:8024` (`fints.21x9.org`). Database files, Firefly uploads and importer configurations are host bind mounts under `~/.docker/firefly-iii/`; no named volumes are used. Store `database_password`, `mysql_root_password`, `app_key` and the exactly 32-character `cron_token` under `secrets.docker.firefly-iii` in the encrypted secrets file. Use a Laravel-compatible application key (for example, a `base64:`-prefixed 32-byte key). The importer defaults to `docker.io/benkl/firefly-iii-fints-importer:latest`; override `docker.firefly-iii.fints_image` with a trusted image tag or digest when needed. A FinTS `Need to login (DialogInitialization)` error refers to the importer banking dialog, not the bank website session. Start a fresh import flow before considering an image change; do not delete stored bank configurations or bypass authentication checks. With the default image unchanged, this option does not change the rendered Compose configuration. By default, `docker.firefly-iii.fints_patch_tan` enables the local [upstream TAN polling fix #235](https://github.com/bnw/firefly-iii-fints-importer/pull/235). After Compose reconciliation, pyinfra copies the container source into a private temporary directory and replaces only the exact known vulnerable block; already fixed or unrecognized code is left alone. No custom image or container restart is required. Run deployment outside active imports; after externally recreating the container, rerun pyinfra before importing. **Rollback from the experimental pending-import and balance-reconciliation patches:** remove the obsolete inventory options `import_pending_transactions`, `fints_reconcile_balance` and `fints_auto_adjust_balance` (they are ignored by deployment). Deploy the rollback to update Compose and the TAN helper. Outside active imports, recreate only the `app` and `fints` services from their official images using `docker compose up -d --no-deps --force-recreate --pull never app fints` in `~/.docker/firefly-iii/`, then rerun deployment to reapply the TAN fix. This intentionally restarts those two services; existing database, uploads and bank configuration bind mounts are preserved. Previously imported or reconciliation transactions are not automatically removed; review them manually. Set `fints_patch_tan` to `False` to stop applying the workaround; this does not undo an existing patch (container recreation restores the image source). After first start, open its UI, set the Firefly III URL to `http://app:8080` from within the Compose network, and provide a Firefly III personal access token. The importer stores its bank connection configurations under `~/.docker/firefly-iii/fints/`. FinTS authentication data is sensitive; protect access to the importer hostname and host directory accordingly.

        **Bank snapshot extension (opt-in):** set `docker.firefly-iii.fints_bank_sync` to `"booked"` to fetch and preview provisional MT940/CAMT transactions, or `"effective"` to additionally maintain tagged provisional withdrawals and deposits. Both enabled modes use the bank-reported **Provisional net amount** directly as the final account balance (as reported by ING). The mode controls transaction imports only. This replaces the previous booked-mode balance target. Enable the extension only for banks that supply the full account balance in that field. The correction is the reported bank balance minus a fresh Firefly current-balance read after every booked and provisional submission, including provisional updates. Firefly excludes future-dated journals from its current balance. Provisional entries therefore use the original value date or Firefly's current date, whichever is earlier; the original bank date remains in the importer ownership record. An unchanged, still-reported provisional entry dated in the future is corrected in place before reading the balance. The correction updates the account's opening balance via Firefly's account API: new opening balance = existing opening balance + bank balance − post-import Firefly balance. The existing opening date is preserved; when no opening balance exists, use the account creation timestamp (or Firefly's current timestamp if unavailable). Zero removes only the opening-balance entry through Firefly's native account API. This intentionally shifts historical balances and is suitable only when the bank balance should override the calculated ledger balance. Unrelated scheduled transactions are not redated. Neither the booked balance nor available funds (which may include credit) are used or added in either enabled mode. The target is never calculated from transaction sums. A missing provisional net amount leaves the opening balance unchanged after transaction imports; there is no fallback to another bank field. `"off"` is the default. Switching from effective to booked removes only verified unmodified provisional transactions on the next successful import; switch to booked and complete an import before disabling the extension entirely. No synthetic correction transactions or new clearing accounts are created. Previously created clearing accounts remain available only for legacy provisional migration; previous balance corrections are preserved. Provisional transactions use their real counterparty and are tagged `fints-provisional`; they do not run rules until the booked transaction is imported. A confirmed unique matching booked transaction replaces the unmodified provisional entry even with incomplete provisional data. A unique non-placeholder bank reference suppresses a stale provisional copy of a booked transaction; without a reference, removal requires a unique exact financial and descriptive match. The reported final balance does not establish the completeness of the provisional list, even if it happens to equal its sum. Unmatched entries are retained for review; switching explicitly to booked mode removes verified unmodified provisional entries. Unmodified legacy provisional transfers still present in the bank snapshot are converted in place. Edited or ambiguous provisional entries are retained for review. Do not use any existing legacy clearing account for other transactions. The bank snapshot is obtained with HKSAL before closing the authenticated dialog, including additional TAN if required. The correction uses the actual post-import Firefly balance in integer cents, checks the account, currency and date, and verifies the result by reading it back. Booked and provisional import attempts finish before balance correction, with import results and balance synchronization reported independently. Explicit Firefly duplicate responses count as already imported when the referenced live group has the same account, currency, date and total amount; renamed counterparties and repeated duplicate messages do not prevent synchronization. The bank-reported balance has no expiration limit; timestamps are informational only. Failed/uncertain imports, unavailable provisional transaction data and retained unmatched entries are reported separately and do not veto correction when the selected bank balance is supplied. The provisional net amount is never compared to the retrieved transaction sum to authorize deletion; modified or unrecognized entries are retained. The importer still validates the selected account and currency and verifies the actual corrected balance. A failed balance write or verification is never reported as success. The completion page shows booked imported/duplicate/failed counts and provisional transaction counts, individual provisional import or already-imported status, confirmed created/unchanged/removed counts, the balance policy (`provisional-net-only`), transaction mode, selected Firefly account ID, exact bank target and its source, balance after import and before/after correction, warnings and the previous/new opening balance and date. The extension upgrades the exact previous bank snapshot patch in place on redeployment; unknown or manually modified upstream sources are refused. Complete the rollback container recreation first if older experimental patches were installed. No previously imported real transactions or legacy corrections are automatically removed. Run imports without concurrent manual changes to the selected account.


    - **Snipe-IT** runs with MariaDB and the official `snipe/snipe-it` image. Its database and application storage use direct host bind mounts from `~/.docker/snipe-it/database/` and `~/.docker/snipe-it/storage/`, respectively. The backing directories are prepared idempotently with MariaDB ownership `999:999` and Snipe-IT ownership `10000:50`. The application binds to `127.0.0.1:8025` and the supplied local Caddy hostname is `snipeit.21x9.org`. Store `database_password`, `mysql_root_password` and a generated Laravel `app_key` under `secrets.docker.snipe-it` in the encrypted secrets file. Generate the key with `docker compose run --rm app php artisan key:generate --show`; keep the same key for the lifetime of the installation.
    - **Huginn** runs the official single-process web image and a separate threaded worker alongside PostgreSQL. The database persists in a host bind mount at `~/.docker/huginn/postgres/` (owned by UID/GID `70:70`); no Docker-managed named volumes are used. The web endpoint binds only to `127.0.0.1:8028` by default (container port `3000`). Set `docker.huginn.domain` to the actual hostname, and add an HTTPS Caddy route such as `"huginn.example.com:443": {"reverse_proxy": "127.0.0.1:8028"}`. The four required encrypted secrets under `secrets.docker.huginn` are `postgres_password`, `app_secret_token`, `seed_password` and `invitation_code`; supply unique, long, URL-safe random values and keep them stable across redeployments. Secrets are written only to the private project `.env` with mode `0600`, not to the Compose template. Set `seed_username` to customize the initial login. The `enable_smokescreen` switch defaults to `true` to block agent HTTP(S) access to private/link-local networks, and must be disabled only for trusted environments requiring internal-service access. The database image can be overridden using `postgres_image`; major PostgreSQL upgrades need backup/dump and restore rather than switching an existing data directory to a newer image. Do not expose the loopback web port directly to untrusted users; protect the public hostname with HTTPS and appropriate authentication. Avoid `sablier` if scheduled agents must run continuously when nobody is visiting the web UI.
    - **Miniflux** uses a PostgreSQL companion container. Its database is persisted in `~/.docker/miniflux/db/`; administrator and database credentials are read from `secrets.docker.miniflux`.
    - **MinIO** provides S3-compatible object storage with [Silo](docker/minio.md), a maintained MinIO fork. Existing MinIO data is used unchanged. API and console publish only to loopback by default; object data persists in `~/.docker/minio/data/`. Store `root_user` and `root_password` under encrypted `secrets.docker.minio`; the shared helper renders them to a private mode-0600 `.env`, not Compose YAML. Use the setup wizard `scripts/docker/minio.py` for preview-first configuration. Do not expose the console or S3 API directly to untrusted networks without a deliberate proxy/authentication and firewall plan.
    - **TimeTagger** stores its data in `~/.docker/timetagger/`, mounted at the container's `/root/_timetagger` directory. Set `docker.timetagger.rfp_compatibility` to `True` to try the experimental Firefox/Mullvad compatibility patch described in [Configuration](configuration.md#timetagger-firefox-compatibility).
    - **Grav** persists the complete web application data directory in `~/.docker/grav/data/`. Its `setup`, `scheduler` and `fix_permissions` options are configurable.
    - **Forgejo** persists application data in `~/.docker/forgejo/data/`. Its web and SSH ports bind to loopback by default; the public domain is configurable. The HTTP host port defaults to `8027` while the container continues listening on `3000`. Override it with `docker.forgejo.port` if needed, and point the corresponding Caddy `reverse_proxy` to the same loopback host port (for example `127.0.0.1:8027`). Existing explicit `port: 3000` host settings are not migrated automatically; update that setting and the Caddy route together to resolve a conflict.
    - **Portainer** persists data in `~/.docker/portainer/data/` and mounts `/var/run/docker.sock`. Access to Portainer effectively grants administrative control over the Docker host; expose it only through a trusted, authenticated reverse proxy.
    - **TasmoAdmin** mounts `~/.docker/tasmoadmin/data/` at `/data/tasmoadmin`, matching its `TASMO_DATADIR` setting.
    - **Wallabag** uses SQLite and persists its database/application data and article images in the two host directories shown above. The directories are mounted into the container paths used by Wallabag's `www-data` process. The supplied local Caddy configuration publishes it as `wallabag.21x9.org`; the initial credentials are `wallabag` / `wallabag`, which must be changed after first login.
    - **Vaultwarden** persists its data in `~/.docker/vaultwarden/`. Public signups and invitations are disabled. An optional Argon2 PHC admin-token hash is read from `secrets.docker.vaultwarden.admin_token`; generate it with `docker run --rm -it vaultwarden/server:latest /vaultwarden hash`. Its supplied local Caddy hostname is `vaultwarden.21x9.org`.
    - **NocoDB** persists application data in `~/.docker/nocodb/data/`, mounted at `/usr/app/data`. Its HTTP interface binds to loopback on port `8019` by default; the supplied local Caddy hostname is `nocodb.21x9.org`.
    - **Linkwarden** uses PostgreSQL 16 and Meilisearch alongside the application. Three host bind mounts store PostgreSQL data, Linkwarden archives/uploads and the Meilisearch index in `~/.docker/linkwarden/postgres/`, `~/.docker/linkwarden/data/` and `~/.docker/linkwarden/meili/`, respectively. Its web interface binds to loopback on port `8021`; the supplied local Caddy hostname is `linkwarden.21x9.org`. Database, NextAuth and Meilisearch secrets are read from `secrets.docker.linkwarden`; use distinct, URL-safe values for all three secrets. `NEXTAUTH_URL` is generated as `https://linkwarden.21x9.org/api/v1/auth` (or the configured domain). All three directories are mounted directly from the host. The manual Homepage bookmark synchronizer supports `docker.linkwarden.blacklist` for bookmark IDs and `docker.linkwarden.exclude_categories` for collection names; category matching ignores case and surrounding whitespace. Both lists default to empty. Run `python scripts/sync-linkwarden.py --dry-run` to preview the result before synchronization. Run `python scripts/sync-linkwarden.py --list-links` to print every Linkwarden link ID, category, title and URL in a tab-separated table for copying IDs into the blacklist. Listing is read-only and does not download favicons or modify files.
    - **WG-Easy** stores WireGuard configuration in a host bind mount at `~/.docker/wg-easy/`; it publishes UDP `51820` for VPN traffic and binds its administration UI to `127.0.0.1:51821`. The UI is reverse-proxied through Caddy at `vpn.21x9.org`. Complete the initial setup wizard to set the public endpoint to `vpn.21x9.org` and create the administrator account. `INSECURE=true` is set only for the HTTP connection between the container and the local Caddy reverse proxy; do not publish the UI port directly.
    - **Homepage** stores its configuration in `~/.docker/homepage/config/`, mounted at `/app/config`. It binds to loopback on port `8020` and sets `HOMEPAGE_ALLOWED_HOSTS` to the configured hostname; the supplied local Caddy hostname is `homepage.21x9.org`. Optional host-data keys `settings`, `services`, `bookmarks`, `widgets`, `docker`, `kubernetes` and `proxmox` are rendered to their matching `*.yaml` files. Each file is rendered only when its key is present; omitted sections are left untouched. The supplied `group_data/@local.py` includes service links to locally deployed applications and grouped bookmarks. Bookmark categories include Misc (GitHub, Kachelmannwetter, dict.leo, docsbot and lookscanned), Social (Reddit, Mastodon, Discord and LinkedIn), Entertainment (YouTube, Last.fm and Letterboxd), and Proton (Mail, Calendar, Drive, Docs, Sheets, VPN, Pass, Authenticator, Wallet, Meet and Lumo). Icons are referenced as local files under `/icons/`; they are not fetched from third-party favicon URLs at dashboard runtime. The icons are stored in `files/homepage/icons/` and synchronized idempotently to `~/.docker/homepage/public/icons/`; synchronization does not delete destination files, so local-only icons are preserved. Homepage is restarted only when this synchronization changes files, ensuring newly deployed icons are picked up without causing unnecessary restarts on unchanged runs. The public asset directories use mode `0755`; icon synchronization does not enforce per-file ownership or permissions, avoiding repeated metadata changes if the Homepage container adjusts mounted asset metadata. The Compose service mounts the icon and image directories separately at `/app/public/icons` and `/app/public/images`. Set each service's `icon` to a path such as `/icons/miniflux.png`. Configure the dashboard background under `docker.homepage.settings.background`; the local example uses the official Homepage sample image hosted by Unsplash. Replace the URL or use a local image such as `/images/background.jpg` stored in `~/.docker/homepage/public/images/`. Homepage also supports `blur`, `saturate` and `brightness` background options. The local example configures `settings.layout.Services` with `style: row` and `columns: 3`, arranging service cards in three columns. Adjust the column count in host data to suit the display. Docker socket access is not enabled by default. Homepage dashboards may expose sensitive widget data, so protect access with a trusted reverse proxy authentication policy, Homepage authentication, or a VPN.

    Homepage supports two distinct widget types: service widgets are configured inside each service entry in services.yaml, while header/info widgets are configured in widgets.yaml. Both are supplied through the docker.homepage.services and docker.homepage.widgets host-data keys. The local example enables:
    - **FRITZ!Box** status, uptime and transfer rates at 192.168.42.1. Enable *Allow access for applications* and *Transmit status information over UPnP* in the FRITZ!Box network settings. The widget does not require credentials and supports at most four fields.
    - **Miniflux** unread/read article counts. Create an API key under Miniflux Settings → API keys.
    - **Forgejo** repository, notification, issue and pull-request counts using Homepage's Gitea-compatible widget. Create an API token with notifications, repository and issue permissions.
    - **Portainer** running/stopped/total container counts. Create an API access token and verify the environment ID (1 in the supplied example) in Portainer.
    - **OpenWeatherMap** current weather and forecast for Cologne, Germany, configured with metric units and a five-minute cache. Homepage reads the API key from the shared `settings.providers.openweathermap` entry, which resolves `HOMEPAGE_VAR_OPENWEATHERMAP_API_KEY` from the container environment. Store the key under `secrets.docker.homepage.environment` in `secrets.json.gpg`; an OpenWeatherMap One Call API subscription/key is required. See the [OpenWeatherMap widget documentation](https://gethomepage.dev/widgets/info/openweathermap/).
    - **Glances** host metrics (CPU, memory, CPU temperature, uptime and the `/` filesystem). The Homepage task manages a system-level `glances-web.service` running as the configured deployment user; this avoids depending on an interactive user session or user D-Bus. When the unit changes, it restarts the service and removes only a stale Glances web-server process matching the configured user, bind address and port before starting the managed instance; the separate Glances server mode (`-s`) is not affected. Glances listens on Docker's host-gateway address (default `172.17.0.1:61208`) and is reached using the Compose `host.docker.internal:host-gateway` mapping. The Homepage network's own gateway (for example `172.27.0.1`) is not the address used by `host.docker.internal`. UFW access is managed centrally through the `ufw` configuration in `group_data/@local.py`: `docker-host-glances` allows the Homepage Docker subnet (`172.27.0.0/16`) to reach the Glances listener at the Docker host-gateway address (`172.17.0.1:61208`). The Homepage task does not add firewall rules itself. The API port is not published by Compose or opened to arbitrary source networks. If the Docker subnet, host-gateway address, Glances bind address or port changes, update the corresponding custom UFW rule to match `docker.homepage.glances.bind_address` and `docker.homepage.glances.port`.
    - A date/time widget using the German locale and 24-hour time format, and DuckDuckGo search. CPU, memory and filesystem metrics are provided by Glances to avoid duplicate resource displays.

    The Miniflux, Forgejo and Portainer service widgets use their public HTTPS hostnames (`rss.21x9.org`, `forgejo.21x9.org` and `portainer.21x9.org`) as API URLs. The Homepage Compose template maps these names to Docker's `host-gateway` address with `extra_hosts`; this prevents container DNS from resolving a public hostname to the host's loopback address (`127.0.0.1`). Caddy receives the HTTPS requests on the host gateway and routes them by hostname to the services bound to host loopback ports. Keep Caddy reachable on the host-gateway interface on port 443. The `host.docker.internal` mapping remains available separately for host services such as Glances. Homepage substitutes `{{HOMEPAGE_VAR_*}}` placeholders from its environment. The example `secrets.json.gpg.example` documents `HOMEPAGE_VAR_MINIFLUX_API_KEY`, `HOMEPAGE_VAR_FORGEJO_API_KEY`, `HOMEPAGE_VAR_PORTAINER_API_KEY` and `HOMEPAGE_VAR_OPENWEATHERMAP_API_KEY` under `hosts.@local.docker.homepage.environment`; `tasks/docker/homepage.py` merges this secret mapping into the container environment, with secret values taking precedence. Keep the actual API keys only in the encrypted secrets file, never in `@local.py`. The Portainer widget's `env: 1` refers to the example environment ID; change it if the Portainer environment has a different ID.

    **Optional integrations:** Homepage also supports widgets for WGEasy, Grafana, Home Assistant and Paperless-ngx. Home Assistant, Paperless-ngx and WG-Easy have opt-in Docker tasks. Grafana can be an external service. Add them as service entries only when the corresponding application is reachable from the Homepage container. For WGEasy v15 and newer, use widget type wgeasy, version 2, and the configured username/password; older releases use API version 1. See the [WGEasy widget documentation](https://gethomepage.dev/widgets/services/wgeasy/). The FRITZ!Box, Miniflux, Forgejo/Gitea and Portainer widget schemas are documented in the [Homepage service widget reference](https://gethomepage.dev/widgets/services/).

    Example optional service entries (add them to a group in docker.homepage.services and replace the URLs and credentials with values reachable from the Homepage container):

    ```python
    {
        "WG-Easy": {
            "href": "https://wg-easy.example.org",
            "widget": {
                "type": "wgeasy",
                "url": "http://wg-easy:51821",
                "version": 2,  # WGEasy v15+
                "username": "{{HOMEPAGE_VAR_WGEASY_USERNAME}}",
                "password": "{{HOMEPAGE_VAR_WGEASY_PASSWORD}}",        },
        },
    },
    {
        "Grafana": {
            "href": "https://grafana.example.org",
            "widget": {
                "type": "grafana",
                "version": 2,  # Grafana > 10.4
                "url": "http://grafana:3000",
                "username": "{{HOMEPAGE_VAR_GRAFANA_USERNAME}}",
                "password": "{{HOMEPAGE_VAR_GRAFANA_PASSWORD}}",
            },
        },
    },
    {
        "Home Assistant": {
            "href": "https://ha.example.org",
            "widget": {
                "type": "homeassistant",
                "url": "http://homeassistant.lan:8123",
                "key": "{{HOMEPAGE_VAR_HOME_ASSISTANT_TOKEN}}",
            },
        },
    },
    {
        "Paperless-ngx": {
            "href": "https://paperless.example.org",
            "widget": {
                "type": "paperlessngx",
                "url": "http://paperless:8000",
                "key": "{{HOMEPAGE_VAR_PAPERLESS_TOKEN}}",
                "fields": ["total", "inbox"],
            },
        },
    },
    ```

    The local Homepage configuration declares the Miniflux, Forgejo and Portainer API-key environment variables with empty defaults. Store their actual values in `secrets.docker.homepage.environment` in `secrets.json.gpg`; `tasks/docker/homepage.py` merges that mapping over `docker.homepage.environment`, so secret values always take precedence. Do not put real credentials in tracked host-data files. For WGEasy v15 and newer, use widget type wgeasy and version 2; older releases use API version 1. See the [WGEasy widget documentation](https://gethomepage.dev/widgets/services/wgeasy/), [Grafana](https://gethomepage.dev/widgets/services/grafana/), [Home Assistant](https://gethomepage.dev/widgets/services/homeassistant/) and [Paperless-ngx](https://gethomepage.dev/widgets/services/paperlessngx/) documentation.

    Header widgets and service widgets can expose network and application data. Keep Homepage behind trusted authentication, a VPN, or an authenticated reverse proxy. API keys must have only the permissions needed for read-only dashboard access.



    **AdGuard Home**

    Enable it by adding an AdGuard Home mapping to `docker` in `@local.py`. It runs as a Docker Compose container using host networking, which lets DNS listen directly on host TCP/UDP port 53 without Docker port publishing. Persistent configuration and query data remain in the bind-mounted directories `~/.docker/adguard_home/conf/` and `~/.docker/adguard_home/work/`. The default image is pinned to `adguard/adguardhome:latest`; override it with `docker.adguard_home.image` when deliberately upgrading.

    Configure the web UI port with `docker.adguard_home.web_port` in `@local.py`. It defaults to `3000` when omitted; set it to `3001` if another service already occupies host port 3000. Forgejo now defaults to host port `8027`:

    ```python
    docker = {
        "adguard_home": {
            "image": "adguard/adguardhome:latest",  # Container image/tag.
            "web_port": 3001,  # Host web UI port, different from another listener on 3000.
        },
    }
    caddy_config = {
        "adguard.example.com:443": {
            "reverse_proxy": "127.0.0.1:3001",
        },
    }
    ```

    On first start, complete AdGuard Home's setup wizard at `http://<host-address>:3000` (the initial setup port remains AdGuard's default). After the configuration file exists, the task stops AdGuard before reconciling only `http.address` to `127.0.0.1:<docker.adguard_home.web_port>`, preserving the rest of `AdGuardHome.yaml`; the normal deployment then restarts the service when the address changes. The first-run configuration is left untouched until the setup wizard creates the file. The web UI is then loopback-only and should be reached through the configured Caddy reverse proxy. The default port remains 3000 unless explicitly overridden.

    DNS continues to use host TCP/UDP port 53. Configure DNS to listen only on the LAN and WireGuard addresses that should serve clients, then add DNS rewrites for the desired local names and aliases. Host networking means there are no Compose port mappings to restrict exposure. Check for an existing host resolver already using port 53 before enabling the container; do not disable or reconfigure the host resolver automatically. Point the FRITZ!Box DHCP DNS setting and/or WireGuard clients' `DNS` setting at the host's reachable AdGuard Home address. The container is opt-in and is not deployed unless `docker.adguard_home` is present.

    **Optional public DNS access:** UFW custom rules can allow DNS from any source by adding `"adguard-dns": {"action": "Allow", "rule": "53"}` to the `ufw` mapping in `@local.py`. A port rule without a protocol suffix opens both TCP and UDP port 53, and UFW reports the source as `Anywhere` (including IPv6 when IPv6 support is enabled). This is intentionally not enabled by default. Exposing DNS publicly can create an open resolver and enable abuse or amplification attacks; configure AdGuard's allowed clients and recursion policy before enabling it. Do not expose the setup wizard or administration UI publicly.

    **Storage migration**

    All configured services use direct host bind mounts below `~/.docker/`; no Docker-managed named volumes are used. When changing a service's storage definition, Docker Compose does not automatically migrate existing data. Back up the source and migrate its contents before switching templates. Existing data already in the documented host directories remains in place.

    `tasks/docker/` contains the service-specific configuration and `templates/docker/` contains the corresponding Compose files. Consult both before changing a service's supported host-data keys or storage layout.


## Docker maintenance

To gracefully stop all currently paused containers (including Sablier-managed
containers), run from the repository root:

```bash
./scripts/stop-paused-containers.sh
```

The script uses the current Docker context and requires access to its daemon.
It unpauses each selected container before stopping it, reports successes and
failures, and leaves other containers and persistent data untouched. Running
it again when no containers are paused makes no changes. Sablier or another
controller may start containers again; avoid concurrent lifecycle operations.
Containers configured for automatic removal may be removed by Docker itself
when stopped, so do not use this command for paused disposable containers
whose writable layer must be retained.

## Implementation

- Service modules: `tasks/docker/`
- Compose templates: `templates/docker/`
- Shared deployment helper: `tasks/docker.py`
- Service dispatcher: `tasks/docker_container.py`

See [Task reference](tasks.md#docker-services) for the concise task summary and [Configuration](configuration.md) for host-data structure.

### Consolidated Docker endpoints

Set the application's `domain` and HTTP `port` in its Docker entry. Hostnames, Caddy reverse proxies and Dehydrated discovery are generated automatically; Sablier is enabled per service by default when the global provider is enabled (MDMesh is always running). No fallback application domains are published automatically.

```python
docker = {
    "miniflux": {
        "domain": "rss.example.com",  # Public hostname.
        "port": 8016,  # Published HTTP port.
        "caddy": {"encode": "gzip"},  # Optional directive overrides.
    },
}
hostnames = {"192.168.42.1": ["router.example.com"]}  # Manual non-Docker mappings.
caddy_config = {}  # Manual non-Docker routes.
```

Set `hostname`, `caddy` or `dehydrated` to `False` independently; set `sablier: {"enabled": False}` for always-running services. Use `docker_caddy_defaults` for shared directives, and `caddy_replace: True` with a custom Caddy dictionary for full replacement. Firefly III supports `fints_domain`, `fints_port` and corresponding `fints_hostname`, `fints_caddy`, `fints_dehydrated` overrides. AdGuard Home uses `web_port`; WG-Easy uses `ui_port`. Certificate discovery respects the existing zone allowlist and blacklist.

**Migration:** copy existing Docker domains and published ports into their service entries; move custom Caddy directives into the corresponding `caddy` dictionaries, then remove duplicate Docker domains from manual `hostnames` and `caddy_config`. Keep unrelated entries. Back up your ignored inventory and review a dry run before deployment. Existing persistent container data and certificate files are not deleted.
