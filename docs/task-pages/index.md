# Individual task pages

This directory contains a dedicated operator page for every Python module under `tasks/`, including core tasks, optional features, Docker service modules, workstation features and COSMIC components. Pages summarize the task reference, configuration location, secret handling and relevant shared helpers; source code and linked reference pages remain authoritative for exact accepted values and implementation details.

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
