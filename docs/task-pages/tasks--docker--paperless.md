# Paperless

<small>Task module: `tasks/docker/paperless.py` · Area: Docker services</small>

## Purpose and behavior

paperless — tasks/docker/paperless.py — Paperless-ngx; database, data/media/consume/export directories and secrets.

tasks/docker/paperless.py — Paperless-ngx.

## Enablement

See the inclusion condition in the deployment [task reference](../tasks.md) and [feature reference](../feature-reference.md). Full deployments and focused task selections can differ; direct module execution may bypass orchestration checks.

## Configuration

Configure this service under `docker.paperless` in host or group data. Accepted service-specific fields and defaults are described in the [Docker service guide](../docker/paperless.md).

- Keep options in the applicable host/group data file and retain the documented defaults unless intentionally overriding them.
- Every example group-data option must have an inline explanation.
- Preview or apply this service module directly:

  ```sh
  pyinfra inventory.py tasks/docker/paperless.py --dry --diff
  pyinfra inventory.py tasks/docker/paperless.py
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

- [Docker service guide](../docker/paperless.md)
- [Configuration guide](../configuration.md)
- [Secrets management](../secrets.md)
- [Task overview](../tasks-overview.md)
- [Task pages index](index.md)


## Service-specific behavior and configuration

The following operational details are maintained from the service guide so this task page documents real behavior, configuration and data handling rather than only linking to references.

**Purpose:** Document management and OCR platform, with PostgreSQL, Valkey, Gotenberg and Tika supporting services.

**Enable and configure:** Add `docker.paperless`. Options: `image` (default `ghcr.io/paperless-ngx/paperless-ngx:latest`), `port` (8022), `domain` (`paperless.21x9.org`), `uid` and `gid` (both default to 1000). Set UID/GID to the host account that should own imported and stored documents. The task creates `~/Paperless` as a symlink to the consume directory.

**Required secrets:** `postgres_password` and `secret_key` under `secrets.docker.paperless`. Use a strong persistent secret key; changing it can invalidate sessions and other cryptographic state.

**Optional configuration and integrations:** Drop documents into `~/Paperless` (the symlink to `consume/`) for import. Configure OCR languages and application settings in Paperless. The task uses the configured host timezone.

**Persistent data:** `~/.docker/paperless/postgres/`, `data/`, `media/`, `consume/` and `export/`.

**Maintenance:** Back up database, data, media, consume and export directories. Keep the UID/GID consistent across restores. Use Paperless's documented backup/restore procedure and avoid modifying files while an import is processing.

See the [complete service guide](../docker/paperless.md) for the full host-data example, encrypted-secret schema, wizard and maintenance commands.
