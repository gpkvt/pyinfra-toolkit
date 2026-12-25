# VSCodium extensions and user settings

<small>Task module: `tasks/vscodium.py` · Dedicated operator reference</small>

## Purpose and behavior

Installs missing configured extensions and merges user settings without replacing unrelated preferences.

## Enablement and dependencies

Optional task gate; additive extension installation and merge-based settings.

See the [task reference](../tasks.md) for the full deployment gate and task ordering. `deploy.py` performs mandatory configuration preflight before initialization; full deployment and focused selections may have different dependency context. Run through the normal entry point unless intentionally diagnosing an isolated module.

## Configuration

**Configuration consumed:** `vscodium`, ` vscodium_enabled (default true)`, ` username`, ` homedir`.

Use the applicable host/group data files (tracked `.example` files are templates) and keep feature flags/defaults consistent with the task reference. The implementation and [feature reference](../feature-reference.md) remain authoritative for accepted structures and exact values. Every example group-data option must have an inline comment.

Preview with:

```sh
pyinfra inventory.py tasks/vscodium.py --dry --diff
pyinfra inventory.py tasks/vscodium.py
```

The first command previews this task directly; the second applies it directly. Direct module runs are supported for most tasks, but bypass `deploy.py`'s configuration preflight, inclusion/feature gates and orchestration. Check the task's dependencies and conditions first. Use `pyinfra inventory.py deploy.py --dry --diff` only when you want to preview the complete orchestrated deployment.

## Secrets and sensitive state

No task-specific secret; avoid putting access tokens in editor settings.

Store sensitive values only in encrypted `secrets.json.gpg` or the supported protected application configuration. Never include decrypted vault content in logs, diffs, docs, tests or tracked examples. See [secrets management](../secrets.md).

## Helpers, files and operations

Optional task gate; additive extension installation and merge-based settings. Review the module source and its concrete imports, templates and files before focused deployment. Shared orchestration is in [deploy.py](https://github.com/gpkvt/pyinfra-toolkit/blob/main/deploy.py) and initialization in [common.py](https://github.com/gpkvt/pyinfra-toolkit/blob/main/common.py); repository sync tools live in `scripts/`, deployed user utilities in `files/scripts/`, and task assets in `files/` or `templates/` where referenced.

## Idempotency and safety

The task is designed to reconcile declared state and avoid unnecessary changes. Review dry-run output before applying, preserve unrelated configuration and user data, and verify an unchanged second run is a no-op. Consider system/network/service access impact before applying privileged changes; no page-level summary replaces source review or a target-specific preview.

## Related documentation

- [Task reference](../tasks.md)
- [Feature reference](../feature-reference.md)
- [Configuration guide](../configuration.md)
- [Secrets management](../secrets.md)
- [Task pages index](index.md)
