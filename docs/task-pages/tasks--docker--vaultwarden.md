# Vaultwarden

**Task module:** Task module: `tasks/docker/vaultwarden.py` · Area: Docker services

## Overview

The following operational details are maintained from the service guide so this task page documents real behavior, configuration and data handling rather than only linking to references.

## Enablement and dependencies

See the inclusion condition in the deployment [task reference](../tasks.md) and [feature reference](../feature-reference.md). Full deployments and focused task selections can differ; direct module execution may bypass orchestration checks.

## Configuration

See the task-specific guide linked below for the configuration schema and defaults.

## Task-specific sensitive values

The task reference identifies secret or credential handling for this module. Store secret values only in the encrypted vault and use the linked task/configuration guide for the exact schema; never copy live credentials into docs, inventory examples or logs.

## Service details

The following operational details are maintained from the service guide so this task page documents real behavior, configuration and data handling rather than only linking to references.

**Purpose:** Lightweight Bitwarden-compatible password manager server.

**Enable and configure:** Add `docker.vaultwarden`. Options: `image` (default `vaultwarden/server:latest`), `port` (8018) and `domain` (default `https://vaultwarden.21x9.org`).

**Optional secret:** `secrets.docker.vaultwarden.admin_token` is an optional Argon2 PHC hash for the administrative interface. Generate it using the upstream container's `/vaultwarden hash` command. The plaintext admin token must never be stored in inventory or the vault in place of the hash.

**Optional configuration and integrations:** Public signups and invitations are disabled by default. Keep the service behind HTTPS and verify WebSocket support in the reverse proxy for client synchronization. Enable administrative access only when needed and protect the admin endpoint.

**Persistent data:** `~/.docker/vaultwarden/`.

**Maintenance:** Back up the complete data directory and preserve the encryption/configuration keys. Verify backup restores before upgrading; client compatibility and database migrations should be checked against upstream release notes.

See the [complete service guide](../docker/vaultwarden.md) for the full host-data example, encrypted-secret schema, wizard and maintenance commands.

## Further reading

- [Task reference](../tasks.md)
- [Feature reference](../feature-reference.md)
- [Configuration guide](../configuration.md)
- [Task pages index](index.md)

- [Service guide](../docker/vaultwarden.md)
