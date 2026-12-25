# Linkwarden

<small>Task module: `tasks/docker/linkwarden.py` · Area: Docker services</small>

## Purpose and behavior

linkwarden — tasks/docker/linkwarden.py — Bookmark manager; PostgreSQL, Meilisearch and app secret.

tasks/docker/linkwarden.py — Linkwarden.

## Enablement

See the inclusion condition in the deployment [task reference](../tasks.md) and [feature reference](../feature-reference.md). Full deployments and focused task selections can differ; direct module execution may bypass orchestration checks.

## Configuration

Configure this service under `docker.linkwarden` in host or group data. Accepted service-specific fields and defaults are described in the [Docker service guide](../docker/linkwarden.md).

- Keep options in the applicable host/group data file and retain the documented defaults unless intentionally overriding them.
- Every example group-data option must have an inline explanation.
- Preview or apply this service module directly:

  ```sh
  pyinfra inventory.py tasks/docker/linkwarden.py --dry --diff
  pyinfra inventory.py tasks/docker/linkwarden.py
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

- [Docker service guide](../docker/linkwarden.md)
- [Configuration guide](../configuration.md)
- [Secrets management](../secrets.md)
- [Task overview](../tasks-overview.md)
- [Task pages index](index.md)


## Service-specific behavior and configuration

The following operational details are maintained from the service guide so this task page documents real behavior, configuration and data handling rather than only linking to references.

**Purpose:** Self-hosted bookmark and web-page archiving/reading service, backed by PostgreSQL and Meilisearch.

**Enable and configure:** Add `docker.linkwarden`. Options: `image` (default `ghcr.io/linkwarden/linkwarden:latest`), `port` (8021), `domain` (`linkwarden.21x9.org`) and `blacklist` (bookmark IDs excluded from Homepage bookmark synchronization).

**Required secrets:** `postgres_password`, `nextauth_secret` and `meili_master_key` under `secrets.docker.linkwarden`. The PostgreSQL password must be URL-safe. Keep all three stable; changing authentication or search keys can affect sessions and encrypted/indexed application state.

**Optional configuration and integrations:** Homepage bookmark synchronization is a separate opt-in workflow; use the encrypted Homepage/Linkwarden API credential and optional `blacklist` for exclusions. The service uses a public hostname for authentication callbacks, so keep the configured domain aligned with reverse-proxy HTTPS.

**Persistent data:** `~/.docker/linkwarden/postgres/`, `data/` and `meili/`.

**Maintenance:** Back up the PostgreSQL database and Linkwarden file storage together; include Meilisearch data if retaining the existing index is important (it can otherwise require reindexing). Preserve the vault keys across restore.

See the [complete service guide](../docker/linkwarden.md) for the full host-data example, encrypted-secret schema, wizard and maintenance commands.
