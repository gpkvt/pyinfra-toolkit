# Homepage

**Task module:** `tasks/docker/homepage.py` · Area: Docker services

## Overview

Customizable start page/dashboard aggregating links, service status and optional widgets.


## Enablement

Optional Docker service. Enable with `docker.homepage` in host/group data; full deployment dispatch and dependencies are covered in the [task reference](../tasks.md).


## Configuration

Set `docker.homepage` in host/group data. Service-specific options and important tweaks are summarized below; see the [service guide](../docker/homepage.md) for full examples.


## Service details

**Enable and configure:** Add `docker.homepage`. Options: `image` (default `ghcr.io/gethomepage/homepage:latest`), `port` (8020), `domain` (`homepage.21x9.org`), plus optional `settings`, `services`, `bookmarks`, `widgets`, `docker`, `kubernetes`, `proxmox`, `environment` and `glances` mappings. Use `environment` only for non-secret defaults; encrypted `secrets.docker.homepage.environment` values override them. These are rendered into separate YAML files under `config/`. Glances can optionally be deployed as a host system service when its configuration is present.

**Secrets:** Optional API keys and widget credentials belong under `secrets.docker.homepage.environment`. Encrypted values override matching public environment values. Do not put API tokens in widget YAML or service definitions. Homepage does not receive Docker socket access from this task.

**Optional configuration and integrations:** Linkwarden bookmark synchronization can reuse the encrypted Linkwarden API credential. Custom icons/images are synchronized additively, preserving local-only files. Keep the dashboard behind a trusted reverse proxy, VPN or Homepage authentication because widgets may display sensitive infrastructure information.

**Persistent data:** `~/.docker/homepage/config/`, `public/icons/` and `public/images/`.

**Maintenance:** Back up the config directory and private environment values. Keep API keys scoped read-only where possible and rotate them through the source service. Review widget compatibility after Homepage upgrades.

## Further reading

- [Task reference](../tasks.md)
- [Feature reference](../feature-reference.md)
- [Configuration guide](../configuration.md)
- [Task pages index](index.md)

- [Service guide](../docker/homepage.md)
