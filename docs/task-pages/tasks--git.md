# Git and user configuration

**Task module:** Task module: `tasks/git.py` · Dedicated operator reference

## Overview

Installs Git and deploys configured user Git settings and credential helpers.

## Enablement and dependencies

User-owned config deployment; GitHub CLI must be separately installed/authenticated for gh credential helper.

## Configuration

**Configuration consumed:** `Git host data`, ` username`, ` usergroup`, ` secrets.git_credentials`.

See the [configuration guide](../configuration.md) and [feature reference](../feature-reference.md) for accepted structures, defaults and feature gates.

## Task-specific sensitive values

Git credentials are in encrypted vault. GitHub/Gist HTTPS uses gh auth git-credential; other hosts use configured store helper.

## Further reading

- [Task reference](../tasks.md)
- [Feature reference](../feature-reference.md)
- [Configuration guide](../configuration.md)
- [Task pages index](index.md)

