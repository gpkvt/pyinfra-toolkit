# Wg Easy

**Task module:** `tasks/docker/wg-easy.py` · Area: Docker services

## Overview

Web-based management UI for WireGuard VPN peers and configuration.


## Enablement

Optional Docker service. Enable with `docker["wg-easy"]` in host/group data; full deployment dispatch and dependencies are covered in the [task reference](../tasks.md).


## Configuration

Set `docker["wg-easy"]` in host/group data. Service-specific options and important tweaks are summarized below; see the [service guide](../docker/wg-easy.md) for full examples.


## Service details

**Enable and configure:** Add `docker["wg-easy"]`. Options: `image` (default `ghcr.io/wg-easy/wg-easy:15`) and `ui_port` (default 51821). The UI is loopback-bound; WireGuard listens on UDP 51820. WG-Easy v15 asks for the public endpoint during its initial setup wizard rather than using the legacy `WG_HOST` environment variable.

**Secrets:** No separate deployment secret is injected by this task. WG-Easy manages its own VPN keys and peer credentials in its persistent state. Protect access to the UI and the host data directory.

**Optional configuration and integrations:** Configure the public VPN endpoint and allowed client networks in the WG-Easy setup/UI. Open UDP 51820 only where VPN clients must connect; keep the management UI behind a trusted HTTPS reverse proxy or VPN. This service is distinct from the repository's host WireGuard interface configuration.

**Persistent data:** `~/.docker/wg-easy/`.

**Maintenance:** Back up the complete data directory, including server keys and peer configurations. Keep a secure offline copy of recovery material. After upgrades, verify existing peer profiles and client connectivity before removing old backups.

## Further reading

- [Task reference](../tasks.md)
- [Feature reference](../feature-reference.md)
- [Configuration guide](../configuration.md)
- [Task pages index](index.md)

- [Service guide](../docker/wg-easy.md)
