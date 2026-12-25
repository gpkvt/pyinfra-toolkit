# Icinga 2 with Icinga Web 2

Icinga is an infrastructure monitoring engine. This opt-in Compose project deploys the official Icinga 2 core, Icinga Web 2 interface and MariaDB used for Icinga Web authentication/configuration. It is a starter single-node stack; it does not install agents on remote machines, configure host/service checks, or deploy Icinga DB/Redis.

## Enable and configure

Add this commented example to your local host data under `docker`:

```python
"icinga": {
    "icinga_image": "icinga/icinga2:latest",  # Official Icinga 2 monitoring core image/tag.
    "web_image": "icinga/icingaweb2:latest",  # Official Icinga Web 2 image/tag.
    "database_image": "mariadb:11",  # MariaDB version for Icinga Web's auth/config database.
    "api_port": 5665,  # Icinga 2 API port on loopback; keep private.
    "web_port": 8032,  # Icinga Web 2 HTTP port on loopback.
},
```

Required encrypted secrets in `hosts.<inventory-host>.docker.icinga`:

```json
{
    "web_admin_password": "REPLACE_WITH_STRONG_PASSWORD",
    "database_password": "REPLACE_WITH_STRONG_PASSWORD",
    "database_root_password": "REPLACE_WITH_DIFFERENT_STRONG_PASSWORD"
}
```

All passwords should be long random values. Do not put credentials in `@local.py` or the Compose template. The shared helper renders them to the service's private mode-0600 `.env`.

## Endpoints and storage

- Icinga Web 2: `http://127.0.0.1:8032` (default). The initial web user is `icingaadmin`; set its password in the encrypted vault.
- Icinga 2 API: `127.0.0.1:5665` (default). It is not exposed to the public network.
- State and configuration: `~/.docker/icinga/icinga2/`, `~/.docker/icinga/icingaweb/`, and `~/.docker/icinga/db/`.

All persistent state uses host-directory bind mounts. Service retirement preserves these directories and the private Compose environment file.

## First-run API connection

The official Icinga 2 container initializes its API and creates a root API user with a generated password when the master setup is first initialized. Icinga Web needs that API account to read monitoring data. After first startup, inspect the generated API user config inside the Icinga 2 container and configure the Icinga Web monitoring backend through its setup/UI or persistent `/data/etc/icingaweb2` configuration. The generated API password is stored in the container's persistent Icinga config; do not paste it into logs or inventory.

The web container's database-backed authentication/configuration is initialized by its official image from the supplied environment. The task does not run remote agent enrollment, add check plugins or configure Icinga DB. Follow the [official Icinga container setup](https://icinga.com/docs/icinga-2/latest/doc/02-installation/For-Container/) and [Icinga Web image guide](https://github.com/Icinga/docker-icingaweb2) before production use.

## Security and operations

Keep both ports loopback-only and publish the web UI through a trusted reverse proxy/VPN. The API endpoint should remain accessible only to trusted monitoring clients. Set explicit image tags for controlled upgrades. Back up the full `~/.docker/icinga/` tree and the encrypted vault; test database restores before upgrading MariaDB major versions.
