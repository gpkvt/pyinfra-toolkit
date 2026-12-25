# Vaultwarden

**Task module:** `tasks/docker/vaultwarden.py` · Area: Docker services

## Overview

Lightweight Bitwarden-compatible password manager server.


## Enablement

Optional Docker service. Enable with `docker.vaultwarden` in host/group data; full deployment dispatch and dependencies are covered in the [task reference](../tasks.md).


## Configuration

Set `docker.vaultwarden` in host/group data. Service-specific options and important tweaks are summarized below; see the [service guide](../docker/vaultwarden.md) for full examples.


## Service details

**Enable and configure:** Add `docker.vaultwarden`. Options: `image` (default `vaultwarden/server:latest`), `port` (8018) and `domain` (default `https://vaultwarden.21x9.org`).

**Optional secret:** `secrets.docker.vaultwarden.admin_token` is an optional Argon2 PHC hash for the administrative interface. Generate it using the upstream container's `/vaultwarden hash` command. The plaintext admin token must never be stored in inventory or the vault in place of the hash.

**Optional configuration and integrations:** Public signups and invitations are disabled by default. Keep the service behind HTTPS and verify WebSocket support in the reverse proxy for client synchronization. Enable administrative access only when needed and protect the admin endpoint.

**Persistent data:** `~/.docker/vaultwarden/`.

**Maintenance:** Back up the complete data directory and preserve the encryption/configuration keys. Verify backup restores before upgrading; client compatibility and database migrations should be checked against upstream release notes.

## Further reading

- [Task reference](../tasks.md)
- [Feature reference](../feature-reference.md)
- [Configuration guide](../configuration.md)
- [Task pages index](index.md)

- [Service guide](../docker/vaultwarden.md)
