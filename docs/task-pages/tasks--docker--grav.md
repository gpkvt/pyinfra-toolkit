# Grav

**Task module:** `tasks/docker/grav.py` · Area: Docker services

## Overview

Flat-file content management system for websites.


## Enablement

Optional Docker service. Enable with `docker.grav` in host/group data; full deployment dispatch and dependencies are covered in the [task reference](../tasks.md).


## Configuration

Set `docker.grav` in host/group data. Service-specific options and important tweaks are summarized below; see the [service guide](../docker/grav.md) for full examples.


## Service details

**Enable and configure:** Add `docker.grav`. Options: `image` (default `getgrav/grav:1.7`), `port` (8080), `channel` (`"stable"`), `setup` (`True`), `scheduler` (`True`) and `fix_permissions` (`True`).

**Secrets:** No deployment secret is required. Manage Grav administrator accounts and plugin credentials inside Grav; store any external integration credentials in the vault rather than inventory.

**Optional configuration and integrations:** The setup, scheduler and permission-repair flags control upstream image startup behavior. Disable automatic permission repair only when you have a deliberate ownership policy and understand the image's expectations.

**Persistent data:** `~/.docker/grav/data/` (container-managed `www-data` ownership).

**Maintenance:** Back up the full data directory, including user content, themes, plugins and configuration. Grav is file-based, so restore the complete directory as a consistent unit. Review plugin compatibility before image upgrades.

## Further reading

- [Task reference](../tasks.md)
- [Feature reference](../feature-reference.md)
- [Configuration guide](../configuration.md)
- [Task pages index](index.md)

- [Service guide](../docker/grav.md)
