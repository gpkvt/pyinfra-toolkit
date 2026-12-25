# User script synchronization

**Task module:** Task module: `tasks/scripts.py` · Dedicated operator reference

## Overview

Synchronizes files/scripts/ into configured user's scripts directory and creates command links, including gpg-vault.

## Enablement and dependencies

Excludes __pycache__, *.pyc and *.pyo; preserves existing destination files/links and does not remove legacy utilities.

## Configuration

**Configuration consumed:** `username`, ` usergroup`, ` homedir`.

See the [configuration guide](../configuration.md) and [feature reference](../feature-reference.md) for accepted structures, defaults and feature gates.

## Task-specific sensitive values

gpg-vault manages secrets.json.gpg locally; deployment does not print decrypted secrets.

## Further reading

- [Task reference](../tasks.md)
- [Feature reference](../feature-reference.md)
- [Configuration guide](../configuration.md)
- [Task pages index](index.md)

