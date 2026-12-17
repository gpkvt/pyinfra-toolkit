# Host configuration

Configure each machine with tracked examples and private local data. Keep feature choices readable, credentials protected and task logic reusable.

- **group_data/:** Host and role settings
- **Workstation feature keys:** Opt-in desktop features
- **secrets:** Encrypted credentials


Host-specific desired state is stored as Python data in `group_data/`. pyinfra exposes the values for a target through `host.data`. Real machine configuration is intentionally untracked: `.gitignore` excludes `group_data/@local.py` and `group_data/workstation.py`. The repository tracks portable templates at `group_data/@local.py.example` and `group_data/workstation.py.example` instead.

After cloning, create local copies before deploying:

```bash
cp group_data/@local.py.example group_data/@local.py
cp group_data/workstation.py.example group_data/workstation.py
```

Edit both files for the target machine. Replace every identity placeholder, verify hardware and network settings, and explicitly enable only the workstation features required on that host. Keep credentials, private keys, USB device rules, real hostnames, IP addresses and other machine-specific data in the ignored local files. Do not force-add these files to Git.

## Which files are used?

Pyinfra loads configuration for the groups a target actually belongs to. The local connector automatically assigns `@local` to the `@local` group, so it receives the ignored `group_data/@local.py`. For a remote target named `web01`, assign it to a group named `web01` if you want to use `group_data/web01.py`. Inventory groups can also add shared configuration for a role or class of hosts. For example, `workstation = ["@local"]` in `inventory.py` makes `@local` a member of the `workstation` group, so pyinfra also loads the ignored `group_data/workstation.py`. Group data and host data are both available through `host.data`; keep shared role settings in the workstation file and distinct host-specific settings in the local file.

The workstation group is optional and supplies shared role defaults. Any host can enable a feature in its own host data. Pyinfra resolves duplicate top-level keys as whole values, not recursive merges. The toolkit rejects duplicate top-level keys across the active configuration sources rather than permitting silent overrides. Define each key in only one source applicable to a target.

Keep configuration data separate from task logic. Put private keys, passwords, API tokens and credential-bearing URLs in the encrypted secrets file, not in group data. Use the deployed `gpg-vault` command to manage that file without routinely handling plaintext manually. See [Secrets management](secrets.md).

## Duplicate configuration keys

Before initialization, every normal or partial `deploy.py` run checks the separate configuration mappings loaded by pyinfra for all active targets, including dry runs. A key defined in more than one active group (including `all` and the local connector's `@local` group) or in both a group and inline inventory host data is an error, even if the values are equal, empty or disabled. Keys may be reused by disjoint host groups. The check lists all conflicting keys, targets and logical group sources (using their conventional `group_data/<group>.py` names); it never prints values.

For example, if both `group_data/workstation.py` and `group_data/@local.py` define `backup`, remove the shared definition and keep the host-specific one. Do not copy disabled example settings into another applicable file if the key already exists.

The check operates on pyinfra's loaded group and host mappings, not guessed filesystem paths. Pyinfra has already merged definitions within the same logical group (including multiple files for that group) and inline host entries before the preflight; it cannot detect those earlier overwrites or repeated assignments and duplicate nested dictionary entries within a single file. Explicit CLI `--data` overrides are not configuration-file definitions and are not checked. Running an individual task file directly bypasses the `deploy.py` preflight; use its partial-task selection for checked targeted deployments.

### Feature types

The mandatory preflight also validates every workstation feature's top-level dictionary, its Boolean `enabled` flag when present, and the COSMIC component dictionaries. A trailing comma after a closing dictionary brace creates a tuple, which is rejected with a diagnostic naming the host, key and actual type. Omitted features and empty dictionaries remain valid. For custom COSMIC directories, use `cosmic["config_files"]`; a separate `cosmic_config_files` helper variable must be attached to that dictionary. The nested spelling `cosmic["cosmic_config_files"]` is accepted as a compatibility alias by deployment; prefer `config_files`. Different definitions of both nested keys are rejected. The check does not rewrite inventory or print values.

## Common settings

| Setting | Purpose | Notes |
| --- | --- | --- |
| `hostname` | System hostname | Managed by `tasks/system.py`. |
| `username` | Primary user | Used by user-scoped tasks; some tasks default to `root` if omitted. |
| `usergroup` | Primary group | Used by user-scoped tasks; some tasks default to `root`. |
| `homedir` | User home directory | Also published as `builtins.homedir`; defaults to `/root/` in `common.initialize()`. |
| `timezone` | System timezone | Use a valid zoneinfo identifier. |
| `locale` | System locale | Defaults to `en_US.UTF-8` in the system task; set to `None` to skip locale management. |
| `keyboard` | XKB keyboard configuration | Empty dictionary disables management. |
| `editor` / `visual_editor` | Default editors | `visual_editor` falls back to `editor`. |

Example:

```python
hostname = "workstation"
username = "deploy"
usergroup = "deploy"
homedir = "/home/deploy"
timezone = "Etc/UTC"
locale = "en_US.UTF-8"
editor = "vim"
```

## Workstation role

### Obsolete configuration keys

The mandatory preflight rejects explicitly retired keys in loaded group and inline host configuration for active targets, even when their values are empty or disabled. It reports the host, conventional source and migration advice without printing values. Unknown custom variables and supported aliases remain valid. As with duplicate checking, files already merged by pyinfra under the same group name cannot be distinguished; explicit CLI overrides are not file sources.

| Retired key | Migration |
| --- | --- |
| `workstation` | Independent top-level feature dictionaries (see below). |
| `dehydrated_domains` | Use `hostnames`, `dehydrated_zones`, `dehydrated_wildcards`. |
| `proton.drive_cll_version` | Rename to `proton.drive_cli_version`. |
| `docker.firefly-iii.import_pending_transactions` | Review the opt-in `fints_bank_sync` mode; do not automatically enable it. |
| `docker.firefly-iii.fints_reconcile_balance`, `docker.firefly-iii.fints_auto_adjust_balance` | Remove these retired options; review the current bank synchronization behavior in [Docker services](docker.md). |

No configuration is rewritten automatically.

### Migrating existing configuration

The former `workstation` dictionary is no longer accepted by `deploy.py`. Back up your ignored inventory files privately before editing. In both `group_data/workstation.py` and `group_data/@local.py`, remove the outer assignment and convert each feature entry into its own assignment (for example, `"power": {...}` becomes `power = {...}`). Keep the contents unchanged, including enabled flags and COSMIC component nesting. Move `backup` to `@local.py` and remove it from shared workstation data. If a feature already exists at the top level, reconcile the two dictionaries manually and keep only the intended definition; do not rely on recursive merging. Review all other applicable group/host files for the same keys. Keep encrypted credentials and existing backup repositories unchanged. Run the normal dry deployment and review the diff before applying. The inventory group name `workstation` and task paths have not changed.

### Feature settings

The tracked `group_data/workstation.py.example` defines independent top-level feature dictionaries. Copy it to the ignored `group_data/workstation.py` and edit it locally. `deploy.py` checks each feature's `enabled` flag and includes its corresponding task only when that flag is true. The example disables every feature until explicitly enabled. Backup is configured separately in `group_data/@local.py.example` and is also disabled by default.

| Setting | Default in tracked example | Effect |
| --- | --- | --- |
| `backup.enabled` | `False` | Selects Borgmatic (default) or Restic using `backend`. Deploys configuration; optional Restic timers are explicitly configured. |
| `power.enabled` | `False` | Installs and enables the selected power manager. `manager` must be `tlp` or `power-profiles-daemon`; the other manager is removed. Optional `tlp_settings` configures reviewed power policies and charge thresholds. |
| `hardware.enabled` | `False` | Installs `fwupd` and, when selected, CPU microcode (`intel` or `amd`). Firmware updates are not applied automatically. |
| `storage.enabled` | `False` | Installs `smartmontools` and `nvme-cli`; optional `smartd: True` enables the existing disk monitoring policy; `health_checks` configures selected timed checks. |
| `peripherals.enabled` | `False` | Enables optional printer/scanner support. Set `printing` and/or `scanning` to true; CUPS is enabled when printing is selected. |
| `desktop.enabled` | `False` | Installs common desktop integration utilities. `packages` can replace the default package list. |
| `maintenance.enabled` | `False` | Installs `needrestart`, `debian-goodies` and `apt-file`; optional `unattended_upgrades: True` enables periodic upgrades without requesting automatic reboot. `update_package_lists_interval` and `unattended_upgrade_interval` set the respective intervals (default `1` day). |

Example role configuration:

```python
power = {"enabled": True, "manager": "tlp"}
hardware = {"enabled": True, "cpu_vendor": "amd"}
storage = {"enabled": True}
peripherals = {
    "enabled": False,
    "printing": False,
    "scanning": False,
}
desktop = {"enabled": False}
maintenance = {"enabled": False}
```

COSMIC configuration uses the top-level `cosmic` dictionary; only its component dictionaries remain nested. Keep the complete dictionary in one applicable group or host file. The COSMIC deployment includes independently gated appearance, window management, input, shortcuts, panel, dock and workspace modules. Selected saved display layouts are supported through `cosmic.display_layouts` and optional hardware-matched first-install seeding through `cosmic.display_seed_edids`. See [COSMIC saved display layouts](#cosmic-saved-display-layouts).

Optional custom COSMIC configuration directories can be synchronized with `cosmic.config_files`. Each entry is a mapping with a repository-relative `src` directory and a destination `dest` relative to the configured user's home directory:

```python
cosmic = {
    "enabled": True,
    "config_files": {
        "appearance": {
            "src": "files/cosmic/local/appearance/",
            "dest": ".config/cosmic/com.system76.CosmicTheme.Mode/v1/",
        },
        "panel": {
            "src": "files/cosmic/local/panel/",
            "dest": ".config/cosmic/com.system76.CosmicPanel.Panel/v1/",
        },
        "dock": {
            "src": "files/cosmic/local/dock/",
            "dest": ".config/cosmic/com.system76.CosmicPanel.Dock/v1/",
        },
    },
}
```

The source directories are synchronized as supplied, with files owned by the configured user and group. Keep machine-specific files and secrets out of tracked source directories. Do not put display/output configuration in these directories if the goal is to keep display layouts machine-specific.

The tracked workstation example disables all features by default. Review each feature's requirements before enabling it. Both backup backends require private repository credentials, and Restic supports optional timers. Borgmatic requires `backup_secrets.borgmatic_passphrase` in the encrypted vault. Its configuration uses `backup.repository` (local absolute path, default: existing top-level `mount` or `/mnt/backup/borg/notebook`), `backup.sources` (default: configured home), `backup.label` (default: existing top-level `label` or `notebook`), retention counts and positive check intervals (`check_frequency`, `read_data_frequency`). Legacy top-level `keep_daily`, `keep_weekly`, `keep_monthly`, `keep_yearly`, `check_repo_freq`, and `check_archive_freq` remain supported when the corresponding nested option is omitted. Existing public policy must match before automatic migration. See [Secrets management](secrets.md) for credential migration; no repository operation is performed.

### Restic backup to Proton Drive

Set the independent `backup` dictionary in your host's `group_data/@local.py`:

```python
backup = {
    "enabled": True,
    "backend": "restic",
    "target": "protondrive",
    "repository": "rclone:protondrive:Backups/workstation",
    "sources": [homedir],
    "exclude": ["**/.cache", "**/node_modules", "**/.local/share/Trash"],
    "exclude_caches": True,
    "keep_daily": 7,
    "keep_weekly": 4,
    "keep_monthly": 6,
    "keep_yearly": 2,
    "check_frequency": "1 week",
    "read_data_frequency": "1 month",
    "compression": "auto",
    "configure_rclone": True,
    "install_rclone": True,
    "rclone_program": "/usr/local/bin/rclone",
}
```

For a local repository, use `target: "local"` and an absolute repository path outside the sources. For another rclone remote, use `target: "rclone"`. Both remote targets use Restic's native rclone transport; the remote name is configured in rclone, not hardcoded. Sources default to the configured home directory. Exclusions default to an empty list; the generated configuration directory and standard rclone configuration directory are always excluded. Restic patterns are written verbatim, one per line, to `~/.config/pyinfra-restic/exclude.txt` (0600). The generated wrapper is `~/.config/pyinfra-restic/run` (0700). Inventory changes replace the managed exclusion file, not other user files.

By default remote targets resolve the latest stable upstream rclone release, verify its published SHA-256 checksum, and install it at `/usr/local/bin/rclone` only when the installed version differs. Set `rclone_version` to a release tag such as `v1.73.0` to pin it, or `install_rclone: False` to manage the binary independently. The upstream release lookup requires network access and curl already available on the target; a failed lookup stops configuration rather than selecting an outdated package. The [Proton Drive backend](https://rclone.org/protondrive/) is beta and may fail with some accounts. Run the following as the configured backup user after deployment, using the configured rclone binary:

```bash
/usr/local/bin/rclone config
/usr/local/bin/rclone lsd protondrive:
```

With `configure_rclone: True` (default `False`), deployment seeds the remote named in `repository` from all eight fields in encrypted `backup_secrets.protondrive` secrets; see [Secrets management](secrets.md). Copy the values verbatim from a working rclone configuration, including obscured password fields and reusable tokens. Empty optional values are accepted. The template creates or appends the section in `~/.config/rclone/rclone.conf` with mode `0600`; the wrapper explicitly selects that file. Existing Proton Drive sections are preserved, including refreshed tokens and settings, rather than overwritten on redeployment. Other remotes and comments are retained. A conflicting backend, encrypted/unparseable configuration or unsafe file path aborts deployment. Do not edit the file or run rclone concurrently with provisioning. To change an existing remote's credentials, use rclone's interactive configuration; vault values are used for initial seeding only. With provisioning disabled, create the remote manually as shown above. No login is attempted during deployment. Set `backup_secrets.restic_password` in the encrypted vault (see [Secrets management](secrets.md)). Deployment creates `~/.config/pyinfra-restic/password` with mode `0600` and the configured ownership, without displaying the value in diffs. Matching files are retained; a different existing password aborts deployment. This does not rotate repository keys. For an existing repository, use its current password. If the vault key is omitted, deployment preserves an existing nonempty password file or fails before preparing backup operations. No password is generated. Rename the old vault-only key `backup` to `backup_secrets`; keep the inventory `backup` dictionary unchanged. In a multi-host vault, put the password in the selected hostname entry or shared.backup_secrets; a hostname entry takes precedence over @local. The `backup` wrapper always references the deployed `exclude.txt` and refuses to start if it is missing or unreadable.

Initialize a **new** repository once, then test and run backups explicitly:

```bash
~/.config/pyinfra-restic/run init
~/.config/pyinfra-restic/run backup --dry-run
~/.config/pyinfra-restic/run backup
~/.config/pyinfra-restic/run snapshots
~/.config/pyinfra-restic/run check
```

Skip initialization for an existing repository. Test a restore into a separate directory before relying on backups. Run as the configured user, not root; files inaccessible to that user are not backed up. Use a separate repository from Borgmatic; switching backends does not migrate or delete existing archives or disable existing independently configured jobs. Without a configured schedule, no backup job is activated. Deployment never directly runs backup, retention, pruning, initialization or restore.

The options above are defaults; existing exclusions remain unchanged. `exclude_caches` skips contents of directories marked by a valid `CACHEDIR.TAG`. `compression` accepts `auto`, `max` or `off`; zstd compression requires Restic repository format v2 (new repositories on Restic 0.14+ default to v2). Existing v1 repositories are not migrated automatically.

Use the wrapper for manual maintenance:

```bash
~/.config/pyinfra-restic/run forget --dry-run
~/.config/pyinfra-restic/run forget
~/.config/pyinfra-restic/run prune
~/.config/pyinfra-restic/run maintenance
```

Review the preview before running `forget`, which removes snapshots permanently. The policy filters to the current hostname and configured source paths, grouped by host and paths. Restic path filters match snapshots containing a configured path; use a dedicated repository for this backup set. Zero disables a retention tier; all zero refuses `forget`. Pruning is separate and reclaims unused data repository-wide; it can be expensive on remote storage. Neither command runs implicitly after backup or maintenance.

`maintenance` checks elapsed time since the last successful maintenance check: a full `check --read-data` takes precedence and also satisfies the metadata check. The initial invocation runs the full check when enabled. Intervals accept positive whole days, weeks or months (a month is 30 days), or integer `0` to disable. Success timestamps and a concurrency lock are stored privately under the generated configuration directory, keyed by configured repository address. A failed check remains due. Manual `check` and `check --read-data` are still available independently and do not update maintenance timestamps. Run maintenance regularly yourself or configure the optional maintenance timer. A full data check downloads the entire repository, which can be expensive over Proton Drive.

## Network and name resolution

`hostnames` maps IP addresses to one or more hostnames and is consumed by `tasks/hosts.py` to manage `/etc/hosts`.

```python
hostnames = {
    "127.0.0.1": ["localhost"],
    "::1": ["localhost"],
    "192.0.2.10": ["app.example.test", "app"],
}
```

Each IP address must map to a list; space-separated strings are no longer
accepted. Convert an old value such as `"app.example.test app"` to
`["app.example.test", "app"]`. An empty list removes all entries for that IP
address from `/etc/hosts`.

VPN-related settings:

| Setting | Purpose |
| --- | --- |
| `local_network_cidr` | IPv4 CIDR used to detect whether the host is on the trusted/local network. |
| `wireguard_interface` | Interface name used by the VPN service task. |
| `wireguard_config` | Mapping of interface names to WireGuard interface settings. |

The VPN task currently checks globally scoped IPv4 addresses only. It disables boot enablement on every deployment and starts `wg-quick@<wireguard_interface>` only during deployment when none belongs to the configured local CIDR. At home it leaves the current running state unchanged. It does not evaluate IPv6 network membership.

## Packages and repositories

- `apt_packages`: list of Debian package names installed by `tasks/apt.py`.
- `apt_sources`: mapping of repository identifiers to signing-key and APT source definitions. The task uses `apt.key` to install/dearmor signing keys and creates `.list` source files. Keyring paths must end in `.gpg`, `.asc`, or `.key` and must match each repository's `signed-by` option.
- `flatpak_packages`: list of Flatpak application IDs. `tasks/flatpak.py` is included only when the Flatpak executable is detected. Flatpak installations and updates retry failures three times with five seconds between retries, then allow the remaining deployment tasks to continue if the remote remains unavailable. Errors remain visible; unsuccessful packages are not considered installed and must be retried later.

Example:

```python
apt_packages = ["curl", "git", "rsync"]
flatpak_packages = ["org.mozilla.firefox"]
```

Review third-party repository URLs, distributions, architectures and signing-key sources before enabling them.

## System hardening and access

| Setting | Consumed by | Purpose |
| --- | --- | --- |
| `sysctl` | `tasks/system.py` | Kernel parameters, applied immediately and persisted in `/etc/sysctl.d/99-local.conf`. |
| `udev` | `tasks/system.py` | Mapping of `.rules` filenames to rule contents. |
| `usbguard` | `tasks/system.py` | Daemon policy and explicit device authorization rules; import active policy with `sync-usbguard.py` (see [System configuration](system.md)). |
| `sudoers_rules` | `tasks/sudo.py` | Custom sudoers lines installed after `visudo` validation. |
| `ssh_keys` | `tasks/ssh_keys.py` | SSH keypair definitions to generate when absent. |
| `ssh_authorized_keys` | `tasks/ssh_keys.py` | Mapping of users to authorized public keys. |
| `ssh_config` | `tasks/ssh_config.py` | SSH client configuration rendered from a template. |
| `apparmor_profiles` | `tasks/apparmor.py` | Profiles to enforce. |

For detailed validation, file paths and safety considerations, see [System configuration](system.md) and [Task reference](tasks.md).

## GitHub repository checkouts

Set `github_repositories` in applicable host or group data to restore developer checkouts. It defaults to an empty mapping (disabled).

```python
github_repositories = {  # Clone missing repositories only.
    "owner/repository": {  # GitHub owner and repository name.
        "path": "git/repository",  # Home-relative destination; default: git/<repository>.
        "branch": "main",  # Initial branch or tag; default: GitHub's default branch.
        "ssh": False,  # HTTPS by default; True uses SSH.
    },
    "owner/another-project": {},  # All defaults.
}
```

Run the task as the configured user. It installs Git if a clone is needed and uses existing Git credentials (for private HTTPS repositories, authenticate GitHub CLI separately if using the toolkit credential helper) or existing SSH keys and host-key verification. Do not put access tokens or credential-bearing URLs in inventory. The target needs Python 3 and network access for missing checkouts. Existing checkouts must have a matching standard GitHub `origin` URL; HTTPS and SSH forms identify the same repository. The optional branch/tag applies only to initial cloning. An existing non-repository directory, symlink, linked worktree, conflicting origin or overlapping configured destination fails safely. No fetch, pull, branch switch, reset, submodule initialization or removal is performed on existing repositories, even if an entry is removed from configuration. Dry runs inspect local metadata only; missing clones are scheduled for apply. If a restored checkout exists before Git is installed, verification is deferred until after installation. The native Nagios configuration check uses this same deployment task and does not query upstream for existing checkouts.

## Optional user and desktop features

| Setting | Module | Expected content |
| --- | --- | --- |
| `zsh` | `tasks/zsh.py` | Truthy enablement value; adds `zsh`, `playerctl` and `zplug` to the core APT package operation, deploys dotfiles and generates `.zshrc`. |
| `zshrc_imports` | `tasks/zsh.py` | Optional list of additional Zsh configuration files or import statements inserted into the generated `.zshrc`; defaults to an empty list. |
| `zplug_plugins` | `tasks/zsh.py` | Optional list of zplug plugin definitions; defaults to an empty list. |
| `tmux` | `tasks/tmux.py` | Truthy enablement value; optional `tmux_settings` mapping. |
| `powerline` | `tasks/powerline.py` | Truthy enablement value. |
| `powerline_fonts` | `tasks/fonts.py` | Boolean-like flag for optional patched fonts. |
| `cosmic` | `tasks/workstation/cosmic/deploy.py` | COSMIC desktop settings, enabled only through the workstation role. Supports selected saved display layouts and opt-in hardware-matched first-install seeding. |
| `cosmic.window_management` | `tasks/workstation/cosmic/window_management.py` | Optional `autotile`, `autotile_behavior` (`PerWorkspace` or `Global`), `focus_follows_cursor`, `cursor_follows_focus`, `edge_snap_threshold` value. |
| `cosmic.input` | `tasks/workstation/cosmic/input.py` | Optional raw COSMIC RON strings for `default` (mouse) and `touchpad`; hardware-specific settings must be supplied explicitly. |
| `cosmic.shortcuts` | `tasks/workstation/cosmic/shortcuts.py` | Optional raw RON map for `com.system76.CosmicSettings.Shortcuts/v1/custom`. |
| `vscodium` | `tasks/vscodium.py` | Extension IDs and optional JSON-compatible user settings. |
| `mullvad_extensions` | `tasks/mullvad_extensions.py` | Extension IDs and download URLs. |
| `mullvad_browser_prefs` | `tasks/mullvad_extensions.py` | Optional literal `user.js` preferences mapping; synced from a managed `user.js` file. |
| `mullvad_browser_dir` | `tasks/mullvad_extensions.py` | Browser distribution directory; task default is `/usr/lib/mullvad-browser/distribution`. |
| `proton` | `tasks/proton.py` | Proton application selection and options. |

### Inventory synchronization

Run repository-local tools from the checkout using `./scripts/sync-cosmic.py`, `./scripts/sync-mullvad-browser.py`, `./scripts/sync-usbguard.py`, `./scripts/sync-ufw.py`, or `./scripts/sync-vscodium.py`. All report the resolved inventory path and list semantic inventory changes, showing ordinary configuration values while protecting detected credentials; they default to a read-only preview and accept `--dry-run`, `--write`, `--target local|workstation` and `--inventory PATH`. COSMIC defaults to workstation; other tools default to local. The old `scripts/export_cosmic_config.py` command remains a compatibility wrapper, but now requires `--write` to update inventory. These tools are no longer installed system-wide. Existing deployed copies and their command links are left untouched by deployment. Review and remove obsolete copies manually if needed.

All inventory sync utilities support `--show-secrets` to explicitly display detected withheld credentials. Without this flag, both input and output must be terminals before the script offers a default-no confirmation. No vault is created or modified; use `gpg-vault edit` or `gpg-vault create` manually. Sensitive proposed changes that reach the shared write boundary block the entire write; existing unrelated inventory is preserved. Known credential markers are heuristic, not exhaustive. See [Secrets management](secrets.md) for limitations.

All inventory sync utilities enable `--diff` and `--verbose` by default, showing grouped additions, removals, complete ordinary configuration before/after values and detailed discovery and exclusion diagnostics. Use `--no-verbose` for changes only, `--no-diff` for change counts instead of details, or both for a concise summary. If no changes are proposed, diff-only previews print `No proposed inventory changes.` The positive flags remain supported. Actionable warnings and credential protection are independent of verbosity. Package and editor extension lists are compared by identifier; ordered rules retain their positions. Detected credentials remain hidden in the ordinary diff, including existing values being removed; withheld credentials can be displayed only with explicit consent. Public signing-key material is summarized to avoid large binary dumps. Firewall rules are shown as complete entries. Output may contain private hostnames, addresses, paths and other local configuration: review it before sharing. Unrelated Python code is never printed. Preview and write use the same reporting logic.

### Run all inventory synchronization tools

Run `python3 scripts/sync-all.py` from the checkout to preview the inventory collectors in order. By default COSMIC, desktop preferences, CUPS, scanners, power and storage target `group_data/workstation.py` and every other collector targets `group_data/@local.py`. An explicit `--target` or `--inventory` applies to every selected collector. Select `--target workstation` or `--inventory PATH` to use a different existing file. All shared preview, write, diff, verbosity and explicit secret-display options are supported.

```bash
python3 scripts/sync-all.py
python3 scripts/sync-all.py --no-verbose --skip usbguard --skip ufw
python3 scripts/sync-all.py --only apt --only flatpak --write
```

Use repeatable `--only NAME` or `--skip NAME` to select collectors. The names are shown by `--help`. Run as the desktop user; UFW and USBGuard may prompt for sudo during read-only discovery. Missing tools or source files are reported as collector failures. Preview continues after failures and exits nonzero; write mode stops at the first failure. Successful earlier collectors may already have written changes atomically to the inventory; the combined command is not an all-or-nothing transaction. Review the summary before retrying. No deployment is triggered.

APT source import remains opt-in via `--sync-sources`; `--exclude-unverified` is supported. Udev rules, cron jobs and sysctl settings still require explicit repeatable `--rule-file`, `--include-command` and `--sysctl-file` arguments. Other advanced collector options remain available through their individual commands. Linkwarden bookmark/icon synchronization is intentionally separate because it uses authenticated API access and may write icons outside inventory.

### Automatic portable preference discovery

Run `python3 scripts/sync-preferences.py` or `python3 scripts/sync-all.py --only preferences` to preview supported saved settings in standard locations. Automatic discovery covers PipeWire, WirePlumber, Fontconfig, GTK 3/4 and Midnight Commander. Audio sources include the standard configuration and direct `.conf` fragments in the corresponding user and `/etc` directories; Fontconfig includes user fonts.conf, legacy .fonts.conf, /etc/fonts/local.conf and direct user/administrator conf.d fragments. Symlinked fragments, vendor defaults, nonstandard locations and unsupported directives are excluded. This is a saved-file import, not a reconstruction of effective runtime settings; conflicting fragments or unsafe/unreadable files skip the entire automatic family with a warning. Existing inventory values take precedence. Review sources and resulting values before using `--write`.

Use repeatable `--preference-family FAMILY` to limit automatic discovery or `--exclude-preference-family FAMILY` to omit a family. `--no-discover-preferences` disables the safe scan. Explicit `--preference-file FAMILY PATH` and `--bluetooth-device ADAPTER DEVICE` retain the selected-only behavior by default; add `--discover-preferences` to combine with discovery of other families. Explicitly selected files override automatic source selection for their family. All these flags are forwarded by sync-all.

Opt in with `--discover-kdeconnect` to import supported saved general, trusted-device and plugin preferences (close KDE Connect first; review information-sharing options). Opt in with `--discover-bluetooth` to read the running BlueZ service's paired-device alias and trust settings. Neither pairs, scans, connects, starts a service or exports keys. The typed KDE Connect `sendPassword` boolean is a privacy policy, not a stored password; it is displayed for review, while non-boolean or unrelated password values remain protected. SSH server, GRUB, PAM, login-manager, GnuPG, BlueZ daemon and rclone preferences still require explicit file selection. The collectors never modify source files, vaults or running services.

### Additional system reverse sync

All commands below use the shared preview/write and destination flags. Imports are additive: existing settings are preserved, matching declarations in actual group-data files are conservatively excluded, and no live configuration is modified. Review previews before writing and never commit private inventory.

| Utility | Source and scope |
| --- | --- |
| `scripts/sync-flatpak.py` | User-installed applications only, excluding Proton app IDs and configured applications. |
| `scripts/sync-apt.py` | Manual APT packages with an install candidate in currently enabled local APT repository indexes, excluding literal task package names (including Zsh and playerctl installed by the Zsh task), configured `desktop.packages` and essential/required/important/standard packages. Task exclusions are conservative across inventory groups, even for disabled tasks. Existing inventory entries are preserved; computed package names and dependency provenance are not guaranteed to be identifiable. Repeat `--baseline PATH` for administrator-maintained package lists. Package provenance is incomplete. |
| `scripts/sync-system.py` | Missing persistent hostname, timezone, locale, editor and keyboard settings. Repeat `--sysctl-file PATH` for selected numeric persistent parameters; excludes the managed 99-local.conf. Existing values are not overwritten. |
| `scripts/sync-hosts.py` | Additional non-loopback addresses outside generated Docker blocks and already configured addresses. Preview and write summaries list each imported IP address and its hostname aliases. |
| `scripts/sync-udev.py` | Explicitly selected administrator files via repeatable `--rule-file PATH`; no files selected by default. Excludes package-owned, generated and configured files and reports selected filenames without printing rule contents. Use `--help` for examples and option descriptions. |
| `scripts/sync-cron.py` | Current user's simple five-field jobs, only for repeatable explicitly approved `--include-command /absolute/path` entries; no arguments, shell pipelines or root jobs. |
| `scripts/sync-ssh.py` | Simple SSH client host aliases with allowlisted options; no global defaults, Include/Match, commands or key contents. |

APT reverse sync automatically reads the optional ignored `group_data/apt-sync-exclude.txt` file. Copy `group_data/apt-sync-exclude.txt.example` to create it. Use one package name or wildcard pattern per line; blank lines and `#` comments are ignored. Repeat `--exclude PATTERN` and `--exclude-file PATH` to add exclusions. Quote wildcard patterns in shell commands, for example `--exclude 'libreoffice-*'`. Patterns support `*` and `?`; a pattern without an architecture suffix matches all architectures, while `package:i386` matches only that architecture. Exclusions are additive and affect imports only; existing excluded inventory entries are reported and preserved. Missing explicit files or invalid patterns abort the sync.

APT synchronization skips version-specific kernel images, headers, modules, tools and related artifacts (including ABI-specific NVIDIA modules). Kernel metapackages and ordinary versioned applications/libraries remain eligible. Already configured release-specific packages are reported and preserved; the tool never automatically substitutes metapackages or uninstalls kernels. APT synchronization checks repository candidates with the installed-package status database excluded. Locally installed `.deb` packages, packages from removed repositories and packages with no eligible repository version are reported and skipped. Previously configured unavailable package names are reported but preserved. This read-only check does not update indexes or verify remote downloads; stale indexes can affect results. It checks the selected candidate against APT release metadata for the local distribution (Ubuntu, Debian or Pop!_OS) and enabled matching definitions in the selected inventory. Release metadata is a portability hint, not authentication. Packages with a valid APT candidate remain eligible even if their source cannot be classified; the script reports unverified repository portability separately. Use `--exclude-unverified` to skip new packages whose repository portability cannot be verified, while preserving existing inventory entries. Without this option, repository availability rather than verified portability determines whether otherwise eligible packages are imported. The strict option may also exclude valid packages from unrecognized distribution mirrors; skipped packages are reported separately from unavailable packages. Existing entries are preserved. Distribution mirrors, Pop!_OS archives and unsupported source options are not grounds for excluding otherwise available packages; unverified sources may require manual configuration before deployment.

Use `scripts/sync-apt.py --sync-sources` to preview importing missing signed `.list` and simple Deb822 `.sources` definitions. The referenced local public keyring is validated with GnuPG in an isolated temporary directory and stored as hex-encoded public data with fingerprints in the same inventory. No key download URL is required. Optional repeatable `--key-url KEYRING=HTTPS_URL` overrides local import. Add `--write` to update inventory only. Existing definitions are not overwritten or re-enabled; key rotations must be reviewed manually. Deb822 inline public keys are validated and retained inline. Multiple explicit keyring paths are supported in `keys` (a list of ordinary `key` mappings); `signed_by_fingerprints` preserves optional full fingerprint selectors, including the `!` suffix. Every referenced key must be reproducible or the entire repository is skipped. Fingerprint-only references export only selected public keys from conventional global APT trust files into a dedicated keyring, retaining selectors. Additional repository `options` preserve Deb822 fields (including multiline list values); traditional architecture/language/target additions and removals are translated. Extended options deploy as Deb822 `.sources`. Disabled definitions are retained but not enabled. Unsafe authentication overrides, invalid fields, credentials and unreadable public keys are rejected. Unrecognized options are passed through only with safe syntax; their compatibility depends on target APT. Existing source files are not removed automatically; review duplicates before deploying. Review trust and target compatibility before deploying; the sync does not validate remote availability or all transitive package dependencies.

The conservative cross-file exclusions can omit values intended for another host. Udev and cron selection is explicit because they can execute commands. SSH authorization is intentionally not imported; changing authorized keys can grant access or lock out administrators. These utilities are not full backups.

### VSCodium reverse sync

Run as the desktop user (not root):

```bash
./scripts/sync-vscodium.py
./scripts/sync-vscodium.py --write
./scripts/sync-vscodium.py --target workstation --write
```

The default target is the existing `group_data/@local.py`; use `--target workstation` or `--inventory PATH` to select another existing inventory. The utility reads default-profile extension IDs with `codium --list-extensions` and JSONC user settings from `${XDG_CONFIG_HOME:-~/.config}/VSCodium/User/settings.json`; use `--settings-file PATH` to select a different settings file. Synchronization works while VSCodium is running and reads only saved settings. Concurrent saves are retried; persistently invalid or unstable settings abort without updating inventory. Unsaved editor changes are not included. Preview lists extension additions/removals and capitalization normalization, counts changed and excluded settings, and identifies the inventory path with ordinary configuration values and detected credentials withheld. Only recognized portable preference families and language overrides are imported; sensitive keys and suspicious strings are excluded. Review local inventory before sharing it: filtering cannot guarantee detection of every private value. Previously configured settings not imported remain untouched. Marketplace extensions are imported without version pins. Repository-owned extensions discovered from `vscode/*/package.json` (including GPG Vault) are reported separately and excluded from the marketplace list, including previously imported entries. Deployment ignores these IDs even in older inventories; install repository extensions separately using their own instructions.

The deployment task merges `vscodium.settings` into existing user settings (configured keys win), preserves unmanaged values and installs missing extensions without uninstalling others. An empty mapping leaves settings alone. The default destination is `<homedir>/.config/VSCodium/User/settings.json`; set `vscodium.settings_path` for a custom absolute path. Close VSCodium before deploying settings. Changed files are serialized as JSON, so JSONC comments and formatting are not preserved when a managed value changes; unchanged files are not rewritten. Do not put credentials in this mapping. Selected named profile resources, keybindings and snippets use the separate [editor profile settings](#vscodium-keybindings-snippets-and-named-profiles). Workspace settings and extension storage are not synchronized.

### Mullvad Browser reverse sync

The preview and write summaries identify added, removed and updated preference keys with ordinary configuration values and detected credentials withheld.

The repository-local `scripts/sync-mullvad-browser.py` utility can preview or copy current browser extension IDs and selected, explicitly managed `user.js` preferences into the ignored host or group inventory file without executing that Python configuration.

Run it from the repository checkout. The default target is `group_data/@local.py`; use `--target workstation` to update `group_data/workstation.py` instead. Both destinations must already exist.

```bash
python3 scripts/sync-mullvad-browser.py --target local
python3 scripts/sync-mullvad-browser.py --target local --write
python3 scripts/sync-mullvad-browser.py --target workstation --write
python3 scripts/sync-mullvad-browser.py --profile /path/to/profile --target local
```

The default distribution directory is `/usr/lib/mullvad-browser/distribution`. The script discovers the default profile through `~/.mullvad/mullvadbrowser/profiles.ini`; use `--profile-root PATH` for another registry or `--profile PATH` to select an explicit profile. Ambiguous profile discovery requires explicit selection. Use `--distribution PATH` for a different installation. The script reads installed extensions and both `prefs.js` (modified browser settings, including about:config) and `user.js`, with saved effective preferences taking precedence. It exports portable scalar preferences across UI, fonts, tabs, downloads, privacy, security, network and performance families, plus explicitly requested keys via repeatable `--include-pref KEY`. Volatile startup bookkeeping (including `toolkit.startup.last_success` and `browser.startup.lastColdStartupCheck`) is excluded even with `--include-pref`; previously synced startup state is removed from the inventory on the next sync. Sensitive key patterns and suspicious string values remain excluded; arbitrary strings require explicit selection or a known portable string key. This is not a full profile backup: cookies, history, passwords, private URLs, proxy details, identifiers and extension storage are not intentionally exported. Review previews before writing. If Mullvad Browser is running, the script warns on stderr that preferences may not yet be saved; close it and repeat the sync. Use `--prefs-file PATH/user.js` or `--prefs-file PATH/prefs.js` to override the source.

Deployment renders the inventory mapping as a distribution user.js and reconciles a marked block in the existing default profile's user.js, preserving all other content. Restart the browser to apply settings. Removing a key does not reset a preference already persisted in prefs.js; reset it in the browser explicitly. Review changes to fingerprinting and privacy settings because they can reduce anonymity.

Add-ons found locally but without an existing configured HTTPS download URL or an HTTPS `sourceURI` cannot be reproduced reliably; they are reported and skipped, never assigned fabricated download URLs. Existing inventory entries are retained by default, including those that are not installed. `--prune` explicitly drops absent extensions that have known URLs; unresolved installed extensions are not used to invent URLs. The script makes no writes unless `--write` is specified, replaces the inventory file atomically, and leaves unchanged files untouched.

`mullvad_browser_prefs` is optional and supports string, boolean, integer, or finite floating-point values. The deployment task generates the distribution `user.js` from this mapping (keeping `extensions.installDistroAddons=true`) and remains idempotent. Without the mapping, the existing tracked `files/mullvad-user.js` is deployed unchanged. Set `mullvad_browser_enabled = True` to apply managed settings. Browser settings in `user.js` take effect after a browser restart and may be superseded by Mullvad Browser's own policies.

Proton Drive CLI follows the official stable release index by default. Set `proton.drive_cli_version` only to pin a release.

Example:

```python
zsh = True
zshrc_imports = [
    "source ~/.config/zsh/local.zsh",
    "source ~/.config/zsh/secrets.zsh",
]
zplug_plugins = ["zsh-users/zsh-autosuggestions", "zsh-users/zsh-syntax-highlighting"]
```

`zshrc_imports` entries are rendered into the generated `.zshrc`; ensure referenced files exist for the configured user. Keep credentials out of these files unless they are protected separately.

## On-demand Samba file exchange

The optional top-level `samba` mapping enables a guest-accessible file exchange server with a shared writable `Upload` dropbox and a read-only `Download` share. The task leaves Samba stopped and masked. By default, `sudo samba-start` selects a connected trusted wired/Wi-Fi subnet; if no physical LAN is connected, it starts a temporary WPA2 access point with local DHCP and no Internet sharing. The AP requires a running NetworkManager, a disconnected AP-capable Wi-Fi adapter and active UFW. Configure trusted CIDRs explicitly; set `network_mode: "fixed"` to retain the previous explicit LAN/VPN binding. Stop an existing legacy session before upgrading. `samba-stop` and idle shutdown remove the owned session network and firewall resources. Upload guests share one Unix identity and can write one another's files; this is not private per-device storage. See [Samba documentation](samba.md) for the full configuration and security model.

Example:

```python
samba = {
    "enabled": True,
    "network_mode": "auto",
    "interface": "enp3s0",  # Prefer this wired adapter if connected to a trusted LAN.
    "allowed_networks": ["192.168.1.0/24"],
    "ap_ssid": "Samba-Dropbox",
    "ap_network": "10.77.0.0/24",
    "ap_interface": None,
    "idle_timeout": 3600,  # 0 disables automatic shutdown
    "upload": {"path": "/srv/samba/upload"},
    "download": {"path": "/srv/samba/download"},
}
```

## Service configuration

### Docker

`docker` is a mapping of service names to service-specific settings. The supported keys are `adguard_home`, `appflowy`, `huginn`, `miniflux`, `timetagger`, `grav`, `forgejo`, `portainer`, `tasmoadmin`, `wallabag`, `vaultwarden`, `nocodb`, `linkwarden`, `homeassistant`, `homepage`, `paperless`, `firefly-iii`, `snipe-it`, `mdmesh` and `wg-easy`. Each service has its own options; inspect its module under `tasks/docker/` and its Compose template under `templates/docker/<service>/` before adding keys.

All current services persist application data through host bind mounts below the configured user's home directory:

| Service | Persistent host path | Default loopback port |
| --- | --- | --- |
| Huginn | `~/.docker/huginn/postgres/` (PostgreSQL database) | `8028` |
| Miniflux | `~/.docker/miniflux/db/` (PostgreSQL database) | `8080` |
| TimeTagger | `~/.docker/timetagger/` | `8080` |
| Grav | `~/.docker/grav/data/` | `8080` |
| Forgejo | `~/.docker/forgejo/data/` | `8027` (HTTP), `2222` (SSH) |
| Portainer | `~/.docker/portainer/data/` | `9000` |
| Home Assistant | `~/.docker/homeassistant/config/` | `8123` on the host network |
| TasmoAdmin | `~/.docker/tasmoadmin/data/` | `8016` |
| Wallabag | `~/.docker/wallabag/data/`, `~/.docker/wallabag/images/` | `8017` |
| Vaultwarden | `~/.docker/vaultwarden/` | `8018` |
| NocoDB | `~/.docker/nocodb/data/` | `8019` |
| Homepage | `~/.docker/homepage/config/` | `8020` |
| Paperless-ngx | `~/.docker/paperless/postgres/`, `data/`, `media/`, `consume/`, `export/` | `8022` |
| Linkwarden | `~/.docker/linkwarden/postgres/`, `data/`, `meili/` | `8021` |
| Firefly III | `~/.docker/firefly-iii/database/`, `upload/`, `fints/` | `8023` (FinTS importer: `8024`) |
| Snipe-IT | `~/.docker/snipe-it/database/`, `storage/` | `8025` |
| AppFlowy | `~/.docker/appflowy/postgres/`, `minio/`, `search/` | `8026` |
| WG-Easy | `~/.docker/wg-easy/` | UI `51821`; WireGuard UDP `51820` |

The interfaces bind to `127.0.0.1` by default, except explicitly published protocol ports such as WG-Easy WireGuard UDP. All persistent service data uses direct host bind mounts below `~/.docker/`, not Docker-managed named volumes. The shared Docker helper renders Compose files under `~/.docker/<service>/` and user-level systemd units under `~/.config/systemd/user/`. Registry digests are checked on deployment; images are pulled only when missing or outdated, and changed images trigger container reconciliation. User-level systemd units manage the Compose projects, while Sablier can start labelled services on demand when enabled.

Service-specific behavior:

- **AppFlowy** deploys the official AppFlowy Self-Hosted Commercial Compose stack behind the existing Caddy instance. The public hostname is `appflowy.21x9.org`; Nginx publishes only `127.0.0.1:8026`. PostgreSQL, MinIO and Search persist in `~/.docker/appflowy/postgres/`, `minio/` and `search/` using host bind mounts. The task creates `~/.docker/appflowy/.env` with mode `0600` from encrypted secrets. Configure `secrets.docker.appflowy.postgres_password`, `admin_password`, `jwt_secret`, `minio_access_key` and `minio_secret_key`. The initial administrator password must be at least 16 URL-safe characters. Generate the PostgreSQL password, JWT secret and MinIO secret key with `openssl rand -hex 32`; generate the exactly 20-character MinIO access key with `openssl rand -hex 10`. The first GoTrue administrator is created from `docker.appflowy.admin_email` (default `admin@appflowy.21x9.org`) and the encrypted `admin_password`. Change the initial password after first login. Cloud, AI, Worker and Search receive their respective Redis connection URLs from the generated environment file and connect to the Compose `redis` service, never container-local `localhost`. Redis follows the upstream ephemeral configuration and has no persistent data mount or AOF; pending queue state may not survive Redis replacement. SMTP and AI provider keys are optional and remain unset by default. AppFlowy is the commercial self-hosted distribution; review the upstream license before deployment. Homepage only links to AppFlowy and does not call its authenticated API.

- **Huginn** requires `docker.huginn.domain` (public hostname without scheme), and defaults to loopback HTTP port `8028`. Optional settings are `image`, `postgres_image`, `port`, `seed_username` and `enable_smokescreen` (defaults to `true`). It deploys web, background worker and PostgreSQL containers; PostgreSQL data is bound below `~/.docker/huginn/postgres/`, with a private `.env` containing `secrets.docker.huginn.postgres_password`, `app_secret_token`, `seed_password` and `invitation_code`. All four secrets are required and should be distinct random URL-safe values. HTTPS is generated from the configured Docker domain. Keep the application secret stable to preserve login sessions and the password stable for the seeded account. PostgreSQL major upgrades require data migration; agent scheduling requires the worker to keep running.
- **Miniflux** runs with a PostgreSQL companion container. Set `docker.miniflux.postgres_version` explicitly and optionally configure `port`; credentials are supplied through `secrets.docker.miniflux`. Deployment fails if the PostgreSQL version is missing or invalid.
- **TimeTagger** mounts its persistent directory at the container's `/root/_timetagger`. An optional `rfp_compatibility` flag enables the experimental compatibility patch below.
- **Grav** supports `image`, `port`, `channel`, `setup`, `scheduler` and `fix_permissions` options.
- **Forgejo** supports `image`, `port`, `ssh_port`, `ssh_server` and `domain`. HTTP and SSH bind to loopback by default. The configurable HTTP host port defaults to `8027` and maps to container port `3000`. If an existing host sets `docker.forgejo.port` explicitly, update it and the corresponding Caddy `reverse_proxy` target together.
- **Portainer** mounts the Docker socket, giving it administrative control over the Docker host. Keep its interface private or protect the reverse-proxy route with strong authentication.
- **TasmoAdmin** mounts its data at `/data/tasmoadmin` inside the container, matching `TASMO_DATADIR`.
- **Wallabag** uses SQLite, stores its database/application data and article images in the two host directories above, and disables public registration. Change the initial `wallabag` / `wallabag` account password immediately. The supplied local configuration publishes it through Caddy at `wallabag.21x9.org`.
- **Vaultwarden** disables public signups and invitations. Its optional `admin_token` secret must contain an Argon2 PHC hash, generated with `docker run --rm -it vaultwarden/server:latest /vaultwarden hash`. The supplied local configuration publishes it through Caddy at `vaultwarden.21x9.org`.
- **NocoDB** persists its application data in `~/.docker/nocodb/data/`, mounted at `/usr/app/data`. It supports `image`, `port` and `domain`; the supplied local configuration publishes it through Caddy at `nocodb.21x9.org`.
- **Homepage** persists its configuration in `~/.docker/homepage/config/`, mounted at `/app/config`. It supports `image`, `port` and `domain`; `domain` is passed to `HOMEPAGE_ALLOWED_HOSTS` and must contain the hostname (and port, if applicable), not a URL scheme. The supplied local configuration publishes it through Caddy at `homepage.21x9.org`. Docker socket integration is not enabled by default. Since widgets can display sensitive data, protect the dashboard with reverse-proxy authentication, Homepage authentication, or a VPN.
- **Paperless-ngx** runs PostgreSQL 17, Valkey, Gotenberg and Tika alongside the web application. PostgreSQL and Paperless application directories are mounted directly from `~/.docker/paperless/` on the host. Set `uid` and `gid` to the numeric user/group IDs that should own Paperless data (defaults to `1000:1000`); PostgreSQL storage is owned by UID/GID `70:70`. Configure `postgres_password` (URL-safe) and `secret_key` in `secrets.docker.paperless`. The web interface binds to loopback port `8022` and the supplied local Caddy hostname is `paperless.21x9.org`.
- **WG-Easy** stores WireGuard configuration in the host bind-mounted directory `~/.docker/wg-easy/`. Its web UI binds to `127.0.0.1:51821` by default and is published through Caddy at `vpn.21x9.org`; WireGuard listens on public UDP port `51820`. The first visit opens the WG-Easy setup wizard: configure the public endpoint as `vpn.21x9.org` and create the administrator account there. The Compose configuration sets `INSECURE=true` because Caddy terminates HTTPS and proxies to the local HTTP UI. Keep the UI behind Caddy and do not expose port `51821` publicly.

Homepage configuration is managed through the `docker.homepage` dictionary in the host's `group_data/<host>.py` (for example, the ignored local copy `group_data/@local.py`). Each configuration area is optional and is rendered into its own YAML file:

| Host-data key | Generated file | Purpose |
| --- | --- | --- |
| `settings` | `settings.yaml` | Dashboard title, theme, layout and global settings |
| `services` | `services.yaml` | Service cards and nested service groups |
| `bookmarks` | `bookmarks.yaml` | Bookmark groups and links |
| `widgets` | `widgets.yaml` | Global and service widget definitions |
| `docker` | `docker.yaml` | Docker integration configuration |
| `kubernetes` | `kubernetes.yaml` | Kubernetes integration configuration |
| `proxmox` | `proxmox.yaml` | Proxmox integration configuration |

The templates serialize supplied Python dictionaries and lists as JSON, which is valid YAML. Use the structure and option names from the [Homepage configuration documentation](https://gethomepage.dev/configs/). Nested service groups and their layout can be expressed directly in host data:

```python
docker = {
    "homepage": {
        "image": "ghcr.io/gethomepage/homepage:latest",
        "port": 8020,
        "domain": "homepage.21x9.org",
        "settings": {
            "title": "Local Dashboard",
            "layout": {
                "Infrastructure": {
                    "style": "row",
                    "columns": 3,
                    "Server": {"style": "row", "columns": 2},
                    "Network": {"style": "row", "columns": 2},
                },
            },
        },
        "services": [
            {
                "Infrastructure": [
                    {
                        "Server": [
                            {"Portainer": {
                                "href": "https://portainer.21x9.org",
                                "description": "Docker management",
                            }},
                        ],
                    },
                ],
            },
        ],
    },
}
```

Only keys present in `docker.homepage` are rendered. Omitted sections are not generated or removed; to clear a previously managed section, provide an empty list or dictionary as appropriate. The files are managed declaratively: manual edits to generated files are replaced on the next deployment.

**Migration note:** The current templates use host bind mounts. If a host was deployed while an earlier Wallabag or Vaultwarden template used Docker-managed named volumes, Compose does not migrate that data automatically. Back up and copy the named-volume contents into the corresponding host directory before switching. Data already present in the host directories is retained.

`docker` service configuration is independent of encrypted credentials. Put Miniflux credentials and the optional Vaultwarden admin-token hash in the encrypted secrets file; see [Secrets management](secrets.md).

### Caddy and Sablier

Caddy, its Sablier plugin and Dehydrated resolve the latest stable GitHub
release by default. Optional `caddy_versions.version`,
`caddy_versions.sablier_plugin`, and `caddy_versions.dehydrated` values pin
individual releases. The task checks unpinned releases concurrently in one
read-only target command. The custom image rebuilds when resolved versions change.
If release discovery fails, Caddy reuses the versions in the existing Dockerfile; a fresh installation requires successful discovery. The Sablier server defaults to `latest`; `docker_sablier.version` is optional.

`caddy_config` maps site addresses to Caddy directives consumed by `tasks/caddy.py`. Caddy is deployed for generated Docker sites or manual sites. Dehydrated uses Hetzner DNS-01 credentials when at least one certificate is configured.

Migration from `dehydrated_domains`: move ordinary certificate names into `hostnames`, configure their parent zones in `dehydrated_zones`, and move any manually requested wildcard certificate (including its SANs) into `dehydrated_wildcards`. The old `dehydrated_domains` setting is no longer consumed. Certificate names are derived from Docker domains, manual Caddy sites and the list-based `hostnames` mapping when they are fully qualified names inside `dehydrated_zones`. Configure this explicit zone allowlist; no DNS lookup or IP-address classification is performed. Private, reserved and public IP addresses are treated identically, which supports NAT and split-horizon DNS. Add internal-only names or IP addresses to `dehydrated_blacklist` to exclude them manually. An IP entry excludes every hostname mapped to that address; a hostname entry excludes only that name. Wildcard blacklist entries match exactly one label. A wildcard certificate is an explicit request covering its entire matching namespace; configuration fails if it overlaps a blacklisted hostname.

Use `dehydrated_wildcards` for explicitly requested wildcard certificates, for example `[["example.com", "*.example.com"]]`; each inner list is one certificate and may include additional SANs. A flat list such as `["*.example.com"]`, an empty inner list, or another malformed entry is rejected; the error reports the offending certificate index, value and Python type to make host-data configuration mistakes easier to locate. Wildcards must fall within an allowlisted zone and suppress matching automatically derived names (one DNS label only). The `dehydrated_auto_domains` setting defaults to `True`; set it to `False` to disable automatic discovery entirely while retaining explicitly configured wildcard certificates. With no resulting certificate definitions, the Hetzner API token is not required and the generated Dehydrated domains file is empty. When certificates are configured, ensure `secrets.dehydrated.hetzner_api_token` is present and scope that token to the required Hetzner DNS zones where possible.

`docker_sablier` is an optional mapping. Set `enabled: True` to deploy Sablier before service Compose projects are prepared. The supplied local configuration uses `default_duration: "10m"`, `blocking_timeout: "10m"`, and `stop_dependencies: True`. Caddy uses the dynamic strategy by default, with `default_theme: "ghost"`, `show_details: True`, and `refresh_frequency: "5s"`; per-service overrides live under `docker.<service>.sablier`. `strategy: "blocking"` is available for clients that cannot use the dynamic loading page. `blocking_timeout` applies only to blocking mode.

`docker_power_save` lists containers managed by the battery monitor. `tasks/docker_power.py` deploys the monitor and its systemd unit; the monitor is disabled while Sablier is enabled and re-enabled when Sablier is disabled. The two mechanisms are mutually exclusive.

### Syncthing

Set `syncthing` to a dictionary to install Syncthing and enable its per-user systemd service (`syncthing@<username>`). The task uses the top-level `username` setting to select the service account and configures the GUI listen address through the Syncthing CLI. The GUI defaults to loopback-only (`127.0.0.1:8384`); change this only when remote access is deliberately secured, for example behind an authenticated reverse proxy or VPN.

```python
syncthing = {
    "gui_address": "127.0.0.1:8384",
}
```

The package creates the device identity and initial configuration on first start. Optional `devices` and `folders` mappings manage selected sharing configuration via Syncthing's granular REST API (Syncthing 1.12+ or 2.x). Existing identities, unrelated settings, pause states and shares are preserved. No device or folder is removed, and no synchronized data is deleted. Changing an existing folder path or type requires manual migration.

- `devices`: canonical remote device ID (copy from the trusted peer) mapped to optional `name`, `addresses` (list of `dynamic` or plain `tcp://host:port` / `quic://host:port`), and boolean `paused`. New devices do not automatically accept folders or act as introducers.
- `folders`: folder ID mapped to required `path` (absolute or `~/`), optional `type` (`sendreceive`, `sendonly`, `receiveonly`; new defaults to `sendreceive`), `label`, `devices` (list of trusted remote IDs), `paused` (boolean), `rescan_interval` (seconds, 0–86400), and `watcher_enabled` (boolean). New directories must already exist and must not overlap another configured folder. New folders default to paused; explicitly set `paused: False` to activate them after reviewing sharing and remote data. Existing pause states are unchanged unless explicitly configured. Omitted devices are not removed from shares. Encrypted or untrusted sharing additions require manual configuration.

The API uses the service account's standard Syncthing configuration location and local TCP GUI (loopback or wildcard listener); HTTPS verifies the locally stored GUI certificate. No API key, password or device private key is exported or logged. Custom service configuration directories, Unix sockets and remote-only GUI listeners are not supported by sharing management. Existing GUI-address-only configurations retain their CLI behavior. Avoid simultaneous GUI configuration edits while deploying, since Syncthing does not expose a conditional revision for membership patches. Syncthing itself handles the effect of active shares, including propagation of remote changes; review before unpausing.

Run `python3 scripts/sync-syncthing.py --device DEVICE_ID --folder FOLDER_ID` as the running instance's owner to preview selected devices/folders and their trusted peers. Repeat either option, then add `--write` after review. Without selections the collector is a no-op. Existing declarations take precedence, new inventory starts disabled, and API keys, encrypted shares, pause state, connection state and other unsupported values are excluded. For `sync-all.py`, use `--syncthing-device` and `--syncthing-folder`.

### Music Player Daemon (MPD)

Preview a reviewed generated server file with `python3 scripts/sync-mpd.py --mpd-config /etc/pyinfra-mpd.conf`, or select `~/.config/pyinfra-mpd/mpd.conf` for desktop mode (requires an unambiguous inventory `homedir` matching the generated state path). The collector accepts only the complete supported toolkit template and adds mode, music directory, bind address, port and ALSA device when applicable. It retains declared settings, refuses a conflicting configured mode, and never enables a new server, changes ACL policy or infers client settings. It does not contact MPD, import arbitrary configuration or read playback state. Add `--write` after reviewing the diff. The same flag works with `sync-all.py`; default inventory is local.

The optional `mpd` mapping enables the music player daemon and terminal clients independently. Both roles default to disabled. System mode (the default) uses the Debian/Ubuntu package's system daemon, ALSA playback and a library readable by the `mpd` account. User mode is intended for desktop PipeWire sessions.

```python
mpd = {
    "server": {
        "enabled": True,
        "mode": "system",
        "music_directory": "/var/lib/mpd/music",
        "manage_acl": False,
        "bind_address": "127.0.0.1",
        "port": 6600,
        "alsa_device": "default",
    },
    "client": {"enabled": True},
}
```

All server options except `enabled` are optional; the example shows the system-mode defaults. Use an existing absolute library path. By default, arrange read/traverse permissions for the service account yourself. Set `mpd.server.manage_acl` to `True` to grant the service account missing traversal on ancestors, read access to existing regular files, read/traverse on library directories and default read/traverse ACLs for new entries. This requires a Linux POSIX-ACL-capable filesystem and a real, non-root library path (no symlink components). Symlinks within the library are not followed; multiply linked files requiring a change are refused. When an ACL mask must widen, previously masked bits on other group-class entries that would become effective are removed; all existing effective permissions for other principals are preserved. This can change their latent ACL bits (which were not granting access), so review such ACLs before deliberately widening their masks later. Existing write permissions are not revoked, and no new write permission is granted. Default ACL inheritance replaces umask filtering. Where a directory has no default ACL, the task gives future entries no group/other access by default (apart from the named MPD entry); existing default ACLs retain other principals' effective permissions, with the same mask adjustment when necessary. Files explicitly created without group-class permissions may still need reconciliation. Disabling ACL management leaves existing ACLs intact.

MPD automatically updates its database when local library files change. The server role also installs `mpc`, checks that the library root is readable/traversable by the service account, and runs a full rescan on initial setup, a changed music path, missing database or repaired ACLs. The scan uses the configured listener and waits for completion; a root-owned marker under `/var/lib/pyinfra-mpd/` records the successful scan. An unchanged deployment does not rescan. ACL repairs restart MPD to refresh filesystem monitoring. Dry runs never write ACLs or request a scan. Its playlists, database, state and stickers remain in the package's usual `/var/lib/mpd/` locations.

The task installs a dedicated `/etc/pyinfra-mpd.conf`, an environment file at `/etc/default/pyinfra-mpd`, and `99-pyinfra.conf` drop-ins for `mpd.service` and `mpd.socket`. The original `/etc/mpd.conf` and `/etc/default/mpd` remain untouched. Review any existing MPD unit overrides and authentication settings before opting in: the managed configuration does not import custom settings or passwords. The socket override clears the package's default listeners and uses the configured specific IPv4 or IPv6 address and port; wildcard and multicast addresses are rejected. The daemon and socket are enabled and started. Unchanged settings, library access and scan state do not restart either unit.

Remote control is unauthenticated and unencrypted in this configuration. Keep loopback unless access is restricted to a trusted network or VPN; for a remote client, use a specific server LAN/VPN address and an appropriately scoped firewall rule. The task does not open firewall ports, enable Zeroconf discovery, or configure audio streaming. Clients control audio playback on the server.

#### Desktop PipeWire playback

On a workstation whose ALSA default device routes through a personal PipeWire session, use the user service:

```python
mpd = {
    "server": {
        "enabled": True,
        "mode": "user",
        "music_directory": f"{homedir}/Music",
    },
    "client": {"enabled": True},
}
```

User mode uses the configured non-root `username` and `homedir` (which must match the account's home), the native MPD PipeWire output plugin and the session's default audio sink. The default library is `<homedir>/Music`; `manage_acl` and `alsa_device` are system-mode options and do not affect desktop playback. Deploy while the configured user's systemd and PipeWire session is running. The desktop user must use the standard systemd user unit path under `~/.config/systemd/user/`. No audio group, session socket permissions or PipeWire security settings are changed, and no lingering is enabled. The service is enabled in the user's default target and uses the configured TCP listener. For a non-loopback bind address, ensure it is available when the user service starts.

The task keeps the existing system configuration, database, queue and playlists intact, disables the previous toolkit-managed system service and socket (or prevents a fresh package's system instance from starting), and enables `pyinfra-mpd.service` in the user's session. It refuses to stop an independently active/enabled system or user MPD instance or overwrite unrelated desktop MPD configuration. The user service has its own private database and playlists under `~/.local/state/pyinfra-mpd/` and configuration under `~/.config/pyinfra-mpd/`; the library is indexed once initially and again when the path changes or the database is missing. The service records its successfully activated configuration to retry failed activations without restarting unchanged playback. Existing system playlists and queue are not copied automatically. No music or previous state is deleted. Use `journalctl --user -u pyinfra-mpd.service` for playback diagnostics.

To return to system mode, first run `systemctl --user disable --now pyinfra-mpd.service` as the desktop user, then remove only the toolkit's `/etc/pyinfra-mpd-user-mode` marker and reload the system manager with `sudo systemctl daemon-reload`. Change `mode` to `"system"` and redeploy. The two desktop guard drop-ins are inert without the marker; user data remains available. Do not remove the marker while the desktop instance is active. The system task refuses to start while the marker exists.

Client-only hosts need only `mpd = {"client": {"enabled": True}}`. This installs `mpc` and `ncmpcpp` without changing personal settings or installing the daemon through package recommendations. For example, on a client with access to the server:

```bash
mpc --host 127.0.0.1 --port 6600 status
ncmpcpp --host 127.0.0.1 --port 6600
```

Replace the address and port for remote connections; use `mpc update` with the appropriate connection parameters to request a library scan. Disabling either role stops toolkit management of that role; it does not uninstall packages, stop existing services or remove music or state. To return to an existing unmanaged system MPD configuration, remove the toolkit's two named systemd drop-ins and reload/restart the service and socket with the original settings after reviewing their listeners.

### Firewall

UFW supports the application/service keys `chromecast-dlna`, `kdeconnect`, `localsend` and `ssh` (TCP port 22), with `Allow` or `Deny` string values. It also accepts custom rules as dictionaries containing an `action` and a `rule` argument string. All configured rules use their inventory key as the UFW comment. Existing matching rules are relabelled in place using UFW's comment update, replacing any comment embedded in a custom rule string. Rules with matching comments are left untouched. Reverse synchronization reuses suitable unique comments as keys, falling back to stable generated names for missing or conflicting comments. Unsupported keys and invalid values raise an error.

For example:

```python
ufw = {
    "ssh": "Allow",
    "kdeconnect": "Allow",
    "docker-host-https": {
        "action": "Allow",
        "rule": "in from 172.16.0.0/12 to 172.17.0.1 port 443 proto tcp",
    },
}
```

The task sets default incoming policy to deny and outgoing policy to allow, applies configured rules, and enables UFW. Review the effective policy and ensure an independent recovery path before applying firewall changes remotely. Set firewall policy deliberately in the ignored local host configuration; the tracked example leaves UFW configuration empty.

### UFW reverse sync

Run `python3 scripts/sync-ufw.py` to preview and add `--write` to import additional manually configured allow/deny rules into the local inventory. The read-only command `sudo ufw show added` works with configured user rules, including when the firewall is inactive. The tool does not change the live firewall or default policies. It excludes matching literal rules from all actual `group_data/*.py` files (not examples), repository-managed UFW application profiles, and incoming Samba allow rules (TCP 139/445, UDP 137/138 and Samba profiles), regardless of configured networks. This includes port lists and ranges overlapping those services. Explicit deny rules and outgoing allowances remain eligible; existing inventory rules are not removed. This conservative scan can exclude a rule configured for another host. Dynamic firewall mappings cannot be safely evaluated and cause an error. Existing rules, comments and configuration are preserved; generated custom rule names are stable. Unsupported commands (including limit, reject and routed rules) are counted and skipped. By default no rules are removed from inventory; an actionable warning reports the number of potentially obsolete rules and recommends `--remove`, even with `--no-verbose`. If discovery is ambiguous, additive mode warns that obsolete rules could not be determined. Pass `--remove` to preview removal of obsolete rules from the selected inventory only; combine with `--write` to apply. Existing Samba allowances are preserved, and malformed or unsupported firewall discovery aborts removal mode. No live firewall rules or other inventory files are modified. Use `--remove` only when the selected inventory represents the current host. Review imported policy and group-data precedence before deployment: synchronization does not reproduce overall firewall rule priority on another host. Use the existing shared `--target`, `--inventory` and `--dry-run` options.


### TimeTagger Firefox compatibility

For [upstream issue #640](https://github.com/almarklein/timetagger/issues/640), opt in with `docker.timetagger.rfp_compatibility = True` in the existing TimeTagger mapping. The default is off. The patch keeps canvas geometry in CSS pixels, binds the login form on DOMContentLoaded instead of waiting for all page resources, and reports login request or browser storage errors without logging credentials. It does not change browser fingerprinting settings, timezone, token handling, API authorization or IndexedDB behavior.

The official image remains unchanged; a read-only mounted launcher patches the container-local Python/Markdown sources before TimeTagger compiles assets on startup. The existing service-worker content hash changes with the modified assets. Repeated starts accept already-patched sources; incompatible upstream source changes stop the opted-in container with an explicit error. Turn the flag off and redeploy to restore the normal upstream startup. The database and existing credentials are preserved. No container needs to be woken solely to apply the patch.

This is an experimental mitigation reviewed against upstream v26.1.3, not a confirmed browser fix. After deployment, test the login button and Enter key, then try the sandbox and the normal app with RFP still enabled. Resize the window and test canvas buttons, dragging and dialogs. Check the browser console for initialization errors, and the container logs for `TimeTagger RFP compatibility active`. If an existing tab still uses old assets, close and reopen it after the service worker updates; do not clear unsynced local data just to refresh the patch.

For non-sensitive browser diagnostics, run the following in the affected page's developer console. It does not read tokens, credentials or stored records:

```javascript
(() => {
    const node = document.querySelector("#canvas");
    const box = node?.getBoundingClientRect();
    console.log({
        ready: document.readyState,
        toolsLoaded: typeof window.tools !== "undefined",
        appInitialized: Boolean(window.canvas),
        cssWidth: box?.width,
        cssHeight: box?.height,
        logicalWidth: window.canvas?.w,
        logicalHeight: window.canvas?.h,
        pixelRatio: window.devicePixelRatio,
        loginFormPresent: Boolean(document.querySelector("#submit_up")?.form),
        serviceWorkerAvailable: "serviceWorker" in navigator
    });
})();
```

If it still fails, report the first relevant console error and whether login, sandbox and authenticated app are affected. Review console output before sharing; do not include authentication request bodies, tokens or records.


## Secrets-dependent configuration

The following features combine host data with encrypted secrets:

- WireGuard requires `wireguard_config` plus matching `secrets.wireguard` entries.
- Caddy's Dehydrated DNS-01 certificate workflow requires `secrets.dehydrated.hetzner_api_token` when Docker and `caddy_config` enable the Caddy task.
- Optional `git_settings` is a mapping of Git keys to strings, for example `{"user.name": "Example User", "alias.st": "status --short"}`. Supported scalar preferences cover user identity, default branch, pull/push behavior, fetch pruning, selected core/diff/merge/rebase options, rerere, commit verbosity and color. Ordinary aliases are restricted to recognized Git commands; shell aliases, credential settings and includes are excluded. The existing repository Git configuration remains the baseline and selected preferences are appended to override its defaults. The task still manages the complete `~/.gitconfig`; manually maintained settings not represented by the baseline or inventory are not preserved. Preview safe additions with `python3 scripts/sync-git.py` before deploying. It reads only the regular `~/.gitconfig`, without resolving includes; repeated keys are skipped.
- Git credentials are deployed only when `secrets.git_credentials` is present.
- SSH key generation can use `secrets.ssh` passphrases.
- Huginn requires `secrets.docker.huginn` for PostgreSQL, application session, seed login and invitation code credentials.
- Miniflux uses `secrets.docker.miniflux` for administrator and PostgreSQL credentials.
- Paperless-ngx requires `secrets.docker.paperless.postgres_password` and `secret_key`.
- Firefly III requires database credentials, `app_key` and a 32-character `cron_token` under `secrets.docker.firefly-iii`.
- Snipe-IT requires database credentials and a persistent Laravel `app_key` under `secrets.docker.snipe-it`.
- Linkwarden requires PostgreSQL, NextAuth and Meilisearch secrets under `secrets.docker.linkwarden`. The bookmark synchronizer reuses `secrets.docker.homepage.environment.HOMEPAGE_VAR_LINKWARDEN_API_KEY`, the same bearer token already supplied to Homepage’s Linkwarden widget; no separate token is required.
  See the [Linkwarden sync commands](command-reference.md#linkwarden-bookmarks) for preview and write modes.
- Homepage can receive widget API keys through `secrets.docker.homepage.environment`, which override matching host-data environment defaults.
- Vaultwarden optionally uses `secrets.docker.vaultwarden.admin_token` for its Argon2 PHC admin-token hash.

The absence of `secrets.json.gpg` does not stop the whole deployment; `common.initialize()` sets an empty secrets dictionary. See [Secrets management](secrets.md) for the supported structure.

## Complete feature index

For the full list of optional task gates, workstation subfeatures, Docker applications, helper modules and configuration-key families, see the [Complete feature and configuration reference](feature-reference.md). It is maintained alongside deploy.py and the task-module inventory.

## Adding a host

See [local and remote inventory examples](configuration-examples.md#local-and-remote-inventory) for a complete inventory snippet.

1. Add a target entry to `_all_hosts` in `inventory.py`.
2. Add its name to `disabled_hosts` until it is ready, if you want to prevent accidental selection through `production`.
3. Create `group_data/<host>.py` with only the settings needed by that host.
4. Verify SSH and privilege escalation.
5. Run a dry deployment with a host limit and review every proposed operation.


## SSH client configuration

Set `ssh_config` to a mapping of OpenSSH `Host` patterns to configuration lines. The `tasks/ssh_config.py` task renders these entries into the configured user's `~/.ssh/config`.

The generated file begins with a hardened `Host *` baseline that applies to all destinations:

- `HashKnownHosts yes` hashes hostnames in `known_hosts`.
- `StrictHostKeyChecking accept-new` accepts and records new host keys, but rejects changed keys.
- `UpdateHostKeys yes` allows OpenSSH to learn additional host keys after a trusted connection.
- `PubkeyAuthentication yes` and `IdentitiesOnly yes` prefer explicitly configured public-key identities.
- `ForwardAgent no`, `ForwardX11 no`, `PermitLocalCommand no` and `ClearAllForwardings yes` disable common forwarding and local-command features.
- `ConnectTimeout 15`, `ServerAliveInterval 60` and `ServerAliveCountMax 3` bound connection setup and detect unresponsive peers.

The baseline is intentionally rendered before custom host entries. OpenSSH uses the first obtained value for most options, so later entries cannot override these baseline values. Other per-host settings remain available:

```python
ssh_config = {
    "github.com": """
  HostName github.com
  IdentityFile ~/.ssh/id_github
  User git
    """,
    "192.0.2.*": """
  User deploy
  Port 2222
    """,
}
```

When connecting to a new host, verify its fingerprint through a trusted channel where practical. `accept-new` protects against changed keys, but the first connection still relies on trusting the key presented at that time.

### Consolidated Docker endpoints

Set the application's `domain` and HTTP `port` in its Docker entry. Hostnames, Caddy reverse proxies and Dehydrated discovery are generated automatically; Sablier is enabled per service by default when the global provider is enabled (MDMesh is always running). No fallback application domains are published automatically.

```python
docker = {
    "miniflux": {
        "domain": "rss.example.com",  # Public hostname.
        "port": 8016,  # Published HTTP port.
        "caddy": {"encode": "gzip"},  # Optional directive overrides.
    },
}
hostnames = {"192.168.42.1": ["router.example.com"]}  # Manual non-Docker mappings.
caddy_config = {}  # Manual non-Docker routes.
```

Set `hostname`, `caddy` or `dehydrated` to `False` independently; set `sablier: {"enabled": False}` for always-running services. Use `docker_caddy_defaults` for shared directives, and `caddy_replace: True` with a custom Caddy dictionary for full replacement. Firefly III supports `fints_domain`, `fints_port` and corresponding `fints_hostname`, `fints_caddy`, `fints_dehydrated` overrides. Its opt-in `fints_bank_sync` setting is `"off"` (default), `"booked"` (preview provisional entries) or `"effective"` (import provisional entries); both enabled modes use the reported provisional net amount directly as the final balance, as supplied by ING; see [Firefly III in Docker services](docker.md) for bank snapshot and ledger behavior. AdGuard Home uses `web_port`; WG-Easy uses `ui_port`. Certificate discovery respects the existing zone allowlist and blacklist.

**Migration:** copy existing Docker domains and published ports into their service entries; move custom Caddy directives into the corresponding `caddy` dictionaries, then remove duplicate Docker domains from manual `hostnames` and `caddy_config`. Keep unrelated entries. Back up your ignored inventory and review a dry run before deployment. Existing persistent container data and certificate files are not deleted.

### Failure notifications

Define named channels in host inventory, for example:

```python
failure_notifications = {
    'backup': {'backend': 'ntfy'},
    'storage': {'backend': 'webhook'},
}
```

For each channel, put its complete HTTPS `url` (including a private ntfy topic or webhook path) and optional bearer `token` in the encrypted vault under `notification_secrets.<channel>`. No endpoint or token belongs in inventory. Set the backup `failure_unit` or storage check's `failure_unit` to `pyinfra-notify@backup.service` or `pyinfra-notify@storage.service` respectively. The system task installs the root-owned private configuration and notification template without enabling or starting the template or contacting any endpoint. A webhook receives JSON with the source, channel, hostname and failure status; ntfy receives a short text message. No logs, disk details or backup metadata are sent. TLS verification is required; redirects and ambient proxies are disabled. Delivery failures are reported in the journal. An existing mail or other notification unit can still be selected instead.

To test delivery deliberately, run `sudo systemctl start pyinfra-notify@backup.service` after deployment (this sends a notification). Omitting a previously provisioned channel preserves it; remove references from failure units before manually retiring unused channels. No automatic retries or delivery guarantee are provided.

### Storage health monitoring

Preview selected generated monitoring policies with `python3 scripts/sync-storage.py --storage-check NAME` (repeat per named check). It reads the matching `pyinfra-storage-health-NAME.service` and `.timer` under `/etc/systemd/system` or an explicit `--storage-unit-dir DIR` and validates both against the generated policy. It imports stable whole-disk by-id paths, device type, interval and optional failure handler only; review device identity and handler before deployment. Existing declarations, including disabled checks, take precedence. New storage configuration starts disabled; no SMART query, service activation, credential import or runtime status inference. Add `--write` after review; both selection flags are forwarded by `sync-all.py` and the default destination is workstation inventory.

In the existing `storage` dictionary, use `health_checks` to configure periodic SMART/NVMe health checks independently of the distribution's smartd configuration. Select whole disks using stable identifiers from `/dev/disk/by-id/` (not partitions).

```python
storage = {
    "enabled": True,  # Install storage monitoring tools.
    "smartd": False,  # Leave existing smartd service state unchanged.
    "health_checks": {
        "archive": {  # Stable name for this monitored drive.
            "device": "/dev/disk/by-id/ata-EXAMPLE",  # Replace with the reviewed whole-disk identifier.
            "type": "auto",  # auto, ata, sat, scsi or nvme.
            "interval_minutes": 60,  # Check every 5–10080 minutes; default 60.
            "failure_unit": "storage-alert.service",  # Optional existing systemd notification service.
        },
    },
}
```

Each check has its own root-owned service and timer; only timers start during deployment (first check after five minutes). The read-only smartctl health query can wake sleeping disks; no self-tests, firmware changes, formatting or repair are performed. The checker distinguishes a confirmed healthy verdict, reported drive trouble, and an unavailable or inconclusive result. Both failure kinds cause a failed unit and optional OnFailure notification. The journal contains generic status, not raw SMART output. A health verdict is not a full diagnostic or prediction of all failures. Review overlapping smartd polling if both are enabled. Use the integrated [failure notifications](#failure-notifications) or an existing notification service; omission reports failures through systemd/journal only. Set a previously configured name to False to disable its managed timer before removing the declaration or disabling storage. Omission leaves existing timers unchanged. No unmanaged smartd files are modified.

### Scheduled Restic jobs and restore verification

After initializing or verifying the repository and manually testing a backup, optionally set `backup["schedule"]` to a mapping with keys `backup`, `maintenance`, `verify-restore`, `freshness` and `config-backup`. Each accepts hourly, daily, weekly, monthly, or a calendar such as `*-*-* 02:30:00` or `Sun *-*-* 04:00:00`. Set a previously configured entry to `False` and deploy while the Restic feature is enabled to disable its managed timer. Omitted entries leave existing timers alone. Stop managed timers before disabling the backup feature or switching backends. Units are named `pyinfra-restic-<username>-<action>.service/.timer`; the system timers invoke the wrapper as the configured user and serialize scheduled jobs with a lock. No service is directly started during deployment. Timers are enabled and started, and can trigger when due; `schedule_persistent: True` also catches up missed runs (may run immediately). Default false. No scheduled retention or pruning is performed.

Choose one or more small, known regular sample files under your configured source paths via `restore_verify_paths`. The wrapper command `~/.config/pyinfra-restic/run verify-restore` restores the latest matching host/source snapshot into a private temporary directory, uses Restic's verification mode, requires every requested file to exist and be regular, and removes only that temporary restore directory afterward. It never restores over live files. Missing samples and Restic errors fail the check. Sample restores are not a complete disaster-recovery test; periodically test full recovery separately.

Set `backup["freshness_max_age_hours"] = 36` (integer 1–8760) and `backup["schedule"]["freshness"] = "daily"` to detect missing or stale backups independently of the backup timer. The manual command `~/.config/pyinfra-restic/run freshness` queries actual repository snapshot metadata, checks the exact current hostname and configured source set, and fails if no matching non-future snapshot is recent enough. It does not restore, delete, or create snapshots. Repository access errors fail separately, and no snapshot metadata or credential values are printed by the check. It requires Python 3 and repository access; remote metadata queries may be slow (10-minute timeout). For alerts, set `backup["failure_unit"]` to an existing administrator-configured systemd service (not a Restic job), which is triggered by failures of the managed scheduled jobs, including freshness. Without it, failures remain visible in systemd and the journal. Use the integrated [failure notifications](#failure-notifications) or configure and test an existing notification service separately; no mail service is installed.

### Configuration-only backup to Proton Drive

With an enabled, initialized Restic Proton Drive repository, add the following options to the existing host-specific `backup` mapping. Use the actual toolkit checkout path on the backup target and list only configuration you intend to archive.

```python
backup["configuration_sources"] = [
    f"{homedir}/pyinfra-toolkit/group_data",
    f"{homedir}/pyinfra-toolkit/inventory.py",
    f"{homedir}/pyinfra-toolkit/secrets.json.gpg",
]
backup.setdefault("schedule", {})["config-backup"] = "daily"
```

The configuration job uses the same encrypted Restic repository, existing credentials, exclusion patterns and scheduled-job lock, but takes separate snapshots tagged `pyinfra-configuration` from only the selected paths. It can run without the ordinary backup timer; set that timer to `False` if not wanted. Existing schedules are unchanged unless explicitly configured. Paths must be literal, absolute, distinct from ordinary backup source paths and must not overlap the generated Restic or rclone credential directories. Do not select a whole checkout containing a decrypted vault, private keys or unrelated files. Include only files and directories needed for recovery; the encrypted vault must already exist and its decryption passphrase must be recoverable independently. The backup runs as the configured user and fails for missing, unreadable or directly symlinked sources. Shared exclusions also apply to this job; review them.

For initial setup, omit the schedule assignment, deploy the source configuration, and test before adding the daily timer and redeploying:

```bash
~/.config/pyinfra-restic/run config-backup --dry-run
~/.config/pyinfra-restic/run config-backup
~/.config/pyinfra-restic/run snapshots --tag pyinfra-configuration
```

The timer is named `pyinfra-restic-<username>-config-backup.timer`. To stop it, set `backup["schedule"]["config-backup"] = False` and deploy before removing its source list or switching backends. No automatic snapshot removal, initialization or pruning is added. Ordinary backup retention and freshness continue to use ordinary source paths; review tagged snapshots separately and restore into a temporary directory before relying on them. The recorded job health report includes the configuration backup service outcome when scheduled.

### Flatpak remotes and overrides

The Flatpak task manages the invoking user's installation. `flatpak_remotes` maps remote names to `url` (HTTPS repository endpoint, not a .flatpakrepo descriptor) and `gpg_key_file` (an existing reviewed public GPG key on the target). New remotes are added with signature verification enabled. Existing conflicting URLs or unsigned definitions are refused; keys of existing remotes are not replaced or verified against the supplied file. No remote is removed. For packages from a newly added remote, explicitly set `flatpak_package_remotes` to map application/runtime IDs to the remote name; otherwise existing remote discovery is used, preferring Flathub. The key must already exist and be readable to the invoking user.

```python
flatpak_overrides = {
    "org.example.App": {
        "shared": {"network": False},
        "sockets": {"wayland": True, "x11": False},
        "devices": {"dri": True},
        "filesystems": {"xdg-download:ro": True},
    },
}
```

Only explicit user overrides are compared and applied, not the application manifest's default permissions. Supported groups are shared (network, ipc), sockets (x11, wayland, fallback-x11, pulseaudio, system-bus, session-bus, ssh-auth, pcsc, cups, gpg-agent), devices (dri, all, kvm, shm), and portable filesystem identifiers (home, host, host-os, host-etc, xdg directories and home-relative paths). Filesystem grants may include :ro or :create; :rw is the default. False denies the named permission. Omitted entries and unrelated override sections are preserved. Grants can weaken sandbox isolation; review them before deployment. Restart applications manually if necessary. Global overrides, arbitrary D-Bus rules and environment variables are not managed.

`python3 scripts/sync-flatpak.py --sync-overrides` previews supported explicit overrides of installed user applications. Use repeatable `--remote-key NAME /path/to/reviewed-public-key.gpg` to import selected existing signed remotes with the provided public key path. This does not export trust keys, credentials or runtime state. Both options are forwarded by sync-all; existing declarations are preserved. See the [Flatpak command reference](https://docs.flatpak.org/en/latest/flatpak-command-reference.html).

### CUPS printing preferences

When `peripherals.enabled` and `peripherals.printing` are true, optional `peripherals.cups` manages selected IPP Everywhere queues and explicit user defaults. CUPS installation and service startup precede queue checks in the same deployment. Dry runs list potential queue/user changes without querying a possibly absent service; execution checks current state before each mutation and skips unchanged preferences. New queues use driverless IPP Everywhere and are enabled for printing; an existing queue with a different endpoint is refused, never redirected. Neither existing queues nor jobs are removed. Options are applied as the configured user using `lpoptions`, not system-wide. Example:

```python
peripherals = {
    "enabled": True,  # Enable peripheral support.
    "printing": True,  # Enable local CUPS.
    "cups": {  # Explicit reviewed printing preferences.
        "queues": {"office": "ipps://printer.example/ipp/print"},  # Driverless endpoint without credentials.
        "default": "office",  # Optional user default printer.
        "options": {"office": {"media": "A4", "sides": "two-sided-long-edge"}},  # Optional supported options.
    },
}
```

Supported options: `media`, `sides`, `print-color-mode`, `print-quality`, `orientation-requested`, and `number-up`, with portable values validated before deployment. Use `scripts/sync-cups.py --queue office --user-options` to preview additive discovery (default workstation inventory). It imports only explicitly selected endpoints and supported user defaults, never credentials, PPDs, job state or arbitrary printer settings. For `sync-all.py`, use `--printer-queue` and `--printer-user-options`. Do not assume every discovered IPP queue uses IPP Everywhere; review compatibility before importing.

### SANE scanner preferences

With `peripherals.enabled` and `peripherals.scanning` enabled, optional `peripherals.scanner` adds reviewed client hosts and backend names and sets an explicit connection timeout. Example:

```python
peripherals = {
    "enabled": True,  # Enable peripheral support.
    "scanning": True,  # Install local scanner support.
    "scanner": {
        "hosts": ["scanner.example"],  # SANE network servers; plain IPv4 or hostname.
        "backends": ["net", "airscan"],  # Add enabled client backends.
        "connect_timeout": 10,  # Optional SANE net connection timeout (1–120 seconds).
    },
}
```

Supported backend names: net, airscan, escl, pixma, epson2, epsonds and hpaio. Airscan installs the distribution package; other hardware-specific driver packages must already be available. Network settings enable net automatically. Existing unrelated entries and comments are preserved; absent selections do not remove hosts or disable backends. No scanner server, firewall rule, credentials or scan jobs are configured. SANE network traffic may be unencrypted; use trusted networks only.

Preview reviewed settings with `python3 scripts/sync-scanners.py --scanner-net-file /etc/sane.d/net.conf --scanner-backend-file /etc/sane.d/dll.conf` and optionally `--discover-scanners` to explicitly probe devices using scanimage -L as the desktop user. The probe may contact configured network scanners, but saves no transient device identifiers or raw output. All flags work with sync-all; default inventory is workstation. See [sane-net](https://www.sane-project.org/man/sane-net.5.html).

### Custom desktop launchers

With `desktop.enabled: True`, optional `desktop.launchers` maps reviewed filenames ending in `.desktop` to complete application entry definitions under the configured user's `~/.local/share/applications/`. Standard paths are used; custom XDG_DATA_HOME is not managed.

```python
desktop = {
    "enabled": True,  # Enable desktop integration.
    "launchers": {  # Optional user application entries.
        "example-editor.desktop": {  # Local filename, not a path.
            "Name": "Example editor",  # Visible application name.
            "Exec": "editor %F",  # Reviewed command; replace with your installed application.
            "Icon": "accessories-text-editor",  # Optional icon name or path.
            "Terminal": "false",  # Desktop Entry boolean string.
        },
    },
}
```

`Name` and `Exec` are required; `Type` defaults to Application. Supported optional fields: GenericName, Comment, TryExec, Icon, Path, Terminal, NoDisplay, StartupNotify, StartupWMClass, Categories, MimeType, Keywords, OnlyShowIn, NotShowIn and localized Name/GenericName/Comment/Keywords. All values are literal Desktop Entry strings (including booleans true/false and semicolon-separated lists). Complex desktop actions, additional sections, DBus activation and arbitrary vendor-specific fields are not imported or managed. The launcher setting does not execute commands, install their applications or create autostart entries. Review all commands and exclude credentials.

New files are marked as managed; existing equivalent unmanaged files are left untouched and conflicting unmanaged files are refused. Managed definitions are replaced only on semantic drift; omitted launcher IDs are never removed. Updates run as the configured user, preserve existing mode/group and refuse symlinks, nonregular files and unsafe directories. No session reload is forced.

Preview selected regular user launchers with `python3 scripts/sync-desktop.py --launcher example-editor.desktop` (repeatable), then add `--write` after review. Existing declarations take precedence; unsupported entries and detected credentials are refused. Combined sync forwards repeatable `--desktop-launcher ID.desktop` to the desktop collector. MIME and user-directory discovery continues as before.

### Desktop autostart

With `desktop.enabled: True`, optional `desktop.autostart` manages reviewed entries in the configured user's `~/.config/autostart/`. Standard XDG paths are used; custom XDG_CONFIG_HOME is not managed. Applications must already be installed.

```python
desktop = {
    "enabled": True,  # Enable desktop integration.
    "autostart": {  # Explicitly reviewed login-time entries.
        "example.desktop": {"Name": "Example", "Exec": "example-app"},  # Start at login.
        "unwanted.desktop": {"Hidden": "true"},  # Mask the same system-wide entry.
    },
}
```

The supported launcher fields above also apply to autostart, plus `Hidden` (literal `"true"` or `"false"`). A mask may contain only `Hidden: "true"` and optional `Type: "Application"`; other entries require Name and Exec. OnlyShowIn and NotShowIn cannot be combined. A user mask suppresses a same-named system-wide autostart entry according to the [XDG autostart specification](https://specifications.freedesktop.org/autostart/latest/). The toolkit does not modify system-wide files, execute commands, stop applications or reload sessions. Effects depend on desktop support and take place at a subsequent login. Review commands and masks carefully; do not mask security or session components.

Existing equivalent files are preserved, conflicting unmanaged files are refused, and omitted entries are never removed. Updates run as the user, preserve mode/group and refuse unsafe paths. To undo a managed mask, configure a complete reviewed replacement entry or manually remove the mask after removing its inventory declaration.

Preview explicit user entries with `python3 scripts/sync-desktop.py --autostart example.desktop`, repeating the flag as needed. Add `--write` after review; imports preserve existing declarations and enabled state and never automatically import system-wide startup entries. Unsupported fields and detected credentials are refused. Combined sync forwards `--desktop-autostart ID.desktop`.

### Tmux preferences

When `tmux` is enabled, optional `tmux_settings` overrides selected literal options through a dedicated `~/.config/tmux/90-pyinfra-toolkit.conf` fragment sourced at the end of the managed `~/.tmux.conf`.

```python
tmux_settings = {
    "mouse": True,  # Enable mouse interaction.
    "base-index": 1,  # First window number.
    "pane-base-index": 1,  # First pane number.
    "pane-border-status": "top",  # Pane border status position.
    "history-limit": 50000,  # Scrollback lines per new pane.
    "escape-time": 10,  # Escape key timeout in milliseconds.
    "status-position": "bottom",  # Main status line placement.
    "renumber-windows": True,  # Close gaps in window numbering.
    "focus-events": True,  # Forward focus events to applications.
}
```

All keys are optional. Boolean values must be Python booleans. Indexes and history-limit accept integers from 0 to 1000000; escape-time accepts 0 to 10000 milliseconds. Pane-border-status accepts off/top/bottom and status-position accepts top/bottom. See the [tmux manual](https://man7.org/linux/man-pages/man1/tmux.1.html) for option semantics. Other commands, key bindings, plugins and shell expressions are not imported through this mapping.

Omitting individual options preserves the toolkit's original configuration or tmux defaults for those options. Omitting or emptying the entire mapping restores the original main configuration without sourcing the fragment; the old fragment is retained on disk. Subsequent changes to a nonempty fragment do not trigger plugin installation or updates unless the main configuration or packages also change. No active server is reloaded or started by the preference management; settings take effect the next time tmux reads its configuration. Plugins or later interactive changes can still override options.

Preview with `python3 scripts/sync-shell.py --tmux-file ~/.config/tmux/90-pyinfra-toolkit.conf` (repeatable), then add `--write` after review. Select regular user-owned files containing only supported literal set commands and comments, not a complete arbitrary tmux configuration. Existing values win; duplicate or conflicting selected options are refused, no live server is queried, and tmux is never enabled by sync. Combined sync forwards `--tmux-file PATH`.

### Shell preferences

When `zsh` is enabled, optional `shell_preferences` declares three mappings: `aliases` (name to command), `functions` (name to reviewed Zsh function body) and `environment` (name to literal string). They are rendered at the end of the existing managed .zshrc, after imports. No shell is started during deployment or synchronization. The generated .zshrc remains fully managed; omit the mapping to retain the previous template behavior. Functions execute only when invoked. Do not include credentials or machine-generated session variables. PATH and dynamic shell environment expressions are deliberately excluded; use the existing reviewed imports for those.

```python
shell_preferences = {
    "aliases": {"ll": "ls -lah"},  # Reviewed alias commands.
    "functions": {"mkcd": 'mkdir -p -- "$1" && cd -- "$1"'},  # Reviewed function bodies.
    "environment": {"PAGER": "less"},  # Literal environment values.
}
```

Preview with `python3 scripts/sync-shell.py --shell-file ~/.config/my-reviewed-shell.zsh`, then repeat with `--write`. Select files containing only simple literal alias/export assignments and simple function definitions. Complex, dynamic or ambiguous definitions require manual review; no live shell environment is imported. Combined sync forwards repeatable `--shell-file PATH`. Existing declarations are retained.

### Importing TLP policy

Run `python3 scripts/sync-power.py --tlp-file /etc/tlp.conf` to preview supported literal TLP settings, optionally adding reviewed drop-ins in precedence order. Existing inventory values take precedence. Each selected file must contain complete valid charge-threshold pairs. No dynamic shell configuration, device state or unsupported settings are imported. Existing inventory must already select `power.manager = "tlp"`; the collector never switches managers or enables the task. New declarations start disabled. Combined sync forwards repeatable `--tlp-file PATH`; the default destination is workstation inventory. Add `--write` after review.

### GTK application preferences

Use `portable_preferences["gtk3"]` and `portable_preferences["gtk4"]` for selected application appearance and interaction settings in the standard user settings.ini files. See [portable preferences](system.md#portable-audio-security-and-desktop-preferences) for supported fields. Preview with `python3 scripts/sync-preferences.py --preference-file gtk3 ~/.config/gtk-3.0/settings.ini` (use gtk4 and the matching file for GTK 4); existing inventory values take precedence. No live desktop settings or CSS are changed.

### KDE Connect preferences

Use `portable_preferences["kdeconnect"]` to manage the local device name and explicit discovery addresses in the existing user's KDE Connect configuration. Example: `{"General.name": "Workstation", "General.customDevices": "192.0.2.10, 192.0.2.11"}`. Addresses are a Qt INI string list separated by comma and space, using simple hostnames or IP literals. Pairing, trusted-device records, certificates, private keys, provider security settings and plugin data are never copied. Set up pairing normally in KDE Connect. Close KDE Connect before modifying the configuration and restart it manually afterwards. Use `python3 scripts/sync-preferences.py --preference-file kdeconnect ~/.config/kdeconnect/config` for preview-first discovery. Existing inventory values take precedence.

Optional `portable_preferences["kdeconnect_plugins"]` manages explicit enable/disable flags for existing paired devices by their saved device ID, for example `{"0123456789abcdef0123456789abcdef": {"kdeconnect_battery": True, "kdeconnect_clipboard": False}}`. Supported plugin IDs: kdeconnect_battery, kdeconnect_ping, kdeconnect_findmyphone, kdeconnect_notifications, kdeconnect_mpriscontrol and kdeconnect_clipboard. Use only plugins supported by the installed version and review information sharing (particularly clipboard and notifications). The toolkit requires a matching existing trusted-device registry entry and configuration directory, creates or merges only that device’s config file, and never modifies pairing, certificates, keys, or the registry. Stop KDE Connect before deployment and restart manually. Preview an explicitly selected saved file with `python3 scripts/sync-preferences.py --preference-file kdeconnect_plugins ~/.config/kdeconnect/DEVICE_ID/config`; sync-all forwards the same flag. Existing declarations take precedence. Commands, remote input and file-access rules remain manual.

Optional `portable_preferences["kdeconnect_plugin_settings"]` maps an existing paired device ID to plugin IDs and selected typed settings in `~/.config/kdeconnect/DEVICE_ID/PLUGIN/config`. Supported QSettings `[General]` options are `kdeconnect_clipboard`: `autoShare`, `sendPassword` (booleans), `maxClipboardFileSizeMB` (integer 0–1000000); and `kdeconnect_sendnotifications`: `generalPersistent`, `generalIncludeBody`, `generalSynchronizeIcons` (booleans), `generalUrgency` (0–2). Use only options supported by your installed KDE Connect version. These are explicit privacy controls; enabling password or notification body sharing can disclose sensitive data. Omitted values remain untouched. Existing paired device and trusted registry entries are required, and no devices are contacted. Stop KDE Connect before deployment or discovery. Preview individual files with `python3 scripts/sync-preferences.py --preference-file kdeconnect_plugin_settings ~/.config/kdeconnect/DEVICE_ID/kdeconnect_clipboard/config` (repeat per plugin, also through sync-all). Selected settings are imported without certificates, private keys or unrelated plugin data; qualified or duplicate directives require manual review.

### Paired Bluetooth device preferences

Use `portable_preferences["bluetooth_devices"]` to select existing paired devices by their uppercase adapter and device Bluetooth addresses, independently of transient hci numbering. For example:

```python
portable_preferences["bluetooth_devices"] = {
    "AA:BB:CC:DD:EE:01": {"AA:BB:CC:DD:EE:02": {"Alias": "Work keyboard", "Trusted": False}},
}
```

Only `Alias` (reviewed portable name) and `Trusted` (explicit boolean) are supported. Enabling trust grants BlueZ's trusted-device privileges; review carefully. This uses the running BlueZ system D-Bus service and refuses absent, ambiguous or unpaired devices. No daemon is started, no discovery scan or connection is initiated, and no pairing keys are read. The device must be paired manually first. Preview discovery with `python3 scripts/sync-preferences.py --bluetooth-device AA:BB:CC:DD:EE:01 AA:BB:CC:DD:EE:02`; the same selection is forwarded by sync-all. Close other device-management tools while deploying.

### Reviewed GRUB configuration staging

For systems already using the Debian/Ubuntu GRUB default configuration, opt in with `portable_preferences["grub"] = {"timeout": 5, "timeout_style": "menu", "kernel_arguments": ["quiet"]}`. Supported options are a menu timeout of 1–120 seconds, menu or countdown style, and additive `quiet` / `splash` kernel arguments only. Existing unrelated arguments are preserved. The task requires an existing regular `/etc/default/grub` and `/etc/default/grub.d` directory and manages only its marked `90-pyinfra-toolkit.cfg` fragment. It refuses an unmarked conflicting file.

This is staging only: it does not install a bootloader, change firmware entries, run update-grub, regenerate initramfs, change the live kernel or reboot. Review the complete effective GRUB configuration and ensure recovery access before manually regenerating boot configuration on the target with the distribution's supported procedure. Other fragments may override these values. Preview importing the exact generated fragment via `python3 scripts/sync-preferences.py --preference-file grub /etc/default/grub.d/90-pyinfra-toolkit.cfg`; arbitrary shell configuration is never evaluated or imported. UKIs and unrestricted kernel arguments remain outside this policy. For existing systemd-boot installations, see [systemd-boot policy](system.md#systemd-boot-policy).

### Non-secret rclone remote definitions

Use `portable_preferences["rclone"]` for explicitly selected non-secret rclone remotes in the configured user's standard `~/.config/rclone/rclone.conf`. It can create or update credential-free alias and local definitions, for example `{"archive": {"type": "alias", "remote": "/mnt/archive"}}`. For public read-only HTTPS sources, opt in to creating an absent HTTP remote with `{"public": {"type": "http", "url": "https://example.test/public/", "create": True}}`. This flag is inventory-only, is never discovered automatically, and cannot redirect an existing remote. For existing SFTP, WebDAV, HTTP, S3, Drive and crypt remotes, supported non-secret fields are checked without changing authenticated endpoints or credentials. Except for explicitly opted-in public HTTP creation, create external remotes normally with rclone first; missing/mismatched definitions fail safely. The existing Proton Drive backup seeding remains separate. Encrypted configuration files and unsupported backends require manual management. No remote is deleted, and the task does not run rclone or access remote data. New configuration files use private permissions.

Preview with `python3 scripts/sync-preferences.py --preference-file rclone ~/.config/rclone/rclone.conf` and review before adding `--write`. Only known backend types and allowlisted non-secret options are imported; tokens, passwords and other unknown fields are excluded. Existing inventory values take precedence. Review imported remote paths and names; they may be host-specific.

### Vault-backed rclone crypt remotes

Opt in using `rclone_crypt = {"remotes": {"archive": {"remote": "storage:archive"}}, "encrypted": True, "config_file": "crypt.conf"}`.
The backing remote must already exist in the selected file, or specify an absolute local path. Set `program` to the installed rclone binary (default `/usr/bin/rclone`); OpenSSL is required. Whole-file encryption additionally requires rclone with `config encryption set/remove` support and a private staging directory on tmpfs. Set raw `password` and optional `password2` under `rclone_crypt_secrets.remotes.archive` in the encrypted vault, and `config_password` for whole-file encryption. The default file is the user's `~/.config/rclone/rclone.conf`. Use a separate basename with plaintext-only provisioning. Existing definitions and passwords must match; no key rotation, remote data access, deletion or automatic plaintext-to-encrypted migration occurs. Existing private files must be owned by the configured user and inaccessible to group and other users. Do not edit the configuration concurrently.

### COSMIC saved display layouts

`cosmic.display_layouts` is an optional list of explicitly reviewed hardware-specific RON output groups. Each entry contains `outputs` (the saved list of connector/make/model records) and `settings` (the corresponding output mode, position, scale, transform and enablement records). The task uses the standard `~/.local/state/cosmic-comp/outputs.ron` path. It updates only matching previously saved groups, retains other layouts byte-for-byte, rejects unknown hardware or unsupported/malformed fields, and requires at least one enabled display per group. It never issues live display commands. Normally configure the hardware in COSMIC first, log out before applying changed layouts, then log back in. For a fresh installation with no saved state file, optionally set `cosmic.display_seed_edids` to a host-local mapping from each connector name (such as `DP-1`) to its previously reviewed lowercase SHA256 EDID digest. Exactly one previously saved output group must be declared. Read fingerprints on the known working machine using `sha256sum /sys/class/drm/card*-*/edid` for connected connectors; check `status` and `modes` in the same directories. The seed requires an exact match of all connected DRM connectors, EDID fingerprints and advertised resolutions, refuses missing or ambiguous hardware, and never starts the compositor or overwrites an existing file. Refresh rate and other settings must come from the previously tested layout; sysfs does not independently confirm refresh rates. The flag is not imported automatically. Existing state files still use the matching-group update behavior. Use host-local inventory rather than sharing a hardware layout across machines; custom XDG state directories are not supported.

Preview saved layouts with `python3 scripts/sync-cosmic.py --target local --display-file ~/.local/state/cosmic-comp/outputs.ron` (or an explicit inventory path containing the cosmic mapping). Existing selected display groups take precedence; review the saved snapshot before using `--write`. Combined sync forwards `--cosmic-display-file PATH` and requires an explicit local target or inventory. Do not duplicate the top-level cosmic key across applicable inventories.

Additional `cosmic.window_management` options are `active_hint` and `cursor_shake_to_find` (booleans), `focus_follows_cursor_delay` (0–10000 ms), `decoration_preference` (ClientSide or ServerSide) and `activation_policy` (Focus, FocusIfActiveWorkspace or Urgent). They are optional and synchronized from their known compositor v1 keys. Use only settings supported by the installed COSMIC version.

### VSCodium keybindings, snippets and named profiles

Extend the existing `vscodium` mapping with optional `keybindings` (list of key/command/when/args objects), `snippets` (filename to named snippet objects), and `profiles` (existing profile name to settings/keybindings/snippets/extensions mappings). The default resource root is the configured user's `~/.config/VSCodium/User`; `profile_user_dir` optionally overrides it. Keybinding updates preserve unrelated ordered rules; snippet and profile setting objects merge selected entries. Existing equivalent JSONC files are untouched; changed files are serialized as JSON, so comments in those changed files are not retained. The task does not run commands inside keybindings or snippets. Missing named profiles are refused by default. Opt in with `vscodium.create_profiles = True` to create absent profiles through the packaged application's supported `--profile` window-launch option, using `xvfb-run`, `openbox` and `wmctrl` on a private X11 display. Install these dependencies first and close all VSCodium instances; root, unsafe profile locations, duplicate names and inherited selected resources are refused. No editor is launched during dry-run or discovery. Apply opens the application with extensions disabled, requests normal window closure, verifies the application-created registry and then reconciles selected resources. Initial graphical startup can update normal editor state. The provisioner does not write or synthesize profile registry IDs. For an existing named profile, optional `extensions` lists unversioned extension IDs, for example `{"Development": {"extensions": ["redhat.vscode-yaml"]}}` within `vscodium.profiles`. Only missing IDs are installed with the supported `codium --profile` CLI; existing and inherited extensions are not removed or changed. Inherited extension indexes are refused. Status reads the saved index without invoking VSCodium; apply checks installation success against the saved index. The resource directory must be named `User` and the editor must be closed. Repository-owned extensions remain managed by their repository tasks. Create a unique named profile in VSCodium first unless explicitly opting into automatic creation. Profile resources inherited from the default profile must be managed through that default profile, not copied. No generated profile IDs, associations, history or global state are imported.

Preview with `python3 scripts/sync-editor-profiles.py --editor-keybindings --editor-snippet python.json --editor-profile Development`. Each selection is optional and repeatable where applicable. Close VSCodium first for a stable saved snapshot. Add `--write` after review; existing declarations take precedence and potential credentials are rejected. Combined sync forwards the same flags to the editor-profiles collector. The upstream headless extension CLI requires an existing profile; optional graphical creation is an apply-only operation. Selected existing profile extension indexes can be imported without running the editor.

### Mullvad Browser bookmarks and search engines

Optional `mullvad_resources` adds explicitly reviewed bookmarks and custom search engines via the browser-local distribution `policies.json`, not the system-wide Firefox policies or live profile database. Example:

```python
mullvad_resources = {
    "bookmarks": [{"name": "Documentation", "url": "https://example.org/docs"}],  # Ordered bookmarks; folders use children lists.
    "search_engines": {"Example": {"url": "https://example.org/search?q={searchTerms}", "alias": "ex"}},  # Explicit HTTPS search definitions.
}
```

Bookmarks are added under the managed Pyinfra Toolkit folder. Search engines support an HTTPS URL template, optional alias and optional POST data containing the searchTerms placeholder. Existing unrelated policies and managed entries are retained; conflicts are refused rather than silently overwritten. No default search, browser privacy, update or suggestion policy is changed. The distribution directory must already exist and be root-owned. Restart the browser and verify active policies in about:policies; the installed browser version must support these policies. See [Mozilla ManagedBookmarks](https://firefox-admin-docs.mozilla.org/reference/policies/managedbookmarks/) and [SearchEngines](https://firefox-admin-docs.mozilla.org/reference/policies/searchengines--default/). Managed entries apply to profiles using the distribution; ordinary personal bookmarks are not replaced. Custom search engines can send queries to their providers, so review destinations.

Close the browser first. Preview saved resources with `python3 scripts/sync-browser-resources.py --browser-profile /path/to/closed/profile --bookmark-folder Documentation --search-engine Example`. Repeat the selections as needed; folder title or GUID must resolve uniquely. The collector reads only selected bookmarked URLs from the saved read-only database and selected user/policy search engines from saved Mozilla search JSON. It never writes the profile, imports history, cookies, logins or built-in engine metadata, or accesses the network. Unsupported URLs/credentials and ambiguous entries are refused. Existing inventory values take precedence. Add `--write` after review. Combined sync forwards the same flags to browser-resources.
