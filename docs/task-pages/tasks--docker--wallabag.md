# Wallabag

**Task module:** Task module: `tasks/docker/wallabag.py` · Area: Docker services

## Overview

The following operational details are maintained from the service guide so this task page documents real behavior, configuration and data handling rather than only linking to references.

## Enablement and dependencies

See the inclusion condition in the deployment [task reference](../tasks.md) and [feature reference](../feature-reference.md). Full deployments and focused task selections can differ; direct module execution may bypass orchestration checks.

## Configuration

See the task-specific guide linked below for the configuration schema and defaults.

## Service details

The following operational details are maintained from the service guide so this task page documents real behavior, configuration and data handling rather than only linking to references.

**Purpose:** Read-it-later service for saving web articles and reading them later.

**Enable and configure:** Add `docker.wallabag`. Options: `image` (default `wallabag/wallabag:latest`), `port` (8017) and `domain` (default `https://wallabag.21x9.org`).

**Secrets:** No deployment secret is injected by the task. Configure the initial account and any OAuth/API integrations in Wallabag.

**Optional configuration and integrations:** Set the public HTTPS URL consistently with the reverse proxy. Browser/mobile clients can use the Wallabag application endpoints; restrict account creation and access according to the application's settings.

**Persistent data:** `~/.docker/wallabag/data/` and `images/` (host bind mounts).

**Maintenance:** Back up both data and images directories. Preserve the full application data set when restoring, and review upstream release notes before changing the image.

See the [complete service guide](../docker/wallabag.md) for the full host-data example, encrypted-secret schema, wizard and maintenance commands.

## Further reading

- [Task reference](../tasks.md)
- [Feature reference](../feature-reference.md)
- [Configuration guide](../configuration.md)
- [Task pages index](index.md)

- [Service guide](../docker/wallabag.md)
