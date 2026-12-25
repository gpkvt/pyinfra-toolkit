# Host configuration

Configure each machine with tracked examples and private local data. This page is the short entry point; detailed settings live in focused subpages.

## Start here

- [Inventory and host data](#which-files-are-used) — loading rules and local files.
- [Duplicate-key preflight](#duplicate-configuration-keys) — validation and safe key placement.
- [Common host settings](#common-settings) — identity, locale, editor and timezone.
- [Workstation](configuration/workstation.md) — feature flags, COSMIC and backup.
- [System and network](configuration/system.md) — packages, repositories, SSH and host configuration.
- [Services](configuration/services.md) — service integrations and shared configuration.
- [Portable preferences](configuration/preferences.md) — inventory synchronization and selected desktop settings.

## Which files are used?

Pyinfra loads configuration for the groups a target actually belongs to. The local connector automatically assigns `@local` to the `@local` group, so it receives the ignored `group_data/@local.py`. For a remote target named `web01`, assign it to a group named `web01` if you want to use `group_data/web01.py`. Inventory groups can also add shared configuration for a role or class of hosts. For example, `workstation = ["@local"]` in `inventory.py` makes `@local` a member of the `workstation` group, so pyinfra also loads the ignored `group_data/workstation.py`. Group data and host data are both available through `host.data`; keep shared role settings in the workstation file and distinct host-specific settings in the local file.

The workstation and server groups are optional and supply shared role defaults. Copy `group_data/server.py.example` to `group_data/server.py` for shared server settings; see [server role examples](server-examples.md). Any host can enable a feature in its own host data. Pyinfra resolves duplicate top-level keys as whole values, not recursive merges. The toolkit rejects duplicate top-level keys across the active configuration sources rather than permitting silent overrides. Define each key in only one source applicable to a target.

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

## More configuration topics

## Complete feature index

For the full list of optional task gates, workstation subfeatures, Docker applications, helper modules and configuration-key families, see the [Complete feature and configuration reference](feature-reference.md). It is maintained alongside deploy.py and the task-module inventory.

## Adding a host

See [local and remote inventory examples](configuration-examples.md#local-and-remote-inventory) for a complete inventory snippet.

1. Add a target entry to `_all_hosts` in `inventory.py`.
2. Add its name to `disabled_hosts` until it is ready, if you want to prevent accidental selection through `production`.
3. Create `group_data/<host>.py` with only the settings needed by that host.
4. Verify SSH and privilege escalation.
5. Run a dry deployment with a host limit and review every proposed operation.

## Links to moved sections

The following anchors are retained for existing links; each points to the new section.

### Workstation role
[Open workstation configuration](configuration/workstation.md)

### Restic backup to Proton Drive
[Open backup configuration](configuration/workstation.md#restic-backup-to-proton-drive)

### Packages and repositories
[Open system configuration](configuration/system.md#packages-and-repositories)

### GitHub repository checkouts
[Open system configuration](configuration/system.md#github-repository-checkouts)

### SSH client configuration
[Open system configuration](configuration/system.md#ssh-client-configuration)

### Optional user and desktop features
[Open portable preferences](configuration/preferences.md#optional-user-and-desktop-features)

### Music Player Daemon (MPD)
[Open service configuration](configuration/services.md#music-player-daemon-mpd)

### Caddy and Sablier
[Open service configuration](configuration/services.md#caddy-and-sablier)

### TimeTagger Firefox compatibility
[Open service configuration](configuration/services.md#timetagger-firefox-compatibility)

### Scheduled Restic jobs and restore verification
[Open portable preferences](configuration/preferences.md#scheduled-restic-jobs-and-restore-verification)

### Inventory synchronization
[Open portable preferences](configuration/preferences.md#inventory-synchronization)

### KDE Connect preferences
[Open portable preferences](configuration/preferences.md#kde-connect-preferences)

### SANE scanner preferences
[Open portable preferences](configuration/preferences.md#sane-scanner-preferences)
