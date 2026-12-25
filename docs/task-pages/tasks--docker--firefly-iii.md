# Firefly Iii

**Task module:** Task module: `tasks/docker/firefly-iii.py` · Area: Docker services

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

**Purpose:** Personal finance manager with MariaDB, scheduled cron jobs and an optional FinTS importer UI.

**Enable and configure:** Add `docker["firefly-iii"]`. Options: `image` (default `fireflyiii/core:latest`), `port` (8023), `domain` (`firefly.21x9.org`), `fints_image` (default `docker.io/benkl/firefly-iii-fints-importer:latest`), `fints_port` (8024), `fints_domain` (`fints.21x9.org`), `fints_patch_tan` (default `True`) and `fints_bank_sync` (default `"off"`). The FinTS importer is a separate interface and should be protected at least as carefully as the finance application.

**Required secrets:** `database_password`, `mysql_root_password`, `app_key` and `cron_token` under `secrets.docker.firefly-iii`. The cron token must be exactly 32 characters. Use a Laravel-compatible application key; never replace the key casually after data has been created.

**Optional configuration and integrations:** The default TAN polling workaround applies a narrowly matched patch to the upstream importer source after deployment; set `fints_patch_tan = False` to stop applying it (recreating the container restores upstream source). `fints_bank_sync` supports `"off"`, `"booked"` and `"effective"`; the latter modes implement a specialized provisional transaction/balance workflow and are documented in the detailed [Firefly III integration notes](../docker.md#service-configuration-and-operational-notes). Enable only after reviewing its balance semantics and confirming the bank supplies the required provisional net amount.

**Persistent data:** `~/.docker/firefly-iii/database/`, `upload/` and `fints/`; private environment file and Compose configuration also live in the service directory.

**Maintenance:** Back up the MariaDB database, uploads and FinTS importer configuration. Do not delete the importer directory to troubleshoot authentication; it contains bank connection configuration. Run imports only after reviewing the upstream importer release and the repository's documented patch behavior.

See the [complete service guide](../docker/firefly-iii.md) for the full host-data example, encrypted-secret schema, wizard and maintenance commands.

## Further reading

- [Task reference](../tasks.md)
- [Feature reference](../feature-reference.md)
- [Configuration guide](../configuration.md)
- [Task pages index](index.md)

- [Service guide](../docker/firefly-iii.md)
