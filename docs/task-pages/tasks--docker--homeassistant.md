# Homeassistant

**Task module:** Task module: `tasks/docker/homeassistant.py` · Area: Docker services

## Overview

The following operational details are maintained from the service guide so this task page documents real behavior, configuration and data handling rather than only linking to references.

## Enablement and dependencies

See the inclusion condition in the deployment [task reference](../tasks.md) and [feature reference](../feature-reference.md). Full deployments and focused task selections can differ; direct module execution may bypass orchestration checks.

## Configuration

See the task-specific guide linked below for the configuration schema and defaults.

## Service details

The following operational details are maintained from the service guide so this task page documents real behavior, configuration and data handling rather than only linking to references.

**Purpose:** Home automation platform for integrations, devices, dashboards and automations.

**Enable and configure:** Add `docker.homeassistant = {}`. Optional `image` defaults to `ghcr.io/home-assistant/home-assistant:stable`. It uses host networking for LAN discovery and listens on TCP 8123; this is not a loopback-only published port.

**Secrets:** No deployment secret is required. Integration tokens, passwords and other credentials are stored in Home Assistant's own configuration and should be protected by the host directory's permissions and backups.

**Optional configuration and integrations:** Hardware integrations that require USB, D-Bus or other host devices need additional explicit host configuration; this task does not grant those devices automatically. Review firewall access to TCP 8123 and restrict it to trusted networks. Home Assistant is intentionally outside Sablier so automations remain available independently of UI visits.

**Persistent data:** `~/.docker/homeassistant/config/`.

**Maintenance:** Back up the complete configuration directory, including `configuration.yaml`, `.storage`, database and secrets. For upgrades, read Home Assistant breaking changes and integration notices; do not jump across multiple major releases without checking migrations.

See the [complete service guide](../docker/homeassistant.md) for the full host-data example, encrypted-secret schema, wizard and maintenance commands.

## Further reading

- [Task reference](../tasks.md)
- [Feature reference](../feature-reference.md)
- [Configuration guide](../configuration.md)
- [Task pages index](index.md)

- [Service guide](../docker/homeassistant.md)
