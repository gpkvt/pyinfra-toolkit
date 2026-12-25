# Deploy

<small>Task module: `tasks/workstation/cosmic/deploy.py` · Area: COSMIC components</small>

## Purpose and behavior

`tasks/workstation/cosmic/deploy.py` — `cosmic` — Deploys explicitly enabled COSMIC appearance, window-management, input, custom-shortcut, panel, dock and workspace settings. Also supports selected saved display layouts and optional hardware-matched initial state.

COSMIC desktop — tasks/workstation/cosmic/deploy.py — cosmic.enabled — Master switch for appearance, window management, input, shortcuts, panel, dock, workspaces and optional config-file sync. Selected saved display layouts and opt-in hardware-matched initial state are managed.

tasks/workstation/cosmic/deploy.py — COSMIC subtask orchestration.

## Enablement

Included by the workstation feature mapping when its top-level configuration dictionary has `enabled: True`; COSMIC submodules also require the COSMIC master feature to be enabled.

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
