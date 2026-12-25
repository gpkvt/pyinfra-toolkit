# SMART and NVMe monitoring tools

**Task module:** Task module: `tasks/workstation/storage.py` · Dedicated operator reference

## Overview

Installs smartmontools and nvme-cli; optionally manages selected disk health checks and systemd failure handlers.

## Enablement and dependencies

Opt-in; target disk selection matters, checks do not automatically repair/format disks.

## Configuration

**Configuration consumed:** `storage.enabled`, ` storage.health_checks`.

See the [configuration guide](../configuration.md) and [feature reference](../feature-reference.md) for accepted structures, defaults and feature gates.

## Further reading

- [Task reference](../tasks.md)
- [Feature reference](../feature-reference.md)
- [Configuration guide](../configuration.md)
- [Task pages index](index.md)

