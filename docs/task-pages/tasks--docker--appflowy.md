# Appflowy

**Task module:** Task module: `tasks/docker/appflowy.py` · Area: Docker services

## Overview

The following operational details are maintained from the service guide so this task page documents real behavior, configuration and data handling rather than only linking to references.

## Enablement and dependencies

See the inclusion condition in the deployment [task reference](../tasks.md) and [feature reference](../feature-reference.md). Full deployments and focused task selections can differ; direct module execution may bypass orchestration checks.

## Configuration

See the task-specific guide linked below for the configuration schema and defaults.

## Service details

The following operational details are maintained from the service guide so this task page documents real behavior, configuration and data handling rather than only linking to references.

**Purpose:** Self-hosted collaborative workspace and knowledge platform. The deployed stack includes Cloud, GoTrue, PostgreSQL/pgvector, Redis, MinIO, AI, Worker, Search, Web, Admin and Nginx components.

**Enable and configure:** Add `docker.appflowy`. Options: `port` (default `8026`), `domain` (default `appflowy.21x9.org`), `admin_email` (initial administrator email; default `admin@appflowy.21x9.org`) and `app_services` (Compose services to start; defaults to `["nginx"]`). Nginx binds to loopback; configure the existing reverse proxy for the public hostname.

**Required secrets:** `secrets.docker.appflowy.postgres_password`, `admin_password`, `jwt_secret`, `minio_access_key` and `minio_secret_key`. The task validates URL-safe values: PostgreSQL password and JWT secret are at least 32 characters, administrator password at least 16, MinIO access key exactly 20 and MinIO secret key at least 32. These values are embedded in connection URLs or service authentication. The rendered `.env` is written with mode `0600`; secret values are not included in Compose diffs. Change the initial administrator password after first sign-in.

**Optional configuration and integrations:** Configure external DNS and HTTPS for the chosen domain. Review AppFlowy's commercial self-hosted license before deployment. Redis queue data is ephemeral; pending queue state may not survive Redis replacement. Homepage receives a normal link only, not an authenticated widget/exporter.

**Persistent data:** `~/.docker/appflowy/postgres/`, `minio/`, `search/`, plus the private `.env` and generated `nginx.conf` under `~/.docker/appflowy/`. Redis is intentionally not persisted.

**Maintenance:** Back up PostgreSQL, MinIO and Search state together with the private environment file. Treat Redis as transient. Follow AppFlowy's release and migration guidance before changing the stack version.

See the [complete service guide](../docker/appflowy.md) for the full host-data example, encrypted-secret schema, wizard and maintenance commands.

## Further reading

- [Task reference](../tasks.md)
- [Feature reference](../feature-reference.md)
- [Configuration guide](../configuration.md)
- [Task pages index](index.md)

- [Service guide](../docker/appflowy.md)
