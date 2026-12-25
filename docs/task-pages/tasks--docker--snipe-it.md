# Snipe It

**Task module:** Task module: `tasks/docker/snipe-it.py` · Area: Docker services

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

**Purpose:** IT asset management for hardware, software, accessories, licenses and assignments; uses MariaDB.

**Enable and configure:** Add `docker["snipe-it"]`. Options: `image` (default `snipe/snipe-it:latest`), `port` (8025), `domain` (`snipeit.21x9.org`) and timezone from the host's `timezone` setting.

**Required secrets:** `database_password`, `mysql_root_password` and `app_key` under `secrets.docker.snipe-it`. Generate a Laravel-compatible application key and retain it across upgrades/restores.

**Optional configuration and integrations:** Set the public hostname and HTTPS reverse-proxy route to match `domain`. Configure mail, LDAP and other application integrations in Snipe-IT itself; their credentials must not be committed to host data.

**Persistent data:** `~/.docker/snipe-it/database/` and `storage/`.

**Maintenance:** Back up MariaDB and Snipe-IT storage together. Follow the upstream upgrade and migration instructions, and preserve the application key and database credentials when restoring.

See the [complete service guide](../docker/snipe-it.md) for the full host-data example, encrypted-secret schema, wizard and maintenance commands.

## Further reading

- [Task reference](../tasks.md)
- [Feature reference](../feature-reference.md)
- [Configuration guide](../configuration.md)
- [Task pages index](index.md)

- [Service guide](../docker/snipe-it.md)
