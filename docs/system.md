# System configuration

Configure operating-system settings such as hostname, locale, timezone, keyboard, kernel parameters and device security.

- **Identity:** Hostname, locale and users
- **Hardware:** Keyboard, udev and USBGuard
- **Kernel:** sysctl and system defaults


`tasks/system.py` manages operating-system settings from the current target's `host.data`. It is included in every full deployment. The supplied implementation targets Debian/Ubuntu-style system configuration files and Linux system facilities. The `gpg-vault` utility is deployed separately as a user script and does not change these system settings; see [Secrets management](secrets.md).

## Settings overview

See the [collapsible core task samples](system-examples.md#core-tasks) for host and group data examples.

| Setting | Type | Default / behavior | Purpose |
| --- | --- | --- | --- |
| `hostname` | string | No change when absent | System hostname. |
| `timezone` | string | No change when absent | System timezone identifier. |
| `locale` | string or `None` | `en_US.UTF-8` | System-wide UTF-8 locale; `None` skips management. |
| `editor` | string | No change when absent | `EDITOR` environment setting. |
| `visual_editor` | string | Falls back to `editor` | `VISUAL` environment setting. |
| `keyboard` | dictionary | `{}` | XKB keyboard settings; empty disables management. |
| `sysctl` | dictionary | `{}` | Kernel parameters; removed entries are removed from the target. |
| `udev` | dictionary | `{}` | Rule filename to rule-content mapping; files of removed entries are deleted. |
| `systemd_settings` | dictionary | `{}` | Opt-in systemd daemon configuration drop-ins. |
| `supplementary_groups` | list of strings | `[]` | Add memberships in existing supplementary groups without removing other memberships. |
| `usbguard` | dictionary | Disabled unless enabled | USB device authorization policy. |

## Systemd daemon settings

The optional `systemd_settings` mapping manages dedicated `/etc/systemd/<family>.conf.d/90-pyinfra-toolkit.conf` drop-ins. It preserves other files and does not start stopped daemons. Changed journald or timesyncd drop-ins restart an already-running corresponding daemon; sleep and core-dump policies apply on subsequent use. Logind policies are written without restarting logind; activate them during the next planned reboot to avoid interrupting existing sessions. Later drop-ins can override the managed settings. The relevant systemd facilities must be installed. Omitting a previously configured family does not remove its file.

```python
systemd_settings = {
    "journald": {"Storage": "persistent", "SystemMaxUse": "1G", "MaxRetentionSec": "30d"},
    "timesyncd": {"NTP": "time.example.org", "FallbackNTP": ""},
    "sleep": {"AllowSuspend": True},
    "coredump": {"Storage": "none", "ProcessSizeMax": 0},
    "logind": {"HandleLidSwitch": "suspend", "HandleLidSwitchDocked": "ignore", "IdleAction": "lock", "IdleActionSec": "30min"},
}
```

Supported options: journald `Storage`, `Compress`, `SystemMaxUse`, `RuntimeMaxUse`, `MaxRetentionSec`; timesyncd `NTP`, `FallbackNTP` (space-separated names/addresses or empty to reset); sleep `AllowSuspend`, `AllowHibernation`, `AllowSuspendThenHibernate`, `AllowHybridSleep`, `HibernateDelaySec`; coredump `Storage`, `Compress`, `ProcessSizeMax`, `ExternalSizeMax`, `JournalSizeMax`; logind `HandlePowerKey`, `HandleSuspendKey`, `HandleHibernateKey`, `HandleRebootKey`, `HandleLidSwitch`, `HandleLidSwitchExternalPower`, `HandleLidSwitchDocked`, `IdleAction`, `IdleActionSec`. Boolean options accept booleans or systemd boolean strings; supported sizes and durations use simple systemd suffixes. Review log retention and core-dump policy before deployment.

Logind actions accept `ignore`, `poweroff`, `reboot`, `halt`, `kexec`, `suspend`, `hibernate`, `hybrid-sleep`, `suspend-then-hibernate` and `lock`. Omitted actions retain the system policy. Desktop environments can take over handling with inhibitor locks; these settings do not override inhibitors or manage session termination. Review idle power-off and sleep behavior, and ensure the target supports the selected action.

Use `python3 scripts/sync-systemd.py --systemd-config-file /etc/systemd/journald.conf` to preview supported settings from an explicitly selected administrator file. Repeat the flag for additional files; conflicting values and continuation lines require manual review. Unrecognized options are not imported, existing inventory values are preserved, and no files are written without `--write`. With no selected files, the collector only reports candidate counts. `sync-all.py` forwards the same flag. This does not manage custom service or timer units.

## Supplementary groups

Set `supplementary_groups = ["audio", "video"]` to add the configured existing `username` to those existing groups. The task never creates accounts or groups, changes primary membership, or removes unrelated memberships. Missing accounts/groups fail during preparation; groups created later in a deployment must already exist or be deployed separately first. Log out and back in to refresh session permissions. Review privileged groups such as `sudo` or `docker` carefully.

Run `python3 scripts/sync-users.py` as the desktop user to preview supplementary memberships (excluding the primary group). `--write` imports additions into the selected inventory without deploying. The inventory username must match the local user; ambiguous declarations are refused or preserved. `sync-all.py` also invokes this collector.

## Hostname and timezone

```python
hostname = "node01"
timezone = "Etc/UTC"
```

The task validates the configured values and uses pyinfra server operations to apply them. Use a valid hostname and a timezone name from the system timezone database.

## Locale

```python
locale = "en_US.UTF-8"
# Set to None to skip locale management.
```

The task checks `/etc/default/locale`, enables the requested locale when necessary, and maintains the `LANG` setting. The configured locale must use UTF-8 encoding. The custom `SystemLocale` fact inspects the current setting. Timezone comparison uses pyinfra's built-in `server.Timezone` fact and resolves `/etc/localtime` against the requested zoneinfo file. Aliases that resolve to the same file (for example, `UTC` and `Etc/UTC`) do not trigger repeated changes; `server.timezone` is scheduled only when the effective timezone differs.

## Default editors

```python
editor = "vim"
visual_editor = "cosmic-editor"
```

The task maintains `EDITOR` and `VISUAL` in `/etc/environment`. If `visual_editor` is not set, it uses the `editor` value. Set either option to `None` to skip that variable. Values are single literal editor commands without arguments. Deployment replaces obsolete or duplicate assignments for selected variables, preserves unrelated lines and existing file ownership and permissions, and leaves an already-correct file unchanged. Existing duplicate assignments are repaired on the next system deployment; malformed selected directives or unsafe file paths require manual review.

## Keyboard layout

```python
keyboard = {
    "layout": "us",
    "model": "pc105",
    "variant": "",
    "options": "",
}
```

Supported fields are `layout`, `model`, `variant` and `options`. Defaults are `us`, `pc105`, empty and empty respectively. The task writes `/etc/default/keyboard`. An empty dictionary disables management; when enabled, layout must not be empty.

## Kernel parameters (sysctl)

```python
sysctl = {
    "net.ipv4.ip_forward": 1,
    "vm.swappiness": 10,
}
```

Each key is a kernel parameter and each value is its desired value. The task validates names and values, applies parameters immediately, and persists them in `/etc/sysctl.d/99-local.conf`. Each configured parameter has exactly one assignment in that file; other lines are preserved.

Removing a parameter, or emptying the dictionary, removes its assignment from the file. The running value stays active until you change it or reboot, because the task does not know the previous value. See [Removed parameters and rules](#removed-parameters-and-rules) for what is kept.

Accepted values are strings, integers, or non-empty lists of strings/integers. Booleans are rejected even though Python treats them as integers. Empty values and embedded newline/carriage-return characters are rejected. Parameter names must match `[a-zA-Z0-9_.-]+`.

## udev rules

```python
udev = {
    "70-network-name.rules": '''
SUBSYSTEM=="net", ACTION=="add", ATTR{address}=="02:00:00:00:00:01", NAME="lan0"
'''
}
```

Each key is a rule filename and each value is the complete rule content. Filenames must begin with a two-digit priority and end in `.rules`, matching `[0-9]{2}-[a-zA-Z0-9_.-]+\.rules`. The task writes rules under `/etc/udev/rules.d/`, sets root ownership and mode `0644`, and reloads udev rules when a file changes. Removing an entry, or emptying the dictionary, deletes its file and reloads the rules. Devices that are already present keep their current names and permissions until they are reconnected or the system restarts.

## Removed parameters and rules

The task records deployed sysctl values and checksums of deployed udev files in `/var/lib/pyinfra-toolkit/system-settings.json`. It removes an entry only if it is in this record and still matches it:

- Parameters and rule files the task never deployed are kept.
- Entries edited on the target are kept. The task prints a warning once and stops tracking them.
- Entries removed from the configuration before this record existed are kept. Delete them by hand, or add them to the configuration, deploy, and remove them again.

Configured entries that already existed on the target, for example after importing them with a sync script, count as deployed. Deleting the record only stops tracking; it changes no settings.

## USBGuard

USBGuard applies a policy to USB devices. A restrictive policy can block essential input devices or remote administration hardware; prepare and validate rules before enabling it. If a device is already blocked, see [Lockout recovery](lockout-recovery.md#usbguard).

```python
usbguard = {
    "enabled": True,
    "implicit_policy": "block",
    "present_device_policy": "apply-policy",
    "rules": [
        "allow id 1d6b:0002",
        "allow id 1d6b:0003",
        "allow id 1050:0407",
    ],
}
```

The example IDs are illustrative only. Generate and review rules for the actual hardware.

| Parameter | Type | Default | Accepted values / meaning |
| --- | --- | --- | --- |
| `enabled` | boolean | `False` | Install and enable the USBGuard daemon. |
| `implicit_policy` | string | `block` | `allow`, `block` or `reject` for devices without a matching rule. |
| `present_device_policy` | string | `apply-policy` | `allow`, `block`, `reject`, `keep` or `apply-policy`. |
| `rules` | list of strings | `[]` | Explicit authorization rules. Required and non-empty when enabled. |

Rules must begin with `allow`, `block` or `reject` and must not contain embedded newlines or null characters.

The task manages:

| Path | Purpose | Mode |
| --- | --- | --- |
| `/etc/usbguard/` | Configuration directory | `0700` |
| `/etc/usbguard/usbguard-daemon.conf` | Daemon configuration | `0600` |
| `/etc/usbguard/rules.conf` | Device policy | `0600` |

The daemon configuration uses `/etc/usbguard/rules.conf`, the configured implicit/present-device policies, `PresentControllerPolicy=keep`, `InsertedDevicePolicy=apply-policy` and `IPCAllowedUsers=root`. USBGuard is installed through APT. Configuration changes cause the service to be enabled and restarted; otherwise the task ensures it is enabled and running.

### Add a USB device safely

1. Ensure you have a recovery path and that essential keyboard/mouse/controller devices have rules.
2. Inspect devices with `sudo usbguard list-devices`.
3. Temporarily authorize the intended device with `sudo usbguard allow-device <ID>`.
4. Inspect the active policy using `sudo usbguard list-rules`.
5. Add the reviewed rule to `usbguard["rules"]` in the relevant group-data file.
6. Run a dry deployment, then apply and verify.

A runtime permanent authorization does not update the pyinfra source configuration. The next deployment may restore the rules from group data.

Useful commands:

| Command | Purpose |
| --- | --- |
| `sudo usbguard list-devices` | List connected devices. |
| `sudo usbguard list-devices -b` | List blocked devices. |
| `sudo usbguard list-devices -a` | List allowed devices. |
| `sudo usbguard list-rules` | Show active rules. |
| `sudo usbguard generate-policy` | Generate an initial policy from currently connected devices. |
| `sudo usbguard allow-device <ID>` | Temporarily allow a device. |
| `sudo usbguard allow-device -p <ID>` | Persistently allow a device in the runtime policy. |

## Managed system files

| Path | Managed setting |
| --- | --- |
| `/etc/default/locale` | System locale (`LANG`). |
| `/etc/environment` | `EDITOR` and `VISUAL`. |
| `/etc/default/keyboard` | Keyboard layout. |
| `/etc/sysctl.d/99-local.conf` | Persistent kernel parameters. |
| `/etc/udev/rules.d/*.rules` | Custom udev rules. |
| `/var/lib/pyinfra-toolkit/system-settings.json` | Record of deployed sysctl parameters and udev rules. |
| `/etc/usbguard/usbguard-daemon.conf` | USBGuard daemon configuration. |
| `/etc/usbguard/rules.conf` | USBGuard authorization policy. |

Hostname and timezone are managed through pyinfra operations rather than direct file writes.

## Validation and execution

The task validates hostnames, timezone identifiers, UTF-8 locale syntax, editor values, keyboard fields, sysctl keys/values, udev filenames/content, and USBGuard options/rules. Invalid configuration raises `ValueError` during task preparation.

Run only this task for focused testing:

```bash
pyinfra inventory.py tasks/system.py --dry --diff
```

For normal provisioning, use `deploy.py` so shared initialization and task selection are consistent. Always review changes to sysctl, udev and USBGuard carefully before applying them remotely.

### Synchronize USBGuard policy into inventory

From the repository, as your normal user:

```bash
python3 scripts/sync-usbguard.py
python3 scripts/sync-usbguard.py --write
```

The first command previews the changes. The second updates only `usbguard` in `group_data/@local.py`; run the utility from the repository checkout. It reads active rules using `sudo usbguard list-rules`, strips transient numeric IDs (with or without a colon), and retains the complete rule contents and order. Unsupported output lines abort the entire import, reporting line numbers without exposing device identifiers. The daemon must be running; command failures or empty rule lists abort without writing. Review the active policy carefully: runtime-only rules may be made persistent by a subsequent deployment. Temporary device authorizations that are not rules are not imported. The daemon configuration file supplies `ImplicitPolicyTarget` and `PresentDevicePolicy`; the script uses `sudo cat` only if that file is unreadable. It never starts/restarts USBGuard and retains the inventory's existing `enabled` flag (defaults to false if missing). Use `--inventory` or `--daemon-config` to override paths. Review the inventory before deployment, especially rules for input devices. Unchanged inventory is not rewritten.

## Persistent data mounts

The optional `mounts` mapping manages selected records in the existing regular `/etc/fstab`. Keys must be normalized paths below `/mnt`, `/media` or `/srv`. Sources use stable UUID/PARTUUID/LABEL/PARTLABEL identifiers, `/dev/disk/by-*`, NFS exports, or absolute bind sources. Each entry requires `nofail` or `noauto` (defaults are `defaults,nofail`). Inline credentials, boot/root/swap entries and duplicate mountpoints are excluded. Existing source and filesystem-type changes require manual migration. No mounted filesystem is activated, unmounted or formatted; omitted entries remain unchanged. The mountpoint directory is ensured, and existing permissions are not managed. Review source availability and mount options before reboot or manual activation.

```python
mounts = {
    "/mnt/archive": {
        "source": "UUID=replace-with-real-filesystem-uuid",
        "fstype": "ext4",
        "options": ["defaults", "nofail"],
        "passno": 2,
    },
}
```

Preview supported records with `python3 scripts/sync-mounts.py` (or use `--fstab-file PATH` for a reviewed alternate file). Existing inventory declarations are preserved. The collector does not import system mounts or records outside the supported subset.

## Existing encrypted data volumes

Optional `crypttab` stages new records for existing LUKS data volumes. Supply a mapping name and LUKS UUID, not a filesystem UUID. Defaults are luks,noauto,nofail; optional readonly is the only additional supported option. For example:

```python
crypttab = {
    "archive": {
        "uuid": "11111111-2222-3333-4444-555555555555",  # Existing LUKS UUID.
        "keyfile": False,  # Password prompt; True selects the vault-backed keyfile reference.
        "options": ["luks", "noauto", "nofail"],  # Never activate automatically.
    },
}
```

Deployment verifies each existing volume using cryptsetup luksUUID and lsblk without formatting, unlocking, mounting, changing keyslots or altering initramfs. Boot/system/swap mounts, conflicting mappings and changes to existing crypttab records are refused. Install cryptsetup and ensure the stable UUID link exists before deployment. An optional encrypted `crypttab_secrets.NAME.keyfile` must reference an already provisioned root-owned `/etc/cryptsetup-keys.d/NAME.key` with mode 0400 or 0600; key bytes are never read or copied. Preserve recovery access and review existing boot configuration before manual activation. No boot-critical entries are imported or managed.

Preview selected password-prompt records with `python3 scripts/sync-mounts.py --crypttab-name archive` (repeat per mapping; optional `--crypttab-file PATH`). The same flags work with sync-all. Keyfile-backed entries require manual vault configuration and are not imported. Review the UUID against the actual disk before deployment.

## systemd-boot policy

Optional `systemd_boot` stages reviewed settings for an existing UEFI systemd-boot installation. For example:

```python
systemd_boot = {
    "loader": {
        "timeout": 5,  # Positive menu timeout, 1–120 seconds.
        "console-mode": "keep",  # keep, auto, max, 0, 1 or 2.
        "editor": False,  # Optional disable of the boot command-line editor; enabling is not managed.
    },
    "entries": {"linux-current.conf": {"title": "Linux workstation"}},  # Optional existing stable Type 1 entry title.
}
```

The task verifies installed systemd-boot with read-only bootctl and locates independently mounted ESP/XBOOTLDR partitions. It refuses ambiguous or symlinked paths, boot-counting entries, missing files and simultaneous GRUB policy. Only the selected loader directives and existing Type 1 entry titles are changed; no default entry, kernel arguments, initrd, UKI, EFI boot order, Secure Boot or boot binaries are managed. It never installs or updates the loader or reboots. EFI variable overrides may take precedence. Review recovery access and the effective boot menu before rebooting; generated entry titles may later be replaced by kernel updates.

Preview portable loader options with `python3 scripts/sync-systemd.py --boot-loader-file /boot/efi/loader/loader.conf` (use the actual ESP path). The same flag works with sync-all. It never imports machine-generated entry IDs or firmware state. See [loader.conf](https://www.freedesktop.org/software/systemd/man/latest/loader.conf.html).

## Custom systemd units

`systemd_units` optionally manages reviewed service, timer, socket and path unit files and their drop-ins, under `/etc/systemd/system` or the configured user's `~/.config/systemd/user`. Define a mapping by scope and unit name. `content` is the complete unit file, `dropins` maps filenames ending in `.conf` to file contents. Files are marked as managed; a conflicting existing unmarked file is refused, while an identical reviewed file can be adopted. Omitted files are never removed. Reloads occur only after a changed file; `enabled`, `running` and `restart_on_change` are optional booleans, so unspecified service state is preserved. User lifecycle management requires a running user manager. File-only user configuration can be installed before login. Review unit semantics with systemd-analyze verify and ensure dependencies exist before deployment. Inline Environment and SetCredential directives, detected credentials and continuation lines are refused; keep secrets in separately protected files or supported vault consumers. No automatic import of arbitrary executable or transient state occurs.

```python
systemd_units = {
    "system": {
        "example.service": {
            "content": "[Service]\\nType=oneshot\\nExecStart=/usr/bin/true\\n",
        },
        "example.timer": {
            "content": "[Timer]\\nOnCalendar=daily\\n[Install]\\nWantedBy=timers.target\\n",
            "enabled": True,
            "running": True,
        },
    },
}
```

Preview selected regular files with `python3 scripts/sync-systemd.py --system-unit-file /etc/systemd/system/example.service --system-unit-file /etc/systemd/system/example.timer` or use `--user-unit-file` for user units. The same flags are forwarded by sync-all. Imports preserve existing desired definitions and do not infer enabled or running state.

## NetworkManager profiles

Set `network_profiles` to a mapping keyed by canonical profile UUID. Each entry requires `name` (the connection ID) and `kind` (`ethernet` or `wifi`). The task queries and modifies only the selected persistent settings of an existing matching profile, preserving all other properties and credentials. It does not invoke connection up/down or restart NetworkManager. Changes can take effect on a later activation. NetworkManager and nmcli must already be installed and accessible on the target. An absent profile is refused unless `create: True` is explicitly supplied; a duplicate connection name also blocks creation. New profiles are loaded from root-owned 0600 keyfiles, with autoconnect disabled unless explicitly enabled. Set `ssid` and `security` (`wpa-psk` or `sae`) for new Wi-Fi profiles, with the passphrase in encrypted `network_secrets.<uuid>.psk`. Existing credentials are not rotated. New profiles require portable printable ASCII names and SSIDs; complex names/security modes need manual provisioning. Never store PSKs in host data.

Supported persistent settings: `connection.autoconnect` (bool), `connection.autoconnect-priority` (integer), IPv4/IPv6 `method`, `dns` (IP list), `dns-search` (domain list), `ignore-auto-dns` (bool), `addresses` (CIDR list) and `gateway` (IP or empty string). Review changes that may affect future network access.

```python
network_profiles = {
    "12345678-1234-4234-8234-123456789abc": {
        "name": "Wired example", "kind": "ethernet",
        "settings": {"ipv4.dns": ["192.0.2.53"], "ipv4.ignore-auto-dns": True},
    },
}
```

List profiles locally with `nmcli -f NAME,UUID,TYPE connection show`, then preview `python3 scripts/sync-network.py --profile UUID` (repeatable); sync-all forwards `--network-profile UUID`. Only selected Ethernet/Wi-Fi persistent settings are imported, never credentials, SSIDs for creation, live leases, active routes, or automatically enabling creation. Existing declarations win. On hosts without NetworkManager skip this collector. See [NetworkManager keyfile documentation](https://networkmanager.dev/docs/api/latest/nm-settings-keyfile.html).

## Portable audio, security and desktop preferences

The optional `portable_preferences` mapping manages selected typed settings in the following families. Existing unrelated configuration is preserved. Dedicated toolkit fragments are not overwritten unless marked as managed; existing file contents are compared privately, with no raw configuration diff. User files are edited as the configured user. These options require the relevant software already installed and use standard Debian/Ubuntu paths. No service is restarted, no Bluetooth device is paired, no GPG keys are imported, and no display manager is enabled. Review changes and apply by restarting the affected application/service manually when safe. Omission leaves existing managed files untouched.

| Family | Destination | Supported options |
| --- | --- | --- |
| pipewire | ~/.config/pipewire/pipewire.conf.d/90-pyinfra-toolkit.conf | default.clock.rate, default.clock.allowed-rates (integer list), default.clock.quantum, default.clock.min-quantum, default.clock.max-quantum |
| wireplumber | ~/.config/wireplumber/wireplumber.conf.d/90-pyinfra-toolkit.conf | Boolean bluetooth.autoswitch-to-headset-profile, device.restore-profile, device.restore-routes, linking.allow-moving-streams, linking.follow-default-target, stream.restore-props, stream.restore-target (WirePlumber 0.5+) |
| bluetooth | /etc/bluetooth/main.conf | General.ControllerMode (dual/bredr/le), General.DiscoverableTimeout, General.PairableTimeout, General.FastConnectable, Policy.AutoEnable |
| sshd | /etc/ssh/sshd_config.d/00-pyinfra-toolkit.conf | PermitRootLogin (no/prohibit-password/forced-commands-only), PasswordAuthentication/KbdInteractiveAuthentication/PermitEmptyPasswords/X11Forwarding (no), PubkeyAuthentication (yes), AllowTcpForwarding (no/local/remote/yes), MaxAuthTries, LoginGraceTime, ClientAliveInterval, ClientAliveCountMax, Port |
| pam_limits | /etc/security/limits.d/90-pyinfra-toolkit.conf | Domain (user, @group, or *) to resource (nofile, nproc, memlock, core, fsize, stack, as) to soft/hard nonnegative integers |
| gpg | ~/.gnupg/gpg.conf | keyid-format (long/0xlong), default-key (public fingerprint), no-emit-version, no-comments, with-fingerprint (booleans) |
| gpg_agent | ~/.gnupg/gpg-agent.conf | default-cache-ttl, max-cache-ttl, default-cache-ttl-ssh, max-cache-ttl-ssh (seconds), enable-ssh-support |
| gdm | /etc/gdm3/custom.conf | daemon.WaylandEnable (bool) |
| sddm | /etc/sddm.conf.d/90-pyinfra-toolkit.conf | General.DisplayServer (x11/wayland/x11-user), General.Numlock (on/off/none), General.InputMethod (empty/qtvirtualkeyboard/ibus/compose), Theme.Current, Theme.CursorTheme, Theme.CursorSize (0–256), Theme.Font, Theme.EnableAvatars, X11.EnableHiDPI, Wayland.EnableHiDPI |
| greetd | /etc/greetd/config.toml | terminal.vt (integer 1–63) |
| kdeconnect_plugins | ~/.config/kdeconnect/DEVICE_ID/config | Existing paired device ID to reviewed plugin IDs and boolean enablement; see [KDE Connect preferences](configuration.md#kde-connect-preferences). |
| kdeconnect_plugin_settings | ~/.config/kdeconnect/DEVICE_ID/PLUGIN/config | Typed clipboard and notification-sending options; see [KDE Connect preferences](configuration.md#kde-connect-preferences). |
| fontconfig | ~/.config/fontconfig/conf.d/90-pyinfra-toolkit.conf | antialias, hinting, autohint, embeddedbitmap (bool), hintstyle, rgba, lcdfilter, sans-serif/serif/monospace (ordered preferred font family lists), aliases (named font to ordered preferred font families), rules (ordered conditional rendering assignments) |
| mc | ~/.config/mc/ini | Midnight-Commander.use_internal_edit, use_internal_view, auto_save_setup, editor_fill_tabs_with_spaces, editor_return_does_auto_indent, editor_syntax_highlighting, editor_line_state (booleans, Midnight-Commander. prefix); editor_tab_spacing (1–16); Panels.show_dot_files, show_backups, show_mini_info, mix_all_files, kilobyte_si, mark_moves_down (booleans, Panels. prefix). |
| gtk3, gtk4 | ~/.config/gtk-3.0/settings.ini, ~/.config/gtk-4.0/settings.ini | Settings.gtk-theme-name, gtk-icon-theme-name, gtk-font-name, gtk-cursor-theme-name, gtk-cursor-theme-size, gtk-enable-animations, gtk-cursor-blink, gtk-overlay-scrolling; gtk3 additionally supports gtk-application-prefer-dark-theme (all keys use the Settings. prefix). |

```python
portable_preferences = {
    "pipewire": {"default.clock.rate": 48000, "default.clock.allowed-rates": [44100, 48000]},
    "wireplumber": {"bluetooth.autoswitch-to-headset-profile": False},
    "bluetooth": {"Policy.AutoEnable": False},
    "pam_limits": {"@audio": {"nofile": {"soft": 4096, "hard": 8192}}},
    "gpg_agent": {"default-cache-ttl": 600},
    "fontconfig": {"hinting": True, "hintstyle": "hintslight", "monospace": ["DejaVu Sans Mono"]},
    "gtk3": {"Settings.gtk-font-name": "Noto Sans 11", "Settings.gtk-application-prefer-dark-theme": True},
    "gtk4": {"Settings.gtk-font-name": "Noto Sans 11", "Settings.gtk-cursor-theme-size": 24},
}
```

Midnight Commander preferences are reconciled by the always-included MC task together with its existing Solarized skin. It preserves unrelated sections, never imports history, paths, credentials, command definitions or confirmation policies, and creates a valid key file if missing. Close MC before deploying or importing; a running MC can save older settings on exit. Preview selected settings with `python3 scripts/sync-preferences.py --preference-file mc ~/.config/mc/ini`. The same flag works with sync-all.

GTK settings create or merge user settings.ini files, preserving unrelated sections and options. Themes and fonts must already be installed; label values are limited to 128 ASCII letters/digits, spaces, underscores, dots, commas, plus and minus signs, starting with a letter or digit and without surrounding whitespace. Cursor size accepts 0–256 (0 uses the default); animations, cursor blinking, overlay scrolling and the GTK 3 dark-theme preference are booleans. Numeric 0/1 in imported files are accepted as equivalent to false/true. No theme assets, CSS, modules, environment variables, recent files or session state are imported. Standard XDG paths only; desktop settings services, portals and application-specific settings (especially libadwaita and sandboxed apps) may override these defaults. Close relevant settings editors before deployment and reopen applications when needed. See [GTK 3 settings](https://docs.gtk.org/gtk3/class.Settings.html) and [GTK 4 settings](https://docs.gtk.org/gtk4/class.Settings.html).

Additional audio settings: PipeWire `clock.power-of-two-quantum`, `settings.check-quantum`, `settings.check-rate` (booleans). WirePlumber `stream.restore-default-targets`, `linking.pause-playback`, `linking.allow-passthrough`, `device.routes.mute-on-alsa-playback-removed`, `device.routes.mute-on-bluetooth-playback-removed` (booleans); `stream.default-playback-volume`, `stream.default-capture-volume`, `device.routes.default-sink-volume`, `device.routes.default-source-volume` (numeric linear volume 0.0–1.0, not percent); `bluetooth.profile-preference` (quality/latency). Use only options supported by the installed version, particularly newer WirePlumber 0.5 releases. Saved runtime settings may override these defaults; no live volumes, devices or playback are changed. See [PipeWire configuration](https://docs.pipewire.org/page_man_pipewire_conf_5.html) and [WirePlumber settings](https://pipewire.pages.freedesktop.org/wireplumber/daemon/configuration/settings.html).

SDDM greeter settings require the selected theme, font, cursor theme and input method to already be installed. The main `/etc/sddm.conf` may override the drop-in. `x11-user` requires compatible SDDM/Xorg. No autologin, authentication, session scripts or service restarts are managed. See [SDDM configuration](https://manpages.debian.org/trixie/sddm/sddm.conf.5.en.html).

For explicit Fontconfig substitutions, set `fontconfig` to `{"aliases": {"Arial": ["Liberation Sans", "DejaVu Sans"]}, "lcdfilter": "lcddefault"}`. This adds simple preferred-family aliases. Generic families use the existing dedicated keys. Font names are reviewed simple printable ASCII labels; install fonts separately. The LCD filter accepts lcdnone/lcddefault/lcdlight/lcdlegacy. The collector recognizes simple unqualified aliases and the supported conditional rules below; arbitrary expressions and external includes remain manual.

Conditional rendering uses an ordered `rules` list. Each rule has a `target` (`font` for the matched font or `pattern` for the request), a nonempty `tests` list and an `edits` mapping. Tests require `name`, `compare` and `value`: family/style use simple font labels, lang uses a language tag, and size/pixelsize/dpi use positive numbers up to 10000. Text comparisons are eq, not_eq, contains and not_contains; numeric comparisons are eq, not_eq, less, less_eq, more and more_eq. Edits support antialias, hinting, autohint, embeddedbitmap, hintstyle, rgba and lcdfilter with the same types as unconditional options. Rules are applied in their listed order within the selected target, after unconditional settings and aliases in the managed file. No arbitrary XML, includes, scan targets or expression-based edits are accepted.

```python
portable_preferences = {
    "fontconfig": {
        "rules": [
            {
                "target": "font",
                "tests": [{"name": "family", "compare": "eq", "value": "Noto Sans"}],
                "edits": {"hinting": False},
            },
        ],
    },
}
```

Only complete rules with the supported explicit attributes and scalar XML element types are imported; partially understood rules are skipped, not simplified. Existing inventory rules take precedence. Review rule ordering and effective font selection using Fontconfig's own utilities. See the [Fontconfig user guide](https://www.freedesktop.org/software/fontconfig/fontconfig-user.html).

SSH settings are deliberately restricted to selected directives; ensure the main sshd configuration includes the drop-in directory, validate with `sshd -t`, inspect effective settings with `sshd -T`, and retain a working administrative session before manually reloading. Earlier SSH directives may take precedence. PAM limits apply to new sessions only and do not alter the authentication stack. GnuPG false flags remove only the corresponding selected directive. Existing Bluetooth, GDM and greetd settings use a preserving line merge; ambiguous duplicate selected sections/options are refused. WirePlumber saved runtime settings may override static configuration.

Preview safe standard-path discovery with `python3 scripts/sync-preferences.py` (also included in sync-all). Use `--preference-file bluetooth /etc/bluetooth/main.conf` for explicit security/device-daemon settings; repeat FAMILY PATH for other reviewed files. Audio imports support simple scalar/list settings from reviewed fragments; complex nested expressions are not imported. Fontconfig imports recognize simple unconditional assignments, preferred aliases and supported explicit conditional rules. Automatic discovery never reads arbitrary profiles, vendor defaults or pairing keys. Existing inventory values take precedence. See [automatic portable preference discovery](configuration/preferences.md#automatic-portable-preference-discovery) for filters, device opt-ins and limitations.
