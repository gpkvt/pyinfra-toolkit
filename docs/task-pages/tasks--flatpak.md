# Flatpak

<small>Task module: `tasks/flatpak.py` · Area: System and optional features</small>

## Purpose and behavior

`tasks/flatpak.py` — Flatpak executable detected during initialization — Installs configured Flatpak application IDs exclusively in the user's Flatpak installation, explicitly preferring the user-scoped Flathub remote when an app is available from multiple remotes; uses a sole alternative user remote when necessary, skips already-installed user apps, and updates/cleans up only user-scoped applications and runtimes. Install/update operations retry up to three times and allow subsequent deployment tasks to proceed after failures; failed downloads remain reported and are retried on a future run.

Flatpak — tasks/flatpak.py — Flatpak executable detected by common.initialize(check_flatpak=True). — Skipped when Flatpak is absent. Uses user-scoped remotes/apps; flatpak_packages supplies application IDs; optional signed remotes and explicit user permission overrides.

tasks/flatpak.py — User-scoped Flatpak management.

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
