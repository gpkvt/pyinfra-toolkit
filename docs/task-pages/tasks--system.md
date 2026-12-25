# Operating-system baseline settings

**Task module:** Task module: `tasks/system.py` · Dedicated operator reference

## Overview

Manages hostname, timezone, locale, editor environment, keyboard, sysctl, udev and USBGuard configuration.

## Enablement and dependencies

System-wide changes; review USB policy and kernel settings before remote deployment; condition-aware operations.

## Configuration

**Configuration consumed:** `hostname`, ` timezone`, ` locale`, ` editor`, ` keyboard`, ` sysctl`, ` udev`, ` usbguard`, ` visual_editor`.

See the [configuration guide](../configuration.md) and [feature reference](../feature-reference.md) for accepted structures, defaults and feature gates.

## Further reading

- [Task reference](../tasks.md)
- [Feature reference](../feature-reference.md)
- [Configuration guide](../configuration.md)
- [Task pages index](index.md)

