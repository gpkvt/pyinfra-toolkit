# Docker battery monitor

**Task module:** Task module: `tasks/docker_power.py` · Dedicated operator reference

## Overview

Deploys monitor script/unit to stop configured containers during battery-saving conditions and restore them; avoids conflict with Sablier.

## Enablement and dependencies

Systemd monitor and validated container-name config; disabled/restored lifecycle must be preserved.

## Configuration

**Configuration consumed:** `docker`, ` docker_power_monitor`, ` docker_power_save`.

See the [configuration guide](../configuration.md) and [feature reference](../feature-reference.md) for accepted structures, defaults and feature gates.

## Task-specific sensitive values

No service secret. Restrict container names to intended managed workloads.

## Further reading

- [Task reference](../tasks.md)
- [Feature reference](../feature-reference.md)
- [Configuration guide](../configuration.md)
- [Task pages index](index.md)

