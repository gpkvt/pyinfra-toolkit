# Forgejo

<small>Task module: `tasks/docker/forgejo.py` · Area: Docker services</small>

## Purpose and behavior

forgejo — tasks/docker/forgejo.py — Git hosting; web and optional SSH clone endpoint.

tasks/docker/forgejo.py — Forgejo.

## Enablement

See the inclusion condition in the deployment [task reference](../tasks.md) and [feature reference](../feature-reference.md). Full deployments and focused task selections can differ; direct module execution may bypass orchestration checks.

## Configuration

Configure this service under `docker.forgejo` in host or group data. Accepted service-specific fields and defaults are described in the [Docker service guide](../docker/forgejo.md).

- Keep options in the applicable host/group data file and retain the documented defaults unless intentionally overriding them.
- Every example group-data option must have an inline explanation.
- Preview or apply this service module directly:

  ```sh
  pyinfra inventory.py tasks/docker/forgejo.py --dry --diff
  pyinfra inventory.py tasks/docker/forgejo.py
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

- [Docker service guide](../docker/forgejo.md)
- [Configuration guide](../configuration.md)
- [Secrets management](../secrets.md)
- [Task overview](../tasks-overview.md)
- [Task pages index](index.md)


## Service-specific behavior and configuration

The following operational details are maintained from the service guide so this task page documents real behavior, configuration and data handling rather than only linking to references.

**Purpose:** Self-hosted Git forge for repositories, issues, pull requests and CI integrations.

**Enable and configure:** Add `docker.forgejo`. Options: `image` (default `codeberg.org/forgejo/forgejo:17`), `port` (8027), `ssh_port` (2222), `ssh_server` (default `False`) and `domain` (default `forgejo.21x9.org`). The HTTP interface is loopback-bound. The SSH host port is published for Git transport; the container SSH server option is separately configurable.

**Secrets:** No mandatory deployment secret is injected by this task. Create and manage administrator credentials, OAuth secrets, runner tokens and application secrets through Forgejo's supported UI/configuration. Do not put these in `@local.py`.

**Optional configuration and integrations:** Set the public hostname and reverse-proxy URL consistently. Enable the container SSH server only if you intend to use it; verify advertised clone URLs and firewall policy after changing SSH settings.

**Persistent data:** `~/.docker/forgejo/data/`.

**Maintenance:** Back up the complete data directory and any external runner configuration. Before upgrading across major Forgejo releases, read the release notes and backup/restore guidance. Keep SSH host keys and repository data together in backups.

See the [complete service guide](../docker/forgejo.md) for the full host-data example, encrypted-secret schema, wizard and maintenance commands.
