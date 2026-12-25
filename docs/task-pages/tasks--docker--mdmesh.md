# Mdmesh

<small>Task module: `tasks/docker/mdmesh.py` · Area: Docker services</small>

## Purpose and behavior

mdmesh — tasks/docker/mdmesh.py — Android-only MDM; PostgreSQL, server, edge and supervisor.

tasks/docker/mdmesh.py — MDMesh Android MDM.

## Enablement

See the inclusion condition in the deployment [task reference](../tasks.md) and [feature reference](../feature-reference.md). Full deployments and focused task selections can differ; direct module execution may bypass orchestration checks.

## Configuration

Configure this service under `docker.mdmesh` in host or group data. Accepted service-specific fields and defaults are described in the [Docker service guide](../docker/mdmesh.md).

- Keep options in the applicable host/group data file and retain the documented defaults unless intentionally overriding them.
- Every example group-data option must have an inline explanation.
- Preview or apply this service module directly:

  ```sh
  pyinfra inventory.py tasks/docker/mdmesh.py --dry --diff
  pyinfra inventory.py tasks/docker/mdmesh.py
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

- [Docker service guide](../docker/mdmesh.md)
- [Configuration guide](../configuration.md)
- [Secrets management](../secrets.md)
- [Task overview](../tasks-overview.md)
- [Task pages index](index.md)


## Service-specific behavior and configuration

The following operational details are maintained from the service guide so this task page documents real behavior, configuration and data handling rather than only linking to references.

**Purpose:** Self-hosted Android mobile-device management (MDM). It manages Android endpoints only; it is not a Linux endpoint manager.

**Enable and configure:** Add `docker.mdmesh` with a valid public `domain`; without the domain the task is skipped. Options: `version` (default `"latest"`, or pin a semantic version), `domain` (hostname only, no scheme or port), `port` (8030), `admin_email` (default `admin@<domain>`), `trusted_proxies` (default loopback CIDRs), `image_owner` and `github_repo`. The web edge binds to loopback and should be published through the existing Caddy HTTPS proxy.

**Required secrets:** `database_password`, `hash_secret` and `admin_password` under `secrets.docker.mdmesh`. Each must be at least 32 characters and must not contain quotes, backslashes or line breaks. Change the initial administrator password after first sign-in.

**Optional configuration and integrations:** Set `trusted_proxies` only to the actual reverse-proxy source CIDRs. The supervisor mounts the Docker socket and can control host containers; treat it as privileged. Sablier is forcibly disabled because device check-ins and enrollment need an always-available endpoint. The task resolves the latest stable GitHub release when `version = "latest"`; pin a semantic version for controlled upgrades.

**Persistent data:** `~/.docker/mdmesh/postgres/`, `server/`, `caddy/data/`, `caddy/config/`, `backups/` and bootstrap assets under `bootstrap/`.

**Maintenance:** Back up PostgreSQL and all runtime directories together. Bootstrap SQL is downloaded from the same tagged release as the images; seeding occurs only for a confirmed fresh database. Inconsistent databases fail closed and are never overwritten. Review release notes and pin versions before planned upgrades.

See the [complete service guide](../docker/mdmesh.md) for the full host-data example, encrypted-secret schema, wizard and maintenance commands.
