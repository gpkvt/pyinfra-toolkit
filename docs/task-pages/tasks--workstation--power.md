# Workstation power management

**Task module:** Task module: `tasks/workstation/power.py` · Dedicated operator reference

## Overview

Installs/enables selected TLP or Power Profiles Daemon and removes conflicting manager.

## Enablement and dependencies

Mutually exclusive power managers; opt-in and reconciles package/service state.

## Configuration

**Configuration consumed:** `power.enabled`, ` power.manager (tlp or power-profiles-daemon)`.

See the [configuration guide](../configuration.md) and [feature reference](../feature-reference.md) for accepted structures, defaults and feature gates.

## Further reading

- [Task reference](../tasks.md)
- [Feature reference](../feature-reference.md)
- [Configuration guide](../configuration.md)
- [Task pages index](index.md)

