# Workstation backup tooling

**Task module:** Task module: `tasks/workstation/backup.py` · Dedicated operator reference

## Overview

Installs/configures Borgmatic (default) or Restic with exclusions, cache filtering, compression, retention and maintenance; does not initialize repositories automatically.

## Enablement and dependencies

Optional role; configure and initialize repository separately, schedule/restore test separately; supports local/rclone/Proton Drive.

## Configuration

**Configuration consumed:** `backup.enabled`, ` backup.schedule`, ` backup.freshness_max_age_hours`, ` backup.failure_unit`, ` repository/backend options`.

See the [configuration guide](../configuration.md) and [feature reference](../feature-reference.md) for accepted structures, defaults and feature gates.

## Task-specific sensitive values

Repository encryption keys, credentials and Proton Drive auth belong in vault/secure local config.

## Further reading

- [Task reference](../tasks.md)
- [Feature reference](../feature-reference.md)
- [Configuration guide](../configuration.md)
- [Task pages index](index.md)

