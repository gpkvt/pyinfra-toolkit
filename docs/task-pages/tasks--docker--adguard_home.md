# Adguard Home

**Task module:** Task module: `tasks/docker/adguard_home.py` · Area: Docker services

## Overview

The following operational details are maintained from the service guide so this task page documents real behavior, configuration and data handling rather than only linking to references.

## Enablement and dependencies

See the inclusion condition in the deployment [task reference](../tasks.md) and [feature reference](../feature-reference.md). Full deployments and focused task selections can differ; direct module execution may bypass orchestration checks.

## Configuration

See the task-specific guide linked below for the configuration schema and defaults.

## Service details

The following operational details are maintained from the service guide so this task page documents real behavior, configuration and data handling rather than only linking to references.

**Purpose:** Network-wide DNS resolver, filtering and DNS rewrites for LAN and WireGuard clients.

**Enable and configure:** Add `docker.adguard_home = {}`. Optional `image` defaults to `adguard/adguardhome:v0.107.80`; `web_port` defaults to `3000`. It uses host networking so DNS listens directly on TCP/UDP 53. The task reconciles the web UI address to `127.0.0.1:<web_port>` after initial setup.

**Secrets:** No deployment secret is required. DNS allowlists, upstream resolvers, filters and administrator credentials are configured in AdGuard Home itself and persisted in its configuration directory; they are not generated from inventory.

**Optional configuration and integrations:** Configure DNS rewrites and upstreams in the AdGuard UI. If remote clients need DNS, create narrowly scoped firewall rules and client access policies. Do not expose an unrestricted recursive resolver to the Internet.

**Persistent data:** `~/.docker/adguard_home/conf/` and `~/.docker/adguard_home/work/`.

**Maintenance:** Back up both directories, especially `conf/AdGuardHome.yaml`. Review upstream release notes before changing the image tag. Host networking means port 53 and the setup/UI ports must be checked against existing host listeners.

See the [complete service guide](../docker/adguard_home.md) for the full host-data example, encrypted-secret schema, wizard and maintenance commands.

## Further reading

- [Task reference](../tasks.md)
- [Feature reference](../feature-reference.md)
- [Configuration guide](../configuration.md)
- [Task pages index](index.md)

- [Service guide](../docker/adguard_home.md)
