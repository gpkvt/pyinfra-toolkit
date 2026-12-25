# Miniflux

**Task module:** Task module: `tasks/docker/miniflux.py` · Area: Docker services

## Overview

The following operational details are maintained from the service guide so this task page documents real behavior, configuration and data handling rather than only linking to references.

## Enablement and dependencies

See the inclusion condition in the deployment [task reference](../tasks.md) and [feature reference](../feature-reference.md). Full deployments and focused task selections can differ; direct module execution may bypass orchestration checks.

## Configuration

See the task-specific guide linked below for the configuration schema and defaults.

## Service details

The following operational details are maintained from the service guide so this task page documents real behavior, configuration and data handling rather than only linking to references.

**Purpose:** Lightweight RSS/Atom feed reader with PostgreSQL.

**Enable and configure:** Add `docker.miniflux`. `postgres_version` is mandatory and must be a positive PostgreSQL major version; `port` defaults to 8080. Choose the database major version deliberately before the first deployment.

**Required secrets:** `postgres_password`, `admin_username` and `admin_password` under `secrets.docker.miniflux`. The PostgreSQL password must be URL-safe. Administrator identity is stored in the vault and injected through the private environment file.

**Optional configuration and integrations:** There are no additional task-managed integrations. Configure feeds, categories and application preferences in Miniflux itself.

**Persistent data:** PostgreSQL database state is stored at `~/.docker/miniflux/db/`.

**Maintenance:** Back up PostgreSQL with a consistent dump. Do not change `postgres_version` without following PostgreSQL's major-upgrade procedure. Keep administrator credentials stable through restores.

See the [complete service guide](../docker/miniflux.md) for the full host-data example, encrypted-secret schema, wizard and maintenance commands.

## Further reading

- [Task reference](../tasks.md)
- [Feature reference](../feature-reference.md)
- [Configuration guide](../configuration.md)
- [Task pages index](index.md)

- [Service guide](../docker/miniflux.md)
