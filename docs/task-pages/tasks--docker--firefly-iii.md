# Firefly Iii

<small>Task module: `tasks/docker/firefly-iii.py` · Area: Docker services</small>

## Purpose and behavior

firefly-iii — tasks/docker/firefly-iii.py — Personal finance manager; database/application secrets.

tasks/docker/firefly-iii.py — Firefly III.

## Enablement

See the inclusion condition in the deployment [task reference](../tasks.md) and [feature reference](../feature-reference.md). Full deployments and focused task selections can differ; direct module execution may bypass orchestration checks.

## Configuration

Configure this service under `docker.firefly-iii` in host or group data. Accepted service-specific fields and defaults are described in the [Docker service guide](../docker/firefly-iii.md).

- Keep options in the applicable host/group data file and retain the documented defaults unless intentionally overriding them.
- Every example group-data option must have an inline explanation.
- Preview or apply this service module directly:

  ```sh
  pyinfra inventory.py tasks/docker/firefly-iii.py --dry --diff
  pyinfra inventory.py tasks/docker/firefly-iii.py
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

- [Docker service guide](../docker/firefly-iii.md)
- [Configuration guide](../configuration.md)
- [Secrets management](../secrets.md)
- [Task overview](../tasks-overview.md)
- [Task pages index](index.md)


## Service-specific behavior and configuration

The following operational details are maintained from the service guide so this task page documents real behavior, configuration and data handling rather than only linking to references.

**Purpose:** Personal finance manager with MariaDB, scheduled cron jobs and an optional FinTS importer UI.

**Enable and configure:** Add `docker["firefly-iii"]`. Options: `image` (default `fireflyiii/core:latest`), `port` (8023), `domain` (`firefly.21x9.org`), `fints_image` (default `docker.io/benkl/firefly-iii-fints-importer:latest`), `fints_port` (8024), `fints_domain` (`fints.21x9.org`), `fints_patch_tan` (default `True`) and `fints_bank_sync` (default `"off"`). The FinTS importer is a separate interface and should be protected at least as carefully as the finance application.

**Required secrets:** `database_password`, `mysql_root_password`, `app_key` and `cron_token` under `secrets.docker.firefly-iii`. The cron token must be exactly 32 characters. Use a Laravel-compatible application key; never replace the key casually after data has been created.

**Optional configuration and integrations:** The default TAN polling workaround applies a narrowly matched patch to the upstream importer source after deployment; set `fints_patch_tan = False` to stop applying it (recreating the container restores upstream source). `fints_bank_sync` supports `"off"`, `"booked"` and `"effective"`; the latter modes implement a specialized provisional transaction/balance workflow and are documented in the detailed [Firefly III integration notes](../docker.md#service-configuration-and-operational-notes). Enable only after reviewing its balance semantics and confirming the bank supplies the required provisional net amount.

**Persistent data:** `~/.docker/firefly-iii/database/`, `upload/` and `fints/`; private environment file and Compose configuration also live in the service directory.

**Maintenance:** Back up the MariaDB database, uploads and FinTS importer configuration. Do not delete the importer directory to troubleshoot authentication; it contains bank connection configuration. Run imports only after reviewing the upstream importer release and the repository's documented patch behavior.

See the [complete service guide](../docker/firefly-iii.md) for the full host-data example, encrypted-secret schema, wizard and maintenance commands.
