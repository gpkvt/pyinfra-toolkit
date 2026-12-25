# User-level Syncthing

**Task module:** Task module: `tasks/syncthing.py` · Dedicated operator reference

## Overview

Installs Syncthing, enables syncthing@<username>, manages GUI listen address and selected devices/additive folder sharing.

## Enablement and dependencies

Loopback GUI default; selected devices/folders are additive and data is not deleted when config is removed.

## Configuration

**Configuration consumed:** `syncthing.enabled`, ` syncthing.gui_address`, ` devices`, ` folders`.

See the [configuration guide](../configuration.md) and [feature reference](../feature-reference.md) for accepted structures, defaults and feature gates.

## Task-specific sensitive values

Device IDs are identifiers, not passwords; GUI credentials should be protected if configured.

## Further reading

- [Task reference](../tasks.md)
- [Feature reference](../feature-reference.md)
- [Configuration guide](../configuration.md)
- [Task pages index](index.md)

