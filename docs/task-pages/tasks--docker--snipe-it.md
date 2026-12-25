# Snipe It

**Task module:** `tasks/docker/snipe-it.py` · Area: Docker services

## Overview

IT asset management for hardware, software, accessories, licenses and assignments; uses MariaDB.


## Enablement

Optional Docker service. Enable with `docker["snipe-it"]` in host/group data; full deployment dispatch and dependencies are covered in the [task reference](../tasks.md).


## Configuration

Set `docker["snipe-it"]` in host/group data. Service-specific options and important tweaks are summarized below; see the [service guide](../docker/snipe-it.md) for full examples.


## Service details

**Enable and configure:** Add `docker["snipe-it"]`. Options: `image` (default `snipe/snipe-it:latest`), `port` (8025), `domain` (`snipeit.21x9.org`) and timezone from the host's `timezone` setting.

**Required secrets:** `database_password`, `mysql_root_password` and `app_key` under `secrets.docker.snipe-it`. Generate a Laravel-compatible application key and retain it across upgrades/restores.

**Optional configuration and integrations:** Set the public hostname and HTTPS reverse-proxy route to match `domain`. Configure mail, LDAP and other application integrations in Snipe-IT itself; their credentials must not be committed to host data.

**Persistent data:** `~/.docker/snipe-it/database/` and `storage/`.

**Maintenance:** Back up MariaDB and Snipe-IT storage together. Follow the upstream upgrade and migration instructions, and preserve the application key and database credentials when restoring.

## Further reading

- [Task reference](../tasks.md)
- [Feature reference](../feature-reference.md)
- [Configuration guide](../configuration.md)
- [Task pages index](index.md)

- [Service guide](../docker/snipe-it.md)
