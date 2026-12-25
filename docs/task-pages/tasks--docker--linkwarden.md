# Linkwarden

**Task module:** `tasks/docker/linkwarden.py` · Area: Docker services

## Overview

Self-hosted bookmark and web-page archiving/reading service, backed by PostgreSQL and Meilisearch.


## Enablement

Optional Docker service. Enable with `docker.linkwarden` in host/group data; full deployment dispatch and dependencies are covered in the [task reference](../tasks.md).


## Configuration

Set `docker.linkwarden` in host/group data. Service-specific options and important tweaks are summarized below; see the [service guide](../docker/linkwarden.md) for full examples.


## Service details

**Enable and configure:** Add `docker.linkwarden`. Options: `image` (default `ghcr.io/linkwarden/linkwarden:latest`), `port` (8021), `domain` (`linkwarden.21x9.org`) and `blacklist` (bookmark IDs excluded from Homepage bookmark synchronization).

**Required secrets:** `postgres_password`, `nextauth_secret` and `meili_master_key` under `secrets.docker.linkwarden`. The PostgreSQL password must be URL-safe. Keep all three stable; changing authentication or search keys can affect sessions and encrypted/indexed application state.

**Optional configuration and integrations:** Homepage bookmark synchronization is a separate opt-in workflow; use the encrypted Homepage/Linkwarden API credential and optional `blacklist` for exclusions. The service uses a public hostname for authentication callbacks, so keep the configured domain aligned with reverse-proxy HTTPS.

**Persistent data:** `~/.docker/linkwarden/postgres/`, `data/` and `meili/`.

**Maintenance:** Back up the PostgreSQL database and Linkwarden file storage together; include Meilisearch data if retaining the existing index is important (it can otherwise require reindexing). Preserve the vault keys across restore.

## Further reading

- [Task reference](../tasks.md)
- [Feature reference](../feature-reference.md)
- [Configuration guide](../configuration.md)
- [Task pages index](index.md)

- [Service guide](../docker/linkwarden.md)
