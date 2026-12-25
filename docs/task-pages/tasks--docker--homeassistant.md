# Homeassistant

<small>Task module: `tasks/docker/homeassistant.py` · Area: Docker services</small>

## Purpose and behavior

homeassistant — tasks/docker/homeassistant.py — Home Assistant Container for smart-home discovery and automations.

tasks/docker/homeassistant.py — Home Assistant Container.

## Enablement

See the inclusion condition in the deployment [task reference](../tasks.md) and [feature reference](../feature-reference.md). Full deployments and focused task selections can differ; direct module execution may bypass orchestration checks.

## Configuration

Configure this service under `docker.homeassistant` in host or group data. Accepted service-specific fields and defaults are described in the [Docker service guide](../docker/homeassistant.md).

- Keep options in the applicable host/group data file and retain the documented defaults unless intentionally overriding them.
- Every example group-data option must have an inline explanation.
- Preview or apply this service module directly:

  ```sh
  pyinfra inventory.py tasks/docker/homeassistant.py --dry --diff
  pyinfra inventory.py tasks/docker/homeassistant.py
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

- [Docker service guide](../docker/homeassistant.md)
- [Configuration guide](../configuration.md)
- [Secrets management](../secrets.md)
- [Task overview](../tasks-overview.md)
- [Task pages index](index.md)


## Service-specific behavior and configuration

The following operational details are maintained from the service guide so this task page documents real behavior, configuration and data handling rather than only linking to references.

**Purpose:** Home automation platform for integrations, devices, dashboards and automations.

**Enable and configure:** Add `docker.homeassistant = {}`. Optional `image` defaults to `ghcr.io/home-assistant/home-assistant:stable`. It uses host networking for LAN discovery and listens on TCP 8123; this is not a loopback-only published port.

**Secrets:** No deployment secret is required. Integration tokens, passwords and other credentials are stored in Home Assistant's own configuration and should be protected by the host directory's permissions and backups.

**Optional configuration and integrations:** Hardware integrations that require USB, D-Bus or other host devices need additional explicit host configuration; this task does not grant those devices automatically. Review firewall access to TCP 8123 and restrict it to trusted networks. Home Assistant is intentionally outside Sablier so automations remain available independently of UI visits.

**Persistent data:** `~/.docker/homeassistant/config/`.

**Maintenance:** Back up the complete configuration directory, including `configuration.yaml`, `.storage`, database and secrets. For upgrades, read Home Assistant breaking changes and integration notices; do not jump across multiple major releases without checking migrations.

See the [complete service guide](../docker/homeassistant.md) for the full host-data example, encrypted-secret schema, wizard and maintenance commands.
