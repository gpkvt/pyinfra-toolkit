# SSH keypairs and authorized keys

**Task module:** Task module: `tasks/ssh_keys.py` · Dedicated operator reference

## Overview

Generates supported keys only when both key files are absent and reconciles authorized_keys; existing private keys are never overwritten.

## Enablement and dependencies

Supports Ed25519 and RSA >=3072 bits; incomplete keypair state fails safely for manual repair.

## Configuration

**Configuration consumed:** `ssh_keys`, ` ssh_authorized_keys`, ` ssh_authorized_keys_enabled`, ` secrets.ssh`.

See the [configuration guide](../configuration.md) and [feature reference](../feature-reference.md) for accepted structures, defaults and feature gates.

## Task-specific sensitive values

Key passphrases/private material use encrypted secrets.ssh; never log or commit private keys.

## Further reading

- [Task reference](../tasks.md)
- [Feature reference](../feature-reference.md)
- [Configuration guide](../configuration.md)
- [Task pages index](index.md)

