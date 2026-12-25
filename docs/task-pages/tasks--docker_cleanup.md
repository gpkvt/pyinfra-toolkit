# Retired managed Docker services cleanup

**Task module:** Task module: `tasks/docker_cleanup.py` · Dedicated operator reference

## Overview

Reconciles obsolete pyinfra-managed Compose projects and user units even after docker config becomes empty.

## Enablement and dependencies

Ownership-aware cleanup stops/removes only obsolete managed containers/units; preserves bind-mounted data and unrelated containers.

## Configuration

**Configuration consumed:** `Current docker service definitions`, ` no separate enable key`.

See the [configuration guide](../configuration.md) and [feature reference](../feature-reference.md) for accepted structures, defaults and feature gates.

## Task-specific sensitive values

No credentials required. Never delete application data or legacy volumes.

## Further reading

- [Task reference](../tasks.md)
- [Feature reference](../feature-reference.md)
- [Configuration guide](../configuration.md)
- [Task pages index](index.md)

