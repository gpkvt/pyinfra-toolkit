# Tasmoadmin

**Task module:** Task module: `tasks/docker/tasmoadmin.py` · Area: Docker services

## Overview

The following operational details are maintained from the service guide so this task page documents real behavior, configuration and data handling rather than only linking to references.

## Enablement and dependencies

See the inclusion condition in the deployment [task reference](../tasks.md) and [feature reference](../feature-reference.md). Full deployments and focused task selections can differ; direct module execution may bypass orchestration checks.

## Configuration

See the task-specific guide linked below for the configuration schema and defaults.

## Service details

The following operational details are maintained from the service guide so this task page documents real behavior, configuration and data handling rather than only linking to references.

**Purpose:** Web-based administration interface for Tasmota-based smart devices.

**Enable and configure:** Add `docker.tasmoadmin`. Options: `image` (default `ghcr.io/tasmoadmin/tasmoadmin:latest`) and `port` (8016).

**Secrets:** No deployment secret is injected. Device addresses and authentication details are configured in TasmoAdmin and stored in its persistent data.

**Optional configuration and integrations:** Ensure the host can reach the Tasmota devices on the relevant LAN/VLAN. Do not expose the administration UI to untrusted networks.

**Persistent data:** `~/.docker/tasmoadmin/data/`.

**Maintenance:** Back up the data directory, including device inventory and application settings. Verify device reachability and application compatibility after upgrades.

See the [complete service guide](../docker/tasmoadmin.md) for the full host-data example, encrypted-secret schema, wizard and maintenance commands.

## Further reading

- [Task reference](../tasks.md)
- [Feature reference](../feature-reference.md)
- [Configuration guide](../configuration.md)
- [Task pages index](index.md)

- [Service guide](../docker/tasmoadmin.md)
