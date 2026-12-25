# MPD server and/or client

**Task module:** Task module: `tasks/mpd.py` · Dedicated operator reference

## Overview

Installs/configures MPD server (system ALSA or user PipeWire) and/or client tools independently; optional library ACL and rescan support.

## Enablement and dependencies

Server defaults loopback-only; server/client modes independently gated; config and library permissions reconciled.

## Configuration

**Configuration consumed:** `mpd.server.enabled`, ` mpd.client.enabled`, ` music path, bind address, port and ACL settings`.

See the [configuration guide](../configuration.md) and [feature reference](../feature-reference.md) for accepted structures, defaults and feature gates.

## Further reading

- [Task reference](../tasks.md)
- [Feature reference](../feature-reference.md)
- [Configuration guide](../configuration.md)
- [Task pages index](index.md)

