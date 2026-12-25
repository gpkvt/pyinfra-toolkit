# On-demand Docker startup

**Task module:** Task module: `tasks/docker_sablier.py` · Dedicated operator reference

## Overview

Deploys Sablier using Docker provider and labels so eligible containers start on demand; mutually exclusive with battery monitor.

## Enablement and dependencies

Sablier container/provider/Compose labels. Keep always-on jobs, device check-ins and network services out of on-demand policy.

## Configuration

**Configuration consumed:** `docker`, ` docker_sablier.enabled`, ` per-service docker.<service>.sablier`.

See the [configuration guide](../configuration.md) and [feature reference](../feature-reference.md) for accepted structures, defaults and feature gates.

## Task-specific sensitive values

No task-level credential; app secrets remain service vault values.

## Further reading

- [Task reference](../tasks.md)
- [Feature reference](../feature-reference.md)
- [Configuration guide](../configuration.md)
- [Task pages index](index.md)

