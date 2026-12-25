# Wallabag

**Task module:** `tasks/docker/wallabag.py` · Area: Docker services

## Overview

Read-it-later service for saving web articles and reading them later.


## Enablement

Optional Docker service. Enable with `docker.wallabag` in host/group data; full deployment dispatch and dependencies are covered in the [task reference](../tasks.md).


## Configuration

Set `docker.wallabag` in host/group data. Service-specific options and important tweaks are summarized below; see the [service guide](../docker/wallabag.md) for full examples.


## Service details

**Enable and configure:** Add `docker.wallabag`. Options: `image` (default `wallabag/wallabag:latest`), `port` (8017) and `domain` (default `https://wallabag.21x9.org`).

**Secrets:** No deployment secret is injected by the task. Configure the initial account and any OAuth/API integrations in Wallabag.

**Optional configuration and integrations:** Set the public HTTPS URL consistently with the reverse proxy. Browser/mobile clients can use the Wallabag application endpoints; restrict account creation and access according to the application's settings.

**Persistent data:** `~/.docker/wallabag/data/` and `images/` (host bind mounts).

**Maintenance:** Back up both data and images directories. Preserve the full application data set when restoring, and review upstream release notes before changing the image.

## Further reading

- [Task reference](../tasks.md)
- [Feature reference](../feature-reference.md)
- [Configuration guide](../configuration.md)
- [Task pages index](index.md)

- [Service guide](../docker/wallabag.md)
