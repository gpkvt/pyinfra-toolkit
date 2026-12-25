# Command reference

Run these commands from the repository root. Use `uv sync` for deployment dependencies or `uv sync --extra dev` for documentation and development checks.

- **Deploy** — preview a target, apply changes or select individual tasks.
- **Synchronize** — review live settings before importing them into inventory.
- **Build documentation** — generate offline or web-hosted HTML.

## Installation

Use the [shell installer](deployment.md#install-the-toolkit) to clone the toolkit and initialize its Python environment, missing configuration, APT sync exclusions and a placeholder secrets template when neither secrets file exists. It supports `--dir`, `--dev`, `--no-apt`, `--no-color`, `--proton-inventory PATH` and `--remote-only`; it never deploys to a target. See [Proton Drive configuration storage](deployment.md#proton-drive-configuration-storage) for recovery, automatic backups and remote inventory.

## Proton Drive configuration backup

`scripts/config-backup.py` stores versioned inventory files and the encrypted vault independently of normal Borgmatic or Restic backups. See [Proton Drive configuration storage](deployment.md#proton-drive-configuration-storage) for the settings file, authentication prerequisites, security considerations and installer options.

Use Python 3.12 or newer. From the configured checkout, set the path to your private bootstrap settings file and initialize the backup:

```bash
settings="$HOME/.config/pyinfra-proton.json"
uv run --no-sync python scripts/config-backup.py --settings "$settings" init
uv run --no-sync python scripts/config-backup.py --settings "$settings" backup
uv run --no-sync python scripts/config-backup.py --settings "$settings" versions
uv run --no-sync python scripts/config-backup.py --settings "$settings" enable
```

| Subcommand | Purpose |
| --- | --- |
| `init` | Create the remote profile's commit directory before the first backup. |
| `backup` | Upload a new version of local configuration if its contents changed; verify an unchanged version. |
| `versions` | List completed revision IDs in ascending order. |
| `restore [--revision ID]` | Restore the latest or a selected committed version into a fresh checkout. |
| `enable` | Install and enable the dedicated daily systemd user timer. |
| `disable` | Stop and disable that timer without deleting its units or backup history. |
| `remote-only` | Verify a remote version and mark a fresh checkout as using remote inventory. |
| `run [--publish] -- COMMAND ...` | Execute a command with temporary remote inventory; publish changed configuration only with `--publish` and a successful command. |

Global options must precede the subcommand: `--root PATH` selects a checkout (defaults to the script's repository), and `--settings PATH` selects the independent private settings file. A remote-only checkout remembers its settings path, so `--settings` may be omitted there. Use `--help` or `restore --help` to display CLI syntax.

### Restore a version

Clone the toolkit into a separate destination without running the ordinary installer first (it creates local placeholders). With Python 3.12+ and the same remote/profile settings, restore the latest version:

```bash
git clone https://github.com/gpkvt/pyinfra-toolkit.git "$HOME/pyinfra-recovery"
python3 scripts/config-backup.py --root "$HOME/pyinfra-recovery" --settings "$settings" restore
```

To recover an older version, use a fresh destination and append `--revision ID` to `restore`, replacing `ID` with an exact value printed by `versions`. A restore refuses to overwrite different private configuration. Review the restored inventory before installing dependencies or deploying. For recovery during bootstrap, use the [installer's Proton Drive option](deployment.md#restore-on-first-installation).

### Inspect or disable scheduled backups

For the example profile `workstation` (replace the profile in both unit names if different):

```bash
systemctl --user list-timers pyinfra-config-backup-workstation.timer
systemctl --user status pyinfra-config-backup-workstation.timer
journalctl --user -u pyinfra-config-backup-workstation.service -n 50
uv run --no-sync python scripts/config-backup.py --settings "$settings" disable
```

Do not run backup or timer commands with sudo. The timer belongs to the controller user and does not enable lingering. Backend errors intentionally omit raw rclone output to protect credentials; diagnose authentication separately in a private terminal.

### Edit remote-only inventory

After [remote-only setup](deployment.md#remote-only-inventory), run:

```bash
uv run --no-sync python scripts/config-backup.py run -- sh
uv run --no-sync python scripts/config-backup.py run --publish -- sh
```

The first shell is for inspection and commands that do not alter inventory. In the second shell, edit inventory or the vault privately, then exit successfully to publish. A failed publishing session can retain a private runtime recovery directory; recover changes before logout. Remote-only inventory needs no local backup timer. Use `make dry-run INVENTORY=protondrive` before applying a deployment.

## Preview and apply a deployment

```bash
uv run pyinfra inventory.py deploy.py --limit @local --dry --diff
uv run pyinfra inventory.py deploy.py --limit @local --diff
```

| Argument | Meaning |
| --- | --- |
| `inventory.py` | Python deployment inventory containing target names, groups and connection options. |
| `deploy.py` | Toolkit entry point that runs configuration preflight, initialization and task selection. |
| `--limit @local` | Restrict operations to the named inventory target. Replace it with the target alias for SSH deployments. |
| `--dry` | Plan operations without applying them. |
| `--diff` | Show available diffs for managed files. |

The Make targets use `inventory.py`, `deploy.py` and `--limit @local` by default. Override the inventory and target explicitly for a remote preview:

```bash
make dry-run INVENTORY=lab.py TARGET_ARGS='--limit lab-node'
make deploy INVENTORY=lab.py TARGET_ARGS='--limit lab-node'
```

For a remote-only Proton Drive checkout, use `make dry-run INVENTORY=protondrive` or `make deploy INVENTORY=protondrive`. Use `python3 scripts/config-backup.py run --publish -- sh` (with Python 3.12+) for explicit inventory or vault edits in a private temporary checkout; see [remote-only inventory](deployment.md#remote-only-inventory).

## Deploy a selected task

Set `PYINFRA_TOOLKIT_TASKS` to a comma-separated list of repository-relative task paths without spaces. Use `deploy.py` so selected tasks receive normal preflight, initialization and feature gating. Docker application selections can also include shared Docker preparation tasks.

```bash
PYINFRA_TOOLKIT_TASKS=tasks/system.py,tasks/hosts.py \
    uv run pyinfra inventory.py deploy.py --limit @local --dry --diff

PYINFRA_TOOLKIT_TASKS=tasks/docker/forgejo.py \
    uv run pyinfra inventory.py deploy.py --limit @local --dry --diff
```

Forgejo must already be configured under `docker` for the second command to select it. Review the [configuration example](configuration-examples.md#docker-service-with-a-generated-endpoint) and [task gates](feature-reference.md#optional-feature-gates).

## Import settings into inventory

The inventory collectors read the machine where the command runs. `--target` selects the local **destination file**. Run desktop collectors as the desktop user so they read the intended profile and user-scoped application data.

| Option | Default and behavior |
| --- | --- |
| `--dry-run` | Preview only. This is also the default when neither mode is supplied. |
| `--write` | Write the proposed changes to the destination inventory file. A subsequent deployment is a separate command. |
| `--target local` | Select `group_data/@local.py`. This is the usual default. |
| `--target workstation` | Select `group_data/workstation.py`. COSMIC, desktop preferences, CUPS and power default to this destination. |
| `--inventory PATH` | Override the destination with an existing regular Python data file. |
| `--diff` / `--no-diff` | Show grouped, sanitized changes by default or display concise counts. |
| `--verbose` / `--no-verbose` | Show discovery diagnostics by default or hide routine diagnostic detail. |
| `--show-secrets` | Permit sensitive values to appear in output. Detected credentials are excluded from inventory writes and require manual vault handling. |

Preview persistent system settings and user-installed Flatpaks without routine discovery detail:

```bash
uv run python scripts/sync-all.py --only system --only flatpak --no-verbose
```

After reviewing the diff, repeat the same selection with `--write`. Without explicit destinations, combined sync uses workstation data for COSMIC, desktop preferences and CUPS and local data for the other collectors. Combined sync stops writes after the first failed collector. A previous collector may already have written its changes.

```bash
uv run python scripts/sync-all.py --only system --only flatpak --no-verbose --write
```

### Collector options

| Collector under `scripts/` | Data read | Additional options |
| --- | --- | --- |
| `sync-all.py` | Runs the collectors below | Repeat `--only NAME` or `--skip NAME`. Use the script name without `sync-` or `.py`. Forwards `--sync-sources`, `--exclude-unverified`, `--rule-file`, `--include-command` and `--sysctl-file` to the relevant collectors. |
| `sync-apt.py` | Installed APT packages and optionally repository definitions | `--sync-sources`, `--exclude-unverified`, repeatable `--baseline PATH`, `--exclude PATTERN`, `--exclude-file PATH`, `--key-url KEYRING=HTTPS_URL`. |
| `sync-flatpak.py` | User-installed Flatpak applications | Shared options.; `--sync-overrides` and repeatable `--remote-key NAME PUBLIC_KEY` import reviewed overrides/remotes. |
| `sync-system.py` | Persistent OS settings | `--etc DIR`, repeatable `--sysctl-file PATH`, `--sync-apt-periodic` (also forwarded by sync-all). |
| `sync-hosts.py` | Unmanaged address and hostname mappings | `--hosts-file PATH` (defaults to `/etc/hosts`). |
| `sync-udev.py` | Selected administrator rules | `--rules-dir DIR`, `--dpkg-info DIR`, repeatable `--rule-file PATH`. |
| `sync-cron.py` | Current user's scheduled jobs | Repeatable `--include-command PATH` to approve executable paths for import. |
| `sync-ssh.py` | SSH client aliases | `--config PATH` (defaults to `~/.ssh/config`). |
| `sync-usbguard.py` | Active USBGuard policy | `--daemon-config PATH`. |
| `sync-ufw.py` | Firewall rules | `--remove` includes absent rules in the proposed inventory removals. |
| `sync-syncthing.py` | Reviewed persistent Syncthing devices and folders | Repeat `--device ID` / `--folder ID`; sync-all forwards `--syncthing-device` / `--syncthing-folder`. No credential or runtime-state import. |
| `sync-preferences.py` | Safe automatic discovery and reviewed portable audio, Bluetooth, security, greeter and font preferences | `--discover-preferences` / `--no-discover-preferences`, repeat `--preference-family FAMILY` / `--exclude-preference-family FAMILY`, `--discover-kdeconnect`, `--discover-bluetooth`, repeat `--preference-file FAMILY PATH` / `--bluetooth-device ADAPTER DEVICE`. All forwarded by sync-all. |
| `sync-network.py` | Selected persistent NetworkManager settings | Repeat `--profile UUID`; no live activation or secrets. Combined sync uses `--network-profile UUID`. |
| `sync-mounts.py` | Supported persistent data mounts | Optional `--fstab-file PATH`; defaults to `/etc/fstab`. Optional `--crypttab-name NAME` and `--crypttab-file PATH` select LUKS data mappings. Never activates mounts or unlocks devices. |
| `sync-git.py` | Selected non-secret Git preferences and ordinary aliases | Reads the regular user Git configuration without includes; preserves declared values. |
| `sync-mpd.py` | Selected managed MPD server configuration | `--mpd-config PATH`; no service contact, lifecycle, ACL or credential import. |
| `sync-storage.py` | Selected generated SMART service/timer policies | Repeat `--storage-check NAME`, optional `--storage-unit-dir DIR`; no disk probing. Defaults to workstation. |
| `sync-power.py` | Selected persistent TLP policy | Repeat `--tlp-file PATH` in precedence order; does not switch the configured manager. |
| `sync-browser-resources.py` | Selected saved Mullvad Browser bookmarks and search engines | `--browser-profile PATH`, repeat `--bookmark-folder TITLE_OR_GUID` / `--search-engine NAME`; close browser first. |
| `sync-editor-profiles.py` | Selected VSCodium keybindings, snippets, existing named profiles and their independent extension indexes | `--editor-keybindings`, repeat `--editor-snippet FILE` / `--editor-profile NAME`; optional `--editor-user-dir PATH`. |
| `sync-shell.py` | Reviewed Zsh definitions and literal tmux options | Repeat `--shell-file PATH` or `--tmux-file PATH` (also forwarded by sync-all); does not source files or query live sessions. |
| `sync-desktop.py` | Portable MIME defaults, XDG directories, selected launchers and autostart entries | Repeat `--launcher ID.desktop` or `--autostart ID.desktop` (combined sync: `--desktop-launcher` or `--desktop-autostart`); preserves declared preferences and does not enable the desktop task. |
| `sync-cosmic.py` | Supported COSMIC settings | `--config-dir DIR` (defaults to `~/.config/cosmic`). |
| `sync-mullvad-browser.py` | Browser extensions and selected preferences | `--distribution DIR`, `--profile DIR`, `--profile-root DIR`, `--prefs-file PATH`, repeatable `--include-pref KEY`, `--prune` for absent extensions with known URLs. |
| `sync-vscodium.py` | Portable VSCodium settings and extensions | `--settings-file PATH`. |

```bash
uv run python scripts/sync-apt.py --sync-sources --exclude-unverified --dry-run
uv run python scripts/sync-cosmic.py --target workstation --no-verbose
uv run python scripts/sync-ssh.py --inventory group_data/lab-node.py --dry-run
```

Use `--help` on each script for its accepted options. See [inventory synchronization](configuration.md#inventory-synchronization) for collector-specific prerequisites and data handling.

### Linkwarden bookmarks

Linkwarden sync has its own command. It fetches authenticated bookmark data using the Homepage Linkwarden API token from the local encrypted vault. `--list-links` lists bookmark IDs and URLs. `--write` updates the managed Homepage bookmarks in local inventory and saves icons.

```bash
uv run python scripts/sync-linkwarden.py --dry-run
uv run python scripts/sync-linkwarden.py --list-links
uv run python scripts/sync-linkwarden.py --write
```

See [Linkwarden bookmarks in Homepage](tasks.md#linkwarden-bookmarks-in-homepage) for setup.

## Run installed utilities

After deployment, run the vault utility from the repository root or pass an explicit encrypted path with `--file`:

```bash
gpg-vault status
gpg-vault edit
```

`edit` opens decrypted data in the configured editor and re-encrypts the result. See the [vault command reference](secrets.md).

On a target configured for on-demand Samba, run the installed commands on the target:

```bash
sudo samba-start
sudo samba-stop
```

Starting detects a trusted wired/Wi-Fi subnet or, when offline, creates a temporary WPA2 hotspot with local DHCP. The command displays SMB addresses and, on a terminal, the generated Wi-Fi password. Stop the service once the transfer is complete. A fixed-interface LAN/VPN mode remains available. See [Samba](samba.md) for access and idle timeout parameters.

## Build the documentation

```bash
uv sync --extra dev
make docs
make docs-web
```

Both builds write to `site/`. Use the offline build to open `site/index.html` directly and the web build for HTTP hosting. See [Development](development.md) for the full check suite.

### APT periodic scheduling import

`python3 scripts/sync-system.py --target workstation --sync-apt-periodic` previews the two effective scheduling intervals from `apt-config shell`, not package update timestamps or current timer state. Use `--write` to import absent `maintenance` interval values into the inventory that declares `maintenance`. If no declaration exists, the collector creates a disabled configuration; it never enables unattended upgrades, changes the live system, imports automatic reboot settings or modifies the APT origin policy. `sync-all.py --sync-apt-periodic` forwards the option to its system collector; select the appropriate inventory explicitly when maintenance is declared outside local data.

### Systemd daemon settings import

`python3 scripts/sync-systemd.py --systemd-config-file /etc/systemd/journald.conf` previews supported settings from a reviewed file. Repeat the flag for other files (including `/etc/systemd/logind.conf` or an administrator logind drop-in), or pass it to `sync-all.py`. See [systemd daemon settings](system.md#systemd-daemon-settings). Use repeatable `--system-unit-file PATH` and `--user-unit-file PATH` to import explicitly reviewed custom units and drop-ins without lifecycle state. See [custom systemd units](system.md#custom-systemd-units).

### systemd-boot import

Use `python3 scripts/sync-systemd.py --boot-loader-file PATH` to preview supported loader.conf policy. See [systemd-boot policy](system.md#systemd-boot-policy).

### Supplementary group import

`python3 scripts/sync-users.py` previews additive memberships for the current desktop user; use `--write` only after reviewing group privileges. The configured username must match the local account. This collector is also included in `sync-all.py`. See [supplementary groups](system.md#supplementary-groups).

## Audit local configuration coverage

Run `python3 scripts/audit-config.py` as the desktop user to identify areas where configuration might exist without dedicated toolkit support. Use `--inventory PATH` repeatedly to select applicable inventory files, or `--json` for machine-readable output. By default, the audit reads existing local, workstation and server inventory files without executing them. Declaration hints distinguish known preference families (for example GTK from Bluetooth or GRUB) and individual systemd policy families. An explicit key counts even when disabled or empty; an empty parent mapping does not declare its children. Computed or unpacked parent mappings are unknown (`null` in JSON) unless the selected family is explicitly declared. The audit is a static hint and does not resolve conditional Python or inventory inheritance.

The audit reports toolkit capability, presence of inventory declarations and filesystem metadata markers separately. A marker does not prove a customization exists, and a declaration does not prove a feature is enabled or deployed. Inaccessible markers are reported as unknown. The audit never reads profile contents, prints credentials or writes configuration. It is not a drift detector, backup or synchronization command.

### Nagios configuration check

Run the normal deployment's native pyinfra dry-run as a Nagios/Icinga-compatible plugin:

```bash
python3 scripts/check-config.py
python3 scripts/check-config.py --timeout 180 --verbose
python3 scripts/check-config.py --strict
python3 scripts/check-config.py --inventory inventory.py --deploy deploy.py
```

The check uses an already installed pyinfra (the checkout's `.venv/bin/pyinfra` if available, otherwise PATH; override with `--pyinfra PATH`). It never runs dependency installation. It runs from the checkout with the same inventory and deployment as `make dry-run`, limited to `@local`, using `--dry --json --limit @local --fail-percent 0`. It ignores inherited partial task selection and yes mode. Use only a trusted checkout, inventory and deployment entrypoint: pyinfra executes their normal Python preparation and fact gathering. Dry-run does not execute planned operations; preparation must remain read-only, as required for all toolkit deployments.

The JSON plan distinguishes definite changes, conditional changes (their execution-time conditions may be false), and unchanged operations. By default only definite changes trigger a warning; conditional operations remain visible in the output and performance data and are not proven unchanged. Use `--strict` to warn about conditional changes too. Counts are operations, not individual settings or commands. For example:

```text
WARNING - 2 changes, 1 conditional, 80 unchanged operations | changes=2;;;; conditional_changes=1;;;; unchanged=80;;;; operations=83;;;;
```

| Exit code | Status | Meaning |
| --- | --- | --- |
| 0 | OK | Nonempty valid plan with no definite changes (and no conditional changes in strict mode) |
| 1 | WARNING | At least one definite change, or a conditional change with `--strict` |
| 2 | CRITICAL | pyinfra exited unsuccessfully |
| 3 | UNKNOWN | Missing executable or inputs, timeout, invalid/empty plan or unsupported target |

The default timeout is 180 seconds; configure the external monitoring timeout longer than this. The child has no stdin or controlling terminal and pyinfra JSON mode suppresses confirmation prompts. Run under the same account and existing noninteractive sudo, SSH and GPG authorization as a normal deployment. The plugin does not decrypt the vault separately, install sudo rules or create additional credentials. A GPG agent or other external credential provider configured to prompt graphically may still do so; unattended deployment authentication must already be configured. A failed or timed-out deployment is not reported as current.

The plugin captures subprocess output privately and never emits raw stdout, stderr, JSON, arguments or diffs. Failures report the exit code and a fixed diagnostic category when recognizable; a missing launcher interpreter is reported separately (recreate `.venv` after moving a checkout). `--verbose` lists definite and conditional operations by index, with known toolkit task paths and exact literal names from their source when available. Dynamic names, arguments and custom deployment names are not printed because they may contain private data. For detailed diagnostics, run `make dry-run` privately. A zero-change plan is not a guarantee of application health or of every execution-time condition. Runtime-only Flatpak unused-package cleanup is not forecast in the plan: Flatpak has no read-only uninstall preview, and the cleanup is evaluated only during an actual deployment.

Migration: the separate literal-setting drift engine, `--privileged`, `--vault`, `--deep`, system-account and audit-credential options have been removed from the monitoring plugin. `--inventory` now selects the actual pyinfra inventory rather than individual group-data files. Existing optional administrator-provisioned audit installations and encrypted audit credentials are not automatically deleted; retire them separately if previously installed. No new provisioning is needed for an account whose normal deployment already works unattended.

### Recorded job health

Run `python3 scripts/audit-config.py --health --json` to report retained outcomes of selected scheduled Restic and SMART jobs. This separate operational report compares the saved managed service definition before reading systemd status, refuses overrides or pending daemon reloads, and never starts a job, contacts a repository or reads disk health directly. Successful results are historical, not proof of present integrity; unavailable evidence (including an unrun job or an unavailable SMART measurement) is unknown. Use explicit backup freshness and restore verification actions to validate live repository contents.

### Explicit live backup verification

Run the following only when you intend to access the selected backup repository. The command uses the literal inventory and host vault unlocked by an already available key or agent cache. Restic runs as the configured backup account; Borgmatic's Borg check requires root (using the account database's home directory). Choose the encrypted vault path explicitly.

```bash
python3 scripts/audit-config.py --verify-backup access --vault secrets.json.gpg
python3 scripts/audit-config.py --verify-backup integrity --vault secrets.json.gpg
python3 scripts/audit-config.py --verify-backup data --vault secrets.json.gpg --verify-timeout 3600
```

Access lists snapshots/archives, integrity checks repository consistency, and data reads and verifies the backed-up data. Restic rclone and Proton Drive targets additionally require `--allow-remote`, a private standard rclone configuration, and an installed trusted rclone program at `/usr/bin/rclone` or `/usr/local/bin/rclone`. Other executables are refused. Local repository paths require a recognized local nonnested mount and nonsymlinked path unless you explicitly pass `--allow-remote`; this prevents accidental access through network, automounted or ambiguous filesystems. These are operational checks, not dry runs: normal backend locks, caches, security metadata and remote authentication/token refresh may write state. No backup, initialization, repair, prune, unlock, rotation or restore is performed. Full-data verification may be expensive; choose a suitable timeout and run outside backup jobs. If interrupted, inspect any stale lock separately; the tool never removes locks. Values and backend output are never printed; credentials are passed in the subprocess environment, which privileged or same-account processes may inspect. Exit status 2 means verification was not confirmed (unknown, timed out, failed or not managed), not necessarily corruption.

### Explicit public upstream freshness

Run this separately from the native configuration check. It performs anonymous, bounded metadata requests for selected Limusic, Proton Drive, official MDMesh, Caddy build-input and managed rclone releases. Explicit release pins are reported as pinned, not treated as upgrade requests. The native configuration check previews deployment changes.

```bash
python3 scripts/audit-freshness.py --json
python3 scripts/audit-freshness.py --public-image docker.io/library/postgres:16 --public-plugin tmux-plugins/tmux-yank
```

Image and plugin names must be explicitly reviewed and supplied as public references. Unselected inventory repositories are never queried. The report checks only references on configured projects with recognized generated units and local containers, plus Sablier when the generated provider artifacts match; it compares exact remote index/manifest digests or platform-specific configuration digests to immutable local image IDs (both classic and containerd image stores) using optional `/usr/bin/skopeo` (anonymous, TLS-verified metadata inspection). Skopeo uses the local registry mapping configuration. Container discovery reads only Compose project/service labels and container identities, including stopped and paused containers; it does not compare Sablier labels or lifecycle state. No image layers are pulled, no containers are started, and custom/private registries are unsupported. For plugins, only plain selected GitHub declarations at standard Zplug/TPM paths are supported; the local origin and default-branch HEAD are read from ordinary Git metadata, without invoking Git or sourcing shell configuration. Custom plugin paths, pinned/detached branches, shallow/packed ambiguity, and unsupported sources remain unknown. The report does not inspect working-tree modifications.

Results are `current`, `different`, `pinned`, or `unknown`; different does not prove that the local revision is older. No release assets, package updates, plugins or fonts are installed. Rclone uses only the root-owned managed binary's version subcommand; no backup or remote-storage operation. This report performs explicit upstream metadata queries; it does not install updates. The native configuration check uses normal deployment facts, which may independently include read-only network queries. Rate limiting, unavailable tools and unsupported metadata remain unknown.

### CUPS printing preferences

Run `python3 scripts/sync-cups.py --queue office --user-options` to review selected local IPP endpoints and explicit user defaults; append `--write` only after review. The default destination is workstation inventory. `sync-all.py` supports repeatable `--printer-queue NAME` and `--printer-user-options`.

### Scanner discovery

Use `python3 scripts/sync-scanners.py --scanner-net-file /etc/sane.d/net.conf` for preview; add `--discover-scanners` to explicitly probe devices without saving runtime IDs. See [SANE scanner preferences](configuration.md#sane-scanner-preferences).
