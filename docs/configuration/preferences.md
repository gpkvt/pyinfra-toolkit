# Portable preferences and inventory synchronization

Synchronization is preview-first. Review discovered values and diffs before using `--write`; secrets and unrelated user data are not imported.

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

All inventory sync utilities support `--show-secrets` to explicitly display detected withheld credentials. Without this flag, both input and output must be terminals before the script offers a default-no confirmation. No vault is created or modified; use `gpg-vault edit` or `gpg-vault create` manually. Sensitive proposed changes that reach the shared write boundary block the entire write; existing unrelated inventory is preserved. Known credential markers are heuristic, not exhaustive. See [Secrets management](../secrets.md) for limitations.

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

Each check has its own root-owned service and timer; only timers start during deployment (first check after five minutes). The read-only smartctl health query can wake sleeping disks; no self-tests, firmware changes, formatting or repair are performed. The checker distinguishes a confirmed healthy verdict, reported drive trouble, and an unavailable or inconclusive result. Both failure kinds cause a failed unit and optional OnFailure notification. The journal contains generic status, not raw SMART output. A health verdict is not a full diagnostic or prediction of all failures. Review overlapping smartd polling if both are enabled. Use the integrated [failure notifications](services.md#failure-notifications) or an existing notification service; omission reports failures through systemd/journal only. Set a previously configured name to False to disable its managed timer before removing the declaration or disabling storage. Omission leaves existing timers unchanged. No unmanaged smartd files are modified.

### Scheduled Restic jobs and restore verification

After initializing or verifying the repository and manually testing a backup, optionally set `backup["schedule"]` to a mapping with keys `backup`, `maintenance`, `verify-restore` and `freshness`. Each accepts hourly, daily, weekly, monthly, or a calendar such as `*-*-* 02:30:00` or `Sun *-*-* 04:00:00`. Set a previously configured entry to `False` and deploy while the Restic feature is enabled to disable its managed timer. Omitted entries leave existing timers alone. Stop managed timers before disabling the backup feature or switching backends. Units are named `pyinfra-restic-<username>-<action>.service/.timer`; the system timers invoke the wrapper as the configured user and serialize scheduled jobs with a lock. No service is directly started during deployment. Timers are enabled and started, and can trigger when due; `schedule_persistent: True` also catches up missed runs (may run immediately). Default false. No scheduled retention or pruning is performed.

Choose one or more small, known regular sample files under your configured source paths via `restore_verify_paths`. The wrapper command `~/.config/pyinfra-restic/run verify-restore` restores the latest matching host/source snapshot into a private temporary directory, uses Restic's verification mode, requires every requested file to exist and be regular, and removes only that temporary restore directory afterward. It never restores over live files. Missing samples and Restic errors fail the check. Sample restores are not a complete disaster-recovery test; periodically test full recovery separately.

Set `backup["freshness_max_age_hours"] = 36` (integer 1–8760) and `backup["schedule"]["freshness"] = "daily"` to detect missing or stale backups independently of the backup timer. The manual command `~/.config/pyinfra-restic/run freshness` queries actual repository snapshot metadata, checks the exact current hostname and configured source set, and fails if no matching non-future snapshot is recent enough. It does not restore, delete, or create snapshots. Repository access errors fail separately, and no snapshot metadata or credential values are printed by the check. It requires Python 3 and repository access; remote metadata queries may be slow (10-minute timeout). For alerts, set `backup["failure_unit"]` to an existing administrator-configured systemd service (not a Restic job), which is triggered by failures of the managed scheduled jobs, including freshness. Without it, failures remain visible in systemd and the journal. Use the integrated [failure notifications](services.md#failure-notifications) or configure and test an existing notification service separately; no mail service is installed.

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

Use `portable_preferences["gtk3"]` and `portable_preferences["gtk4"]` for selected application appearance and interaction settings in the standard user settings.ini files. See [portable preferences](../system.md#portable-audio-security-and-desktop-preferences) for supported fields. Preview with `python3 scripts/sync-preferences.py --preference-file gtk3 ~/.config/gtk-3.0/settings.ini` (use gtk4 and the matching file for GTK 4); existing inventory values take precedence. No live desktop settings or CSS are changed.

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

This is staging only: it does not install a bootloader, change firmware entries, run update-grub, regenerate initramfs, change the live kernel or reboot. Review the complete effective GRUB configuration and ensure recovery access before manually regenerating boot configuration on the target with the distribution's supported procedure. Other fragments may override these values. Preview importing the exact generated fragment via `python3 scripts/sync-preferences.py --preference-file grub /etc/default/grub.d/90-pyinfra-toolkit.cfg`; arbitrary shell configuration is never evaluated or imported. UKIs and unrestricted kernel arguments remain outside this policy. For existing systemd-boot installations, see [systemd-boot policy](../system.md#systemd-boot-policy).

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
