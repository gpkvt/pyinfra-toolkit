# Paperless

**Task module:** `tasks/docker/paperless.py` · Area: Docker services

## Overview

Document management and OCR platform, with PostgreSQL, Valkey, Gotenberg and Tika supporting services.


## Enablement

Optional Docker service. Enable with `docker.paperless` in host/group data; full deployment dispatch and dependencies are covered in the [task reference](../tasks.md).


## Configuration

Set `docker.paperless` in host/group data. Service-specific options and important tweaks are summarized below; see the [service guide](../docker/paperless.md) for full examples.


## Service details

**Enable and configure:** Add `docker.paperless`. Options: `image` (default `ghcr.io/paperless-ngx/paperless-ngx:latest`), `port` (8022), `domain` (`paperless.21x9.org`), `uid` and `gid` (both default to 1000). Set UID/GID to the host account that should own imported and stored documents. The task creates `~/Paperless` as a symlink to the consume directory.

**Required secrets:** `postgres_password` and `secret_key` under `secrets.docker.paperless`. Use a strong persistent secret key; changing it can invalidate sessions and other cryptographic state.

**Optional configuration and integrations:** Drop documents into `~/Paperless` (the symlink to `consume/`) for import. Configure OCR languages and application settings in Paperless. The task uses the configured host timezone.

**Persistent data:** `~/.docker/paperless/postgres/`, `data/`, `media/`, `consume/` and `export/`.

**Maintenance:** Back up database, data, media, consume and export directories. Keep the UID/GID consistent across restores. Use Paperless's documented backup/restore procedure and avoid modifying files while an import is processing.

## Further reading

- [Task reference](../tasks.md)
- [Feature reference](../feature-reference.md)
- [Configuration guide](../configuration.md)
- [Task pages index](index.md)

- [Service guide](../docker/paperless.md)
