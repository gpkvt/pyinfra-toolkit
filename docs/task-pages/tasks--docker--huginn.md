# Huginn

**Task module:** Task module: `tasks/docker/huginn.py` · Area: Docker services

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

**Purpose:** Event-driven automation platform built from agents that monitor, transform and act on events; includes web and threaded worker services with PostgreSQL.

**Enable and configure:** Add `docker.huginn` and set the required public `domain`. Options: `image` (default `ghcr.io/huginn/huginn-single-process:latest`), `postgres_image` (default `postgres:16-alpine`), `port` (8028), `seed_username` (default `admin`) and `enable_smokescreen` (default `True`). The PostgreSQL major version is configurable; changing it requires a database migration, not merely an image pull.

**Required secrets:** `postgres_password`, `app_secret_token`, `seed_password` and `invitation_code` under `secrets.docker.huginn`. Values must be URL-safe single-line random strings; the app token must be at least 32 characters and the other values at least 16 characters. These secrets are needed before the service task can prepare deployment.

**Optional configuration and integrations:** Smokescreen is enabled by default to block outbound requests to private/link-local networks; disabling it changes the SSRF protection boundary. Review each agent's outbound destinations and credentials.

**Persistent data:** `~/.docker/huginn/postgres/` (PostgreSQL UID/GID 70:70); Compose and private environment files are in the same project directory.

**Maintenance:** Back up PostgreSQL with a consistent database dump and preserve the encrypted vault values. Export/review important agents before major upgrades. Pin both application and database images when reproducibility is required.

See the [complete service guide](../docker/huginn.md) for the full host-data example, encrypted-secret schema, wizard and maintenance commands.

## Further reading

- [Task reference](../tasks.md)
- [Feature reference](../feature-reference.md)
- [Configuration guide](../configuration.md)
- [Task pages index](index.md)

- [Service guide](../docker/huginn.md)
