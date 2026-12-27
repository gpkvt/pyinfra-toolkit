# Workstation configuration samples

Add shared settings to `group_data/workstation.py` for the workstation inventory group. Use host data for machine-specific settings, especially backup paths and hardware choices.

- **Backup** — local Restic and legacy Borgmatic
- **Workstation** — power, hardware and desktop utilities
- **COSMIC** — individual components and configuration directories

## Backup

??? example "Local Restic repository"

    Provision the repository password through [encrypted backup credentials](secrets.md#supported-top-level-keys). Use a repository path outside the source tree and ensure the account can write there. Deployment prepares configuration. Initialize new repositories and test backups explicitly before enabling any schedule. See [Restic usage and Proton Drive configuration](configuration.md#restic-backup-to-proton-drive).

    ```python
    backup = {
        "enabled": True,
        "backend": "restic",
        "target": "local",
        "repository": "/mnt/backups/lab-restic",
        "sources": ["/home/deploy/Documents"],
        "exclude": ["**/.cache"],
        "exclude_caches": True,
        "keep_daily": 7,
        "keep_weekly": 4,
    }
    ```

??? example "Scheduled Restic backup and sample restore"

    After testing the repository and backup command, merge these options into your existing Restic backup configuration. Replace the sample path with a real small file under your sources.

    ```python
    backup["schedule"] = {"backup": "daily", "maintenance": "weekly", "verify-restore": "monthly"}
    backup["restore_verify_paths"] = ["/home/deploy/Documents/sample.txt"]
    ```

    Timers use the configured account and preserve backups; no pruning is scheduled. See [scheduled Restic jobs](configuration.md#scheduled-restic-jobs-and-restore-verification).

??? example "Borgmatic backend"

    Select the local Borgmatic backend and set `backup_secrets.borgmatic_passphrase` in the encrypted vault. For an existing repository use its actual passphrase, not a new one. Review repository and source paths before deployment. See [Secrets management](secrets.md).

    ```python
    backup = {"enabled": True, "backend": "borgmatic"}
    ```

## Tools and hardware

??? example "Power management"

    Choose either power-profiles-daemon or tlp. The task removes the competing manager.

    ```python
    power = {"enabled": True, "manager": "power-profiles-daemon"}
    ```

??? example "TLP battery thresholds and power policy"

    With TLP selected, set `tlp_settings` to a mapping of supported options. Both start and stop thresholds must be supplied for each battery (BAT0 or BAT1), with integers from 0 to 100 and start below stop. Hardware and driver support vary; check with `tlp-stat -b`. Supported additional options are CPU_ENERGY_PERF_POLICY_ON_AC/BAT (performance, balance_performance, default, balance_power, power), CPU_BOOST_ON_AC/BAT (0 or 1), and WIFI_PWR_ON_AC/BAT (on or off). A dedicated drop-in is installed; later settings, including /etc/tlp.conf, may override it. No restart is forced; settings take effect the next time TLP applies its policy. Empty settings leave the drop-in untouched.

    ```python
    power = {"enabled": True, "manager": "tlp", "tlp_settings": {
        "START_CHARGE_THRESH_BAT0": 40, "STOP_CHARGE_THRESH_BAT0": 80,
        "CPU_ENERGY_PERF_POLICY_ON_BAT": "balance_power",
    }}
    ```

??? example "Firmware and CPU microcode"

    Select intel or amd only for matching hardware. Use None to install firmware tools without selecting a microcode package.

    ```python
    hardware = {"enabled": True, "cpu_vendor": None}
    ```

??? example "Storage inspection"

    Install smartmontools and nvme-cli for manual diagnostics. Set `smartd: True` to start and enable the distribution's smartmontools service for supported SATA/SAS/NVMe drives. Existing smartd configuration controls its polling and notifications; this does not rewrite it. Optionally configure selected independent SMART/NVMe health checks with `health_checks` (see [storage monitoring](configuration/preferences.md#storage-health-monitoring)). Monitoring can wake disks. Omission or false leaves existing smartd service state alone.

    ```python
    storage = {"enabled": True}
    ```

??? example "ZFS administration"

    Installs Debian's `zfsutils-linux` and `zfs-zed` packages. Define only storage objects you want managed: missing pools/datasets/snapshots are created only when their explicit `create` flag is true; selected pool and dataset properties are reconciled on every run only when they differ. Pool creation requires stable `/dev/disk/by-id/` device paths and is never forced. Existing pool topology is not modified. Removing entries from inventory never destroys pools, datasets or devices; named one-time snapshots are not auto-pruned. Scheduled snapshot retention explicitly removes only matching timestamped snapshots under its configured prefix. Pool imports/exports, scrub schedules and destructive lifecycle actions remain administrator-managed. ZFS kernel-module availability depends on the target kernel and package sources.

    ```python
    zfs = {
        "enabled": True,  # Install ZFS tools and manage the explicitly declared objects below.
        "pools": {
            "tank": {
                "create": True,  # Create only if absent; existing pool layout is never changed.
                "ashift": 12,  # Pool sector alignment value (9-16); set for target disk sector sizes.
                "vdevs": [{"type": "mirror", "devices": ["/dev/disk/by-id/ata-EXAMPLE_DISK_A", "/dev/disk/by-id/ata-EXAMPLE_DISK_B"]}],  # Explicit mirror layout; stable device IDs, review before creation.
                "properties": {"autotrim": "on"},  # Selected pool properties; only differing values are set.
            },
        },
        "datasets": {
            "tank/data": {
                "create": True,  # Create dataset only if absent.
                "properties": {"compression": "zstd", "mountpoint": "/srv/data", "atime": "off"},  # Selected dataset properties.
            },
            "tank/backups": {
                "create": True,  # Create dataset only if absent.
                "properties": {"compression": "lz4", "quota": "2T"},  # Example capacity limit and compression.
            },
            "tank/iscsi": {
                "create": True,  # Create a zvol only if absent.
                "type": "volume",  # Use a ZFS block volume instead of a mounted filesystem.
                "volsize": "100G",  # Required logical volume size.
                "sparse": True,  # Allow thin provisioning; monitor pool capacity.
                "properties": {"volblocksize": "16K"},  # Block size must be selected before creation for best results.
            },
        },
        "snapshots": {
            "baseline": {"dataset": "tank/data", "create": True},  # Create tank/data@baseline once; no automatic deletion.
        },
        "snapshot_schedules": {
            "data_daily": {"dataset": "tank/data", "prefix": "daily", "keep": 14, "hour": 2, "minute": 0},  # Daily snapshots; retain 14 under this prefix.
        },
        "scrub_schedules": {
            "tank": {"day_of_month": 1, "hour": 3, "minute": 0},  # Monthly scrub; skip active scrub/resilver.
        },
    }
    ```

    Scheduled snapshots use UTC timestamp names and prune only snapshots matching their configured dataset/prefix retention policy; this explicitly configured cleanup is limited to that prefix. Scrub jobs run through root cron and skip pools already scrubbing or resilvering. Set a schedule's `present: False` to remove its named cron entry; keep the declaration as a tombstone until pyinfra applies the removal. These schedules require the configured pool/dataset to exist (or be created by this same ZFS config). Existing pools or datasets can be referenced without creation using `create: False` (the default). For datasets or snapshots on a pool not declared in `pools`, set `existing_pool: True` to acknowledge it is administrator-managed. Property values are passed to ZFS CLI; verify property names and semantics for your installed OpenZFS version. The task compares live state before changes, fails closed if state cannot be read, and is dry-run safe through pyinfra.


??? example "Printers and scanners"

    Printing enables CUPS, then checks and applies selected queues and user defaults in the same deployment. Dry runs conservatively list potential preference changes. Select scanning independently.

    ```python
    peripherals = {"enabled": True, "printing": True, "scanning": False}
    ```

??? example "Desktop utilities"

    The packages list replaces the defaults. Omit it to use the standard package set.

    ```python
    desktop = {"enabled": True, "packages": ["xdg-utils", "xdg-user-dirs"]}
    ```

??? example "Default applications and XDG directories"

    Merge these keys into the existing desktop dictionary. Empty mappings leave preferences unchanged. MIME and directory settings use the standard `~/.config/mimeapps.list` and `~/.config/user-dirs.dirs` files; desktop-specific overrides may take precedence. Application IDs must already be installed and selected directories must already exist (the task does not move data or create user folders). `.` means the home directory. Preview discovered preferences with `python3 scripts/sync-desktop.py`. For launchers and login-time entries, see [custom desktop launchers](configuration/preferences.md#custom-desktop-launchers) and [desktop autostart](configuration/preferences.md#desktop-autostart).

    ```python
    desktop = {
        "enabled": True,
        "mime_defaults": {"text/plain": ["org.gnome.TextEditor.desktop"]},
        "user_dirs": {"DOWNLOAD": "Downloads", "DOCUMENTS": "Documents"},
        "launchers": {  # Optional custom application launcher definitions.
            "example-editor.desktop": {"Name": "Example editor", "Exec": "editor %F", "Terminal": "false"},
        },
        "autostart": {},  # Optional reviewed login-time entries or masks.
    }
    ```

??? example "System maintenance"

    Install maintenance utilities for interactive use. Set `unattended_upgrades: True` to install unattended-upgrades and enable periodic package-list refresh and upgrades through APT configuration. Both `update_package_lists_interval` and `unattended_upgrade_interval` default to `1` day; accept an integer from `0` to `3650` (`0` disables the individual action) or `"always"` (every scheduled invocation). The distribution and administrator origin policy determines eligible packages (not necessarily security-only on customized systems); review it with `apt-config dump`. The managed drop-in disables automatic reboot, subject to later overrides. Existing APT timers must be enabled for scheduled execution. Omission or false leaves the existing configuration alone; remove the managed drop-in manually to revert. No upgrade command is invoked by this option during deployment. Preview the two effective interval settings with `python3 scripts/sync-system.py --target workstation --sync-apt-periodic`; the collector preserves existing desired values and never enables upgrades or imports origin or reboot policy.

    ```python
    maintenance = {"enabled": True}
    ```

??? example "LiMusic"

    Install the verified stable x86-64 AppImage and desktop launcher.

    ```python
    limusic = {"enabled": True}
    ```

## COSMIC components

??? example "Appearance"

    Merge the selected entries from this section into one top-level cosmic dictionary. Both the master flag and the relevant component flag enable a component.

    ```python
    cosmic = {"enabled": True, "appearance": {"enabled": True, "mode": "dark"}}
    ```

??? example "Window management"

    Merge window_management into the existing cosmic dictionary. See [saved display layouts and extended settings](configuration/preferences.md#cosmic-saved-display-layouts).

    ```python
    cosmic = {
        "enabled": True,
        "window_management": {
            "enabled": True,
            "autotile": True,
            "autotile_behavior": "PerWorkspace",
            "focus_follows_cursor": False,
            "cursor_follows_focus": False,
            "edge_snap_threshold": 10,
        },
    }
    ```

??? example "Mouse and touchpad"

    Run `uv run python scripts/sync-cosmic.py --dry-run` from a working COSMIC session to see the raw RON values. Replace the illustrative strings before enabling input management.

    ```python
    cosmic = {
        "enabled": True,
        "input": {
            "enabled": False,
            "default": "<RON from CosmicComp/v1/input_default>",
            "touchpad": "<RON from CosmicComp/v1/input_touchpad>",
        },
    }
    ```

??? example "Keyboard shortcuts"

    Export the complete custom shortcut map from the working COSMIC session and paste it into `ron` before enabling shortcuts.

    ```python
    cosmic = {
        "enabled": True,
        "shortcuts": {"enabled": False, "ron": "<RON from CosmicSettings.Shortcuts/v1/custom>"},
    }
    ```

??? example "Workspaces"

    Export workspace settings from the working COSMIC session and paste the value into `ron` before enabling workspace management.

    ```python
    cosmic = {
        "enabled": True,
        "workspaces": {"enabled": False, "ron": "<RON from CosmicComp/v1/workspaces>"},
    }
    ```

??? example "Panel"

    This sets a small panel across the top edge of the screen. Omit `applets` to preserve the default layout.

    ```python
    cosmic = {
        "enabled": True,
        "panel": {"enabled": True, "position": "top", "size": "small", "extend": True},
    }
    ```

??? example "Dock"

    This configures a compact dock at the bottom of the screen. Omit `applets` to preserve the default layout.

    ```python
    cosmic = {
        "enabled": True,
        "dock": {"enabled": True, "position": "bottom", "size": "small", "extend": False},
    }
    ```

??? example "Custom configuration directories"

    Prepare the source directory in the checkout. Use a home-relative destination and keep the associated component enabled. Review any copied files for host-specific settings.

    ```python
    cosmic = {
        "enabled": True,
        "appearance": {"enabled": True, "mode": "dark"},
        "config_files": {
            "appearance": {
                "src": "files/cosmic/local/appearance/",
                "dest": ".config/cosmic/com.system76.CosmicTheme.Mode/v1/",
            },
        },
    }
    ```
