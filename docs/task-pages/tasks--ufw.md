# UFW firewall policy

**Task module:** Task module: `tasks/ufw.py` · Dedicated operator reference

## Overview

Sets incoming deny/outgoing allow defaults, reconciles application/port/custom rules, then enables UFW.

## Enablement and dependencies

Rejects unknown profile names/actions/malformed custom rules; compares existing rules; review SSH access and lockout risk.

## Configuration

**Configuration consumed:** `ufw.enabled`, ` ufw application rules`, ` custom rule definitions`.

See the [configuration guide](../configuration.md) and [feature reference](../feature-reference.md) for accepted structures, defaults and feature gates.

## Further reading

- [Task reference](../tasks.md)
- [Feature reference](../feature-reference.md)
- [Configuration guide](../configuration.md)
- [Task pages index](index.md)

