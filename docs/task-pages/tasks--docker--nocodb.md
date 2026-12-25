# Nocodb

**Task module:** `tasks/docker/nocodb.py` · Area: Docker services

## Overview

No-code database interface for creating applications and collaborating on structured data.


## Enablement

Optional Docker service. Enable with `docker.nocodb` in host/group data; full deployment dispatch and dependencies are covered in the [task reference](../tasks.md).


## Configuration

Set `docker.nocodb` in host/group data. Service-specific options and important tweaks are summarized below; see the [service guide](../docker/nocodb.md) for full examples.


## Service details

**Enable and configure:** Add `docker.nocodb`. Options: `image` (default `nocodb/nocodb:latest`), `port` (8019) and `domain` (default `https://nocodb.21x9.org`; include the scheme).

**Secrets:** No deployment secret is currently injected by the task. Configure NocoDB user accounts, database connection credentials and integration tokens in the application; keep external credentials in the vault if referenced by other managed tasks.

**Optional configuration and integrations:** Configure external database connections in the NocoDB UI. Ensure the public URL and reverse-proxy URL agree, especially for redirects and callbacks.

**Persistent data:** `~/.docker/nocodb/data/`.

**Maintenance:** Back up the data directory and any external databases that NocoDB connects to (those databases are not backed up by this service). Review upstream migration notes before upgrades.

## Further reading

- [Task reference](../tasks.md)
- [Feature reference](../feature-reference.md)
- [Configuration guide](../configuration.md)
- [Task pages index](index.md)

- [Service guide](../docker/nocodb.md)
