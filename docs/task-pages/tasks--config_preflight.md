# Configuration safety preflight

**Task module:** Task module: `tasks/config_preflight.py` · Dedicated operator reference

## Overview

Checks active inventory sources for duplicate top-level configuration keys and aborts before initialization or task preparation; runs for full, partial and dry-run deploys.

## Enablement and dependencies

Mandatory deploy.py preflight; intentionally read-only and not independently selectable.

## Configuration

**Configuration consumed:** `All active host/group data keys`, ` no feature flag`.

See the [configuration guide](../configuration.md) and [feature reference](../feature-reference.md) for accepted structures, defaults and feature gates.

## Further reading

- [Task reference](../tasks.md)
- [Feature reference](../feature-reference.md)
- [Configuration guide](../configuration.md)
- [Task pages index](index.md)

