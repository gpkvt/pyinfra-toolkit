# Portainer

**Task module:** `tasks/docker/portainer.py` · Area: Docker services

## Overview

Web UI for administering Docker containers, images, networks and related resources.


## Enablement

Optional Docker service. Enable with `docker.portainer` in host/group data; full deployment dispatch and dependencies are covered in the [task reference](../tasks.md).


## Configuration

Set `docker.portainer` in host/group data. Service-specific options and important tweaks are summarized below; see the [service guide](../docker/portainer.md) for full examples.


## Service details

**Enable and configure:** Add `docker.portainer`. Options: `image` (default `portainer/portainer-ce:lts`) and `port` (9000).

**Secrets:** No deployment secret is injected. Set up the Portainer administrator account during first-run onboarding and manage credentials through Portainer.

**Optional configuration and integrations:** Portainer mounts the Docker socket and therefore has administrative control over the Docker host. Keep it restricted to loopback behind a trusted authenticated reverse proxy or VPN; do not expose it directly to the Internet.

**Persistent data:** `~/.docker/portainer/data/`.

**Maintenance:** Back up the data directory and preserve Portainer's encryption key/configuration if separately configured. Treat Portainer upgrades as privileged host-management changes and review release notes before applying them.

## Further reading

- [Task reference](../tasks.md)
- [Feature reference](../feature-reference.md)
- [Configuration guide](../configuration.md)
- [Task pages index](index.md)

- [Service guide](../docker/portainer.md)
