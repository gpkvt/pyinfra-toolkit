# Timetagger

<small>Task module: `tasks/docker/timetagger.py` · Area: Docker services</small>

## Purpose and behavior

timetagger — tasks/docker/timetagger.py — Time tracking; credentials stored in mode-0600 environment file.

tasks/docker/timetagger.py — TimeTagger.

## Enablement

See the inclusion condition in the deployment [task reference](../tasks.md) and [feature reference](../feature-reference.md). Full deployments and focused task selections can differ; direct module execution may bypass orchestration checks.

## Configuration

Configure this service under `docker.timetagger` in host or group data. Accepted service-specific fields and defaults are described in the [Docker service guide](../docker/timetagger.md).

- Keep options in the applicable host/group data file and retain the documented defaults unless intentionally overriding them.
- Every example group-data option must have an inline explanation.
- Preview or apply this service module directly:

  ```sh
  pyinfra inventory.py tasks/docker/timetagger.py --dry --diff
  pyinfra inventory.py tasks/docker/timetagger.py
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

- [Docker service guide](../docker/timetagger.md)
- [Configuration guide](../configuration.md)
- [Secrets management](../secrets.md)
- [Task overview](../tasks-overview.md)
- [Task pages index](index.md)


## Service-specific behavior and configuration

The following operational details are maintained from the service guide so this task page documents real behavior, configuration and data handling rather than only linking to references.

**Purpose:** Self-hosted time tracking and timesheet application.

**Enable and configure:** Add `docker.timetagger`. Options: `port` (8080) and `rfp_compatibility` (default `False`). The compatibility flag deploys a local launcher patch for a specific Firefox/Mullvad compatibility issue; it is opt-in.

**Required secret:** `secrets.docker.timetagger.credentials` must be a single-line `username:bcrypt-hash` value. It is written to `~/.docker/timetagger/.env` with mode `0600` and excluded from Compose diffs.

**Optional configuration and integrations:** Enable `rfp_compatibility` only when the affected browser compatibility behavior is needed. The patch is deployed as a separate helper file and triggers service reconciliation when changed.

**Persistent data:** `~/.docker/timetagger/` (application data and private `.env`).

**Maintenance:** Back up the application data directory and preserve the credential hash in the vault. If disabling the compatibility patch, recreate/reconcile the container as documented so the upstream launcher is restored.

See the [complete service guide](../docker/timetagger.md) for the full host-data example, encrypted-secret schema, wizard and maintenance commands.
