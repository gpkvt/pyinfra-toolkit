# Vaultwarden

<small>Task module: `tasks/docker/vaultwarden.py` · Area: Docker services</small>

## Purpose and behavior

vaultwarden — tasks/docker/vaultwarden.py — Bitwarden-compatible password manager; admin token in encrypted secrets.

tasks/docker/vaultwarden.py — Vaultwarden.

## Enablement

See the inclusion condition in the deployment [task reference](../tasks.md) and [feature reference](../feature-reference.md). Full deployments and focused task selections can differ; direct module execution may bypass orchestration checks.

## Configuration

Configure this service under `docker.vaultwarden` in host or group data. Accepted service-specific fields and defaults are described in the [Docker service guide](../docker/vaultwarden.md).

- Keep options in the applicable host/group data file and retain the documented defaults unless intentionally overriding them.
- Every example group-data option must have an inline explanation.
- Preview or apply this service module directly:

  ```sh
  pyinfra inventory.py tasks/docker/vaultwarden.py --dry --diff
  pyinfra inventory.py tasks/docker/vaultwarden.py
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

- [Docker service guide](../docker/vaultwarden.md)
- [Configuration guide](../configuration.md)
- [Secrets management](../secrets.md)
- [Task overview](../tasks-overview.md)
- [Task pages index](index.md)


## Service-specific behavior and configuration

The following operational details are maintained from the service guide so this task page documents real behavior, configuration and data handling rather than only linking to references.

**Purpose:** Lightweight Bitwarden-compatible password manager server.

**Enable and configure:** Add `docker.vaultwarden`. Options: `image` (default `vaultwarden/server:latest`), `port` (8018) and `domain` (default `https://vaultwarden.21x9.org`).

**Optional secret:** `secrets.docker.vaultwarden.admin_token` is an optional Argon2 PHC hash for the administrative interface. Generate it using the upstream container's `/vaultwarden hash` command. The plaintext admin token must never be stored in inventory or the vault in place of the hash.

**Optional configuration and integrations:** Public signups and invitations are disabled by default. Keep the service behind HTTPS and verify WebSocket support in the reverse proxy for client synchronization. Enable administrative access only when needed and protect the admin endpoint.

**Persistent data:** `~/.docker/vaultwarden/`.

**Maintenance:** Back up the complete data directory and preserve the encryption/configuration keys. Verify backup restores before upgrading; client compatibility and database migrations should be checked against upstream release notes.

See the [complete service guide](../docker/vaultwarden.md) for the full host-data example, encrypted-secret schema, wizard and maintenance commands.
