# Mdmesh

**Task module:** Task module: `tasks/docker/mdmesh.py` · Area: Docker services

## Overview

The following operational details are maintained from the service guide so this task page documents real behavior, configuration and data handling rather than only linking to references.

## Enablement and dependencies

See the inclusion condition in the deployment [task reference](../tasks.md) and [feature reference](../feature-reference.md). Full deployments and focused task selections can differ; direct module execution may bypass orchestration checks.

## Configuration

See the task-specific guide linked below for the configuration schema and defaults.

## Service details

The following operational details are maintained from the service guide so this task page documents real behavior, configuration and data handling rather than only linking to references.

**Purpose:** Self-hosted Android mobile-device management (MDM). It manages Android endpoints only; it is not a Linux endpoint manager.

**Enable and configure:** Add `docker.mdmesh` with a valid public `domain`; without the domain the task is skipped. Options: `version` (default `"latest"`, or pin a semantic version), `domain` (hostname only, no scheme or port), `port` (8030), `admin_email` (default `admin@<domain>`), `trusted_proxies` (default loopback CIDRs), `image_owner` and `github_repo`. The web edge binds to loopback and should be published through the existing Caddy HTTPS proxy.

**Required secrets:** `database_password`, `hash_secret` and `admin_password` under `secrets.docker.mdmesh`. Each must be at least 32 characters and must not contain quotes, backslashes or line breaks. Change the initial administrator password after first sign-in.

**Optional configuration and integrations:** Set `trusted_proxies` only to the actual reverse-proxy source CIDRs. The supervisor mounts the Docker socket and can control host containers; treat it as privileged. Sablier is forcibly disabled because device check-ins and enrollment need an always-available endpoint. The task resolves the latest stable GitHub release when `version = "latest"`; pin a semantic version for controlled upgrades.

**Persistent data:** `~/.docker/mdmesh/postgres/`, `server/`, `caddy/data/`, `caddy/config/`, `backups/` and bootstrap assets under `bootstrap/`.

**Maintenance:** Back up PostgreSQL and all runtime directories together. Bootstrap SQL is downloaded from the same tagged release as the images; seeding occurs only for a confirmed fresh database. Inconsistent databases fail closed and are never overwritten. Review release notes and pin versions before planned upgrades.

See the [complete service guide](../docker/mdmesh.md) for the full host-data example, encrypted-secret schema, wizard and maintenance commands.

## Further reading

- [Task reference](../tasks.md)
- [Feature reference](../feature-reference.md)
- [Configuration guide](../configuration.md)
- [Task pages index](index.md)

- [Service guide](../docker/mdmesh.md)
