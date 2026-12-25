# Hardened SSH client configuration

<small>Task module: `tasks/ssh_config.py` · Dedicated operator reference</small>

## Purpose and behavior

Renders global SSH client baseline followed by configured host entries; baseline sets secure host-key, forwarding and keepalive defaults.

## Enablement and dependencies

OpenSSH first-obtained values mean global Host * baseline may override later host-specific values; accept-new rejects changed host keys.

See the [task reference](../tasks.md) for the full deployment gate and task ordering. `deploy.py` performs mandatory configuration preflight before initialization; full deployment and focused selections may have different dependency context. Run through the normal entry point unless intentionally diagnosing an isolated module.

## Configuration

**Configuration consumed:** `ssh_config`, ` username`, ` homedir`.

Use the applicable host/group data files (tracked `.example` files are templates) and keep feature flags/defaults consistent with the task reference. The implementation and [feature reference](../feature-reference.md) remain authoritative for accepted structures and exact values. Every example group-data option must have an inline comment.

Preview with:

```sh
pyinfra inventory.py tasks/ssh_config.py --dry --diff
pyinfra inventory.py tasks/ssh_config.py
```

The first command previews this task directly; the second applies it directly. Direct module runs are supported for most tasks, but bypass `deploy.py`'s configuration preflight, inclusion/feature gates and orchestration. Check the task's dependencies and conditions first. Use `pyinfra inventory.py deploy.py --dry --diff` only when you want to preview the complete orchestrated deployment.

## Secrets and sensitive state

SSH private keys/passphrases are handled by ssh_keys/secrets.ssh, not SSH client config.

Store sensitive values only in encrypted `secrets.json.gpg` or the supported protected application configuration. Never include decrypted vault content in logs, diffs, docs, tests or tracked examples. See [secrets management](../secrets.md).

## Helpers, files and operations

OpenSSH first-obtained values mean global Host * baseline may override later host-specific values; accept-new rejects changed host keys. Review the module source and its concrete imports, templates and files before focused deployment. Shared orchestration is in [deploy.py](https://github.com/gpkvt/pyinfra-toolkit/blob/main/deploy.py) and initialization in [common.py](https://github.com/gpkvt/pyinfra-toolkit/blob/main/common.py); repository sync tools live in `scripts/`, deployed user utilities in `files/scripts/`, and task assets in `files/` or `templates/` where referenced.

## Idempotency and safety

The task is designed to reconcile declared state and avoid unnecessary changes. Review dry-run output before applying, preserve unrelated configuration and user data, and verify an unchanged second run is a no-op. Consider system/network/service access impact before applying privileged changes; no page-level summary replaces source review or a target-specific preview.

## Related documentation

- [Task reference](../tasks.md)
- [Feature reference](../feature-reference.md)
- [Configuration guide](../configuration.md)
- [Secrets management](../secrets.md)
- [Task pages index](index.md)
