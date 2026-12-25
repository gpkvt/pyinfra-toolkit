# Backup

<small>Task module: `tasks/workstation/backup.py` · Area: Workstation role</small>

## Purpose and behavior

`tasks/workstation/backup.py` — Deploys Borgmatic (default) or Restic with a dedicated exclusion file, cache filtering, compression, retention and manual integrity maintenance for local/rclone/Proton Drive repositories. Does not initialize repositories automatically. Optional Restic schedules, snapshot freshness checks and failure handlers are supported. — `backup.enabled`, `backup.schedule`, `backup.freshness_max_age_hours`, `backup.failure_unit`

Backup tools — tasks/workstation/backup.py — backup.enabled — Selects Borgmatic or Restic; Restic supports local and rclone/Proton Drive repositories, inventory-managed exclusions, cache filtering, compression, retention, integrity maintenance, optional scheduled jobs, snapshot freshness checks, failure-handler integration and verified sample restores.

tasks/workstation/backup.py — Workstation backup tools.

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
