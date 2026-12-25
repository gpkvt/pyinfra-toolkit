# Timetagger

**Task module:** Task module: `tasks/docker/timetagger.py` · Area: Docker services

## Overview

The following operational details are maintained from the service guide so this task page documents real behavior, configuration and data handling rather than only linking to references.

## Enablement and dependencies

See the inclusion condition in the deployment [task reference](../tasks.md) and [feature reference](../feature-reference.md). Full deployments and focused task selections can differ; direct module execution may bypass orchestration checks.

## Configuration

See the task-specific guide linked below for the configuration schema and defaults.

## Task-specific sensitive values

The task reference identifies secret or credential handling for this module. Store secret values only in the encrypted vault and use the linked task/configuration guide for the exact schema; never copy live credentials into docs, inventory examples or logs.

## Service details

The following operational details are maintained from the service guide so this task page documents real behavior, configuration and data handling rather than only linking to references.

**Purpose:** Self-hosted time tracking and timesheet application.

**Enable and configure:** Add `docker.timetagger`. Options: `port` (8080) and `rfp_compatibility` (default `False`). The compatibility flag deploys a local launcher patch for a specific Firefox/Mullvad compatibility issue; it is opt-in.

**Required secret:** `secrets.docker.timetagger.credentials` must be a single-line `username:bcrypt-hash` value. It is written to `~/.docker/timetagger/.env` with mode `0600` and excluded from Compose diffs.

**Optional configuration and integrations:** Enable `rfp_compatibility` only when the affected browser compatibility behavior is needed. The patch is deployed as a separate helper file and triggers service reconciliation when changed.

**Persistent data:** `~/.docker/timetagger/` (application data and private `.env`).

**Maintenance:** Back up the application data directory and preserve the credential hash in the vault. If disabling the compatibility patch, recreate/reconcile the container as documented so the upstream launcher is restored.

See the [complete service guide](../docker/timetagger.md) for the full host-data example, encrypted-secret schema, wizard and maintenance commands.

## Further reading

- [Task reference](../tasks.md)
- [Feature reference](../feature-reference.md)
- [Configuration guide](../configuration.md)
- [Task pages index](index.md)

- [Service guide](../docker/timetagger.md)
