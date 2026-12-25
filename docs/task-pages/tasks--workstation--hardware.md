# Firmware and CPU microcode tools

**Task module:** Task module: `tasks/workstation/hardware.py` · Dedicated operator reference

## Overview

Installs fwupd and optionally vendor CPU microcode; does not apply firmware updates automatically.

## Enablement and dependencies

Opt-in; firmware update execution remains an operator decision.

## Configuration

**Configuration consumed:** `hardware.enabled`, ` hardware.cpu_vendor (intel, amd or unset)`.

See the [configuration guide](../configuration.md) and [feature reference](../feature-reference.md) for accepted structures, defaults and feature gates.

## Further reading

- [Task reference](../tasks.md)
- [Feature reference](../feature-reference.md)
- [Configuration guide](../configuration.md)
- [Task pages index](index.md)

