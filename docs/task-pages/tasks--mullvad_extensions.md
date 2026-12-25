# Mullvad Browser extensions and policy

**Task module:** Task module: `tasks/mullvad_extensions.py` · Dedicated operator reference

## Overview

Downloads configured browser extensions and reconciles managed user.js preferences in browser distribution and existing default profile.

## Enablement and dependencies

Managed prefs only; avoids overwriting unrelated profile state; optional feature gate.

## Configuration

**Configuration consumed:** `mullvad_extensions`, ` mullvad_browser_dir`, ` mullvad_browser_enabled`, ` related browser preference/resource config`.

See the [configuration guide](../configuration.md) and [feature reference](../feature-reference.md) for accepted structures, defaults and feature gates.

## Further reading

- [Task reference](../tasks.md)
- [Feature reference](../feature-reference.md)
- [Configuration guide](../configuration.md)
- [Task pages index](index.md)

