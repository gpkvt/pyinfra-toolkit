# Apparmor

<small>Task module: `tasks/apparmor.py` · Area: System and optional features</small>

## Purpose and behavior

`tasks/apparmor.py` — `apparmor_profiles` — Loads/enforces configured AppArmor profiles.

AppArmor — tasks/apparmor.py — apparmor_profiles is truthy and apparmor_enabled (default true). — Loads/enforces configured profiles.

tasks/apparmor.py — AppArmor profile enforcement.

## Enablement

See the inclusion condition in the deployment [task reference](../tasks.md) and [feature reference](../feature-reference.md). Full deployments and focused task selections can differ; direct module execution may bypass orchestration checks.

## Configuration

Use host/group data rather than editing task code. The exact keys, gates and defaults are listed in the [Task reference](../tasks.md) and [feature reference](../feature-reference.md).

- Keep options in the applicable host/group data file and retain the documented defaults unless intentionally overriding them.
- Every example group-data option must have an inline explanation.
- Use `pyinfra inventory.py deploy.py --dry --diff` to preview the full deployment; focused runs must still respect the documented gates and shared dependencies.

## Secrets

No task-specific secret field is explicitly identified in the matching task-reference entry. If the task requires authentication indirectly, keep credentials in the encrypted vault; see [Secrets management](../secrets.md).

## Helpers, templates and assets

Shared initialization and orchestration are handled by [`deploy.py`](https://github.com/gpkvt/pyinfra-toolkit/blob/main/deploy.py) and [`common.py`](https://github.com/gpkvt/pyinfra-toolkit/blob/main/common.py). Review the module and referenced templates/files for any task-specific helpers.

- Static task assets and templates are under `files/` and `templates/`; use the actual paths referenced by the module as the source of truth.
- Repository maintenance/sync helpers live under `scripts/`; deployed user utilities live under `files/scripts/`.

## Idempotency and safety

The task is intended to reconcile desired host state without unnecessary changes. Review its operations and conditions before deployment, preserve existing user data and credentials, and use dry-run output to check planned changes. For Docker tasks, persistent application state uses host bind mounts under `{{ homedir }}/.docker/<service>/`; service retirement must preserve data and unrelated containers.

## Related documentation

- [Task reference](../tasks.md) and [feature reference](../feature-reference.md)
- [Configuration guide](../configuration.md)
- [Secrets management](../secrets.md)
- [Task overview](../tasks-overview.md)
- [Task pages index](index.md)


## Implementation details

### Module documentation

AppArmor hardening for Pop!_OS 24.04 LTS.

Installs AppArmor utilities, enables the service, enforces
configured profiles and reloads policies only when enforcement
changes are required.

### Configuration consumed by this task

- Task configuration is read from the loaded host/group data and any vault values explicitly referenced by this module. Defaults and gates are the ones in the implementation; unset optional values remain disabled or use their declared fallback.
- [Inspect the actual configuration reads and defaults in `tasks/apparmor.py`](https://github.com/gpkvt/pyinfra-toolkit/blob/main/tasks/apparmor.py). Do not place credentials in plaintext inventory; values read from `secrets` belong in the encrypted vault.

### Operations, helpers and assets

This module's operation flow, imported helpers, templates and file assets are defined by its source. Review those concrete imports and operation names before a focused deployment; preview with `pyinfra inventory.py deploy.py --dry --diff` to see which operations and conditions apply.
