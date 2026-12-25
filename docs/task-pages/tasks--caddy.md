# Caddy reverse proxy and certificate automation

**Task module:** Task module: `tasks/caddy.py` · Dedicated operator reference

## Overview

Builds/deploys the Docker Caddy image with Sablier support and Dehydrated DNS-01 certificate renewal.

## Enablement and dependencies

Docker Compose/systemd integration, Caddy/Sablier and Dehydrated/Hetzner DNS challenge.

## Configuration

**Configuration consumed:** `docker`, ` caddy_config`, ` caddy_enabled`, ` caddy_versions`, ` dehydrated_auto_domains`, ` dehydrated_zones`, ` dehydrated_blacklist`, ` dehydrated_wildcards`.

See the [configuration guide](../configuration.md) and [feature reference](../feature-reference.md) for accepted structures, defaults and feature gates.

## Task-specific sensitive values

DNS provider credentials and certificate account material are vault data; never store private keys or tokens in tracked config.

## Further reading

- [Task reference](../tasks.md)
- [Feature reference](../feature-reference.md)
- [Configuration guide](../configuration.md)
- [Task pages index](index.md)

