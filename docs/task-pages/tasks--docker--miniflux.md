# Miniflux

<small>Task module: `tasks/docker/miniflux.py` · Area: Docker services</small>

## Purpose and behavior

miniflux — tasks/docker/miniflux.py — RSS reader with PostgreSQL companion and explicit database major version.

tasks/docker/miniflux.py — Miniflux.

## Enablement

See the inclusion condition in the deployment [task reference](../tasks.md) and [feature reference](../feature-reference.md). Full deployments and focused task selections can differ; direct module execution may bypass orchestration checks.

## Configuration

Configure this service under `docker.miniflux` in host or group data. Accepted service-specific fields and defaults are described in the [Docker service guide](../docker/miniflux.md).

- Keep options in the applicable host/group data file and retain the documented defaults unless intentionally overriding them.
- Every example group-data option must have an inline explanation.
- Preview or apply this service module directly:

  ```sh
  pyinfra inventory.py tasks/docker/miniflux.py --dry --diff
  pyinfra inventory.py tasks/docker/miniflux.py
  ```

  Direct runs bypass `deploy.py` preflight, service inclusion gates and orchestration. Confirm Docker/shared-helper prerequisites and service config. Use the full `deploy.py` preview to inspect all configured services together.

## Secrets

No task-specific secret field is explicitly identified in the matching task-reference entry. If the task requires authentication indirectly, keep credentials in the encrypted vault; see [Secrets management](../secrets.md).

## Helpers, templates and assets

Shared Docker deployment uses [`tasks/docker.py`](../docker.md), [`tasks/docker_container.py`](../docker.md), [`tasks/docker_cleanup.py`](../docker.md) and [Docker lifecycle documentation](../docker-services.md). Service-specific Compose templates live under `templates/`.

- Static task assets and templates are under `files/` and `templates/`; use the actual paths referenced by the module as the source of truth.
- Repository maintenance/sync helpers live under `scripts/`; deployed user utilities live under `files/scripts/`.

## Idempotency and safety

The task is intended to reconcile desired host state without unnecessary changes. Review its operations and conditions before deployment, preserve existing user data and credentials, and use dry-run output to check planned changes. For Docker tasks, persistent application state uses host bind mounts under `{{ homedir }}/.docker/<service>/`; service retirement must preserve data and unrelated containers.

## Related documentation

- [Docker service guide](../docker/miniflux.md)
- [Configuration guide](../configuration.md)
- [Secrets management](../secrets.md)
- [Task overview](../tasks-overview.md)
- [Task pages index](index.md)


## Service-specific behavior and configuration

The following operational details are maintained from the service guide so this task page documents real behavior, configuration and data handling rather than only linking to references.

**Purpose:** Lightweight RSS/Atom feed reader with PostgreSQL.

**Enable and configure:** Add `docker.miniflux`. `postgres_version` is mandatory and must be a positive PostgreSQL major version; `port` defaults to 8080. Choose the database major version deliberately before the first deployment.

**Required secrets:** `postgres_password`, `admin_username` and `admin_password` under `secrets.docker.miniflux`. The PostgreSQL password must be URL-safe. Administrator identity is stored in the vault and injected through the private environment file.

**Optional configuration and integrations:** There are no additional task-managed integrations. Configure feeds, categories and application preferences in Miniflux itself.

**Persistent data:** PostgreSQL database state is stored at `~/.docker/miniflux/db/`.

**Maintenance:** Back up PostgreSQL with a consistent dump. Do not change `postgres_version` without following PostgreSQL's major-upgrade procedure. Keep administrator credentials stable through restores.

See the [complete service guide](../docker/miniflux.md) for the full host-data example, encrypted-secret schema, wizard and maintenance commands.
