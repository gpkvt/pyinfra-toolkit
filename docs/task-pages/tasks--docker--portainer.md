# Portainer

**Task module:** Task module: `tasks/docker/portainer.py` · Area: Docker services

## Overview

The following operational details are maintained from the service guide so this task page documents real behavior, configuration and data handling rather than only linking to references.

## Enablement and dependencies

See the inclusion condition in the deployment [task reference](../tasks.md) and [feature reference](../feature-reference.md). Full deployments and focused task selections can differ; direct module execution may bypass orchestration checks.

## Configuration

See the task-specific guide linked below for the configuration schema and defaults.

## Service details

The following operational details are maintained from the service guide so this task page documents real behavior, configuration and data handling rather than only linking to references.

**Purpose:** Web UI for administering Docker containers, images, networks and related resources.

**Enable and configure:** Add `docker.portainer`. Options: `image` (default `portainer/portainer-ce:lts`) and `port` (9000).

**Secrets:** No deployment secret is injected. Set up the Portainer administrator account during first-run onboarding and manage credentials through Portainer.

**Optional configuration and integrations:** Portainer mounts the Docker socket and therefore has administrative control over the Docker host. Keep it restricted to loopback behind a trusted authenticated reverse proxy or VPN; do not expose it directly to the Internet.

**Persistent data:** `~/.docker/portainer/data/`.

**Maintenance:** Back up the data directory and preserve Portainer's encryption key/configuration if separately configured. Treat Portainer upgrades as privileged host-management changes and review release notes before applying them.

See the [complete service guide](../docker/portainer.md) for the full host-data example, encrypted-secret schema, wizard and maintenance commands.

## Further reading

- [Task reference](../tasks.md)
- [Feature reference](../feature-reference.md)
- [Configuration guide](../configuration.md)
- [Task pages index](index.md)

- [Service guide](../docker/portainer.md)
