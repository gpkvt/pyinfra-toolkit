# Complete feature and configuration reference

This page indexes every deployment feature and Python task module. It explains what is always included, what is optional, which host/group settings enable it, and where to find operational detail.

- **Features:** Core and optional capabilities
- **Configuration:** Host and role settings
- **Task modules:** Implementation reference

Use this page to discover capabilities; use [Host configuration](configuration.md), [ZFS storage management](zfs.md), [Task reference](tasks.md), [Docker services](docker.md), [System configuration](system.md), [Samba](samba.md), [server role samples](server-examples.md), and [Secrets management](secrets.md) for detailed settings and safety notes. The current implementation in deploy.py, each task module and its template remains authoritative.

## Repository and deployment model

| Layer | File or directory | Responsibility |
| --- | --- | --- |
| Inventory | inventory.py | Targets, SSH connection options, privilege escalation and inventory groups. |
| Host/group data | group_data/ | Desired state for a host or role, exposed together through host.data. |
| Orchestration | deploy.py | Shared initialization, baseline task inclusion and optional feature gates. |
| Shared initialization | common.py | Home directory and encrypted secrets selection. |
| Task modules | tasks/ | Install packages, manage files/services and reconcile applications. |
| Templates | templates/ | Jinja2 templates for generated configuration and service definitions. |
| Static assets | files/ | Files copied or synchronized by tasks. |
| Secrets | secrets.json.gpg | Encrypted credentials and private keys, selected by inventory hostname. |

A feature is selected through host/group data, not by editing deploy.py. A non-empty mapping/list is not always equivalent to a Boolean. The tracked examples are conservative; workstation and server role features and Samba are disabled by default.

## Core tasks: always included

See the [core task configuration samples](system-examples.md#core-tasks).

The configuration preflight runs first on every full or partial deploy.py run, including dry runs. Remaining core modules are included by every full deploy.py run. Individual operations inside a module can still be conditional on configuration or target facts.

| Module | What it manages | Main inputs / notes |
| --- | --- | --- |
| tasks/config_preflight.py | Reject duplicate keys across loaded configuration sources. | [Duplicate configuration keys](configuration.md#duplicate-configuration-keys); no target operations. |
| tasks/apt.py | APT repositories, signing keys, package indexes, upgrades and packages. | apt_sources, apt_packages. |
| tasks/hosts.py | Managed /etc/hosts entries. | hostnames maps IP addresses to lists of names. |
| tasks/sudo.py | Custom sudoers drop-in, validation and permissions. | sudoers_rules; validated with visudo. |
| tasks/system.py | Hostname, timezone, locale, editor environment, keyboard, sysctl, udev, supplementary groups, selected systemd daemon settings, custom unit files, NetworkManager profiles, portable audio/security/desktop preferences and persistent data mounts and USBGuard. | See [System configuration](system.md). |
| tasks/ssh_keys.py | SSH key generation when absent and authorized-key reconciliation. | ssh_keys, ssh_authorized_keys, ssh_authorized_keys_enabled, secrets.ssh; existing private keys are not overwritten. |
| tasks/git.py | Git installation and optional non-secret preferences/configuration and credential integration. | Git host data and secrets.git_credentials. |
| tasks/fonts.py | Font packages and optional Powerline-patched fonts. | powerline_fonts. |
| tasks/scripts.py | User scripts and command links, including gpg-vault. | username, usergroup; see [Secrets](secrets.md). |
| tasks/mc.py | Midnight Commander installation and user configuration. | username, usergroup. |

## Optional feature gates

See the [network and access samples](system-examples.md#network-and-access), [user and desktop app samples](system-examples.md#user-and-desktop-applications) and [Docker lifecycle integrations](docker.md#optional-lifecycle-integrations).

These are the inclusion conditions currently evaluated by deploy.py. “Truthy” means present and non-empty unless a Boolean/default is stated.

| Feature / module | Gate | Defaults and behavior |
| --- | --- | --- |
| Flatpak — tasks/flatpak.py | Flatpak executable found on the target. | Skipped when Flatpak is absent, with a warning if flatpak_packages is not empty. Uses user-scoped remotes/apps; flatpak_packages supplies application IDs; optional signed remotes and explicit user permission overrides. |
| Cron — tasks/cron.py | Always; installs cron only if cron_jobs is non-empty. | Installs/enables cron, manages named user/root jobs and removes retired ones. Each job needs a name, command and schedule. See [Cron jobs](tasks.md#cron-jobs). |
| GitHub checkouts — tasks/github_repositories.py | github_repositories is non-empty. | Clones missing repositories under home after Git/SSH configuration; existing local work remains untouched. |
| SSH client — tasks/ssh_config.py | ssh_config is truthy. | Renders the configured user's SSH client configuration and hardened baseline. |
| WireGuard — tasks/wireguard.py | wireguard_config, secrets.wireguard, and wireguard_enabled (default true). | Installs WireGuard and writes interface configuration; does not start the interface. |
| Automatic VPN — tasks/vpn.py | local_network_cidr and wireguard_interface, plus vpn_enabled (default true). | Starts wg-quick during deployment when no global IPv4 address is in the local CIDR; disables boot enablement. IPv6 is not considered. |
| MPD — tasks/mpd.py | mpd.server.enabled or mpd.client.enabled (both default false). | Manages MPD with an explicit listener and system ALSA or user PipeWire playback, and/or installs mpc and ncmpcpp. See [MPD](configuration.md#music-player-daemon-mpd). |
| Syncthing — tasks/syncthing.py | syncthing is truthy and syncthing.enabled (default true). | Installs/enables the configured user's service. GUI binds to loopback by default; optional selected devices and additive folder sharing. |
| Zsh — tasks/zsh.py | zsh is truthy. | Deploys Zsh configuration, imports/plugins and the LiMusic-aware HyFetch helper. |
| tmux — tasks/tmux.py | tmux is truthy; optional tmux_settings. | Deploys tmux configuration and selected literal options. |
| Powerline — tasks/powerline.py | powerline is truthy. | Deploys Powerline prompt configuration. |
| Samba — tasks/samba.py | samba is truthy and samba.enabled (default false). | Installs on-demand file shares with automatic trusted LAN/Wi-Fi detection and an isolated offline hotspot fallback; fixed LAN/VPN mode remains available. Samba remains stopped/masked until explicitly started. See [Samba](samba.md). |
| UFW — tasks/ufw.py | ufw is truthy and ufw.enabled (default true). | Applies firewall policy and rules. Review remote SSH access before enabling. |
| Fail2ban — tasks/fail2ban.py | fail2ban.enabled is true. | Installs and enables the native host intrusion-prevention daemon; configure trusted admin IPs before enabling the SSH jail. See [Fail2ban](fail2ban.md). |
| Dropbear — tasks/dropbear.py | dropbear.enabled is true. | Installs the native SSH daemon with explicit root public keys; password authentication is disabled by default. See [Dropbear](dropbear.md). |
| Docker — tasks/docker.py, tasks/docker_container.py | docker is truthy. | Installs/configures Docker and dispatches Compose services, including Grafana, Prometheus, Redis, RabbitMQ, Icinga 2 with Icinga Web 2, Munin, Postfix SMTP relay, Mosquitto MQTT, DNSCrypt Proxy. DNS services remain loopback-only by default. Persistent data uses host bind mounts below the configured home directory's .docker/. |
| Docker cleanup — tasks/docker_cleanup.py | Full deployment, including an empty docker mapping. | Retires removed service keys; stops and removes managed Compose containers and networks while preserving volumes, images, project directories and configuration. See [Docker services](docker.md). |
| Docker battery monitor — tasks/docker_power.py | Docker is enabled and docker_power_monitor (default true). | Battery-aware container stop/restore behavior; mutually exclusive with Sablier. |
| Sablier — tasks/docker_sablier.py | Docker is enabled and docker_sablier.enabled is true. | On-demand container startup; disables the battery monitor and restores containers previously stopped by it. |
| Caddy/Dehydrated — tasks/caddy.py | caddy_enabled (default true) and resolved Caddy configuration. | Docker Caddy reverse proxy and DNS-01 certificate support. Hetzner API token required for that DNS challenge. |
| AppArmor — tasks/apparmor.py | apparmor_profiles is truthy and apparmor_enabled (default true). | Loads/enforces configured profiles. |
| Mullvad extensions — tasks/mullvad_extensions.py | mullvad_extensions or mullvad_browser_prefs is truthy and mullvad_browser_enabled (default true). | Installs configured extensions and reconciles managed browser/about:config preferences in user.js. |
| VSCodium settings and extensions — tasks/vscodium.py | vscodium is truthy and vscodium_enabled (default true). | Installs missing extension IDs and merges configured user settings, keybindings, snippets and selected existing named profiles. |
| Proton — tasks/proton.py | proton is truthy. | Selects Proton applications and installation sources. Drive CLI follows the latest stable release by default; optional drive_cli_version pins a release. |

## Server role features

See the [server configuration samples](server-examples.md). Assign hosts to the `server` inventory group and copy `group_data/server.py.example` to `group_data/server.py`. The master role and each service are opt-in.

| Feature | Module | Configuration | Effect / limitations |
| --- | --- | --- | --- |
| Firewall | `tasks/server/firewall.py` and `tasks/ufw.py` | `server.enabled`, `server.firewall.enabled`, `server.firewall.rules` | Denies unsolicited incoming traffic, allows outgoing traffic and SSH by default; opens HTTP(S) for enabled Nginx and configured WireGuard UDP listener ports. |
| WireGuard server | `tasks/server/vpn.py` and `tasks/wireguard.py` | `server.vpn.enabled`, `wireguard_config`, `secrets.wireguard` | Deploys interface configs and enables `wg-quick@INTERFACE` at boot. Does not use workstation network-detection activation. |
| OpenSSH server | `tasks/server/deploy.py`, `tasks/server/ssh.py`, `tasks/system.py` | `server.ssh.enabled`, `server.ssh.options` | Installs/enables sshd and applies a validated hardened policy. Password and keyboard-interactive authentication are disabled by default; verify key access first. |
| Nginx | `tasks/server/nginx.py` | `server.nginx.enabled`, `server.nginx.sites` | Installs/enables Nginx, manages named site files and symlinks, validates with `nginx -t`, and reloads only when managed files or links change. Unrelated/default sites are preserved. |\n| WG-Easy VPN management | Docker service dispatcher via `tasks/docker/wg-easy.py` | `server.wg_easy.enabled`, optional `docker["wg-easy"]` | Enables WG-Easy through the server role while preserving Docker Compose, Sablier and host bind-mount persistence; its UI stays loopback-bound and VPN traffic uses UDP 51820. |
| Samba file exchange | `tasks/samba.py` | `server.samba.enabled`, existing `samba` settings | Enables the existing native on-demand Samba task through the server role. Samba remains stopped/masked until explicitly started; share and network settings stay in top-level `samba`. |

The server role reuses the shared UFW, WireGuard configuration and portable sshd preference implementations. Review firewall exposure, VPN routing and SSH recovery access before applying changes.

## Workstation role features

See the [workstation configuration samples](workstation-examples.md).

Workstation tasks require the matching top-level feature dictionary with enabled: true. The sample inventory assigns @local to the workstation group; add server targets to the `server` group to load server defaults. Shared features are disabled in group_data/workstation.py.example and group_data/server.py.example; backup is disabled in group_data/@local.py.example.

| Feature | Module | Configuration | Effect / limitations |
| --- | --- | --- | --- |
| Backup tools | tasks/workstation/backup.py | backup.enabled | Selects Borgmatic or Restic; Restic supports local and rclone/Proton Drive repositories, inventory-managed exclusions, cache filtering, compression, retention, integrity maintenance, optional scheduled jobs, snapshot freshness checks, failure-handler integration and verified sample restores. |
| Power management | tasks/workstation/power.py | power.enabled, manager, tlp_settings | Selects tlp or power-profiles-daemon and removes the conflicting manager. |
| Firmware/microcode | tasks/workstation/hardware.py | hardware.enabled, cpu_vendor | Installs fwupd and optional Intel/AMD microcode; does not apply firmware updates. |
| Storage inspection | tasks/workstation/storage.py | storage.enabled, smartd, health_checks | Installs SMART/NVMe tools; optional existing smartd policy or selected timed health checks with failure-handler integration. |
| ZFS administration | tasks/zfs.py | zfs.enabled | Installs ZFS tools; optionally creates configured pools, datasets and named snapshots and reconciles selected properties, schedules snapshots with explicit prefix retention and schedules scrubs. Never destroys/replaces pool or dataset storage. |
| Printers/scanners | tasks/workstation/peripherals.py | peripherals.enabled, printing, scanning | Installs selected packages; CUPS is enabled when printing is selected. |
| Desktop utilities | tasks/workstation/desktop.py | desktop.enabled, optional packages, mime_defaults, user_dirs, launchers, autostart | Installs integration packages and manages selected freedesktop preferences, application launchers and autostart entries. |
| Maintenance | tasks/workstation/maintenance.py | maintenance.enabled, unattended_upgrades, update_package_lists_interval, unattended_upgrade_interval | Installs interactive maintenance tools; optional configurable periodic APT upgrades without automatic reboot. |
| LiMusic | tasks/workstation/limusic.py | limusic.enabled | Installs latest stable x86-64 AppImage, verifies SHA-256 and creates icon/desktop launcher. |
| COSMIC desktop | tasks/workstation/cosmic/deploy.py | cosmic.enabled | Master switch for appearance, window management, input, shortcuts, panel, dock, workspaces and optional config-file sync. Selected saved display layouts and opt-in hardware-matched initial state are managed. |

### COSMIC subfeatures

See the [COSMIC component samples](workstation-examples.md#cosmic-components).

All subfeatures are nested below cosmic and have their own enabled flag.

| Key | Module | Settings |
| --- | --- | --- |
| appearance | tasks/workstation/cosmic/appearance.py | mode: dark or light. |
| window_management | tasks/workstation/cosmic/window_management.py | autotile, autotile_behavior (PerWorkspace/Global), focus_follows_cursor, cursor_follows_focus, edge_snap_threshold. |
| input | tasks/workstation/cosmic/input.py | Raw RON strings for default mouse and touchpad settings. |
| shortcuts | tasks/workstation/cosmic/shortcuts.py | Complete custom shortcut RON map. |
| panel | tasks/workstation/cosmic/panel.py | Position, size, autohide, extend, anchor gap and optional left/center/right applet lists. |
| dock | tasks/workstation/cosmic/dock.py | Position, size, autohide, extend, anchor gap and optional applet lists. |
| workspaces | tasks/workstation/cosmic/workspaces.py | Custom workspace RON configuration. |
| config_files | tasks/workstation/cosmic/config_files.py | Named directory mappings with repository-relative src and home-relative dest. |

The live COSMIC exporter is scripts/sync-cosmic.py. Use --dry-run to preview supported settings before updating host data. It preserves management flags and unrelated values and leaves unsupported settings unchanged.

## Docker application catalog

See the [Docker application samples](docker-examples.md#applications) for each service key.

Enable Docker applications by adding a service mapping below docker. Each service has its own module and usually a Compose template. Check the module/template for accepted keys and required secrets; do not assume every service accepts the same generic options.

| Configuration key | Module | Application / notes |
| --- | --- | --- |
| adguard_home | tasks/docker/adguard_home.py | AdGuard Home DNS filtering; host networking and firewall review required. |
| appflowy | tasks/docker/appflowy.py | AppFlowy workspace; PostgreSQL, MinIO, Search and private environment file. |
| firefly-iii | tasks/docker/firefly-iii.py | Personal finance manager; database/application secrets. |
| forgejo | tasks/docker/forgejo.py | Git hosting; web and optional SSH clone endpoint. |
| grav | tasks/docker/grav.py | Grav CMS; image/channel/setup/scheduler options. |
| huginn | tasks/docker/huginn.py | Automation agents; PostgreSQL, web process, worker and encrypted secrets. |
| homeassistant | tasks/docker/homeassistant.py | Home Assistant Container for smart-home discovery and automations. |
| homepage | tasks/docker/homepage.py | Service dashboard, widgets, services, bookmarks and icon synchronization. |
| linkwarden | tasks/docker/linkwarden.py | Bookmark manager; PostgreSQL, Meilisearch and app secret. |
| mdmesh | tasks/docker/mdmesh.py | Android-only MDM; PostgreSQL, server, edge and supervisor. |
| miniflux | tasks/docker/miniflux.py | RSS reader with PostgreSQL companion and explicit database major version. |
| minio | tasks/docker/minio.py | S3-compatible object storage (Silo, a maintained MinIO fork) with encrypted root credentials and persistent host bind data. |
| nocodb | tasks/docker/nocodb.py | No-code database frontend. |
| paperless | tasks/docker/paperless.py | Paperless-ngx; database, data/media/consume/export directories and secrets. |
| portainer | tasks/docker/portainer.py | Docker management UI; privileged host control. |
| snipe-it | tasks/docker/snipe-it.py | IT asset management; database and Laravel secrets. |
| tasmoadmin | tasks/docker/tasmoadmin.py | Tasmota device management. |
| timetagger | tasks/docker/timetagger.py | Time tracking; credentials stored in mode-0600 environment file. |
| vaultwarden | tasks/docker/vaultwarden.py | Bitwarden-compatible password manager; admin token in encrypted secrets. |
| wallabag | tasks/docker/wallabag.py | Read-it-later application. |
| wg-easy | tasks/docker/wg-easy.py | WireGuard web administration and UDP endpoint. |
| grafana | tasks/docker/grafana.py | Grafana dashboard server; encrypted admin password and loopback UI. |
| prometheus | tasks/docker/prometheus.py | Prometheus metrics collection/query UI; configurable retention and persistent TSDB. |
| redis | tasks/docker/redis.py | Redis cache/queue service; AOF persistence and optional encrypted password. |
| rabbitmq | tasks/docker/rabbitmq.py | RabbitMQ AMQP broker and management UI; encrypted credentials. |
| icinga | tasks/docker/icinga.py | Icinga 2 core, Icinga Web 2 and MariaDB starter stack; API setup remains manual. |
| munin | tasks/docker/munin.py | Munin monitoring master and graph UI; node list and persistent graph data. |
| postfix | tasks/docker/postfix.py | Loopback outbound SMTP relay; optional encrypted upstream credentials. |
| mosquitto | tasks/docker/mosquitto.py | Authenticated MQTT broker; encrypted credentials and persistent data. |
| dnscrypt_proxy | tasks/docker/dnscrypt_proxy.py | DNSCrypt encrypted resolver on loopback TCP/UDP alternate port. |

Docker persistent service state is stored in host directories under the configured user's `.docker/<service>/`. These are bind mounts, not Docker-managed named volumes. Supporting containers may intentionally use ephemeral storage; inspect Compose templates before relying on data durability. Most web interfaces bind to loopback for Caddy; AdGuard and VPN protocol ports are deliberate exceptions. See [Docker services](docker.md) for ports, storage, Caddy, Sablier and lifecycle behavior.

### Docker helper and lifecycle modules

| Module | Role |
| --- | --- |
| tasks/docker.py | Docker installation and shared Compose/systemd deployment helper. |
| tasks/docker_container.py | Configured service dispatcher. |
| tasks/docker_power.py | Battery-aware container monitor and restore logic. |
| tasks/docker_sablier.py | Sablier server and on-demand startup labels. |
| tasks/caddy.py | Caddy reverse proxy deployment. |
| helpers/homepage_config.py | Homepage configuration support. |
| scripts/sync-linkwarden.py | Manual Linkwarden-to-Homepage bookmark synchronization (preview by default). |
| scripts/docker/_service_config.py | Shared schema/default/secret definitions for the expanded Docker setup wizard catalog. |

## Complete task-module inventory

This list includes implementation, nested feature, helper and test-fixture modules. Helper modules are not necessarily included directly by deploy.py.

| Python module | Purpose |
| --- | --- |
| tasks/apparmor.py | AppArmor profile enforcement. |
| tasks/apt.py | APT repositories and packages. |
| tasks/caddy.py | Caddy reverse proxy and certificate integration. |
| tasks/config_preflight.py | Mandatory read-only configuration collision check. |
| tasks/cron.py | Named cron jobs. |
| tasks/docker.py | Shared Docker installation and Compose helper. |
| tasks/docker/adguard_home.py | AdGuard Home. |
| tasks/docker/appflowy.py | AppFlowy. |
| tests/fixtures/ci-smoke.py | CI-only Compose smoke fixture, not a production service. |
| tasks/docker/firefly-iii.py | Firefly III. |
| tasks/docker/forgejo.py | Forgejo. |
| tasks/docker/grav.py | Grav. |
| tasks/docker/huginn.py | Huginn event automation and PostgreSQL. |
| tasks/docker/homeassistant.py | Home Assistant Container. |
| tasks/docker/homepage.py | Homepage. |
| tasks/docker/linkwarden.py | Linkwarden. |
| scripts/sync-linkwarden.py | Bookmark synchronization helper. |
| tasks/docker/mdmesh.py | MDMesh Android MDM. |
| tasks/docker/miniflux.py | Miniflux. |
| tasks/docker/minio.py | MinIO-compatible object storage (Silo). |
| tasks/docker/nextcloud.py | Nextcloud with PostgreSQL, Valkey cache and ONLYOFFICE Document Server. |
| tasks/docker/nocodb.py | NocoDB. |
| tasks/docker/paperless.py | Paperless-ngx. |
| tasks/docker/portainer.py | Portainer. |
| tasks/docker/snipe-it.py | Snipe-IT. |
| tasks/docker/tasmoadmin.py | TasmoAdmin. |
| tasks/docker/timetagger.py | TimeTagger. |
| tasks/docker/vaultwarden.py | Vaultwarden. |
| tasks/docker/wallabag.py | Wallabag. |
| tasks/docker/wg-easy.py | WG-Easy. |
| tasks/docker/grafana.py | Grafana dashboard service. |
| tasks/docker/prometheus.py | Prometheus metrics service. |
| tasks/docker/redis.py | Redis service. |
| tasks/docker/rabbitmq.py | RabbitMQ service. |
| tasks/docker/icinga.py | Icinga 2, Icinga Web 2 and MariaDB. |
| tasks/docker/munin.py | Munin master service. |
| tasks/docker/postfix.py | Postfix outbound SMTP relay. |
| tasks/docker/mosquitto.py | Authenticated Mosquitto MQTT service. |
| tasks/docker/dnscrypt_proxy.py | DNSCrypt Proxy resolver. |
| tasks/dropbear.py | Native Dropbear SSH system service. |
| tasks/fail2ban.py | Native Fail2ban system daemon. |
| tasks/docker_container.py | Docker service dispatcher. |
| tasks/docker_power.py | Docker battery monitor. |
| tasks/docker_sablier.py | Sablier deployment. |
| tasks/flatpak.py | User-scoped Flatpak management. |
| tasks/fonts.py | Fonts. |
| tasks/git.py | Git configuration and optional non-secret preferences. |
| helpers/homepage_config.py | Homepage configuration helpers. |
| helpers/docker_config.py | Resolve Docker endpoint hostnames, Caddy routes and certificate discovery. |
| tasks/hosts.py | /etc/hosts entries. |
| tasks/mc.py | Midnight Commander. |
| tasks/mpd.py | Music Player Daemon and terminal clients. |
| tasks/mullvad_extensions.py | Mullvad Browser extensions. |
| tasks/powerline.py | Powerline prompt. |
| tasks/proton.py | Proton applications. |
| tasks/samba.py | On-demand Samba file exchange. |
| tasks/scripts.py | User scripts and command links. |
| tasks/ssh_config.py | SSH client configuration. |
| tasks/ssh_keys.py | SSH keys and authorized keys. |
| tasks/sudo.py | Sudoers configuration. |
| tasks/syncthing.py | Syncthing. |
| tasks/system.py | Host/system configuration and hardening. |
| tasks/tmux.py | tmux configuration. |
| tasks/ufw.py | UFW firewall. |
| tasks/vpn.py | Conditional WireGuard activation. |
| tasks/vscodium.py | VSCodium settings and extensions. |
| tasks/wireguard.py | WireGuard installation/configuration. |
| tasks/workstation/backup.py | Workstation backup tools. |
| tasks/workstation/cosmic/appearance.py | COSMIC theme appearance. |
| helpers/cosmic_config.py | COSMIC settings helpers. |
| tasks/workstation/cosmic/config_files.py | COSMIC config directory synchronization. |
| tasks/workstation/cosmic/deploy.py | COSMIC subtask orchestration. |
| tasks/workstation/cosmic/dock.py | COSMIC dock. |
| tasks/workstation/cosmic/input.py | COSMIC mouse/touchpad input. |
| tasks/workstation/cosmic/panel.py | COSMIC panel and applets. |
| tasks/workstation/cosmic/shortcuts.py | COSMIC shortcuts. |
| tasks/workstation/cosmic/window_management.py | COSMIC window-management preferences. |
| tasks/workstation/cosmic/workspaces.py | COSMIC workspace layout. |
| tasks/workstation/desktop.py | Desktop integration packages and selected freedesktop preferences. |
| tasks/workstation/hardware.py | Firmware tools and CPU microcode. |
| tasks/workstation/limusic.py | LiMusic AppImage and launcher. |
| tasks/workstation/maintenance.py | Interactive maintenance tools. |
| tasks/workstation/peripherals.py | Printer/scanner support. |
| tasks/workstation/power.py | Workstation power manager. |
| tasks/workstation/storage.py | SMART/NVMe utilities. |
| tasks/zsh.py | Zsh and shell helper. |

## Configuration key index

The host schema is group_data/@local.py.example; the workstation schema is group_data/workstation.py.example. Copy them to ignored local files and customize them.

| Configuration keys | Purpose | Detailed reference |
| --- | --- | --- |
| hostname, username, usergroup, homedir | Host identity and user paths. | [Common settings](configuration.md#common-settings) |
| timezone, locale, keyboard, editor, visual_editor | OS defaults and environment. | [Common settings](configuration.md#common-settings), [System](system.md) |
| hostnames | Managed hosts-file mappings. | [Network](configuration/system.md#network-and-name-resolution) |
| local_network_cidr, wireguard_interface, wireguard_enabled, vpn_enabled, wireguard_config | WireGuard and VPN activation. | [Network](configuration/system.md#network-and-name-resolution) |
| apt_packages, apt_sources, flatpak_packages | Package sources and application IDs. | [Packages](configuration.md#packages-and-repositories) |
| sysctl, udev, usbguard, sudoers_rules | Kernel, device, USB and privilege policy. | [System](system.md) |
| github_repositories | Clone missing GitHub repositories into home-relative paths. | [GitHub repository checkouts](configuration.md#github-repository-checkouts) |
| ssh_keys, ssh_authorized_keys, ssh_authorized_keys_enabled, ssh_config | SSH identities, access and client defaults. | [SSH client configuration](configuration.md#ssh-client-configuration) |
| zsh, zshrc_imports, zplug_plugins, tmux, tmux_settings, powerline, powerline_fonts | Shell, terminal and prompt. | [Optional user features](configuration.md#optional-user-and-desktop-features) |
| cron_jobs | Named user/root cron entries. | [Cron jobs](tasks.md#cron-jobs) |
| samba | On-demand LAN/Wi-Fi or isolated temporary hotspot shares, fixed LAN/VPN mode and idle timeout. | [Samba](samba.md) |
| mpd | Independent server and client installation; server mode (system ALSA or user PipeWire), music path, optional system ACL management, bind address and port. | [MPD](configuration.md#music-player-daemon-mpd) |
| syncthing | User-level Syncthing, GUI address, devices and folders. | [Syncthing](configuration/services.md#syncthing) |
| ufw | Firewall defaults and rules. | [Firewall](configuration/services.md#firewall) |
| docker_install, docker_power_monitor, docker, docker_power_save | Docker installation, services and battery-aware containers. | [Docker](docker.md) |
| docker_sablier | On-demand container sessions and provider strategy. | [Docker/Sablier](docker.md#optional-lifecycle-integrations) |
| caddy_config, caddy_enabled, caddy_versions | Reverse proxy and Caddy plugin. | [Docker](docker.md), [Caddy/Sablier](configuration.md#caddy-and-sablier) |
| dehydrated_auto_domains, dehydrated_zones, dehydrated_blacklist, dehydrated_wildcards | Certificate discovery/enrollment policy. | [Caddy/Sablier](configuration.md#caddy-and-sablier) |
| apparmor_profiles, apparmor_enabled | AppArmor profiles and master gate. | [System](system.md) |
| mullvad_extensions, mullvad_browser_dir, mullvad_browser_enabled | Browser extensions and policy location. | [Optional user features](configuration.md#optional-user-and-desktop-features) |
| vscodium, vscodium_enabled | VSCodium user settings, extensions and master gate. | [Optional user features](configuration.md#optional-user-and-desktop-features) |
| proton | Proton components and Drive CLI version. | [Optional user features](configuration.md#optional-user-and-desktop-features) |
| backup, power, hardware, storage, peripherals, desktop, maintenance, limusic, cosmic | Independent opt-in workstation feature dictionaries. | [Workstation role](configuration.md#workstation-role) |
| secrets.json.gpg | Host-scoped/shared credentials and private keys. | [Secrets](secrets.md) |

## Operational safety and idempotency

- Run a dry deployment and inspect the diff before applying changes.
- Keep real host data and secrets out of Git. Tracked .example files are templates, not production configuration.
- Review firewall, VPN, SSH, Samba, Docker socket and reverse-proxy changes for lockout or exposure risk.
- Tasks should check current state before changing it. An identical second deployment should not report changes or restart services without a real reason.
- Docker persistence uses explicit host bind mounts below the configured home directory's .docker/; Docker-managed named volumes are not used.
- Installing backup tools is not a backup strategy: configure repositories, encryption credentials, schedules and restore tests separately.
- A dry run is a planning aid, not rollback. Back up important state and retain console/out-of-band access for network changes.

## Related guides

- [Architecture](architecture.md) — repository structure and runtime lifecycle.
- [Host configuration](configuration.md) — field-level host and role settings.
- [Deployment](deployment.md) — preview and apply.
- [Task reference](tasks.md) — detailed task behavior and examples.
- [Docker](docker.md) — service ports, storage and lifecycle.
- [Secrets](secrets.md) — encrypted credential schema and tools.
- [Templates](templates.md) — generated files and static payloads.
- [Development](development.md) — tests, linting and contribution workflow.
