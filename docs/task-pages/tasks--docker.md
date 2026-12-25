# Docker engine and service dispatch

**Task module:** Task module: `tasks/docker.py` · Dedicated operator reference

## Overview

Installs Docker and establishes shared Compose/systemd deployment flow for configured services.

## Enablement and dependencies

Shared Docker config resolver and Compose helper; dispatches configured services and lifecycle integrations.

## Configuration

**Configuration consumed:** `docker_install`, ` docker`, ` docker_power_monitor`, ` docker_sablier`.

See the [configuration guide](../configuration.md) and [feature reference](../feature-reference.md) for accepted structures, defaults and feature gates.

## Task-specific sensitive values

Service-specific credentials belong in encrypted secrets.json.gpg; Docker socket access is effectively root-equivalent.

## Further reading

- [Task reference](../tasks.md)
- [Feature reference](../feature-reference.md)
- [Configuration guide](../configuration.md)
- [Task pages index](index.md)

