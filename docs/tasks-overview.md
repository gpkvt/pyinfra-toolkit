# Task overview

The deployment is built from reusable Python modules under `tasks/`. `deploy.py` orchestrates the normal run: it validates active configuration, loads the baseline and selects optional features from inventory, host data and group data. This page explains what the task families do, how to select them and how to run a focused module. The [task reference](tasks.md) lists module-level responsibilities and configuration keys; the [feature reference](feature-reference.md) describes feature gates. See the [Core task reference](tasks.md#core-tasks), [Optional task reference](tasks.md#optional-tasks), [Docker guide](docker.md) and [Workstation features](feature-reference.md#workstation-role-features) for the corresponding details.

- **Core baseline:** Common operating-system, account and user-environment configuration included in a full deployment.
- **Optional features:** Network services, application tooling and integrations selected by host/group data.
- **Workstation role:** Desktop, hardware and maintenance features explicitly enabled per host.
- **Server role:** Firewall, WireGuard server, hardened OpenSSH server and Nginx site configuration.
- **Docker:** Shared Compose lifecycle and separately documented application services.

## Task areas

| Area | What it covers | Selection and key configuration | Notes |
| --- | --- | --- | --- |
| System foundations | APT repositories/packages, hostname and hosts entries, timezone/locale, sysctl, udev, USBGuard, sudoers, SSH keys, Git, fonts, Midnight Commander and deployed user scripts. | Core tasks run on a full deployment. Common keys include `apt_sources`, `apt_packages`, `hostnames`, `sudoers_rules`, `ssh_keys`, `ssh_authorized_keys`, Git settings and `powerline_fonts`. | SSH private keys are never overwritten; incomplete keypairs fail safely. Sudoers rules are validated with `visudo`. |
| User and developer tools | SSH client configuration, GitHub checkouts, Flatpak apps, Zsh, tmux, Powerline, Proton apps, VSCodium extensions and browser extensions. | Optional gates include `ssh_config`, `github_repositories`, `zsh`, `tmux`, `powerline`, `proton`, `vscodium` and `mullvad_extensions`; Flatpak apps are reconciled when Flatpak is available. | Existing Git checkouts are verified without fetching or changing local branches. VSCodium settings are merged rather than replacing unrelated preferences. |
| Network and services | WireGuard configuration and conditional activation, Syncthing, MPD, Samba, UFW, Caddy/Dehydrated, AppArmor and cron jobs. | Configure the corresponding host/group keys such as `wireguard_config`, `local_network_cidr`, `syncthing`, `mpd`, `samba`, `ufw`, `apparmor_profiles` and `cron_jobs`. | WireGuard file creation does not itself start the interface. VPN activation is conditional on the target network. Syncthing sharing is additive; it does not delete user data. Firewall definitions are validated rather than silently ignored. |
| Docker runtime and lifecycle | Docker installation, Compose deployment, systemd user units, managed-container cleanup, battery-aware stopping and Sablier on-demand startup. | Enable services under `docker`; configure `docker_sablier` for Sablier. | Persistent data uses host bind mounts under `~/.docker/<service>/`; cleanup preserves data and volumes. Sablier and the battery monitor are mutually exclusive. |
| Server role | UFW firewall, WireGuard server interfaces, hardened OpenSSH server and Nginx virtual hosts. | `server.enabled` plus individual `server.firewall`, `server.vpn`, `server.ssh` and `server.nginx` gates in `group_data/server.py`. | Verify key-based access before enabling SSH; review firewall ports and VPN routing. Nginx validates configuration before reload and preserves unrelated sites. See [server examples](server-examples.md). |
| Workstation role | Backup, power management, firmware/microcode tools, disk health checks, printer/scanner support, desktop utilities, maintenance tools and LiMusic. | Each top-level feature requires `enabled: True`; defaults live in `group_data/workstation.py`. | Backup repositories are not initialized automatically. Firmware updates are not applied automatically. Power selects either TLP or Power Profiles Daemon. |
| Server role | UFW firewall policy, WireGuard interfaces enabled at boot, hardened OpenSSH server and Nginx virtual hosts. | Set `server.enabled: True`, then enable individual features in `group_data/server.py`. | SSH password login is disabled by default; verify key-based access first. Firewall opens SSH by default and HTTP(S) when Nginx is enabled. Review VPN ports and routing. See [server examples](server-examples.md). |
| COSMIC desktop | Appearance, config-file synchronization, dock, panel/applets, input devices, shortcuts, window management and workspaces. | Configure the `cosmic` mapping and explicitly enable the required components. | Use `python scripts/sync-cosmic.py --dry-run` to preview supported live settings; add `--write` to update group data. Unsupported or ambiguous values remain unchanged. |

For exact options, defaults and task inclusion conditions, use the linked [task reference](tasks.md), [feature reference](feature-reference.md), [configuration guide](configuration.md) [workstation examples](workstation-examples.md) and [server examples](server-examples.md). Docker applications have their own [service catalog](docker-services.md) and per-service guides; those service guides remain the authoritative source for ports, storage, credentials and service-specific options.

## How task selection works

1. **Inventory resolution:** Inventory membership determines the target and the applicable host/group data.
2. **Safety preflight:** `deploy.py` checks active configuration sources for duplicate top-level keys before initialization, including partial and dry-run deployments.
3. **Task selection:** Baseline modules are included by the deployment entry point. Optional modules are selected from their configuration gates; workstation features additionally require their nested `enabled: True`; server services require both `server.enabled` and their nested `enabled: True`.
4. **Reconciliation:** Tasks compare desired and actual state before changes. Repeated runs with unchanged inputs should converge without unnecessary rewrites, restarts or package operations.

Configure features in host or group data rather than editing task modules. Keep credentials, tokens, passwords and private keys in the encrypted secrets source; never put decrypted values in inventory examples, documentation or diagnostic output. Review network exposure, firewall policy, VPN routing and privileged container settings before enabling related features.

## Running tasks

Most task modules can be invoked directly for focused diagnosis or a targeted change. For example:

```bash
# Preview only the APT task
pyinfra inventory.py tasks/apt.py --dry --diff

# Apply only the APT task after reviewing the preview
pyinfra inventory.py tasks/apt.py
```

Replace `tasks/apt.py` with the module you intend to run. Direct invocation bypasses `deploy.py` orchestration, its configuration preflight, and optional feature gates; it may also omit prerequisites or dependent tasks. Check the module's implementation and configuration before using it. Internal helpers and dispatch modules are not necessarily standalone tasks.

For the normal orchestrated deployment, preview the selected tasks together:

```bash
pyinfra inventory.py deploy.py --dry --diff
```

Review the target hosts and planned operations before applying changes, especially for networking, firewall, authentication, storage and service lifecycle changes. A dry run is a review step, not a substitute for backups or access recovery.

## Shared conventions and helpers

- `deploy.py` owns task ordering and feature selection; `common.py` provides shared initialization and helpers.
- Repository maintenance and inventory synchronization tools live in `scripts/`; deployed system utilities live in `files/scripts/`; templates and task assets live in `templates/` and `files/`.
- Task options belong in the applicable host/group data. Tracked `.example` files are templates, not live configuration; every example option has an inline explanatory comment.
- Tasks should be idempotent. Inspect the dry-run diff and expect unchanged configuration to produce no changes.
- Preserve unrelated files, existing keys and user data. Docker service cleanup may remove obsolete pyinfra-managed containers and units, but must not remove persistent data or unrelated containers.

## Further reading

- [Task reference](tasks.md) — module responsibilities, inclusion conditions and configuration keys.
- [Feature reference](feature-reference.md) — complete feature index and task gates.
- [Configuration](configuration.md) and [configuration examples](configuration-examples.md) — host/group data and supported options.
- [Docker guide](docker.md) and [Docker service catalog](docker-services.md) — shared lifecycle and application-specific details.
- [Deployment](deployment.md) and [command reference](command-reference.md) — installation, preview and execution commands.
- [Secrets](secrets.md) — encrypted credentials and vault workflows.
