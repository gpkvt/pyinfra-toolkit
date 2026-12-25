# Nextcloud

<small>Task module: `tasks/docker/nextcloud.py` · Area: Docker services</small>

## Purpose and behavior

`tasks/docker/nextcloud.py` — `docker.nextcloud` — Nextcloud, PostgreSQL, Valkey and ONLYOFFICE deployment with vault-backed credentials.

tasks/docker/nextcloud.py — Nextcloud with PostgreSQL, Valkey cache and ONLYOFFICE Document Server.

## Enablement

See the inclusion condition in the deployment [task reference](../tasks.md) and [feature reference](../feature-reference.md). Full deployments and focused task selections can differ; direct module execution may bypass orchestration checks.

## Configuration

Configure this service under `docker.nextcloud` in host or group data. Accepted service-specific fields and defaults are described in the [Docker service guide](../docker/nextcloud.md).

- Keep options in the applicable host/group data file and retain the documented defaults unless intentionally overriding them.
- Every example group-data option must have an inline explanation.
- Preview or apply this service module directly:

  ```sh
  pyinfra inventory.py tasks/docker/nextcloud.py --dry --diff
  pyinfra inventory.py tasks/docker/nextcloud.py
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

- [Docker service guide](../docker/nextcloud.md)
- [Configuration guide](../configuration.md)
- [Secrets management](../secrets.md)
- [Task overview](../tasks-overview.md)
- [Task pages index](index.md)


## Service-specific behavior and configuration

The following operational details are maintained from the service guide so this task page documents real behavior, configuration and data handling rather than only linking to references.

**Purpose:** Personal cloud for files, calendar, contacts and collaboration, with ONLYOFFICE Document Server for browser-based document editing. The stack includes PostgreSQL and Redis/Valkey-compatible cache.

**Enable and configure:** Add `docker.nextcloud`. Options: `image` (default `nextcloud:apache`), `postgres_image` (`postgres:17-alpine`), `onlyoffice_image` (`onlyoffice/documentserver:latest`), `port` (8029), `onlyoffice_port` (8090) and `domain` (default `cloud.example.com`). Route both interfaces through trusted HTTPS reverse-proxy hostnames as required; set the Nextcloud public domain consistently.

**Required secrets:** `postgres_password`, `admin_user`, `admin_password` and `onlyoffice_jwt_secret` under `secrets.docker.nextcloud`. Use strong random values and keep the JWT secret identical in both sides of the ONLYOFFICE integration.

**Optional configuration and integrations:** The ONLYOFFICE connector must be installed/enabled in Nextcloud and configured with the Document Server URL and matching JWT secret after deployment; the Compose task does not complete this one-time application setup automatically. Redis cache storage is ephemeral.

**Persistent data:** `~/.docker/nextcloud/postgres/` and `data/`; Redis cache is not persisted.

**Maintenance:** Back up PostgreSQL and the complete Nextcloud data directory together. Use Nextcloud's maintenance mode or another documented consistent backup procedure. Follow Nextcloud upgrade paths and app compatibility requirements; upgrade ONLYOFFICE separately and verify connector compatibility.

See the [complete service guide](../docker/nextcloud.md) for the full host-data example, encrypted-secret schema, wizard and maintenance commands.
