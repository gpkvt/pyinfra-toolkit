# Miniflux

**Task module:** `tasks/docker/miniflux.py` · Area: Docker services

## Overview

Lightweight RSS/Atom feed reader with PostgreSQL.


## Enablement

Optional Docker service. Enable with `docker.miniflux` in host/group data; full deployment dispatch and dependencies are covered in the [task reference](../tasks.md).


## Configuration

Set `docker.miniflux` in host/group data. Service-specific options and important tweaks are summarized below; see the [service guide](../docker/miniflux.md) for full examples.


## Service details

**Enable and configure:** Add `docker.miniflux`. `postgres_version` is mandatory and must be a positive PostgreSQL major version; `port` defaults to 8080. Choose the database major version deliberately before the first deployment.

**Required secrets:** `postgres_password`, `admin_username` and `admin_password` under `secrets.docker.miniflux`. The PostgreSQL password must be URL-safe. Administrator identity is stored in the vault and injected through the private environment file.

**Optional configuration and integrations:** There are no additional task-managed integrations. Configure feeds, categories and application preferences in Miniflux itself.

**Persistent data:** PostgreSQL database state is stored at `~/.docker/miniflux/db/`.

**Maintenance:** Back up PostgreSQL with a consistent dump. Do not change `postgres_version` without following PostgreSQL's major-upgrade procedure. Keep administrator credentials stable through restores.

## Further reading

- [Task reference](../tasks.md)
- [Feature reference](../feature-reference.md)
- [Configuration guide](../configuration.md)
- [Task pages index](index.md)

- [Service guide](../docker/miniflux.md)
