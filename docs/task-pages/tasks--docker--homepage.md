# Homepage

<small>Task module: `tasks/docker/homepage.py` · Area: Docker services</small>

## Purpose and behavior

homepage — tasks/docker/homepage.py — Service dashboard, widgets, services, bookmarks and icon synchronization.

tasks/docker/homepage.py — Homepage.

## Enablement

See the inclusion condition in the deployment [task reference](../tasks.md) and [feature reference](../feature-reference.md). Full deployments and focused task selections can differ; direct module execution may bypass orchestration checks.

## Configuration

Configure this service under `docker.homepage` in host or group data. Accepted service-specific fields and defaults are described in the [Docker service guide](../docker/homepage.md).

- Keep options in the applicable host/group data file and retain the documented defaults unless intentionally overriding them.
- Every example group-data option must have an inline explanation.
- Preview or apply this service module directly:

  ```sh
  pyinfra inventory.py tasks/docker/homepage.py --dry --diff
  pyinfra inventory.py tasks/docker/homepage.py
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

- [Docker service guide](../docker/homepage.md)
- [Configuration guide](../configuration.md)
- [Secrets management](../secrets.md)
- [Task overview](../tasks-overview.md)
- [Task pages index](index.md)


## Service-specific behavior and configuration

The following operational details are maintained from the service guide so this task page documents real behavior, configuration and data handling rather than only linking to references.

**Purpose:** Customizable start page/dashboard aggregating links, service status and optional widgets.

**Enable and configure:** Add `docker.homepage`. Options: `image` (default `ghcr.io/gethomepage/homepage:latest`), `port` (8020), `domain` (`homepage.21x9.org`), plus optional `settings`, `services`, `bookmarks`, `widgets`, `docker`, `kubernetes`, `proxmox`, `environment` and `glances` mappings. Use `environment` only for non-secret defaults; encrypted `secrets.docker.homepage.environment` values override them. These are rendered into separate YAML files under `config/`. Glances can optionally be deployed as a host system service when its configuration is present.

**Secrets:** Optional API keys and widget credentials belong under `secrets.docker.homepage.environment`. Encrypted values override matching public environment values. Do not put API tokens in widget YAML or service definitions. Homepage does not receive Docker socket access from this task.

**Optional configuration and integrations:** Linkwarden bookmark synchronization can reuse the encrypted Linkwarden API credential. Custom icons/images are synchronized additively, preserving local-only files. Keep the dashboard behind a trusted reverse proxy, VPN or Homepage authentication because widgets may display sensitive infrastructure information.

**Persistent data:** `~/.docker/homepage/config/`, `public/icons/` and `public/images/`.

**Maintenance:** Back up the config directory and private environment values. Keep API keys scoped read-only where possible and rotate them through the source service. Review widget compatibility after Homepage upgrades.

See the [complete service guide](../docker/homepage.md) for the full host-data example, encrypted-secret schema, wizard and maintenance commands.
