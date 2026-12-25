# Nextcloud

**Task module:** `tasks/docker/nextcloud.py` · Area: Docker services

## Overview

Personal cloud for files, calendar, contacts and collaboration, with ONLYOFFICE Document Server for browser-based document editing. The stack includes PostgreSQL and Redis/Valkey-compatible cache.


## Enablement

Optional Docker service. Enable with `docker.nextcloud` in host/group data; full deployment dispatch and dependencies are covered in the [task reference](../tasks.md).


## Configuration

Set `docker.nextcloud` in host/group data. Service-specific options and important tweaks are summarized below; see the [service guide](../docker/nextcloud.md) for full examples.


## Service details

**Enable and configure:** Add `docker.nextcloud`. Options: `image` (default `nextcloud:apache`), `postgres_image` (`postgres:17-alpine`), `onlyoffice_image` (`onlyoffice/documentserver:latest`), `port` (8029), `onlyoffice_port` (8090) and `domain` (default `cloud.example.com`). Route both interfaces through trusted HTTPS reverse-proxy hostnames as required; set the Nextcloud public domain consistently.

**Required secrets:** `postgres_password`, `admin_user`, `admin_password` and `onlyoffice_jwt_secret` under `secrets.docker.nextcloud`. Use strong random values and keep the JWT secret identical in both sides of the ONLYOFFICE integration.

**Optional configuration and integrations:** The ONLYOFFICE connector must be installed/enabled in Nextcloud and configured with the Document Server URL and matching JWT secret after deployment; the Compose task does not complete this one-time application setup automatically. Redis cache storage is ephemeral.

**Persistent data:** `~/.docker/nextcloud/postgres/` and `data/`; Redis cache is not persisted.

**Maintenance:** Back up PostgreSQL and the complete Nextcloud data directory together. Use Nextcloud's maintenance mode or another documented consistent backup procedure. Follow Nextcloud upgrade paths and app compatibility requirements; upgrade ONLYOFFICE separately and verify connector compatibility.

## Further reading

- [Task reference](../tasks.md)
- [Feature reference](../feature-reference.md)
- [Configuration guide](../configuration.md)
- [Task pages index](index.md)

- [Service guide](../docker/nextcloud.md)
