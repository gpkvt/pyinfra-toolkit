# Huginn

**Task module:** `tasks/docker/huginn.py` · Area: Docker services

## Overview

Event-driven automation platform built from agents that monitor, transform and act on events; includes web and threaded worker services with PostgreSQL.


## Enablement

Optional Docker service. Enable with `docker.huginn` in host/group data; full deployment dispatch and dependencies are covered in the [task reference](../tasks.md).


## Configuration

Set `docker.huginn` in host/group data. Service-specific options and important tweaks are summarized below; see the [service guide](../docker/huginn.md) for full examples.


## Service details

**Enable and configure:** Add `docker.huginn` and set the required public `domain`. Options: `image` (default `ghcr.io/huginn/huginn-single-process:latest`), `postgres_image` (default `postgres:16-alpine`), `port` (8028), `seed_username` (default `admin`) and `enable_smokescreen` (default `True`). The PostgreSQL major version is configurable; changing it requires a database migration, not merely an image pull.

**Required secrets:** `postgres_password`, `app_secret_token`, `seed_password` and `invitation_code` under `secrets.docker.huginn`. Values must be URL-safe single-line random strings; the app token must be at least 32 characters and the other values at least 16 characters. These secrets are needed before the service task can prepare deployment.

**Optional configuration and integrations:** Smokescreen is enabled by default to block outbound requests to private/link-local networks; disabling it changes the SSRF protection boundary. Review each agent's outbound destinations and credentials.

**Persistent data:** `~/.docker/huginn/postgres/` (PostgreSQL UID/GID 70:70); Compose and private environment files are in the same project directory.

**Maintenance:** Back up PostgreSQL with a consistent database dump and preserve the encrypted vault values. Export/review important agents before major upgrades. Pin both application and database images when reproducibility is required.

## Further reading

- [Task reference](../tasks.md)
- [Feature reference](../feature-reference.md)
- [Configuration guide](../configuration.md)
- [Task pages index](index.md)

- [Service guide](../docker/huginn.md)
