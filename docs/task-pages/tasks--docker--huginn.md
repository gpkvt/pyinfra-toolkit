# Huginn

<small>Task module: `tasks/docker/huginn.py` · Area: Docker services</small>

## Purpose and behavior

huginn — tasks/docker/huginn.py — Automation agents; PostgreSQL, web process, worker and encrypted secrets.

tasks/docker/huginn.py — Huginn event automation and PostgreSQL.

## Enablement

See the inclusion condition in the deployment [task reference](../tasks.md) and [feature reference](../feature-reference.md). Full deployments and focused task selections can differ; direct module execution may bypass orchestration checks.

## Configuration

Configure this service under `docker.huginn` in host or group data. Accepted service-specific fields and defaults are described in the [Docker service guide](../docker/huginn.md).

- Keep options in the applicable host/group data file and retain the documented defaults unless intentionally overriding them.
- Every example group-data option must have an inline explanation.
- Preview or apply this service module directly:

  ```sh
  pyinfra inventory.py tasks/docker/huginn.py --dry --diff
  pyinfra inventory.py tasks/docker/huginn.py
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

- [Docker service guide](../docker/huginn.md)
- [Configuration guide](../configuration.md)
- [Secrets management](../secrets.md)
- [Task overview](../tasks-overview.md)
- [Task pages index](index.md)


## Service-specific behavior and configuration

The following operational details are maintained from the service guide so this task page documents real behavior, configuration and data handling rather than only linking to references.

**Purpose:** Event-driven automation platform built from agents that monitor, transform and act on events; includes web and threaded worker services with PostgreSQL.

**Enable and configure:** Add `docker.huginn` and set the required public `domain`. Options: `image` (default `ghcr.io/huginn/huginn-single-process:latest`), `postgres_image` (default `postgres:16-alpine`), `port` (8028), `seed_username` (default `admin`) and `enable_smokescreen` (default `True`). The PostgreSQL major version is configurable; changing it requires a database migration, not merely an image pull.

**Required secrets:** `postgres_password`, `app_secret_token`, `seed_password` and `invitation_code` under `secrets.docker.huginn`. Values must be URL-safe single-line random strings; the app token must be at least 32 characters and the other values at least 16 characters. These secrets are needed before the service task can prepare deployment.

**Optional configuration and integrations:** Smokescreen is enabled by default to block outbound requests to private/link-local networks; disabling it changes the SSRF protection boundary. Review each agent's outbound destinations and credentials.

**Persistent data:** `~/.docker/huginn/postgres/` (PostgreSQL UID/GID 70:70); Compose and private environment files are in the same project directory.

**Maintenance:** Back up PostgreSQL with a consistent database dump and preserve the encrypted vault values. Export/review important agents before major upgrades. Pin both application and database images when reproducibility is required.

See the [complete service guide](../docker/huginn.md) for the full host-data example, encrypted-secret schema, wizard and maintenance commands.
