# Linkwarden

**Task module:** Task module: `tasks/docker/linkwarden.py` · Area: Docker services

## Overview

The following operational details are maintained from the service guide so this task page documents real behavior, configuration and data handling rather than only linking to references.

## Enablement and dependencies

See the inclusion condition in the deployment [task reference](../tasks.md) and [feature reference](../feature-reference.md). Full deployments and focused task selections can differ; direct module execution may bypass orchestration checks.

## Configuration

See the task-specific guide linked below for the configuration schema and defaults.

## Service details

The following operational details are maintained from the service guide so this task page documents real behavior, configuration and data handling rather than only linking to references.

**Purpose:** Self-hosted bookmark and web-page archiving/reading service, backed by PostgreSQL and Meilisearch.

**Enable and configure:** Add `docker.linkwarden`. Options: `image` (default `ghcr.io/linkwarden/linkwarden:latest`), `port` (8021), `domain` (`linkwarden.21x9.org`) and `blacklist` (bookmark IDs excluded from Homepage bookmark synchronization).

**Required secrets:** `postgres_password`, `nextauth_secret` and `meili_master_key` under `secrets.docker.linkwarden`. The PostgreSQL password must be URL-safe. Keep all three stable; changing authentication or search keys can affect sessions and encrypted/indexed application state.

**Optional configuration and integrations:** Homepage bookmark synchronization is a separate opt-in workflow; use the encrypted Homepage/Linkwarden API credential and optional `blacklist` for exclusions. The service uses a public hostname for authentication callbacks, so keep the configured domain aligned with reverse-proxy HTTPS.

**Persistent data:** `~/.docker/linkwarden/postgres/`, `data/` and `meili/`.

**Maintenance:** Back up the PostgreSQL database and Linkwarden file storage together; include Meilisearch data if retaining the existing index is important (it can otherwise require reindexing). Preserve the vault keys across restore.

See the [complete service guide](../docker/linkwarden.md) for the full host-data example, encrypted-secret schema, wizard and maintenance commands.

## Further reading

- [Task reference](../tasks.md)
- [Feature reference](../feature-reference.md)
- [Configuration guide](../configuration.md)
- [Task pages index](index.md)

- [Service guide](../docker/linkwarden.md)
