# Nextcloud

**Task module:** Task module: `tasks/docker/nextcloud.py` · Area: Docker services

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

**Purpose:** Personal cloud for files, calendar, contacts and collaboration, with ONLYOFFICE Document Server for browser-based document editing. The stack includes PostgreSQL and Redis/Valkey-compatible cache.

**Enable and configure:** Add `docker.nextcloud`. Options: `image` (default `nextcloud:apache`), `postgres_image` (`postgres:17-alpine`), `onlyoffice_image` (`onlyoffice/documentserver:latest`), `port` (8029), `onlyoffice_port` (8090) and `domain` (default `cloud.example.com`). Route both interfaces through trusted HTTPS reverse-proxy hostnames as required; set the Nextcloud public domain consistently.

**Required secrets:** `postgres_password`, `admin_user`, `admin_password` and `onlyoffice_jwt_secret` under `secrets.docker.nextcloud`. Use strong random values and keep the JWT secret identical in both sides of the ONLYOFFICE integration.

**Optional configuration and integrations:** The ONLYOFFICE connector must be installed/enabled in Nextcloud and configured with the Document Server URL and matching JWT secret after deployment; the Compose task does not complete this one-time application setup automatically. Redis cache storage is ephemeral.

**Persistent data:** `~/.docker/nextcloud/postgres/` and `data/`; Redis cache is not persisted.

**Maintenance:** Back up PostgreSQL and the complete Nextcloud data directory together. Use Nextcloud's maintenance mode or another documented consistent backup procedure. Follow Nextcloud upgrade paths and app compatibility requirements; upgrade ONLYOFFICE separately and verify connector compatibility.

See the [complete service guide](../docker/nextcloud.md) for the full host-data example, encrypted-secret schema, wizard and maintenance commands.

## Further reading

- [Task reference](../tasks.md)
- [Feature reference](../feature-reference.md)
- [Configuration guide](../configuration.md)
- [Task pages index](index.md)

- [Service guide](../docker/nextcloud.md)
