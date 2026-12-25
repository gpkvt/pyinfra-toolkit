# Wg Easy

<small>Task module: `tasks/docker/wg-easy.py` · Area: Docker services</small>

## Purpose and behavior

wg-easy — tasks/docker/wg-easy.py — WireGuard web administration and UDP endpoint.

tasks/docker/wg-easy.py — WG-Easy.

## Enablement

See the inclusion condition in the deployment [task reference](../tasks.md) and [feature reference](../feature-reference.md). Full deployments and focused task selections can differ; direct module execution may bypass orchestration checks.

## Configuration

Configure this service under `docker.wg-easy` in host or group data. Accepted service-specific fields and defaults are described in the [Docker service guide](../docker/wg-easy.md).

- Keep options in the applicable host/group data file and retain the documented defaults unless intentionally overriding them.
- Every example group-data option must have an inline explanation.
- Preview or apply this service module directly:

  ```sh
  pyinfra inventory.py tasks/docker/wg-easy.py --dry --diff
  pyinfra inventory.py tasks/docker/wg-easy.py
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

- [Docker service guide](../docker/wg-easy.md)
- [Configuration guide](../configuration.md)
- [Secrets management](../secrets.md)
- [Task overview](../tasks-overview.md)
- [Task pages index](index.md)


## Service-specific behavior and configuration

The following operational details are maintained from the service guide so this task page documents real behavior, configuration and data handling rather than only linking to references.

**Purpose:** Web-based management UI for WireGuard VPN peers and configuration.

**Enable and configure:** Add `docker["wg-easy"]`. Options: `image` (default `ghcr.io/wg-easy/wg-easy:15`) and `ui_port` (default 51821). The UI is loopback-bound; WireGuard listens on UDP 51820. WG-Easy v15 asks for the public endpoint during its initial setup wizard rather than using the legacy `WG_HOST` environment variable.

**Secrets:** No separate deployment secret is injected by this task. WG-Easy manages its own VPN keys and peer credentials in its persistent state. Protect access to the UI and the host data directory.

**Optional configuration and integrations:** Configure the public VPN endpoint and allowed client networks in the WG-Easy setup/UI. Open UDP 51820 only where VPN clients must connect; keep the management UI behind a trusted HTTPS reverse proxy or VPN. This service is distinct from the repository's host WireGuard interface configuration.

**Persistent data:** `~/.docker/wg-easy/`.

**Maintenance:** Back up the complete data directory, including server keys and peer configurations. Keep a secure offline copy of recovery material. After upgrades, verify existing peer profiles and client connectivity before removing old backups.

See the [complete service guide](../docker/wg-easy.md) for the full host-data example, encrypted-secret schema, wizard and maintenance commands.
