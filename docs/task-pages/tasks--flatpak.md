# User-scoped Flatpak apps

**Task module:** Task module: `tasks/flatpak.py` · Dedicated operator reference

## Overview

Installs configured app IDs only in the target user's installation; prefers user Flathub, skips installed apps, updates/cleans user apps/runtimes.

## Enablement and dependencies

Retries installs/updates up to three times, reports failures and retries on future runs; does not manage system-wide apps.

## Configuration

**Configuration consumed:** `flatpak_packages`, ` Flatpak executable detected at initialization`.

See the [configuration guide](../configuration.md) and [feature reference](../feature-reference.md) for accepted structures, defaults and feature gates.

## Further reading

- [Task reference](../tasks.md)
- [Feature reference](../feature-reference.md)
- [Configuration guide](../configuration.md)
- [Task pages index](index.md)

