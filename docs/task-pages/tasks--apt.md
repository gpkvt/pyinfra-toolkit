# APT repositories and packages

**Task module:** Task module: `tasks/apt.py` · Dedicated operator reference

## Overview

Configures repository signing keys and sources, refreshes indexes, upgrades packages when repository state changes, then installs configured packages and dependencies.

## Enablement and dependencies

APT keyrings, sources and package operations; disabled repository entries remain configuration only.

## Configuration

**Configuration consumed:** `apt_sources`, ` apt_packages`.

See the [configuration guide](../configuration.md) and [feature reference](../feature-reference.md) for accepted structures, defaults and feature gates.

## Task-specific sensitive values

Repository signing keys are public trust material. Do not put repository credentials in inventory; use encrypted secrets if private repository auth is needed.

## Further reading

- [Task reference](../tasks.md)
- [Feature reference](../feature-reference.md)
- [Configuration guide](../configuration.md)
- [Task pages index](index.md)

