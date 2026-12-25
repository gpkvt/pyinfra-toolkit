# AppArmor profile hardening

**Task module:** Task module: `tasks/apparmor.py` · Dedicated operator reference

## Overview

Loads/enforces configured profiles; installs AppArmor utilities and enables policy enforcement only when profiles are configured.

## Enablement and dependencies

System packages/service and profile enforcement; deployment gate is in deploy.py.

## Configuration

**Configuration consumed:** `apparmor_profiles`, ` apparmor_enabled (default true)`.

See the [configuration guide](../configuration.md) and [feature reference](../feature-reference.md) for accepted structures, defaults and feature gates.

## Further reading

- [Task reference](../tasks.md)
- [Feature reference](../feature-reference.md)
- [Configuration guide](../configuration.md)
- [Task pages index](index.md)

