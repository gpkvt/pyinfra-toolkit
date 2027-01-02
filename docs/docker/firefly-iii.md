# Firefly Iii

**Purpose:** Personal finance manager with MariaDB, scheduled cron jobs and an optional FinTS importer UI.

**Enable and configure:** Add `docker["firefly-iii"]`. Options: `image` (default `fireflyiii/core:latest`), `port` (8023), `domain` (`firefly.21x9.org`), `fints_image` (default `docker.io/benkl/firefly-iii-fints-importer:latest`), `fints_port` (8024), `fints_domain` (`fints.21x9.org`), `fints_patch_tan` (default `True`) and `fints_bank_sync` (default `"off"`). The FinTS importer is a separate interface and should be protected at least as carefully as the finance application.

**Required secrets:** `database_password`, `mysql_root_password`, `app_key` and `cron_token` under `secrets.docker.firefly-iii`. The cron token must be exactly 32 characters. Use a Laravel-compatible application key; never replace the key casually after data has been created.

**Optional configuration and integrations:** The default TAN polling workaround applies a narrowly matched patch to the upstream importer source after deployment; set `fints_patch_tan = False` to stop applying it (recreating the container restores upstream source). `fints_bank_sync` supports `"off"`, `"booked"` and `"effective"`; the latter modes implement a specialized provisional transaction/balance workflow and are documented in the detailed [Firefly III integration notes](../docker.md#service-configuration-and-operational-notes). Enable only after reviewing its balance semantics and confirming the bank supplies the required provisional net amount.

**Persistent data:** `~/.docker/firefly-iii/database/`, `upload/` and `fints/`; private environment file and Compose configuration also live in the service directory.

**Maintenance:** Back up the MariaDB database, uploads and FinTS importer configuration. MariaDB follows its newest long-term release and upgrades the database on start; it cannot be downgraded afterwards. Do not delete the importer directory to troubleshoot authentication; it contains bank connection configuration. Run imports only after reviewing the upstream importer release and the repository's documented patch behavior.

## Populate with the service wizard

Run `./scripts/docker/firefly-iii.py` for an interactive preview. Add `--write` to
persist the reviewed host configuration and supported encrypted secrets. The
wizard retains existing values by default and never prints generated secrets.
See the [wizard guide](../docker-config-wizards.md) for all options.

## Complete host configuration

Add this mapping to the existing `docker` dictionary in `group_data/@local.py`. All supported task options and defaults are listed below. Keep unrelated service entries intact.

```python
docker = {
    "firefly-iii": {
        "image": "fireflyiii/core:latest",  # Container image/tag.
        "port": 8023,  # Host web interface port.
        "domain": "firefly.21x9.org",  # Public hostname or URL; align it with the reverse proxy and application URL.
        "fints_image": "docker.io/benkl/firefly-iii-fints-importer:latest",  # FinTS importer image/tag.
        "fints_port": 8024,  # FinTS importer host port.
        "fints_patch_tan": True,  # Apply the documented TAN polling compatibility patch.
        "fints_bank_sync": "off",  # Optional bank synchronization mode: off, booked or effective.
        "fints_domain": "fints.21x9.org",  # Public hostname for the optional FinTS importer.
    },
}
```

## Encrypted secrets

Store the following object under `hosts.<inventory-host>.docker.firefly-iii` in `secrets.json.gpg`. Replace all placeholders; never commit live credentials.

```json
{
  "database_password": "REPLACE_WITH_URL_SAFE_PASSWORD",
  "mysql_root_password": "REPLACE_WITH_URL_SAFE_PASSWORD",
  "app_key": "REPLACE_WITH_32_CHARACTER_BASE64_APP_KEY",
  "cron_token": "REPLACE_WITH_EXACTLY_32_RANDOM_CHARACTERS"
}
```

### Generate values

Run commands locally and paste their output into the matching field in `gpg-vault edit`. Commands do not edit the vault automatically.

- database_password: `openssl rand -hex 32`
- mysql_root_password: `openssl rand -hex 32`
- app_key: `php -r 'echo "base64:" . base64_encode(random_bytes(32)) . PHP_EOL;'`
- cron_token: `openssl rand -hex 16`

API tokens and account names must be obtained from their issuing application.

## Operations and maintenance

- Enable or retire this service by adding or removing only its key under `docker`. Retirement preserves its data.
- Persistent state belongs under `~/.docker/firefly-iii/` and uses host-directory bind mounts. Back up the entire service directory and encrypted vault; use consistent database dumps for database-backed services.
- Check status with `systemctl --user status firefly-iii.service` and logs with `journalctl --user -u firefly-iii.service`.
- Inspect containers with `docker compose -f ~/.docker/firefly-iii/docker-compose.yml ps`.
- Review upstream release notes before upgrades or database migrations. Back up first and test restores periodically.
- Publish web interfaces through a trusted HTTPS reverse proxy or VPN; do not expose internal database/cache ports.

See [Docker lifecycle](../docker.md) and [Secrets management](../secrets.md).
