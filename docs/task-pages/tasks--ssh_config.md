# Hardened SSH client configuration

**Task module:** Task module: `tasks/ssh_config.py` · Dedicated operator reference

## Overview

Renders global SSH client baseline followed by configured host entries; baseline sets secure host-key, forwarding and keepalive defaults.

## Enablement and dependencies

OpenSSH first-obtained values mean global Host * baseline may override later host-specific values; accept-new rejects changed host keys.

## Configuration

**Configuration consumed:** `ssh_config`, ` username`, ` homedir`.

See the [configuration guide](../configuration.md) and [feature reference](../feature-reference.md) for accepted structures, defaults and feature gates.

## Task-specific sensitive values

SSH private keys/passphrases are handled by ssh_keys/secrets.ssh, not SSH client config.

## Further reading

- [Task reference](../tasks.md)
- [Feature reference](../feature-reference.md)
- [Configuration guide](../configuration.md)
- [Task pages index](index.md)

