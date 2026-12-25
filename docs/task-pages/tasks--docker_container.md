# Docker Compose container helper

**Task module:** Task module: `tasks/docker_container.py` · Dedicated operator reference

## Overview

Creates/reconciles configured Compose services, persistent bind mounts, container labels and systemd/user lifecycle.

## Enablement and dependencies

Shared Compose deployment helper; persistent data stays under {{ homedir }}/.docker/<service>/.

## Configuration

**Configuration consumed:** `docker service dictionaries`, ` shared Docker config`.

See the [configuration guide](../configuration.md) and [feature reference](../feature-reference.md) for accepted structures, defaults and feature gates.

## Task-specific sensitive values

Reads service-scoped encrypted vault values; keep credentials out of plaintext host/group data.

## Further reading

- [Task reference](../tasks.md)
- [Feature reference](../feature-reference.md)
- [Configuration guide](../configuration.md)
- [Task pages index](index.md)

