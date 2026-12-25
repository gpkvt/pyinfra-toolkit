# Individual task pages

This directory contains a dedicated operator page for every Python module under `tasks/`, including core tasks, optional features, Docker service modules, workstation features and COSMIC components. Each page gives a concise task-specific overview, enablement notes, configuration keys and important tweaks. Shared run instructions, secret-handling rules, helper locations and safety conventions are documented once below; linked reference pages and source code remain authoritative for full schemas and implementation details.

## How to use individual task pages

Each page is a short operator overview: what the module manages, when it is included, which configuration keys or service settings affect it, and any task-specific caveats. Use the linked task, feature, configuration or service guide for full schemas and examples.

### Run a task

Most deployment task modules can be run directly against the inventory to preview or apply only that module:

```sh
pyinfra inventory.py tasks/apt.py --dry --diff
pyinfra inventory.py tasks/apt.py
```

Replace `tasks/apt.py` with the module path shown on the page. The first command is a dry-run preview; the second applies the selected module. Direct invocation is useful for focused work but **does not run deploy.py's configuration preflight, task inclusion/feature gates, or full orchestration**. Check prerequisites and dependencies first. Some modules are intentionally not independently runnable (for example, mandatory safety checks or internal dispatch/helper tasks); their pages explain this.

To preview the complete orchestrated deployment, including all selected tasks and their ordering, use:

```sh
pyinfra inventory.py deploy.py --dry --diff
```

Review the planned operations before applying privileged, network, firewall, service or storage changes.

### Configuration and tweaks

- Set task options in the applicable host or group data file. The repository's `.example` files are templates; copy/adapt their settings in your inventory rather than editing examples as live config.
- The task page lists configuration keys and notable options; the [configuration guide](../configuration.md), [configuration examples](../configuration-examples.md), [task reference](../tasks.md) and [feature reference](../feature-reference.md) define accepted structures, defaults and enablement conditions.
- Optional features are gated by deployment configuration. A direct task run can bypass those gates, so confirm that the task is intended for the target before invoking it.
- Every group-data example option must have an inline explanatory comment.

### Secrets and sensitive state

Keep credentials, tokens, private keys, passwords and other sensitive values in the encrypted vault (or a documented protected application configuration), not plain inventory, tracked examples, docs or logs. Task pages call out any known task-specific secret keys; the [secrets guide](../secrets.md) documents vault structure and workflows. Never expose decrypted vault values in diffs or diagnostics.

### Shared implementation and safety

- `deploy.py` provides deployment orchestration and task ordering; `common.py` handles shared initialization and helpers.
- Repository inventory/configuration sync tools are in `scripts/`; deployed system utilities are in `files/scripts/`; task-specific templates/assets are in `templates/` or `files/` where used. Docker modules share the Docker dispatch/container/cleanup helpers documented in the [Docker guide](../docker-services.md).
- Tasks are intended to be idempotent: unchanged declared and actual state should result in no changes. Inspect dry-run output, preserve unrelated state and user data, and avoid focused runs that skip necessary prerequisites. Docker persistent data is stored in host bind mounts under `~/.docker/<service>/`; do not remove data or unrelated containers as part of service maintenance.

---

## System and optional features

- [`tasks/apparmor.py`](./tasks--apparmor.md)
- [`tasks/apt.py`](./tasks--apt.md)
- [`tasks/caddy.py`](./tasks--caddy.md)
- [`tasks/config_preflight.py`](./tasks--config_preflight.md)
- [`tasks/cron.py`](./tasks--cron.md)
- [`tasks/docker.py`](./tasks--docker.md)
- [`tasks/docker_cleanup.py`](./tasks--docker_cleanup.md)
- [`tasks/docker_container.py`](./tasks--docker_container.md)
- [`tasks/docker_power.py`](./tasks--docker_power.md)
- [`tasks/docker_sablier.py`](./tasks--docker_sablier.md)
- [`tasks/flatpak.py`](./tasks--flatpak.md)
- [`tasks/fonts.py`](./tasks--fonts.md)
- [`tasks/git.py`](./tasks--git.md)
- [`tasks/github_repositories.py`](./tasks--github_repositories.md)
- [`tasks/hosts.py`](./tasks--hosts.md)
- [`tasks/mc.py`](./tasks--mc.md)
- [`tasks/mpd.py`](./tasks--mpd.md)
- [`tasks/mullvad_extensions.py`](./tasks--mullvad_extensions.md)
- [`tasks/powerline.py`](./tasks--powerline.md)
- [`tasks/proton.py`](./tasks--proton.md)
- [`tasks/samba.py`](./tasks--samba.md)
- [`tasks/scripts.py`](./tasks--scripts.md)
- [`tasks/ssh_config.py`](./tasks--ssh_config.md)
- [`tasks/ssh_keys.py`](./tasks--ssh_keys.md)
- [`tasks/sudo.py`](./tasks--sudo.md)
- [`tasks/syncthing.py`](./tasks--syncthing.md)
- [`tasks/system.py`](./tasks--system.md)
- [`tasks/tmux.py`](./tasks--tmux.md)
- [`tasks/ufw.py`](./tasks--ufw.md)
- [`tasks/vpn.py`](./tasks--vpn.md)
- [`tasks/vscodium.py`](./tasks--vscodium.md)
- [`tasks/wireguard.py`](./tasks--wireguard.md)
- [`tasks/zsh.py`](./tasks--zsh.md)

## Docker services

- [`tasks/docker/adguard_home.py`](./tasks--docker--adguard_home.md)
- [`tasks/docker/appflowy.py`](./tasks--docker--appflowy.md)
- [`tasks/docker/firefly-iii.py`](./tasks--docker--firefly-iii.md)
- [`tasks/docker/forgejo.py`](./tasks--docker--forgejo.md)
- [`tasks/docker/grav.py`](./tasks--docker--grav.md)
- [`tasks/docker/homeassistant.py`](./tasks--docker--homeassistant.md)
- [`tasks/docker/homepage.py`](./tasks--docker--homepage.md)
- [`tasks/docker/huginn.py`](./tasks--docker--huginn.md)
- [`tasks/docker/linkwarden.py`](./tasks--docker--linkwarden.md)
- [`tasks/docker/mdmesh.py`](./tasks--docker--mdmesh.md)
- [`tasks/docker/miniflux.py`](./tasks--docker--miniflux.md)
- [`tasks/docker/nextcloud.py`](./tasks--docker--nextcloud.md)
- [`tasks/docker/nocodb.py`](./tasks--docker--nocodb.md)
- [`tasks/docker/paperless.py`](./tasks--docker--paperless.md)
- [`tasks/docker/portainer.py`](./tasks--docker--portainer.md)
- [`tasks/docker/snipe-it.py`](./tasks--docker--snipe-it.md)
- [`tasks/docker/tasmoadmin.py`](./tasks--docker--tasmoadmin.md)
- [`tasks/docker/timetagger.py`](./tasks--docker--timetagger.md)
- [`tasks/docker/vaultwarden.py`](./tasks--docker--vaultwarden.md)
- [`tasks/docker/wallabag.py`](./tasks--docker--wallabag.md)
- [`tasks/docker/wg-easy.py`](./tasks--docker--wg-easy.md)

## Workstation role

- [`tasks/workstation/backup.py`](./tasks--workstation--backup.md)
- [`tasks/workstation/desktop.py`](./tasks--workstation--desktop.md)
- [`tasks/workstation/hardware.py`](./tasks--workstation--hardware.md)
- [`tasks/workstation/limusic.py`](./tasks--workstation--limusic.md)
- [`tasks/workstation/maintenance.py`](./tasks--workstation--maintenance.md)
- [`tasks/workstation/peripherals.py`](./tasks--workstation--peripherals.md)
- [`tasks/workstation/power.py`](./tasks--workstation--power.md)
- [`tasks/workstation/storage.py`](./tasks--workstation--storage.md)

## COSMIC components

- [`tasks/workstation/cosmic/appearance.py`](./tasks--workstation--cosmic--appearance.md)
- [`tasks/workstation/cosmic/config_files.py`](./tasks--workstation--cosmic--config_files.md)
- [`tasks/workstation/cosmic/deploy.py`](./tasks--workstation--cosmic--deploy.md)
- [`tasks/workstation/cosmic/dock.py`](./tasks--workstation--cosmic--dock.md)
- [`tasks/workstation/cosmic/input.py`](./tasks--workstation--cosmic--input.md)
- [`tasks/workstation/cosmic/panel.py`](./tasks--workstation--cosmic--panel.md)
- [`tasks/workstation/cosmic/shortcuts.py`](./tasks--workstation--cosmic--shortcuts.md)
- [`tasks/workstation/cosmic/window_management.py`](./tasks--workstation--cosmic--window_management.md)
- [`tasks/workstation/cosmic/workspaces.py`](./tasks--workstation--cosmic--workspaces.md)

## Cross-cutting references

- [Task reference](../tasks.md)
- [Feature reference](../feature-reference.md)
- [Configuration](../configuration.md)
- [Secrets management](../secrets.md)
- [Docker lifecycle and service data](../docker-services.md)
