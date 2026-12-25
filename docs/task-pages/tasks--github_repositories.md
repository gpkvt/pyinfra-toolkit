# GitHub repository checkout management

**Task module:** Task module: `tasks/github_repositories.py` · Dedicated operator reference

## Overview

Clones missing configured GitHub repositories into home-relative paths as target user; verifies existing origin without fetch/branch changes.

## Enablement and dependencies

Existing working trees are not fetched, switched or modified; origin mismatch is reported rather than silently rewritten.

## Configuration

**Configuration consumed:** `github_repositories`, ` username`, ` homedir`.

See the [configuration guide](../configuration.md) and [feature reference](../feature-reference.md) for accepted structures, defaults and feature gates.

## Task-specific sensitive values

Private repository authentication uses the target user's Git credential setup; no repository tokens in config.

## Further reading

- [Task reference](../tasks.md)
- [Feature reference](../feature-reference.md)
- [Configuration guide](../configuration.md)
- [Task pages index](index.md)

