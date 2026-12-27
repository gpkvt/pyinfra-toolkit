# Workstation configuration

Workstation features are opt-in. Keep shared role settings in `group_data/workstation.py` and host-specific settings in the applicable host data file. Define each top-level key only once across sources loaded for a target.

## Workstation role

### Obsolete configuration keys

The mandatory preflight rejects explicitly retired keys in loaded group and inline host configuration for active targets, even when their values are empty or disabled. It reports the host, conventional source and migration advice without printing values. Unknown custom variables and supported aliases remain valid. As with duplicate checking, files already merged by pyinfra under the same group name cannot be distinguished; explicit CLI overrides are not file sources.

| Retired key | Migration |
| --- | --- |
| `workstation` | Independent top-level feature dictionaries (see below). |
| `dehydrated_domains` | Use `hostnames`, `dehydrated_zones`, `dehydrated_wildcards`. |
| `proton.drive_cll_version` | Rename to `proton.drive_cli_version`. |
| `docker.firefly-iii.import_pending_transactions` | Review the opt-in `fints_bank_sync` mode; do not automatically enable it. |
| `docker.firefly-iii.fints_reconcile_balance`, `docker.firefly-iii.fints_auto_adjust_balance` | Remove these retired options; review the current bank synchronization behavior in [Docker services](../docker.md). |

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
| `zfs.enabled` | `False` | Installs ZFS tools; optionally creates explicitly configured pools, datasets and named snapshots, selected properties, snapshot retention schedules and scrub schedules. Never destroys or replaces pool/dataset storage. |
| `peripherals.enabled` | `False` | Enables optional printer/scanner support. Set `printing` and/or `scanning` to true; CUPS is enabled when printing is selected. |
| `desktop.enabled` | `False` | Installs common desktop integration utilities. `packages` can replace the default package list. |
| `maintenance.enabled` | `False` | Installs `needrestart`, `debian-goodies` and `apt-file`; optional `unattended_upgrades: True` enables periodic upgrades without requesting automatic reboot. `update_package_lists_interval` and `unattended_upgrade_interval` set the respective intervals (default `1` day). |

Example role configuration:

```python
power = {"enabled": True, "manager": "tlp"}
hardware = {"enabled": True, "cpu_vendor": "amd"}
storage = {"enabled": True}
zfs = {"enabled": True}  # Install ZFS tools and enable only the explicitly configured management below.
peripherals = {
    "enabled": False,
    "printing": False,
    "scanning": False,
}
desktop = {"enabled": False}
maintenance = {"enabled": False}
```

COSMIC configuration uses the top-level `cosmic` dictionary; only its component dictionaries remain nested. Keep the complete dictionary in one applicable group or host file. The COSMIC deployment includes independently gated appearance, window management, input, shortcuts, panel, dock and workspace modules. Selected saved display layouts are supported through `cosmic.display_layouts` and optional hardware-matched first-install seeding through `cosmic.display_seed_edids`. See [COSMIC saved display layouts](preferences.md#cosmic-saved-display-layouts).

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

The tracked workstation example disables all features by default. Review each feature's requirements before enabling it. Both backup backends require private repository credentials, and Restic supports optional timers. Borgmatic requires `backup_secrets.borgmatic_passphrase` in the encrypted vault. Its configuration uses `backup.repository` (local absolute path, default: existing top-level `mount` or `/mnt/backup/borg/notebook`), `backup.sources` (default: configured home), `backup.label` (default: existing top-level `label` or `notebook`), retention counts and positive check intervals (`check_frequency`, `read_data_frequency`). Legacy top-level `keep_daily`, `keep_weekly`, `keep_monthly`, `keep_yearly`, `check_repo_freq`, and `check_archive_freq` remain supported when the corresponding nested option is omitted. Existing public policy must match before automatic migration. See [Secrets management](../secrets.md) for credential migration; no repository operation is performed.

For backing up the toolkit inventory and encrypted vault independently of any normal backup backend, or using Proton Drive as the authoritative inventory store, see [Proton Drive configuration storage](../deployment.md#proton-drive-configuration-storage).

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

With `configure_rclone: True` (default `False`), deployment seeds the remote named in `repository` from all eight fields in encrypted `backup_secrets.protondrive` secrets; see [Secrets management](../secrets.md). Copy the values verbatim from a working rclone configuration, including obscured password fields and reusable tokens. Empty optional values are accepted. The template creates or appends the section in `~/.config/rclone/rclone.conf` with mode `0600`; the wrapper explicitly selects that file. Existing Proton Drive sections are preserved, including refreshed tokens and settings, rather than overwritten on redeployment. Other remotes and comments are retained. A conflicting backend, encrypted/unparseable configuration or unsafe file path aborts deployment. Do not edit the file or run rclone concurrently with provisioning. To change an existing remote's credentials, use rclone's interactive configuration; vault values are used for initial seeding only. With provisioning disabled, create the remote manually as shown above. No login is attempted during deployment. Set `backup_secrets.restic_password` in the encrypted vault (see [Secrets management](../secrets.md)). Deployment creates `~/.config/pyinfra-restic/password` with mode `0600` and the configured ownership, without displaying the value in diffs. Matching files are retained; a different existing password aborts deployment. This does not rotate repository keys. For an existing repository, use its current password. If the vault key is omitted, deployment preserves an existing nonempty password file or fails before preparing backup operations. No password is generated. Rename the old vault-only key `backup` to `backup_secrets`; keep the inventory `backup` dictionary unchanged. In a multi-host vault, put the password in the selected hostname entry or shared.backup_secrets; a hostname entry takes precedence over @local. The `backup` wrapper always references the deployed `exclude.txt` and refuses to start if it is missing or unreadable.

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
