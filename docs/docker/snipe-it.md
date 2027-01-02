# Snipe It

**Purpose:** IT asset management for hardware, software, accessories, licenses and assignments; uses MariaDB.

**Enable and configure:** Add `docker["snipe-it"]`. Options: `image` (default `snipe/snipe-it:latest`), `port` (8025), `domain` (`snipeit.21x9.org`) and timezone from the host's `timezone` setting.

**Required secrets:** `database_password`, `mysql_root_password` and `app_key` under `secrets.docker.snipe-it`. Generate a Laravel-compatible application key and retain it across upgrades/restores.

**Optional configuration and integrations:** Set the public hostname and HTTPS reverse-proxy route to match `domain`. Configure mail, LDAP and other application integrations in Snipe-IT itself; their credentials must not be committed to host data.

**Persistent data:** `~/.docker/snipe-it/database/` and `storage/`.

**Maintenance:** Back up MariaDB and Snipe-IT storage together. MariaDB follows its newest long-term release and upgrades the database on start; it cannot be downgraded afterwards. Follow the upstream upgrade and migration instructions, and preserve the application key and database credentials when restoring.

## Populate with the service wizard

Run `./scripts/docker/snipe-it.py` for an interactive preview. Add `--write` to
persist the reviewed host configuration and supported encrypted secrets. The
wizard retains existing values by default and never prints generated secrets.
See the [wizard guide](../docker-config-wizards.md) for all options.

## Complete host configuration

Add this mapping to the existing `docker` dictionary in `group_data/@local.py`. Values below show supported options and defaults; keep other service entries intact.

```python
docker = {
    "snipe-it": {
        "image": "snipe/snipe-it:latest",  # Container image/tag.
        "port": 8025,  # Host web interface port.
        "domain": "snipeit.21x9.org",  # Public hostname or URL; align it with the reverse proxy and application URL.
    },
}
```

## Encrypted secrets

Store this object at `hosts.<inventory-host>.docker.snipe-it` in `secrets.json.gpg`. Replace placeholders; never commit live credentials.

```json
{
  "database_password": "REPLACE_WITH_URL_SAFE_PASSWORD",
  "mysql_root_password": "REPLACE_WITH_URL_SAFE_PASSWORD",
  "app_key": "REPLACE_WITH_GENERATED_LARAVEL_APP_KEY"
}
```

### Generate values

Run commands locally and paste their output into `gpg-vault edit`.

- database_password: `openssl rand -hex 32`
- mysql_root_password: `openssl rand -hex 32`
- app_key: `php -r 'echo "base64:" . base64_encode(random_bytes(32)) . PHP_EOL;'`

## Operations and maintenance

- Add or remove only this service key under `docker`; retirement retains application data.
- Persistent state stays under `~/.docker/snipe-it/` on host-directory bind mounts. Back up the entire service directory and encrypted vault; use consistent database dumps where applicable.
- Status: `systemctl --user status snipe-it.service`; logs: `journalctl --user -u snipe-it.service`.
- Containers: `docker compose -f ~/.docker/snipe-it/docker-compose.yml ps`.
- Review upstream release notes before upgrades or database migrations. Back up first and test restores periodically.
- Publish web interfaces through a trusted HTTPS reverse proxy or VPN; do not expose internal database/cache ports.

See [Docker lifecycle](../docker.md) and [Secrets management](../secrets.md).
