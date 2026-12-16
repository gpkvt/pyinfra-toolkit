# Command reference

Run these commands from the repository root. Use `uv sync` for deployment dependencies or `uv sync --extra dev` for documentation and development checks.

- **Deploy** — preview a target, apply changes or select individual tasks.
- **Synchronize** — review live settings before importing them into inventory.
- **Build documentation** — generate offline or web-hosted HTML.

## Installation

Use the [shell installer](deployment.md#install-the-toolkit) to clone the toolkit and initialize its Python environment, missing configuration, APT sync exclusions and a placeholder secrets template when neither secrets file exists. It supports `--dir`, `--dev`, `--no-apt` and `--no-color`; it never deploys to a target.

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

Run `python3 scripts/audit-config.py` as the desktop user to identify areas where configuration might exist without dedicated toolkit support. Use `--inventory PATH` repeatedly to select applicable inventory files, or `--json` for machine-readable output. By default, the audit reads existing local and workstation inventory files without executing them. Declaration hints distinguish known preference families (for example GTK from Bluetooth or GRUB) and individual systemd policy families. An explicit key counts even when disabled or empty; an empty parent mapping does not declare its children. Computed or unpacked parent mappings are unknown (`null` in JSON) unless the selected family is explicitly declared. The audit is a static hint and does not resolve conditional Python or inventory inheritance.

The audit reports toolkit capability, presence of inventory declarations and filesystem metadata markers separately. A marker does not prove a customization exists, and a declaration does not prove a feature is enabled or deployed. Inaccessible markers are reported as unknown. The audit never reads profile contents, prints credentials or writes configuration. It is not a drift detector, backup or synchronization command.

### Local configuration drift

`python3 scripts/audit-config.py --drift --json` compares selected literal local/workstation inventory declarations against actual persistent configuration. It never deploys, executes inventory Python or prints desired/actual values; it reads the vault only on explicit request. Report statuses are `current`, `drift`, `unknown`, `not-declared` and `not-managed`. Duplicate or unsupported computed declarations and unavailable checks report unknown. The audit resolves earlier, unambiguous `username` and `homedir` string assignments within the same inventory file, including simple string concatenation and f-strings without conversions or format specifiers. This also supports references such as `backup = {'sources': [homedir]}`; arbitrary function calls, cross-file references and reassigned identities remain unknown. User settings require the configured username and home to match the current account. The checks cover hostname, timezone, APT and Flatpak package presence, supplementary groups, explicit Flatpak overrides, Git, desktop MIME/user directories and selected launchers, data mounts, selected NetworkManager properties, portable preferences and managed systemd policy drop-in contents. Systemd checks compare generated file contents only, not file ownership, permissions, effective precedence or running daemon settings. Flatpak remote checks compare the URL and verification flag, plus readable per-remote public-key fingerprint sets using GPG without a keyring. Effective trust compares the per-remote ring, OSTree global fallback and reviewed additional key paths; custom parent repositories, external configuration and unsupported locations remain unknown. This does not verify a downloaded signature or key validity. This is not a full deployment simulation, does not comprehensively verify live service state, and does not resolve inventory inheritance. Use the same report from Pyinfra Manager Diagnostics → Check local configuration drift.

The desktop drift check also compares explicitly selected user autostart entries and masks; it does not check the live desktop session or effective system-wide autostart behavior.

Additional coverage: locale, independently parsed literal editor variables (duplicates or unsupported syntax for the selected variable remain unknown), keyboard defaults, persistent sysctl and udev files, selected systemd units/drop-ins and explicit lifecycle where the local manager is reachable, Zsh fragment and tmux options, saved VSCodium resources, Mullvad distribution bookmark/search policies at reviewed system or matching-account home paths, selected power-manager package, absence of the conflicting manager, enabled/running service and optional TLP policy, maintenance packages and optional managed APT periodic policy, selected printer/scanner support packages (including explicitly selected AirScan), CUPS service and queues/options, SANE client settings (without device probes), /etc/hosts and the managed sudoers file, saved COSMIC output groups, selected appearance, window management, input, shortcuts, panel, dock and workspace values, additive repository-supplied COSMIC files, and USBGuard rules/policies. These checks do not reload configuration or verify effective precedence. Explicitly disabled opt-in features are not managed; unavailable or conflicting COSMIC source files remain unknown. Unchecked sibling features yield unknown where applicable; unavailable VSCodium extension registries, nonstandard browser policy paths, live desktop components, service-specific backup/storage/runtime state, credentials, encrypted configuration without vault access, and other listed unsupported task inputs remain unknown rather than being silently omitted or declared current. See the fixed field list in helpers/config_drift.py. No configuration values appear in output.

APT source audits compare embedded/imported public key bytes and, for URL-backed keys, explicit full `key.fingerprints` sets or `signed_by_fingerprints` restrictions against local public GPG metadata. A URL alone or short key ID cannot establish the expected key identity offline; those keyrings remain unknown. No key is downloaded or imported.

Local Restic backup policy can report current when the generated wrapper, selected schedule, packages and explicitly unlocked password are verified. Remote configuration and unavailable credential or timer evidence remain unknown; use the separate health or repository verification commands for actual backup operation checks.

Storage drift checks compare saved crypttab mapping names, UUIDs, reviewed options and keyfile references, and the selected private rclone configuration's presence, encryption mode and visible crypt definitions. They do not unlock disks, read keyfile contents, contact remote storage or rotate passwords. By default, matching encrypted rclone files and matching keyfile-backed crypttab entries remain unknown because credentials are unavailable. To explicitly verify credentials, use `python3 scripts/audit-config.py --drift --vault secrets.json.gpg` (GPG honors the same account configuration as deployment, including configured noninteractive credentials, and never prompts). The vault is resolved for the configured local host and read into memory only; no decrypted values are printed or stored. Vault selection uses standard-library code and does not require importing pyinfra. For drift reports, an unavailable or failed vault unlock emits a fixed warning and continues without credential evidence; explicit live backup verification still requires a successful unlock. Encrypted rclone inspection uses the fixed system `/usr/bin/rclone` binary, not an inventory-supplied command. An unavailable executable, inaccessible keyfile, unsupported encryption header, ambiguous file or missing credential is unknown. The Manager and ordinary CLI use the same vault-free check by default. The SSH key check inspects only selected pair presence, ownership and permission modes; it never reads private keys. AppArmor checks selected loaded enforcement state; deep audits also compare service enablement and activity.

The WireGuard drift check reads only selected regular configuration files under `/etc/wireguard/`. It compares ordered saved public directives and expected root ownership and mode; matching public configuration alone remains unknown until private and peer values can be verified with explicit `--vault`. The values remain in memory and never appear in the report. It does not activate interfaces or execute hooks. The separate `wireguard_interface` check compares the deployment's local IPv4 membership policy with systemd's boot enablement and active state. On the local network either active or inactive is acceptable; outside it, the service must be active. Transitional or unavailable state stays unknown.

The systemd-boot drift check uses read-only bootctl discovery and the same validated file planner as deployment. It reports selected loader menu policy and entry-title differences, but never changes firmware variables, installs the loader, or examines kernel arguments as desired state. An absent selected entry on an otherwise verified mount is drift; ambiguous, inaccessible or unmounted partitions are unknown.

Optional `python3 scripts/audit-config.py --drift --deep --json` enables recursive permission/ACL checks for selected Samba upload and MPD library policies. It refuses network, automounted, nested or symlinked trees, uses only bounded read-only subprocess queries, and never starts services or opens media contents. Deep audits additionally compare UFW saved user-chain order, kernel policies and chain hooks via read-only iptables-save queries, and AppArmor service state. Custom firewall precedence and arbitrary packet reachability are not inferred. The ordinary CLI and Manager do not traverse libraries. Inaccessible or timed-out checks remain unknown.

Optional `python3 scripts/audit-config.py --health --json` reports retained outcomes of selected scheduled Restic and SMART jobs separately from configuration drift. It compares the saved managed service definition before reading systemd status, refuses overrides or pending daemon reloads, and never starts a job, contacts a repository or reads disk health directly. Successful results are historical, not proof of present integrity; unavailable evidence (including an unrun job or an unavailable SMART measurement) is unknown. Use the existing explicit backup freshness and restore verification actions to validate live repository contents.


### Nagios configuration check

Run the read-only local drift audit as a Nagios-compatible monitoring plugin:

```bash
python3 scripts/check-config.py
python3 scripts/check-config.py --inventory group_data/@local.py --inventory group_data/workstation.py
python3 scripts/check-config.py --deep --timeout 120
python3 scripts/check-config.py --verbose
```

The check uses the existing drift engine, defaults to the checkout's existing local and workstation inventory files, and reports one line to stdout with Nagios performance data. For example:

```text
CRITICAL - 24 current, 2 drift, 1 unknown; drift: hostname, ufw; unknown: backup | current=24;;;; drift=2;;;; unknown=1;;;; not_declared=30;;;; not_managed=5;;;;
```

Exit codes:

| Code | State | Meaning |
| --- | --- | --- |
| 0 | OK | At least one setting is verified, all checked managed settings match, and none are unknown. |
| 1 | WARNING | Some settings match, but other settings cannot be verified. |
| 2 | CRITICAL | At least one confirmed mismatch, even if other settings are unknown. |
| 3 | UNKNOWN | No settings verified, invalid arguments, invalid audit output, audit failure or timeout. |

Undeclared and unmanaged settings do not cause alerts. Performance data counts all five report categories; at most ten setting names per problem category are shown. Counts are audit rows, not individual files or changes.

The optional legacy `--privileged` flag uses `sudo -n` for a second pass over a fixed set of permission-denied system checks. It never requests a password and requires existing administrator authorization. The first pass remains unprivileged and keeps your desktop session; the second does not invoke desktop commands or user services. With explicit `--vault secrets.json.gpg`, the normal account unlocks GPG in memory and passes only selected WireGuard, Borgmatic, crypttab-reference or notification credentials to the restricted subprocess over a temporary peer-authenticated Unix socket, never in arguments, sudo stdin/I/O logs or output. The elevated process never invokes GPG. Never grant passwordless sudo or other elevation to an interpreter, arbitrary commands or a user-writable checkout. If authorization or the second pass fails, affected settings remain unknown (`privileged-pass-failed`); other results and dependent selectors are retained or recomputed. Failed vault unlocks retain the ordinary report and add a fixed vault-unavailable warning (at least WARNING if all checks otherwise match). Desktop MPD and user Restic checks are not retried as root. The Nagios plugin timeout bounds the overall audit; for the optional deep or vault-backed pass use e.g. `--timeout 180`.

#### Unattended system and credential checks

For continuous monitoring without a sudo password, pinentry, agent cache or unlocked desktop, provision a separate **administrator-controlled, root-owned installation** of the toolkit with its reviewed inventory and template/source files, for example under `/opt/pyinfra-audit`. All code, configuration inputs, the interpreter and parent directories must be root-owned and not writable by the monitored user. The actual configured account must be able to read the audit code, reviewed inventory and required templates, but must not be able to modify them. Keep private inventory readable only by the intended account and administrators. Update this installation and its inventory whenever the desired configuration changes; otherwise it verifies the installed snapshot, not an edited development checkout.

Use the existing authorized credential provisioning channel to supply the vault JSON (or only the supported credential families for this host) to `scripts/provision-audit-credentials.py` on a private stdin pipe. This administrator-side **one-time provisioning or rotation** utility selects the configured host and supported audit families, compares an existing encrypted credential privately, and only writes changed ciphertext with `--write`. It requires a working machine credential store, systemd-creds, and an authorized plaintext source in memory. It refuses terminal input and does not decrypt GPG, request passwords or print secrets. Do not feed plaintext through sudo I/O logging, shell arguments, environment variables, temporary plaintext files or monitoring logs. Do not provision a symmetric GPG passphrase in inventory.

```bash
cd /opt/pyinfra-audit
install -d -m 0700 /etc/credstore.encrypted
# In an authorized root provisioning pipeline, invoke this with JSON on stdin.
# Omitting --write previews whether an update is needed.
/usr/bin/python3 -E -s -B /opt/pyinfra-audit/scripts/provision-audit-credentials.py \
    --output /etc/credstore.encrypted/pyinfra-audit.cred --write
```

The encrypted credential is bound to the machine's systemd host key. It is not the GPG vault and contains only the selected host's supported comparison credentials; unrelated entries, including Proton Drive backup login credentials, are omitted. Use a trusted provisioning source, restrict access to root, and rotate it whenever the expected secrets change. Existing encrypted GPG vaults cannot be decrypted without authorization; no audit creates, guesses or stores their passphrase.

Run the following command from an **already root-authorized scheduler or service**, using a root-owned Python installation with the toolkit's dependencies and substituting the actual inventory account. No sudo or GPG vault decryption/pinentry occurs:

```bash
cd /opt/pyinfra-audit
/usr/bin/python3 -E -s -B scripts/check-config.py \
    --system-account workstation-user \
    --encrypted-credentials /etc/credstore.encrypted/pyinfra-audit.cred \
    --deep --timeout 180 --verbose
```

The normal checks run after dropping to the configured account's UID, GID and supplementary groups, with its home and runtime directory. Only the Docker, rclone crypt and Restic password comparison credentials for the selected host are supplied over a private subprocess pipe. Restricted system checks run in the administrator process and never query desktop MPD or user Restic as root. The root-owned snapshot and the literal account/home must match; unsafe paths, identity mismatches and invalid child reports fail closed. Independent system evidence is retained if the user process fails. If the machine credential cannot be decrypted, independent checks continue with a fixed warning. A missing user service manager, missing source files, unsupported settings and other unavailable evidence still report unknown. The same mode works without `--encrypted-credentials` if no expected secret comparison is needed.

For interactive invocation from the normal account, an administrator may install a separate root-owned, fixed-argument wrapper around the command above and authorize **only that wrapper, with no arguments**, using a dedicated sudoers rule. The wrapper must clear the environment, use the fixed root-owned checkout, account and encrypted credential, and accept no caller-controlled configuration or paths. Use `sudo -n -- /usr/local/sbin/pyinfra-check-config` only after that wrapper is installed and explicitly authorized. Never authorize `python3`, `timeout`, or the user-writable repository via NOPASSWD. Root scheduling needs no sudoers exception at all.

Use `--verbose` to append every drift or unknown setting on separate lines, preserving the original first line, exit code and performance data. For JSON diagnostics, use `python3 scripts/audit-config.py --drift --explain --json`; `--explain` adds a fixed `reason` code to unknown rows only. Without these flags, the output schema is unchanged. Reasons distinguish unresolved declarations or feature selectors, mismatched/unresolved account identity, observed permission/read/query failures (including missing files or commands and query timeouts), invalid or unsupported data, and incomplete evidence. `incomplete-evidence` includes partial checks, unavailable credentials and helper-level uncertainty; it does not assert a specific underlying cause. COSMIC additionally distinguishes conflicting source files, unavailable source files, unsupported components and absence of selected evidence. Exception messages, paths, credentials and actual configuration values are never included in the reason output.

Configure Nagios/Icinga to invoke the script using an absolute path and an interpreter with the toolkit's dependencies installed. Run as the configured desktop account, with only the permissions needed to read the selected configuration; do not grant unrestricted sudo to the monitoring account. User-specific or privileged checks may remain unknown when the monitoring account cannot inspect them. Without explicit `--vault` or `--encrypted-credentials`, the plugin never requests credential decryption. It never performs a deployment. Use `--vault` with the account's existing unattended GPG configuration, key or agent cache. The audit forces batch/loopback mode, closes stdin and captures plaintext in memory. It does not need a separate machine-encrypted credential when existing GPG access works unattended. Combine `--privileged --vault secrets.json.gpg` if the trusted checkout already has noninteractive sudo authorization. The machine-encrypted audit credential described above is an alternative when such authorization or persistent GPG access is unavailable. The default timeout is 60 seconds; choose a monitoring service timeout longer than the plugin timeout. `--deep` is optional and may require more time. The same coverage and literal-inventory limitations as the ordinary audit apply; OK is not a comprehensive machine health guarantee.

### Explicit live backup verification

Run the following only when you intend to access the selected backup repository. The command uses the literal inventory and host vault unlocked by an already available key or agent cache. Restic runs as the configured backup account; Borgmatic's Borg check requires root (using the account database's home directory). Choose the encrypted vault path explicitly.

```bash
python3 scripts/audit-config.py --verify-backup access --vault secrets.json.gpg
python3 scripts/audit-config.py --verify-backup integrity --vault secrets.json.gpg
python3 scripts/audit-config.py --verify-backup data --vault secrets.json.gpg --verify-timeout 3600
```

Access lists snapshots/archives, integrity checks repository consistency, and data reads and verifies the backed-up data. Restic rclone and Proton Drive targets additionally require `--allow-remote`, a private standard rclone configuration, and an installed trusted rclone program at `/usr/bin/rclone` or `/usr/local/bin/rclone`. Other executables are refused. Local repository paths require a recognized local nonnested mount and nonsymlinked path unless you explicitly pass `--allow-remote`; this prevents accidental access through network, automounted or ambiguous filesystems. These are operational checks, not dry runs: normal backend locks, caches, security metadata and remote authentication/token refresh may write state. No backup, initialization, repair, prune, unlock, rotation or restore is performed. Full-data verification may be expensive; choose a suitable timeout and run outside backup jobs. If interrupted, inspect any stale lock separately; the tool never removes locks. Values and backend output are never printed; credentials are passed in the subprocess environment, which privileged or same-account processes may inspect. Exit status 2 means verification was not confirmed (unknown, timed out, failed or not managed), not necessarily corruption.

### Explicit public upstream freshness

Run this separately from local configuration drift. It performs anonymous, bounded metadata requests for selected Limusic, Proton Drive, official MDMesh, Caddy build-input and managed rclone releases. It compares pinned releases only through the ordinary configuration audit; pinned values are not upgrade requests.

```bash
python3 scripts/audit-freshness.py --json
python3 scripts/audit-freshness.py --public-image docker.io/library/postgres:16 --public-plugin tmux-plugins/tmux-yank
```

Image and plugin names must be explicitly reviewed and supplied as public references. Unselected inventory repositories are never queried. The report checks only references on configured projects with recognized generated units and local containers, plus Sablier when the generated provider artifacts match; it compares exact remote index/manifest digests or platform-specific configuration digests to immutable local image IDs (both classic and containerd image stores) using optional `/usr/bin/skopeo` (anonymous, TLS-verified metadata inspection). Skopeo uses the local registry mapping configuration. No image layers are pulled, no containers are started, and custom/private registries are unsupported. For plugins, only plain selected GitHub declarations at standard Zplug/TPM paths are supported; the local origin and default-branch HEAD are read from ordinary Git metadata, without invoking Git or sourcing shell configuration. Custom plugin paths, pinned/detached branches, shallow/packed ambiguity, and unsupported sources remain unknown. The report does not inspect working-tree modifications.

Results are `current`, `different`, `pinned`, or `unknown`; different does not prove that the local revision is older. No release assets, package updates, plugins or fonts are installed. Rclone uses only the root-owned managed binary's version subcommand; no backup or remote-storage operation. Network access is explicit in this command and never occurs during the ordinary drift audit. Rate limiting, unavailable tools and unsupported metadata remain unknown.

### Local drift coverage matrix

The table describes selected persistent configuration, not a complete simulation of a deployment. Missing/inaccessible tools or ambiguous declarations produce **unknown**; matching supported fields do not establish the health of unmanaged application data. A confirmed mismatch takes precedence over an unknown sibling check. The report never executes inventory Python. Duplicate nested mapping keys are ambiguous and reported unknown. Disabling Caddy does not disable independent Sablier provider or Docker hostname checks.

| Settings | Compared state | Limitations |
| --- | --- | --- |
| `hostname`, `timezone`, `apt_packages`, `supplementary_groups` | Read-only local hostname, time zone, installed packages and memberships | Does not simulate APT upgrades |
| `flatpak_packages`, `flatpak_overrides`, `flatpak_remotes`, `flatpak_package_remotes` | User packages, selected overrides, remote definitions and explicitly selected installed package origins | Effective keyring fingerprint mismatches are detected, including global fallback and reviewed additional paths; unsupported trust sources and conflicting installed origins remain unknown; unselected package mappings are not compared. No remote is contacted or package reinstalled. |
| `git_settings`, `desktop`, `portable_preferences` | Selected Git, MIME, directories, launchers, autostart and supported portable preferences | No effective precedence or live desktop verification |
| `mounts`, `network_profiles` | Saved fstab and NetworkManager properties | No mount activation, live leases or credentials |
| `systemd_settings`, `systemd_units` | Managed drop-ins, unit content and explicitly selected lifecycle | Manager permissions or ambiguous runtime state may make lifecycle unknown |
| `locale`, `editor`, `visual_editor`, `keyboard`, `sysctl`, `udev`, `hostnames`, `sudoers_rules` | Selected persistent assignments and managed files | No runtime sysctl or precedence check |
| `shell_preferences`, `tmux_settings`, `vscodium`, `mullvad_resources` | Saved selected shell, editor and browser resources | Saved default extension IDs are compared when a registry is available; reviewed home/system distribution paths supported; unrelated paths remain unknown |
| `power`, `maintenance`, `peripherals`, `cosmic`, `usbguard` | Selected power-manager packages/service and optional TLP policy, maintenance packages and optional unattended-upgrades policy, printer/scanner packages, CUPS service and queues/options, SANE client settings, COSMIC outputs and USBGuard configuration | Service checks require the local manager; CUPS queues require a reachable local scheduler; no device probes; unchecked sibling features remain unknown |
| `crypttab`, `rclone_crypt`, `systemd_boot` | Saved crypttab, rclone encryption and definitions, installed systemd-boot menu/entry settings | No live disk activation, backing storage access or firmware changes; secret checks require explicit vault access |
| `apparmor_profiles`, `ssh_keys` | Selected enforcement state and keypair file metadata | No policy-content, private-key or keypair cryptographic verification |
| `cron_jobs`, `ssh_config`, `ssh_authorized_keys` | Named cron schedules/commands, ordered managed SSH configuration and inline public keys for the local account | Other accounts, file-based keys and inaccessible crontabs remain unknown; no jobs or SSH commands execute |
| `ufw` | Active firewall, default policies, selected rule identities/comments and managed application profile contents | No privilege escalation; inaccessible or unsupported output remains unknown |
| `syncthing` | Saved GUI address and selected sharing via the existing loopback GET-only planner | No remote peers contacted, service start or REST writes |
| `apt_sources` | Generated source definitions and local embedded/imported public keys | Downloaded signing-key identity remains unknown; no network or APT update |
| `docker` | Verified generated user units, stale project ownership markers, exact generated Compose and Sablier override content when trusted templates and Jinja2 are available, opt-in private dotenv content, selected unit mode, expected container service identities, labels and installed image IDs, selected bind mounts, port bindings, restart policy and capabilities; selected runtime environment entries with explicit vault access | Partial check: matching evidence remains unknown; stopped/paused/created containers are not failures. Only local socket queries, no Compose execution or mutations; private dotenv is read only with explicit vault access. Explicit empty mapping still checks for stale units. |
| `wireguard_config` | Selected saved interface directives and root-owned file metadata; private key and ordered peer directives with explicit `--vault` | Without vault access matching public settings remain unknown. Inaccessible or ambiguous files are unknown; no hooks, tunnel activation or network contact. |
| `samba`, `mpd` (partial) | Saved Samba share/network/idle policy, helpers, package and directory metadata; MPD library/listener/audio settings, selected packages, scan marker, nonempty database presence, desktop activation digest and selected systemd lifecycle | Read-only automatic session guard presence or exact fixed-mode session firewall rules, and AppArmor hook when available; optional `--deep` checks upload ownership/sticky directories and MPD ACLs on local nonnested mounts only. Matching stopped Samba policy can report current with positive deep upload permissions, masked service, idle timer and no stale session firewall. Active automatic sessions remain unknown when exact bindings cannot be verified. Matching MPD configuration and lifecycle can report current; managed library ACLs require positive deep evidence. This does not verify playback or general firewall precedence. No service activation or media scan. |
| `wireguard_interface` | Local network membership, boot enablement and conditional running state | No tunnel activation; transitional or unavailable service state remains unknown |
| `backup`, `storage` | Selected Restic exclusions, generated wrapper (including sample/freshness helpers), opt-in password verification, managed timer definitions, package state and storage health policies | Borgmatic root-only file metadata and exact generated configuration with explicit vault credentials and literal render context; otherwise unknown. Repository access and active health are not checked. No backup/restore, remote contact or disk probing. |
| `mullvad_extensions`, `mullvad_browser_prefs` | Saved extension source markers, selected default-profile registrations, distribution user.js and the managed profile block | No browser launch, download or prefs.js inspection. Root-owned, non-writable system distribution directories under /opt and /usr/local/lib are also supported; unrelated paths and ambiguous profiles remain unknown. |
| `caddy_config`, `docker_caddy_defaults`, `docker_sablier`, `docker_hostname_ip`, `dehydrated_auto_domains`, `dehydrated_zones`, `dehydrated_blacklist`, `dehydrated_wildcards` | Generated Caddy routes, Docker hostname mappings in /etc/hosts, available last-loaded digest and Dehydrated certificate definitions | Matching generated policy reports current; enabled Sablier also requires matching saved provider configuration and a running provider. No container execution, DNS queries, credential reads or renewal; certificate health and image freshness are separate. |
| `hardware`, `limusic`, `proton` | Selected firmware packages, installed AppImage metadata, Proton package/Flatpak state and pinned CLI release | No firmware update, application launch or latest-release lookup; matching local installations report current regardless of upstream release freshness. |
| `zsh`, `zshrc_imports`, `zplug_plugins`, `powerline`, `tmux` | Ordered saved import/plugin directives, selected installed packages, login shell and static resource files when checkout available | Exact shipped additive resources, tmux configuration, and simple selected tmux plugin directory presence at standard locations; Zsh checks the configured declarations rather than requiring a login to install plugins. No sourcing, plugin execution, live-session inspection or upstream freshness. Powerline font presence is checked against an available owned saved extraction; no download or font cache refresh. |
| `docker_install`, `docker_power_monitor`, `docker_power_save`, `caddy_versions` | Docker packages, saved battery policy and scripts, explicit monitor lifecycle, and pinned Caddy build versions; Sablier provider policy is included in `docker_sablier` | No power events, image pulls, latest-release lookups, container activation or Compose reconciliation. Exact saved service-specific Compose and vault-backed dotenv comparisons are supported. With explicit vault access, compares selected command, entrypoint and healthcheck overrides against local image defaults, plus trusted generated AppFlowy dotenv chains and Compose variable operators. Matching saved artifacts, selected runtime fields and local image identities can report current; unresolved credentials, environment context and unsupported syntax remain unknown. Upstream freshness is checked separately; no container is started. |
| `failure_notifications` | Root-owned notification files, unit and deployed helper; selected destination settings with explicit vault access | No notification delivery or endpoint contact. Matching secret-backed state requires explicit vault access. |

Task selectors are reported through their selected dependent checks; explicitly disabled features are not-managed (not deletion requests). Unresolved context remains unknown. They are not a claim that the corresponding deployment feature is unsupported.

| Settings | Why not compared |
| --- | --- |
| `wireguard_enabled`, `vpn_enabled`, `local_network_cidr` | Deployment selectors and network context are not independent persistent settings |
| `mullvad_browser_dir`, `mullvad_profile_root`, `mullvad_browser_enabled`, `vscodium_enabled` | Profile discovery, install state and enabling/path context are not independently compared |
| `ssh_authorized_keys_enabled`, `apparmor_enabled`, `powerline_fonts` | Task selectors and an upstream font archive without a stable local manifest are not independently compared |
| `caddy_enabled` | Deployment selector, not independent persistent state |

### CUPS printing preferences

Run `python3 scripts/sync-cups.py --queue office --user-options` to review selected local IPP endpoints and explicit user defaults; append `--write` only after review. The default destination is workstation inventory. `sync-all.py` supports repeatable `--printer-queue NAME` and `--printer-user-options`.

### Scanner discovery

Use `python3 scripts/sync-scanners.py --scanner-net-file /etc/sane.d/net.conf` for preview; add `--discover-scanners` to explicitly probe devices without saving runtime IDs. See [SANE scanner preferences](configuration.md#sane-scanner-preferences).
