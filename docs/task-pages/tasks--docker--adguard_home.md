# Adguard Home

<small>Task module: `tasks/docker/adguard_home.py` · Area: Docker services</small>

## Purpose and behavior

adguard_home — tasks/docker/adguard_home.py — AdGuard Home DNS filtering; host networking and firewall review required.

tasks/docker/adguard_home.py — AdGuard Home.

## Enablement

See the inclusion condition in the deployment [task reference](../tasks.md) and [feature reference](../feature-reference.md). Full deployments and focused task selections can differ; direct module execution may bypass orchestration checks.

## Configuration

Configure this service under `docker.adguard_home` in host or group data. Accepted service-specific fields and defaults are described in the [Docker service guide](../docker/adguard_home.md).

- Keep options in the applicable host/group data file and retain the documented defaults unless intentionally overriding them.
- Every example group-data option must have an inline explanation.
- Preview or apply this service module directly:

  ```sh
  pyinfra inventory.py tasks/docker/adguard_home.py --dry --diff
  pyinfra inventory.py tasks/docker/adguard_home.py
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

- [Docker service guide](../docker/adguard_home.md)
- [Configuration guide](../configuration.md)
- [Secrets management](../secrets.md)
- [Task overview](../tasks-overview.md)
- [Task pages index](index.md)


## Service-specific behavior and configuration

The following operational details are maintained from the service guide so this task page documents real behavior, configuration and data handling rather than only linking to references.

**Purpose:** Network-wide DNS resolver, filtering and DNS rewrites for LAN and WireGuard clients.

**Enable and configure:** Add `docker.adguard_home = {}`. Optional `image` defaults to `adguard/adguardhome:v0.107.80`; `web_port` defaults to `3000`. It uses host networking so DNS listens directly on TCP/UDP 53. The task reconciles the web UI address to `127.0.0.1:<web_port>` after initial setup.

**Secrets:** No deployment secret is required. DNS allowlists, upstream resolvers, filters and administrator credentials are configured in AdGuard Home itself and persisted in its configuration directory; they are not generated from inventory.

**Optional configuration and integrations:** Configure DNS rewrites and upstreams in the AdGuard UI. If remote clients need DNS, create narrowly scoped firewall rules and client access policies. Do not expose an unrestricted recursive resolver to the Internet.

**Persistent data:** `~/.docker/adguard_home/conf/` and `~/.docker/adguard_home/work/`.

**Maintenance:** Back up both directories, especially `conf/AdGuardHome.yaml`. Review upstream release notes before changing the image tag. Host networking means port 53 and the setup/UI ports must be checked against existing host listeners.

See the [complete service guide](../docker/adguard_home.md) for the full host-data example, encrypted-secret schema, wizard and maintenance commands.
