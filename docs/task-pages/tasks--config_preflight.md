# Config Preflight

<small>Task module: `tasks/config_preflight.py` · Area: System and optional features</small>

## Purpose and behavior

`tasks/config_preflight.py` — Aborts preparation on duplicate top-level configuration keys across active sources; no operations or secret reads. — [Duplicate configuration keys](../configuration.md#duplicate-configuration-keys)

tasks/config_preflight.py — Reject duplicate keys across loaded configuration sources. — [Duplicate configuration keys](../configuration.md#duplicate-configuration-keys); no target operations.

tasks/config_preflight.py — Mandatory read-only configuration collision check.

## Enablement

Mandatory read-only preflight executed before initialization on full and partial deployment runs, including dry runs. It is not a selectable task.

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

pyinfra-toolkit | Usage and configuration preflight

Run from the repository root (Debian/Ubuntu targets):
  uv sync                         Install/update Python dependencies
  source .venv/bin/activate       Activate the environment
  make help                       List repository commands

Configuration:
  inventory.py                    Hosts, groups and connection settings
  group_data/@local.py            Local host settings
  group_data/workstation.py       Shared workstation settings
  group_data/*.py.example         Examples; copy only when missing, then review
  secrets.json.gpg                Encrypted credentials (gpg-vault create/edit)
  Enable only needed features; keep private inventory and secrets out of Git.

Deployment:
  pyinfra inventory.py deploy.py --limit @local --dry --diff
  pyinfra inventory.py deploy.py --limit @local --diff
  Preview first; use the appropriate host limit and privileges for your target.
  Optional partial deployment: PYINFRA_TOOLKIT_TASKS=tasks/system.py
  (prefix the deployment command; normal configuration gates still apply).

Import existing local settings into inventory (run as the desktop user):
  python3 scripts/sync-all.py                   Preview supported collectors
  python3 scripts/sync-all.py --only apt --only flatpak
  python3 scripts/sync-all.py --skip usbguard --skip ufw
  python3 scripts/sync-all.py --write           Write reviewed inventory changes
  python3 scripts/sync-apt.py --sync-sources    Include APT repositories
  python3 scripts/sync-cosmic.py                Preview COSMIC settings
  Individual sync scripts: apt, flatpak, system, hosts, udev, cron, ssh,
  usbguard, ufw, cosmic, mullvad-browser, vscodium (scripts/sync-NAME.py).
  Use --help for collector-specific options, --target local/workstation
  or --inventory PATH for destinations, --no-diff or --no-verbose for less output.
  Default: preview only; COSMIC targets workstation, others local in sync-all.
  --write edits inventory, not the live system; it never triggers deployment.
  Sensitive values are withheld from inventory; manage them in the vault.
  Linkwarden bookmark/icon sync is separate: scripts/sync-linkwarden.py --help.

Other tools:
  make docs       Build searchable local documentation (site/index.html)
  make manager    Build the optional COSMIC deployment manager
  make check      Run developer checks (uv sync --extra dev first)
  gpg-vault edit  Edit the encrypted vault (after installing the helper)
  See README.md, docs/configuration.md and docs/deployment.md for details.

Preflight checks duplicate, obsolete and invalid configuration keys before
loading secrets or preparing operations. Resolve reported errors before retrying.

### Configuration consumed by this task

- Task configuration is read from the loaded host/group data and any vault values explicitly referenced by this module. Defaults and gates are the ones in the implementation; unset optional values remain disabled or use their declared fallback.
- [Inspect the actual configuration reads and defaults in `tasks/config_preflight.py`](https://github.com/gpkvt/pyinfra-toolkit/blob/main/tasks/config_preflight.py). Do not place credentials in plaintext inventory; values read from `secrets` belong in the encrypted vault.

### Operations, helpers and assets

This module's operation flow, imported helpers, templates and file assets are defined by its source. Review those concrete imports and operation names before a focused deployment; preview with `pyinfra inventory.py deploy.py --dry --diff` to see which operations and conditions apply.
