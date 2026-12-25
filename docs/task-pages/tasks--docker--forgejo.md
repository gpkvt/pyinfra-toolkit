# Forgejo

**Task module:** `tasks/docker/forgejo.py` · Area: Docker services

## Overview

Self-hosted Git forge for repositories, issues, pull requests and CI integrations.


## Enablement

Optional Docker service. Enable with `docker.forgejo` in host/group data; full deployment dispatch and dependencies are covered in the [task reference](../tasks.md).


## Configuration

Set `docker.forgejo` in host/group data. Service-specific options and important tweaks are summarized below; see the [service guide](../docker/forgejo.md) for full examples.


## Service details

**Enable and configure:** Add `docker.forgejo`. Options: `image` (default `codeberg.org/forgejo/forgejo:17`), `port` (8027), `ssh_port` (2222), `ssh_server` (default `False`) and `domain` (default `forgejo.21x9.org`). The HTTP interface is loopback-bound. The SSH host port is published for Git transport; the container SSH server option is separately configurable.

**Secrets:** No mandatory deployment secret is injected by this task. Create and manage administrator credentials, OAuth secrets, runner tokens and application secrets through Forgejo's supported UI/configuration. Do not put these in `@local.py`.

**Optional configuration and integrations:** Set the public hostname and reverse-proxy URL consistently. Enable the container SSH server only if you intend to use it; verify advertised clone URLs and firewall policy after changing SSH settings.

**Persistent data:** `~/.docker/forgejo/data/`.

**Maintenance:** Back up the complete data directory and any external runner configuration. Before upgrading across major Forgejo releases, read the release notes and backup/restore guidance. Keep SSH host keys and repository data together in backups.

## Further reading

- [Task reference](../tasks.md)
- [Feature reference](../feature-reference.md)
- [Configuration guide](../configuration.md)
- [Task pages index](index.md)

- [Service guide](../docker/forgejo.md)
