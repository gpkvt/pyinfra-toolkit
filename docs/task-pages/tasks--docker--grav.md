# Grav

<small>Task module: `tasks/docker/grav.py` · Area: Docker services</small>

## Purpose and behavior

grav — tasks/docker/grav.py — Grav CMS; image/channel/setup/scheduler options.

tasks/docker/grav.py — Grav.

## Enablement

See the inclusion condition in the deployment [task reference](../tasks.md) and [feature reference](../feature-reference.md). Full deployments and focused task selections can differ; direct module execution may bypass orchestration checks.

## Configuration

Configure this service under `docker.grav` in host or group data. Accepted service-specific fields and defaults are described in the [Docker service guide](../docker/grav.md).

- Keep options in the applicable host/group data file and retain the documented defaults unless intentionally overriding them.
- Every example group-data option must have an inline explanation.
- Preview or apply this service module directly:

  ```sh
  pyinfra inventory.py tasks/docker/grav.py --dry --diff
  pyinfra inventory.py tasks/docker/grav.py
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

- [Docker service guide](../docker/grav.md)
- [Configuration guide](../configuration.md)
- [Secrets management](../secrets.md)
- [Task overview](../tasks-overview.md)
- [Task pages index](index.md)


## Service-specific behavior and configuration

The following operational details are maintained from the service guide so this task page documents real behavior, configuration and data handling rather than only linking to references.

**Purpose:** Flat-file content management system for websites.

**Enable and configure:** Add `docker.grav`. Options: `image` (default `getgrav/grav:1.7`), `port` (8080), `channel` (`"stable"`), `setup` (`True`), `scheduler` (`True`) and `fix_permissions` (`True`).

**Secrets:** No deployment secret is required. Manage Grav administrator accounts and plugin credentials inside Grav; store any external integration credentials in the vault rather than inventory.

**Optional configuration and integrations:** The setup, scheduler and permission-repair flags control upstream image startup behavior. Disable automatic permission repair only when you have a deliberate ownership policy and understand the image's expectations.

**Persistent data:** `~/.docker/grav/data/` (container-managed `www-data` ownership).

**Maintenance:** Back up the full data directory, including user content, themes, plugins and configuration. Grav is file-based, so restore the complete directory as a consistent unit. Review plugin compatibility before image upgrades.

See the [complete service guide](../docker/grav.md) for the full host-data example, encrypted-secret schema, wizard and maintenance commands.
