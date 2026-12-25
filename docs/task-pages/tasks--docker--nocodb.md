# Nocodb

<small>Task module: `tasks/docker/nocodb.py` · Area: Docker services</small>

## Purpose and behavior

nocodb — tasks/docker/nocodb.py — No-code database frontend.

tasks/docker/nocodb.py — NocoDB.

## Enablement

See the inclusion condition in the deployment [task reference](../tasks.md) and [feature reference](../feature-reference.md). Full deployments and focused task selections can differ; direct module execution may bypass orchestration checks.

## Configuration

Configure this service under `docker.nocodb` in host or group data. Accepted service-specific fields and defaults are described in the [Docker service guide](../docker/nocodb.md).

- Keep options in the applicable host/group data file and retain the documented defaults unless intentionally overriding them.
- Every example group-data option must have an inline explanation.
- Preview or apply this service module directly:

  ```sh
  pyinfra inventory.py tasks/docker/nocodb.py --dry --diff
  pyinfra inventory.py tasks/docker/nocodb.py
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

- [Docker service guide](../docker/nocodb.md)
- [Configuration guide](../configuration.md)
- [Secrets management](../secrets.md)
- [Task overview](../tasks-overview.md)
- [Task pages index](index.md)


## Service-specific behavior and configuration

The following operational details are maintained from the service guide so this task page documents real behavior, configuration and data handling rather than only linking to references.

**Purpose:** No-code database interface for creating applications and collaborating on structured data.

**Enable and configure:** Add `docker.nocodb`. Options: `image` (default `nocodb/nocodb:latest`), `port` (8019) and `domain` (default `https://nocodb.21x9.org`; include the scheme).

**Secrets:** No deployment secret is currently injected by the task. Configure NocoDB user accounts, database connection credentials and integration tokens in the application; keep external credentials in the vault if referenced by other managed tasks.

**Optional configuration and integrations:** Configure external database connections in the NocoDB UI. Ensure the public URL and reverse-proxy URL agree, especially for redirects and callbacks.

**Persistent data:** `~/.docker/nocodb/data/`.

**Maintenance:** Back up the data directory and any external databases that NocoDB connects to (those databases are not backed up by this service). Review upstream migration notes before upgrades.

See the [complete service guide](../docker/nocodb.md) for the full host-data example, encrypted-secret schema, wizard and maintenance commands.
