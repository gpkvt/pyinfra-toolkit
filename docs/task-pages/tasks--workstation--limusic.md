# LiMusic AppImage and desktop launcher

**Task module:** Task module: `tasks/workstation/limusic.py` · Dedicated operator reference

## Overview

Downloads latest stable x86-64 AppImage, verifies published SHA-256, installs matching icon and COSMIC-discoverable launcher; preserves AppImage updater.

## Enablement and dependencies

Version/tag change triggers download; installs under ~/.local/opt/limusic/ and user icon/desktop directories.

## Configuration

**Configuration consumed:** `limusic.enabled`.

See the [configuration guide](../configuration.md) and [feature reference](../feature-reference.md) for accepted structures, defaults and feature gates.

## Further reading

- [Task reference](../tasks.md)
- [Feature reference](../feature-reference.md)
- [Configuration guide](../configuration.md)
- [Task pages index](index.md)

