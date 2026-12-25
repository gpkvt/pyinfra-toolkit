# Wg Easy

**Task module:** Task module: `tasks/docker/wg-easy.py` · Area: Docker services

## Overview

The following operational details are maintained from the service guide so this task page documents real behavior, configuration and data handling rather than only linking to references.

## Enablement and dependencies

See the inclusion condition in the deployment [task reference](../tasks.md) and [feature reference](../feature-reference.md). Full deployments and focused task selections can differ; direct module execution may bypass orchestration checks.

## Configuration

See the task-specific guide linked below for the configuration schema and defaults.

## Service details

The following operational details are maintained from the service guide so this task page documents real behavior, configuration and data handling rather than only linking to references.

**Purpose:** Web-based management UI for WireGuard VPN peers and configuration.

**Enable and configure:** Add `docker["wg-easy"]`. Options: `image` (default `ghcr.io/wg-easy/wg-easy:15`) and `ui_port` (default 51821). The UI is loopback-bound; WireGuard listens on UDP 51820. WG-Easy v15 asks for the public endpoint during its initial setup wizard rather than using the legacy `WG_HOST` environment variable.

**Secrets:** No separate deployment secret is injected by this task. WG-Easy manages its own VPN keys and peer credentials in its persistent state. Protect access to the UI and the host data directory.

**Optional configuration and integrations:** Configure the public VPN endpoint and allowed client networks in the WG-Easy setup/UI. Open UDP 51820 only where VPN clients must connect; keep the management UI behind a trusted HTTPS reverse proxy or VPN. This service is distinct from the repository's host WireGuard interface configuration.

**Persistent data:** `~/.docker/wg-easy/`.

**Maintenance:** Back up the complete data directory, including server keys and peer configurations. Keep a secure offline copy of recovery material. After upgrades, verify existing peer profiles and client connectivity before removing old backups.

See the [complete service guide](../docker/wg-easy.md) for the full host-data example, encrypted-secret schema, wizard and maintenance commands.

## Further reading

- [Task reference](../tasks.md)
- [Feature reference](../feature-reference.md)
- [Configuration guide](../configuration.md)
- [Task pages index](index.md)

- [Service guide](../docker/wg-easy.md)
