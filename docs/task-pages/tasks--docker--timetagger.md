# Timetagger

**Task module:** `tasks/docker/timetagger.py` · Area: Docker services

## Overview

Self-hosted time tracking and timesheet application.


## Enablement

Optional Docker service. Enable with `docker.timetagger` in host/group data; full deployment dispatch and dependencies are covered in the [task reference](../tasks.md).


## Configuration

Set `docker.timetagger` in host/group data. Service-specific options and important tweaks are summarized below; see the [service guide](../docker/timetagger.md) for full examples.


## Service details

**Enable and configure:** Add `docker.timetagger`. Options: `port` (8080) and `rfp_compatibility` (default `False`). The compatibility flag deploys a local launcher patch for a specific Firefox/Mullvad compatibility issue; it is opt-in.

**Required secret:** `secrets.docker.timetagger.credentials` must be a single-line `username:bcrypt-hash` value. It is written to `~/.docker/timetagger/.env` with mode `0600` and excluded from Compose diffs.

**Optional configuration and integrations:** Enable `rfp_compatibility` only when the affected browser compatibility behavior is needed. The patch is deployed as a separate helper file and triggers service reconciliation when changed.

**Persistent data:** `~/.docker/timetagger/` (application data and private `.env`).

**Maintenance:** Back up the application data directory and preserve the credential hash in the vault. If disabling the compatibility patch, recreate/reconcile the container as documented so the upstream launcher is restored.

## Further reading

- [Task reference](../tasks.md)
- [Feature reference](../feature-reference.md)
- [Configuration guide](../configuration.md)
- [Task pages index](index.md)

- [Service guide](../docker/timetagger.md)
