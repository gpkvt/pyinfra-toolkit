# Snipe It

<small>Task module: `tasks/docker/snipe-it.py` · Area: Docker services</small>

## Purpose and behavior

snipe-it — tasks/docker/snipe-it.py — IT asset management; database and Laravel secrets.

tasks/docker/snipe-it.py — Snipe-IT.

## Enablement

See the inclusion condition in the deployment [task reference](../tasks.md) and [feature reference](../feature-reference.md). Full deployments and focused task selections can differ; direct module execution may bypass orchestration checks.

## Configuration

Configure this service under `docker.snipe-it` in host or group data. Accepted service-specific fields and defaults are described in the [Docker service guide](../docker/snipe-it.md).

- Keep options in the applicable host/group data file and retain the documented defaults unless intentionally overriding them.
- Every example group-data option must have an inline explanation.
- Preview or apply this service module directly:

  ```sh
  pyinfra inventory.py tasks/docker/snipe-it.py --dry --diff
  pyinfra inventory.py tasks/docker/snipe-it.py
  ```

  Direct runs bypass `deploy.py` preflight, service inclusion gates and orchestration. Confirm Docker/shared-helper prerequisites and service config. Use the full `deploy.py` preview to inspect all configured services together.

## Secrets

The task reference identifies secret or credential handling for this module. Store secret values only in the encrypted vault and use the linked task/configuration guide for the exact schema; never copy live credentials into docs, inventory examples or logs.

## Helpers, templates and assets

Shared Docker deployment uses [`tasks/docker.py`](../docker.md), [`tasks/docker_container.py`](../docker.md), [`tasks/docker_cleanup.py`](../docker.md) and [Docker lifecycle documentation](../docker-services.md). Service-specific Compose templates live under `templates/`.

- Static task assets and templates are under `files/` and `templates/`; use the actual paths referenced by the module as the source of truth.
- Repository maintenance/sync helpers live under `scripts/`; deployed user utilities live under `files/scripts/`.

## Idempotency and safety

The task is intended to reconcile desired host state without unnecessary changes. Review its operations and conditions before deployment, preserve existing user data and credentials, and use dry-run output to check planned changes. For Docker tasks, persistent application state uses host bind mounts under `{{ homedir }}/.docker/<service>/`; service retirement must preserve data and unrelated containers.

## Related documentation

- [Docker service guide](../docker/snipe-it.md)
- [Configuration guide](../configuration.md)
- [Secrets management](../secrets.md)
- [Task overview](../tasks-overview.md)
- [Task pages index](index.md)


## Service-specific behavior and configuration

The following operational details are maintained from the service guide so this task page documents real behavior, configuration and data handling rather than only linking to references.

**Purpose:** IT asset management for hardware, software, accessories, licenses and assignments; uses MariaDB.

**Enable and configure:** Add `docker["snipe-it"]`. Options: `image` (default `snipe/snipe-it:latest`), `port` (8025), `domain` (`snipeit.21x9.org`) and timezone from the host's `timezone` setting.

**Required secrets:** `database_password`, `mysql_root_password` and `app_key` under `secrets.docker.snipe-it`. Generate a Laravel-compatible application key and retain it across upgrades/restores.

**Optional configuration and integrations:** Set the public hostname and HTTPS reverse-proxy route to match `domain`. Configure mail, LDAP and other application integrations in Snipe-IT itself; their credentials must not be committed to host data.

**Persistent data:** `~/.docker/snipe-it/database/` and `storage/`.

**Maintenance:** Back up MariaDB and Snipe-IT storage together. Follow the upstream upgrade and migration instructions, and preserve the application key and database credentials when restoring.

See the [complete service guide](../docker/snipe-it.md) for the full host-data example, encrypted-secret schema, wizard and maintenance commands.
