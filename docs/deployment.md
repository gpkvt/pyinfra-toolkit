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
| `--proton-inventory PATH` | Restore a verified configuration version from Proton Drive before initializing any placeholders. PATH is the independent private settings file. |
| `--remote-only` | With `--proton-inventory`, verify the remote version but keep private inventory and vault out of the checkout. |
| `--help` | Show installer usage without changing anything. |

The installer displays five numbered stages, distinguishes new files (`NEW`) from preserved files (`KEEP`), and reports warnings and errors explicitly. Colors are enabled only when both output streams are terminals and `TERM` is not `dumb`; redirected output is plain. Git, APT and uv keep their native output so progress and failure details remain visible. Successful runs print next steps appropriate to the existing vault state. No additional terminal UI dependency is required.

Pass options after `sh -s --` when piping the script:

```sh
curl -fsSL https://raw.githubusercontent.com/gpkvt/pyinfra-toolkit/main/scripts/install.sh | \
    sh -s -- --dir "$HOME/src/pyinfra-toolkit" --dev --no-apt
```

If Git and uv are already installed, the installer needs no sudo privileges. It refuses to run as root. On an existing toolkit checkout it does not fetch, pull, reset or switch branches. It runs `uv sync --inexact` (with the development extra when requested), retaining extra installed packages rather than removing them. It initializes missing `group_data/@local.py`, `group_data/workstation.py`, `group_data/server.py` and `group_data/apt-sync-exclude.txt` from the tracked examples with user-only permissions. If neither `secrets.json` nor `secrets.json.gpg` exists, it copies the plaintext JSON example `secrets.json.gpg.example` to `secrets.json` (mode `0600`). Existing plaintext and encrypted secrets are preserved; the installer uses `flock` (provided by util-linux) to coordinate with other vault writers. The template is not an active vault and contains placeholders, not generated credentials. Review it privately, remove unused entries, replace placeholders and encrypt it using `bash files/scripts/gpg-vault encrypt` from the repository root before using secrets in deployment. An unrelated destination is rejected.

The installer does not run pyinfra deployments or build the optional desktop manager. If cloning or dependency setup fails, correct the reported problem and retry. Review the inventory and example-derived settings before previewing a deployment; they are not ready-to-apply configuration.

## Proton Drive configuration storage

The controller's configuration storage is entirely independent of `backup` (Borgmatic, Restic, or disabled). It uses rclone to store **ordinary files**, not a Restic repository or an archive. The selected Proton Drive folder contains one directory per profile, with `versions/<revision>/inventory.py`, `group_data/*.py`, optional `host_data/*.py`, `group_data/apt-sync-exclude.txt` if present, and `secrets.json.gpg`. The latter remains GPG-encrypted. Ordinary configuration files are readable in Proton Drive; its transport/backend provides end-to-end encryption, not an additional toolkit encryption layer. Never put passwords or private keys in Python inventory.

Install a current compatible rclone with the [Proton Drive backend](https://rclone.org/protondrive/) and configure a working remote as your normal controller user using `rclone config`. The backend is beta and account compatibility can vary. Keep its configuration and credentials outside the checkout, independently accessible on a new machine. Create a private settings file (mode 0600), for example `~/.config/pyinfra-proton.json`:

```json
{
  "remote": "protondrive:Pyinfra",
  "profile": "workstation",
  "rclone_config": "/home/YOUR_USERNAME/.config/rclone/rclone.conf",
  "rclone_program": "/usr/local/bin/rclone"
}
```

Replace the absolute paths and select a distinct profile for each independent inventory. The rclone config must be owner-only and contain the selected Proton Drive remote (not an encrypted rclone configuration file). An existing GPG vault and its passphrase are still required; no plaintext vault is ever uploaded. Recover Proton credentials/2FA and the GPG passphrase independently; they cannot be obtained from a vault that has not yet been downloaded. Do not share the profile folder with untrusted users, because Python inventory executes when pyinfra loads it.

### Automatic configuration backup

From the configured checkout, as the normal user:

```bash
settings="$HOME/.config/pyinfra-proton.json"
python3 scripts/config-backup.py --settings "$settings" init
python3 scripts/config-backup.py --settings "$settings" backup
python3 scripts/config-backup.py --settings "$settings" enable
```

Use Python 3.12+ (or `uv run --no-sync python`). The first command creates the profile's manifest directory; it never initializes or modifies an ordinary backup repository. The next command uploads a version only when files differ. All files are verified against SHA-256 before the small commit manifest is published last; incomplete uploads never become the latest version. Existing versions are not overwritten or pruned. The dedicated user timer runs daily, catches up when the user systemd manager next starts, and is named `pyinfra-config-backup-<profile>.timer`. It does not enable lingering or alter other timers. Disable it using the same settings and `disable`. Existing files and remote history remain. Inspect failures with `journalctl --user -u pyinfra-config-backup-workstation.service`.

Use `versions` to list committed IDs and `restore --revision ID` to select an older version into a fresh checkout. The latest version is the default. Use one writer per profile; the local lock and repeated remote revision checks detect ordinary stale edits, but Proton Drive does not offer a cross-controller compare-and-swap transaction. Failed uploads can leave uncommitted file directories; they are never automatically removed. Configuration is bounded to 256 files and 32 MiB. Only conventional, literal, regular inventory files are included; custom external resources, templates, SSH keys, arbitrary data and plaintext secrets are not backed up.

### Restore on first installation

On the new machine, install and authenticate rclone first and recreate the private settings file with the same remote folder and profile. Run:

```sh
curl -fsSL https://raw.githubusercontent.com/gpkvt/pyinfra-toolkit/main/scripts/install.sh | \
    sh -s -- --proton-inventory "$HOME/.config/pyinfra-proton.json"
```

The installer validates the complete downloaded version before writing anything. It restores the actual inventory, group/host data and encrypted vault with private permissions; only an unmodified tracked inventory.py may be replaced. Existing differing configuration, symlinks, plaintext vaults or a failed download abort recovery without falling back to placeholders. A repeat with identical files is a no-op. No deployment runs; review restored host names, hardware and paths before previewing. A normal installation without this option retains the existing behavior.

### Remote-only inventory

To use Proton Drive as the authoritative store, install into a fresh checkout with both options:

```sh
curl -fsSL https://raw.githubusercontent.com/gpkvt/pyinfra-toolkit/main/scripts/install.sh | \
    sh -s -- --proton-inventory "$HOME/.config/pyinfra-proton.json" --remote-only
```

This stores only a private local marker pointing to the independent settings file. It does not save private group/host data or the encrypted vault in the checkout. The stock tracked inventory.py remains, but direct local deployment is refused. Repeated installer runs preserve this mode. To switch an existing local installation, back it up and verify it, then create a separate fresh checkout; no local configuration is automatically deleted.

```bash
make dry-run INVENTORY=protondrive
make deploy INVENTORY=protondrive
uv run --no-sync python scripts/config-backup.py run -- sh
uv run --no-sync python scripts/config-backup.py run --publish -- sh
```

The runner downloads the current verified version into an owned private runtime directory (`XDG_RUNTIME_DIR`), together with committed toolkit code from Git HEAD. It uses the original checkout's installed Python environment via PATH; run `pyinfra` directly inside this shell rather than creating another environment. Uncommitted toolkit code changes are not used. A normal run does not publish changes. In a publish shell, edit group data or run the existing sync utilities (with explicit `--write`) and `bash files/scripts/gpg-vault edit`; exit successfully to publish the complete changed version. Publishing does not run a deployment automatically. The CLI refuses stale edits, never uploads plaintext secrets, and removes temporary files after successful or unchanged runs. Failed publish sessions retain a private runtime recovery directory and report its path; recover changes before logout. A remote-only checkout does not need a local backup timer. Use this CLI workflow rather than the desktop Manager's local inventory/vault editing; there is no offline fallback. Deployment necessarily reads configuration temporarily on the controller, and credentials may be used on targets by the existing tasks.

## Before the first deployment

If you used the installer above, the runtime environment and missing configuration files are already initialized. Otherwise, install Python 3.12 or newer and your distribution's uv package (see [Development](development.md) for environment requirements). From the repository root, initialize the runtime environment with `uv sync`. Copy the tracked `group_data/@local.py.example`, `group_data/workstation.py.example` and `group_data/server.py.example` files to their ignored counterparts only if they do not already exist. Never overwrite existing inventory just to initialize the project. Activate the environment with `source .venv/bin/activate` or use `uv run`.

1. Read the safety notes in the [README](https://github.com/gpkvt/pyinfra-toolkit/blob/main/README.md).
2. Review `inventory.py`; verify target names, SSH hostnames, ports, users and `_sudo` settings.
3. Review the matching `group_data/<host>.py` and every group-data file for groups assigned to that target. Remove example settings that do not belong on the target. For example, `@local` belongs to the `workstation` group in the supplied inventory and therefore receives `group_data/workstation.py`; add server targets to the `server` inventory group to load `group_data/server.py`.
4. Prepare `secrets.json.gpg` only if the enabled features need secrets. If the installer created `secrets.json`, review and encrypt it with `bash files/scripts/gpg-vault encrypt`. Otherwise use `bash files/scripts/gpg-vault create` or `edit` from the repository root; see [Secrets management](secrets.md).
5. Confirm SSH connectivity and privilege escalation on remote targets.
6. Back up important system and application configuration, and arrange console/out-of-band access for firewall or network changes. Read [Lockout recovery](lockout-recovery.md) before changing SSH, firewall or USBGuard settings.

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
10. `tasks/cron.py`

The core set can still have conditional behavior internally, but its modules are included on every deployment. `tasks/scripts.py` also deploys the `gpg-vault` utility from `files/scripts/` and creates its command link. The complete inclusion matrix, including cron, Samba, Docker lifecycle and workstation feature gates, is in the [Feature reference](feature-reference.md).

### Optional tasks

The optional modules are included only when the relevant configuration and runtime prerequisites are satisfied. The full inclusion matrix is maintained in the [Feature reference](feature-reference.md).

| Feature | Inclusion condition | Module(s) |
| --- | --- | --- |
| Flatpak | Flatpak executable detected on the target | `tasks/flatpak.py` |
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

Docker service dispatch is configuration-key based. Supported application keys include `adguard_home`, `appflowy`, `firefly-iii`, `forgejo`, `grav`, `homeassistant`, `homepage`, `linkwarden`, `mdmesh`, `miniflux`, `nocodb`, `nextcloud`, `paperless`, `portainer`, `snipe-it`, `tasmoadmin`, `timetagger`, `vaultwarden`, `wallabag` and `wg-easy`. See [Docker services](docker.md) and the [Feature reference](feature-reference.md) for the application catalog.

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
