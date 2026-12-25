# Portainer

<small>Task module: `tasks/docker/portainer.py` · Area: Docker services</small>

## Purpose and behavior

portainer — tasks/docker/portainer.py — Docker management UI; privileged host control.

tasks/docker/portainer.py — Portainer.

## Enablement

See the inclusion condition in the deployment [task reference](../tasks.md) and [feature reference](../feature-reference.md). Full deployments and focused task selections can differ; direct module execution may bypass orchestration checks.

## Configuration

Configure this service under `docker.portainer` in host or group data. Accepted service-specific fields and defaults are described in the [Docker service guide](../docker/portainer.md).

- Keep options in the applicable host/group data file and retain the documented defaults unless intentionally overriding them.
- Every example group-data option must have an inline explanation.
- Preview or apply this service module directly:

  ```sh
  pyinfra inventory.py tasks/docker/portainer.py --dry --diff
  pyinfra inventory.py tasks/docker/portainer.py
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

- [Docker service guide](../docker/portainer.md)
- [Configuration guide](../configuration.md)
- [Secrets management](../secrets.md)
- [Task overview](../tasks-overview.md)
- [Task pages index](index.md)


## Service-specific behavior and configuration

The following operational details are maintained from the service guide so this task page documents real behavior, configuration and data handling rather than only linking to references.

**Purpose:** Web UI for administering Docker containers, images, networks and related resources.

**Enable and configure:** Add `docker.portainer`. Options: `image` (default `portainer/portainer-ce:lts`) and `port` (9000).

**Secrets:** No deployment secret is injected. Set up the Portainer administrator account during first-run onboarding and manage credentials through Portainer.

**Optional configuration and integrations:** Portainer mounts the Docker socket and therefore has administrative control over the Docker host. Keep it restricted to loopback behind a trusted authenticated reverse proxy or VPN; do not expose it directly to the Internet.

**Persistent data:** `~/.docker/portainer/data/`.

**Maintenance:** Back up the data directory and preserve Portainer's encryption key/configuration if separately configured. Treat Portainer upgrades as privileged host-management changes and review release notes before applying them.

See the [complete service guide](../docker/portainer.md) for the full host-data example, encrypted-secret schema, wizard and maintenance commands.
