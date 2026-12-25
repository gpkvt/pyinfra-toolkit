# Grav

**Task module:** Task module: `tasks/docker/grav.py` · Area: Docker services

## Overview

The following operational details are maintained from the service guide so this task page documents real behavior, configuration and data handling rather than only linking to references.

## Enablement and dependencies

See the inclusion condition in the deployment [task reference](../tasks.md) and [feature reference](../feature-reference.md). Full deployments and focused task selections can differ; direct module execution may bypass orchestration checks.

## Configuration

See the task-specific guide linked below for the configuration schema and defaults.

## Service details

The following operational details are maintained from the service guide so this task page documents real behavior, configuration and data handling rather than only linking to references.

**Purpose:** Flat-file content management system for websites.

**Enable and configure:** Add `docker.grav`. Options: `image` (default `getgrav/grav:1.7`), `port` (8080), `channel` (`"stable"`), `setup` (`True`), `scheduler` (`True`) and `fix_permissions` (`True`).

**Secrets:** No deployment secret is required. Manage Grav administrator accounts and plugin credentials inside Grav; store any external integration credentials in the vault rather than inventory.

**Optional configuration and integrations:** The setup, scheduler and permission-repair flags control upstream image startup behavior. Disable automatic permission repair only when you have a deliberate ownership policy and understand the image's expectations.

**Persistent data:** `~/.docker/grav/data/` (container-managed `www-data` ownership).

**Maintenance:** Back up the full data directory, including user content, themes, plugins and configuration. Grav is file-based, so restore the complete directory as a consistent unit. Review plugin compatibility before image upgrades.

See the [complete service guide](../docker/grav.md) for the full host-data example, encrypted-secret schema, wizard and maintenance commands.

## Further reading

- [Task reference](../tasks.md)
- [Feature reference](../feature-reference.md)
- [Configuration guide](../configuration.md)
- [Task pages index](index.md)

- [Service guide](../docker/grav.md)
