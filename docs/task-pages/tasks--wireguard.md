# WireGuard installation and interface config

**Task module:** Task module: `tasks/wireguard.py` · Dedicated operator reference

## Overview

Installs WireGuard and writes /etc/wireguard/<interface>.conf from configured interface/peer definitions; does not start service.

## Enablement and dependencies

Configuration and activation are separate tasks; restrict config permissions and review routes before enabling VPN.

## Configuration

**Configuration consumed:** `wireguard_config`, ` wireguard_enabled (default true)`, ` secrets.wireguard`.

See the [configuration guide](../configuration.md) and [feature reference](../feature-reference.md) for accepted structures, defaults and feature gates.

## Task-specific sensitive values

Private keys and peer secrets belong in encrypted secrets.wireguard.

## Further reading

- [Task reference](../tasks.md)
- [Feature reference](../feature-reference.md)
- [Configuration guide](../configuration.md)
- [Task pages index](index.md)

