# Tasmoadmin

**Task module:** `tasks/docker/tasmoadmin.py` · Area: Docker services

## Overview

Web-based administration interface for Tasmota-based smart devices.


## Enablement

Optional Docker service. Enable with `docker.tasmoadmin` in host/group data; full deployment dispatch and dependencies are covered in the [task reference](../tasks.md).


## Configuration

Set `docker.tasmoadmin` in host/group data. Service-specific options and important tweaks are summarized below; see the [service guide](../docker/tasmoadmin.md) for full examples.


## Service details

**Enable and configure:** Add `docker.tasmoadmin`. Options: `image` (default `ghcr.io/tasmoadmin/tasmoadmin:latest`) and `port` (8016).

**Secrets:** No deployment secret is injected. Device addresses and authentication details are configured in TasmoAdmin and stored in its persistent data.

**Optional configuration and integrations:** Ensure the host can reach the Tasmota devices on the relevant LAN/VLAN. Do not expose the administration UI to untrusted networks.

**Persistent data:** `~/.docker/tasmoadmin/data/`.

**Maintenance:** Back up the data directory, including device inventory and application settings. Verify device reachability and application compatibility after upgrades.

## Further reading

- [Task reference](../tasks.md)
- [Feature reference](../feature-reference.md)
- [Configuration guide](../configuration.md)
- [Task pages index](index.md)

- [Service guide](../docker/tasmoadmin.md)
