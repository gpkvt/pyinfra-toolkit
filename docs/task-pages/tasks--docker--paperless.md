# Paperless

**Task module:** Task module: `tasks/docker/paperless.py` · Area: Docker services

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

**Purpose:** Document management and OCR platform, with PostgreSQL, Valkey, Gotenberg and Tika supporting services.

**Enable and configure:** Add `docker.paperless`. Options: `image` (default `ghcr.io/paperless-ngx/paperless-ngx:latest`), `port` (8022), `domain` (`paperless.21x9.org`), `uid` and `gid` (both default to 1000). Set UID/GID to the host account that should own imported and stored documents. The task creates `~/Paperless` as a symlink to the consume directory.

**Required secrets:** `postgres_password` and `secret_key` under `secrets.docker.paperless`. Use a strong persistent secret key; changing it can invalidate sessions and other cryptographic state.

**Optional configuration and integrations:** Drop documents into `~/Paperless` (the symlink to `consume/`) for import. Configure OCR languages and application settings in Paperless. The task uses the configured host timezone.

**Persistent data:** `~/.docker/paperless/postgres/`, `data/`, `media/`, `consume/` and `export/`.

**Maintenance:** Back up database, data, media, consume and export directories. Keep the UID/GID consistent across restores. Use Paperless's documented backup/restore procedure and avoid modifying files while an import is processing.

See the [complete service guide](../docker/paperless.md) for the full host-data example, encrypted-secret schema, wizard and maintenance commands.

## Further reading

- [Task reference](../tasks.md)
- [Feature reference](../feature-reference.md)
- [Configuration guide](../configuration.md)
- [Task pages index](index.md)

- [Service guide](../docker/paperless.md)
