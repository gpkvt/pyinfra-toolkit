# Nocodb

**Task module:** Task module: `tasks/docker/nocodb.py` · Area: Docker services

## Overview

The following operational details are maintained from the service guide so this task page documents real behavior, configuration and data handling rather than only linking to references.

## Enablement and dependencies

See the inclusion condition in the deployment [task reference](../tasks.md) and [feature reference](../feature-reference.md). Full deployments and focused task selections can differ; direct module execution may bypass orchestration checks.

## Configuration

See the task-specific guide linked below for the configuration schema and defaults.

## Service details

The following operational details are maintained from the service guide so this task page documents real behavior, configuration and data handling rather than only linking to references.

**Purpose:** No-code database interface for creating applications and collaborating on structured data.

**Enable and configure:** Add `docker.nocodb`. Options: `image` (default `nocodb/nocodb:latest`), `port` (8019) and `domain` (default `https://nocodb.21x9.org`; include the scheme).

**Secrets:** No deployment secret is currently injected by the task. Configure NocoDB user accounts, database connection credentials and integration tokens in the application; keep external credentials in the vault if referenced by other managed tasks.

**Optional configuration and integrations:** Configure external database connections in the NocoDB UI. Ensure the public URL and reverse-proxy URL agree, especially for redirects and callbacks.

**Persistent data:** `~/.docker/nocodb/data/`.

**Maintenance:** Back up the data directory and any external databases that NocoDB connects to (those databases are not backed up by this service). Review upstream migration notes before upgrades.

See the [complete service guide](../docker/nocodb.md) for the full host-data example, encrypted-secret schema, wizard and maintenance commands.

## Further reading

- [Task reference](../tasks.md)
- [Feature reference](../feature-reference.md)
- [Configuration guide](../configuration.md)
- [Task pages index](index.md)

- [Service guide](../docker/nocodb.md)
