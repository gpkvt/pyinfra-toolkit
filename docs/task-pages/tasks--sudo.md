# Custom sudoers policy

**Task module:** Task module: `tasks/sudo.py` · Dedicated operator reference

## Overview

Writes custom rules to /etc/sudoers.d/99-local, validates with visudo and applies restrictive permissions.

## Enablement and dependencies

Validation before accepting policy; malformed sudoers config should fail deployment rather than risk sudo access.

## Configuration

**Configuration consumed:** `sudoers_rules`.

See the [configuration guide](../configuration.md) and [feature reference](../feature-reference.md) for accepted structures, defaults and feature gates.

## Further reading

- [Task reference](../tasks.md)
- [Feature reference](../feature-reference.md)
- [Configuration guide](../configuration.md)
- [Task pages index](index.md)

