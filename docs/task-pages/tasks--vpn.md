# Conditional WireGuard activation

**Task module:** Task module: `tasks/vpn.py` · Dedicated operator reference

## Overview

Starts wg-quick@<interface> at deployment when target is outside configured local IPv4 network; separate from WireGuard file creation.

## Enablement and dependencies

Uses IPv4 facts and network-aware gate; core APT installs wireguard-tools.

## Configuration

**Configuration consumed:** `local_network_cidr`, ` wireguard_interface`, ` vpn_enabled (default true)`.

See the [configuration guide](../configuration.md) and [feature reference](../feature-reference.md) for accepted structures, defaults and feature gates.

## Task-specific sensitive values

No direct secret read; depends on wireguard task config and vault peer values.

## Further reading

- [Task reference](../tasks.md)
- [Feature reference](../feature-reference.md)
- [Configuration guide](../configuration.md)
- [Task pages index](index.md)

