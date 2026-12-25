# Samba share lifecycle

**Task module:** Task module: `tasks/samba.py` · Dedicated operator reference

## Overview

Manages configured LAN/Wi-Fi or isolated temporary hotspot shares, fixed LAN/VPN mode and idle timeout.

## Enablement and dependencies

Optional service/firewall/network config; carefully review exposure and preserve existing share data.

## Configuration

**Configuration consumed:** `samba.enabled and share/network/mode/idle-timeout settings`.

See the [configuration guide](../configuration.md) and [feature reference](../feature-reference.md) for accepted structures, defaults and feature gates.

## Task-specific sensitive values

Samba account passwords belong in encrypted vault; avoid plaintext share credentials.

## Further reading

- [Task reference](../tasks.md)
- [Feature reference](../feature-reference.md)
- [Configuration guide](../configuration.md)
- [Task pages index](index.md)

