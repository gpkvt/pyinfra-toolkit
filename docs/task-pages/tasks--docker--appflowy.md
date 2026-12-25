# Appflowy

<small>Task module: `tasks/docker/appflowy.py` · Area: Docker services</small>

## Purpose and behavior

appflowy — tasks/docker/appflowy.py — AppFlowy workspace; PostgreSQL, MinIO, Search and private environment file.

tasks/docker/appflowy.py — AppFlowy.

## Enablement

See the inclusion condition in the deployment [task reference](../tasks.md) and [feature reference](../feature-reference.md). Full deployments and focused task selections can differ; direct module execution may bypass orchestration checks.

## Configuration

Configure this service under `docker.appflowy` in host or group data. Accepted service-specific fields and defaults are described in the [Docker service guide](../docker/appflowy.md).

- Keep options in the applicable host/group data file and retain the documented defaults unless intentionally overriding them.
- Every example group-data option must have an inline explanation.
- Preview or apply this service module directly:

  ```sh
  pyinfra inventory.py tasks/docker/appflowy.py --dry --diff
  pyinfra inventory.py tasks/docker/appflowy.py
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

- [Docker service guide](../docker/appflowy.md)
- [Configuration guide](../configuration.md)
- [Secrets management](../secrets.md)
- [Task overview](../tasks-overview.md)
- [Task pages index](index.md)


## Service-specific behavior and configuration

The following operational details are maintained from the service guide so this task page documents real behavior, configuration and data handling rather than only linking to references.

**Purpose:** Self-hosted collaborative workspace and knowledge platform. The deployed stack includes Cloud, GoTrue, PostgreSQL/pgvector, Redis, MinIO, AI, Worker, Search, Web, Admin and Nginx components.

**Enable and configure:** Add `docker.appflowy`. Options: `port` (default `8026`), `domain` (default `appflowy.21x9.org`), `admin_email` (initial administrator email; default `admin@appflowy.21x9.org`) and `app_services` (Compose services to start; defaults to `["nginx"]`). Nginx binds to loopback; configure the existing reverse proxy for the public hostname.

**Required secrets:** `secrets.docker.appflowy.postgres_password`, `admin_password`, `jwt_secret`, `minio_access_key` and `minio_secret_key`. The task validates URL-safe values: PostgreSQL password and JWT secret are at least 32 characters, administrator password at least 16, MinIO access key exactly 20 and MinIO secret key at least 32. These values are embedded in connection URLs or service authentication. The rendered `.env` is written with mode `0600`; secret values are not included in Compose diffs. Change the initial administrator password after first sign-in.

**Optional configuration and integrations:** Configure external DNS and HTTPS for the chosen domain. Review AppFlowy's commercial self-hosted license before deployment. Redis queue data is ephemeral; pending queue state may not survive Redis replacement. Homepage receives a normal link only, not an authenticated widget/exporter.

**Persistent data:** `~/.docker/appflowy/postgres/`, `minio/`, `search/`, plus the private `.env` and generated `nginx.conf` under `~/.docker/appflowy/`. Redis is intentionally not persisted.

**Maintenance:** Back up PostgreSQL, MinIO and Search state together with the private environment file. Treat Redis as transient. Follow AppFlowy's release and migration guidance before changing the stack version.

See the [complete service guide](../docker/appflowy.md) for the full host-data example, encrypted-secret schema, wizard and maintenance commands.
