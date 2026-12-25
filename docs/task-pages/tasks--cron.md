# Named cron jobs

**Task module:** Task module: `tasks/cron.py` · Dedicated operator reference

## Overview

Installs/enables cron when jobs exist and reconciles named user/root crontab entries; removal uses present=False while retaining the stable name.

## Enablement and dependencies

Stable cron_name updates existing entries; rejects duplicate names, multiline values and unknown fields.

## Configuration

**Configuration consumed:** `cron_jobs`, ` username`, ` usergroup`.

See the [configuration guide](../configuration.md) and [feature reference](../feature-reference.md) for accepted structures, defaults and feature gates.

## Task-specific sensitive values

Commands may contain sensitive data; avoid embedding credentials and reference protected files/environment instead.

## Further reading

- [Task reference](../tasks.md)
- [Feature reference](../feature-reference.md)
- [Configuration guide](../configuration.md)
- [Task pages index](index.md)

