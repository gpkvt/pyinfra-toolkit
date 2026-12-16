# Deployment workflow

Prepare a target, preview the operations and apply only the changes needed to bring it into the desired state.

- **Prepare:** Inventory, data and access
- **Preview:** Dry run with diffs
- **Apply:** Run and verify changes


Run deployments from the repository root. Deployment preparation prints a compact usage guide from `tasks/config_preflight.py`, including preview, synchronization, vault and documentation commands, even for dry runs and partial deployments. `deploy.py` first runs the mandatory [duplicate-key preflight](configuration.md#duplicate-configuration-keys), then initializes shared state and includes task modules according to the selected host's configuration and available secrets.

## Install the toolkit

Run the installer as your normal user on a Debian or Ubuntu controller with network access. The public bootstrap command requires curl and a publicly readable repository:

```sh
curl -fsSL https://raw.githubusercontent.com/gpkvt/pyinfra-toolkit/main/scripts/install.sh | sh
```

Download and inspect the script before executing it if you prefer not to pipe remote code directly into a shell:

```sh
curl -fsSLo install.sh https://raw.githubusercontent.com/gpkvt/pyinfra-toolkit/main/scripts/install.sh
# Review install.sh before running the next command.
sh install.sh
```

For a private repository, authenticate with the [GitHub CLI](https://cli.github.com/) first and configure Git to use its credentials. The account must have read access to the repository:

```sh
gh auth login
gh auth setup-git
gh api -H 'Accept: application/vnd.github.raw+json' \
    repos/gpkvt/pyinfra-toolkit/contents/scripts/install.sh | sh
```

The installer uses Git and the distribution's uv package (0.4.21 or newer). If either command is missing, it attempts to install only the missing packages using sudo and APT. The distribution's configured repositories must provide those packages; if uv is unavailable, install it from a trusted distribution repository before retrying. Python 3.12 or newer is required by the toolkit; uv can obtain a compatible Python interpreter according to its normal configuration.

| Option | Behavior |
| --- | --- |
| `--dir PATH` | Install into a different directory; defaults to `~/pyinfra-toolkit`. |
| `--dev` | Include development and documentation dependencies. |
| `--no-apt` | Fail if Git or uv is missing instead of using sudo or APT. |
| `--no-color` | Disable colors in installer messages; also honors a nonempty `NO_COLOR` environment variable. |
| `--help` | Show installer usage without changing anything. |

The installer displays five numbered stages, distinguishes new files (`NEW`) from preserved files (`KEEP`), and reports warnings and errors explicitly. Colors are enabled only when both output streams are terminals and `TERM` is not `dumb`; redirected output is plain. Git, APT and uv keep their native output so progress and failure details remain visible. Successful runs print next steps appropriate to the existing vault state. No additional terminal UI dependency is required.

Pass options after `sh -s --` when piping the script:

```sh
curl -fsSL https://raw.githubusercontent.com/gpkvt/pyinfra-toolkit/main/scripts/install.sh | \
    sh -s -- --dir "$HOME/src/pyinfra-toolkit" --dev --no-apt
```

If Git and uv are already installed, the installer needs no sudo privileges. It refuses to run as root. On an existing toolkit checkout it does not fetch, pull, reset or switch branches. It runs `uv sync --inexact` (with the development extra when requested), retaining extra installed packages rather than removing them. It initializes missing `group_data/@local.py`, `group_data/workstation.py` and `group_data/apt-sync-exclude.txt` from the tracked examples with user-only permissions. If neither `secrets.json` nor `secrets.json.gpg` exists, it copies the plaintext JSON example `secrets.json.gpg.example` to `secrets.json` (mode `0600`). Existing plaintext and encrypted secrets are preserved; the installer uses `flock` (provided by util-linux) to coordinate with other vault writers. The template is not an active vault and contains placeholders, not generated credentials. Review it privately, remove unused entries, replace placeholders and encrypt it using `bash files/scripts/gpg-vault encrypt` from the repository root before using secrets in deployment. An unrelated destination is rejected.

The installer does not run pyinfra deployments or build the optional desktop manager. If cloning or dependency setup fails, correct the reported problem and retry. Review the inventory and example-derived settings before previewing a deployment; they are not ready-to-apply configuration.

## Before the first deployment

If you used the installer above, the runtime environment and missing configuration files are already initialized. Otherwise, install Python 3.12 or newer and your distribution's uv package (see [Development](development.md) for environment requirements). From the repository root, initialize the runtime environment with `uv sync`. Copy the tracked `group_data/@local.py.example` and `group_data/workstation.py.example` files to their ignored counterparts only if they do not already exist. Never overwrite existing inventory just to initialize the project. Activate the environment with `source .venv/bin/activate` or use `uv run`.

1. Read the safety notes in the [README](https://github.com/gpkvt/pyinfra-toolkit/blob/main/README.md).
2. Review `inventory.py`; verify target names, SSH hostnames, ports, users and `_sudo` settings.
3. Review the matching `group_data/<host>.py` and every group-data file for groups assigned to that target. Remove example settings that do not belong on the target. For example, `@local` belongs to the `workstation` group in the supplied inventory and therefore receives `group_data/workstation.py`.
4. Prepare `secrets.json.gpg` only if the enabled features need secrets. If the installer created `secrets.json`, review and encrypt it with `bash files/scripts/gpg-vault encrypt`. Otherwise use `bash files/scripts/gpg-vault create` or `edit` from the repository root; see [Secrets management](secrets.md).
5. Confirm SSH connectivity and privilege escalation on remote targets.
6. Back up important system and application configuration, and arrange console/out-of-band access for firewall or network changes.

## Preview and apply

See the [command reference](command-reference.md) for individual task selection, Make overrides and synchronization examples.

```bash
# Show the planned changes without applying them
pyinfra inventory.py deploy.py --dry --diff

# Apply the deployment
pyinfra inventory.py deploy.py --diff
```

Limit execution to one host when testing:

```bash
pyinfra inventory.py deploy.py --limit @local --dry --diff
```

The precise CLI options can vary with pyinfra versions; consult `pyinfra --help` if an option is unavailable. `--diff` helps inspect file changes. A dry run is not a substitute for reviewing task code, backups, or recovery access.

## Task selection

### Core tasks

The read-only `tasks/config_preflight.py` check runs first, even for partial deployments and dry runs. Any duplicate top-level key across the active configuration sources aborts preparation for all targets before secrets are loaded or deployment operations are prepared. Resolve all reported conflicts before retrying.

These modules are always included by `deploy.py`:

1. `tasks/apt.py`
2. `tasks/hosts.py`
3. `tasks/sudo.py`
4. `tasks/system.py`
5. `tasks/ssh_keys.py`
6. `tasks/git.py`
7. `tasks/fonts.py`
8. `tasks/scripts.py`
9. `tasks/mc.py`

The core set can still have conditional behavior internally, but its modules are included on every deployment. `tasks/scripts.py` also deploys the `gpg-vault` utility from `files/scripts/` and creates its command link. The complete inclusion matrix, including cron, Samba, Docker lifecycle and workstation feature gates, is in the [Feature reference](feature-reference.md).

### Optional tasks

The optional modules are included only when the relevant configuration and runtime prerequisites are satisfied. The full inclusion matrix is maintained in the [Feature reference](feature-reference.md).

| Feature | Inclusion condition | Module(s) |
| --- | --- | --- |
| Cron | Non-empty `cron_jobs` | `tasks/cron.py` |
| Flatpak | Flatpak executable detected during initialization | `tasks/flatpak.py` |
| SSH client | Truthy `ssh_config` | `tasks/ssh_config.py` |
| GitHub checkouts | Non-empty `github_repositories` | `tasks/github_repositories.py` |
| WireGuard config | Truthy `wireguard_config` and `secrets.wireguard`; `wireguard_enabled` defaults true | `tasks/wireguard.py` |
| VPN activation | `local_network_cidr` and `wireguard_interface`; `vpn_enabled` defaults true | `tasks/vpn.py` |
| Syncthing | Truthy `syncthing`; nested `enabled` defaults true | `tasks/syncthing.py` |
| Shell/terminal | Truthy `zsh`, `tmux` or `powerline` respectively | `tasks/zsh.py`, `tasks/tmux.py`, `tasks/powerline.py` |
| Samba | Truthy `samba`; nested `enabled` defaults false | `tasks/samba.py` |
| UFW | Truthy `ufw`; nested `enabled` defaults true | `tasks/ufw.py` |
| Docker | Truthy `docker` | `tasks/docker.py`, `tasks/docker_container.py` |
| Docker cleanup | Full deployment, even when `docker` is empty | `tasks/docker_cleanup.py` |
| Docker battery monitor | Docker enabled; `docker_power_monitor` defaults true | `tasks/docker_power.py` |
| Sablier | Docker enabled and `docker_sablier.enabled` true | `tasks/docker_sablier.py` |
| Caddy/certificates | `caddy_enabled` defaults true; resolved Caddy configuration determines deployment | `tasks/caddy.py` |
| AppArmor | Truthy `apparmor_profiles`; `apparmor_enabled` defaults true | `tasks/apparmor.py` |
| Mullvad extensions | Truthy `mullvad_extensions`; `mullvad_browser_enabled` defaults true | `tasks/mullvad_extensions.py` |
| VSCodium extensions | Truthy `vscodium`; `vscodium_enabled` defaults true | `tasks/vscodium.py` |
| Proton applications | Truthy `proton` | `tasks/proton.py` |

Docker service dispatch is configuration-key based. Supported application keys include `adguard_home`, `appflowy`, `firefly-iii`, `forgejo`, `grav`, `homeassistant`, `homepage`, `linkwarden`, `mdmesh`, `miniflux`, `nocodb`, `paperless`, `portainer`, `snipe-it`, `tasmoadmin`, `timetagger`, `vaultwarden`, `wallabag` and `wg-easy`. See [Docker services](docker.md) and the [Feature reference](feature-reference.md) for the application catalog.

Sablier and the Docker battery monitor are mutually exclusive. When Sablier is enabled, the battery monitor is disabled and containers it previously stopped are restored. Caddy's Dehydrated DNS-01 flow requires `secrets.dehydrated.hetzner_api_token`. The old standalone `tasks/dehydrated.py` module is retired; use the supported Caddy certificate integration and its owner-scoped renewal timer. Existing standalone certificates, configuration and timers are not removed automatically. If you previously invoked the old module directly, review and migrate certificate consumers and disable redundant renewal jobs manually before switching.

### Workstation role tasks

The workstation role supplies shared data through inventory group membership, not by naming a host `workstation`. Features may also be enabled in host data. In the supplied inventory, `workstation = ["@local"]` assigns the local target to the group; its shared settings are in `group_data/workstation.py`.

`deploy.py` checks the `enabled` flags in these independent top-level feature dictionaries and includes the matching module only when `enabled` is true:

| Setting | Module | Notes |
| --- | --- | --- |
| `backup.enabled` | `tasks/workstation/backup.py` | Deploys the selected Borgmatic or Restic configuration; does not schedule or run backups. |
| `power.enabled` | `tasks/workstation/power.py` | Installs/enables either TLP or Power Profiles Daemon and removes the conflicting manager. |
| `hardware.enabled` | `tasks/workstation/hardware.py` | Installs fwupd and optional Intel/AMD microcode; no unattended firmware updates. |
| `storage.enabled` | `tasks/workstation/storage.py` | Installs SMART/NVMe inspection tools; no polling or alert schedule. |
| `peripherals.enabled` | `tasks/workstation/peripherals.py` | Printer and scanner packages are separately controlled by `printing` and `scanning`; printing enables CUPS. |
| `desktop.enabled` | `tasks/workstation/desktop.py` | Installs common desktop integration packages; optional `packages` replaces the defaults. |
| `maintenance.enabled` | `tasks/workstation/maintenance.py` | Installs maintenance utilities only; no unattended upgrades or scheduled reboots. |
| `cosmic.enabled` | `tasks/workstation/cosmic/deploy.py` | Applies independently enabled appearance, window management, input, shortcuts, panel, dock, workspaces and optional config-file synchronization. Selected saved display layouts and optional first-install hardware-matched seeding are supported. |
| `limusic.enabled` | `tasks/workstation/limusic.py` | Installs the latest stable x86-64 AppImage after SHA-256 verification and creates a desktop launcher. |

The tracked workstation example and the host-specific backup example disable all workstation features by default. Keep backup settings in `group_data/@local.py`. Audit and explicitly enable each feature before applying a deployment.

## Deployment behavior to understand

For the full top-level host-data index, optional task gates, COSMIC subfeatures, Docker application catalog and every task module, see the [Complete feature and configuration reference](feature-reference.md).

- `tasks/apt.py` configures configured repositories, refreshes package indexes, upgrades packages when the index update changes, and installs configured packages.
- `tasks/system.py` can change hostname, timezone, locale, editor environment, keyboard layout, sysctl, udev and USBGuard configuration.
- `tasks/ufw.py` sets default incoming traffic to deny and outgoing traffic to allow, applies supported application/port rules, then enables UFW. Supported keys are `chromecast-dlna`, `kdeconnect`, `localsend` and `ssh`; each accepts `Allow` or `Deny`, while unknown keys/values are ignored. Explicitly allow the actual remote-management port before deployment: the checked-in local example sets `ssh` to `Deny`, which can cut off remote access.
- `tasks/ssh_keys.py` does not overwrite existing private keys, but can manage authorized keys.
- `tasks/wireguard.py` installs WireGuard and writes interface configuration; it does not start or enable the service.
- `tasks/vpn.py` disables boot enablement and starts `wg-quick@<interface>` during deployment when no globally scoped IPv4 address belongs to `local_network_cidr`. It only examines IPv4 addresses.
- Docker tasks prepare Compose projects with `docker compose up --no-start` so Sablier can start services on demand. A changed Compose file triggers an image pull and service reconciliation; user-level systemd operations run as the configured account (or via `runuser` when deployment runs as root). Sablier's default dynamic strategy serves a themed loading page while a service starts; blocking mode is available for clients that cannot use the dynamic page. See [Task reference](tasks.md#docker-services).

## Recommended operating loop

1. Make one focused configuration change.
2. Run a dry deployment against one host.
3. Inspect the diff and the task implementation for high-impact operations.
4. Apply to the test host.
5. Verify the resulting service, network, access and application behavior.
6. Expand to additional hosts only after validation.

For task-level detail, see [Task reference](tasks.md). For implementation work, see [Development](development.md).
