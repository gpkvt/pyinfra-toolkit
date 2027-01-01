# System and user configuration samples

Add individual samples to the appropriate host or group data file. Merge each sample into the existing assignment when the key is already defined. See [inventory placement](configuration-examples.md).

- **System** — APT, operating-system settings and local security
- **Network** — SSH, VPN, file sharing and firewall
- **Applications** — shells, desktop applications and user settings

## Core tasks

??? example "Configuration preflight"

    These two files can both apply to the same target. Keep each top-level key in one applicable source. Preflight runs automatically on full and partial deployments. See [duplicate-key checks](configuration.md#duplicate-configuration-keys).

    ```python
    # group_data/@local.py
    timezone = "Etc/UTC"

    # group_data/workstation.py
    storage = {"enabled": True}
    ```

??? example "APT packages and signed repositories"

    The repository definition is disabled until you replace the example URLs and verify its signing key. See [APT fields](configuration.md#packages-and-repositories).

    ```python
    apt_packages = ["curl", "git"]
    apt_sources = {
        "example": {
            "enabled": False,
            "key": {
                "url": "https://packages.example.org/signing-key.asc",
                "path": "/etc/apt/keyrings/example.asc",
            },
            "repository": {
                "url": "https://packages.example.org/debian",
                "distribution": "stable",
                "components": ["main"],
            },
        },
    }
    ```

??? example "Hosts file"

    A nonempty list sets the names for an address. An empty list removes the entry for that address.

    ```python
    hostnames = {"192.0.2.20": ["lab.example.com", "lab"]}
    ```

??? example "Sudoers drop-in"

    Use an existing group. This example requires authentication to run one fixed command. The generated drop-in is validated with visudo. To revoke the rules, set an empty list and deploy again. Make sure the deployment account does not depend on them for its own sudo access.

    ```python
    sudoers_rules = ["%operators ALL=(root) /usr/bin/systemctl status cron.service"]
    ```

??? example "Hostname, timezone, locale, editors and keyboard"

    Use a locale available on the target. For other constraints and defaults, see [system settings](system.md).

    ```python
    hostname = "lab-node"
    timezone = "Etc/UTC"
    locale = "en_US.UTF-8"
    editor = "nano"
    visual_editor = "nano"
    keyboard = {"layout": "us", "model": "pc105", "variant": "", "options": ""}
    ```

??? example "Kernel parameters and udev"

    The example udev rule adds a device alias for a device identified by its serial. Replace the illustrative serial with the intended device's value. See [sysctl](system.md#kernel-parameters-sysctl) and [udev rules](system.md#udev-rules).

    ```python
    sysctl = {"vm.swappiness": 10}
    udev = {
        "70-example-serial.rules": (
            'SUBSYSTEM=="tty", ENV{ID_SERIAL_SHORT}=="EXAMPLE123", SYMLINK+="lab-console"'
        ),
    }
    ```

??? example "USBGuard"

    Use the disabled example while preparing policy. Generate and review rules for the target before setting enabled to True. See [USBGuard](system.md#usbguard).

    ```python
    usbguard = {
        "enabled": False,
        "implicit_policy": "block",
        "present_device_policy": "apply-policy",
        "rules": ["allow id 1d6b:0002"],
    }
    ```

??? example "SSH identity and authorized keys"

    The first setting generates a key if it is absent. Replace the commented placeholder with complete public keys when managing authorization. Check existing access and keep a recovery login. Put any key passphrases in [the vault](secrets.md).

    ```python
    ssh_keys = [{"name": "id_lab", "type": "ed25519", "comment": "lab account"}]
    ssh_authorized_keys_enabled = False
    # ssh_authorized_keys = {"deploy": ["ssh-ed25519 REPLACE_WITH_PUBLIC_KEY"]}
    ```

??? example "Git, deployed scripts and Midnight Commander"

    These core tasks use the configured account and home directory. Git optionally takes a list of credential URLs in the encrypted vault's git_credentials key. See [vault fields](secrets.md#supported-top-level-keys).

    ```python
    username = "deploy"
    usergroup = "deploy"
    homedir = "/home/deploy"
    ```

??? example "Fonts"

    Core font packages are installed automatically. This flag opts in to Powerline-patched fonts.

    ```python
    powerline_fonts = True
    ```

## Network and access

??? example "SSH client settings"

    Use a real target alias and an existing SSH identity. See the [baseline policy](configuration.md#ssh-client-configuration).

    ```python
    ssh_config = {
        "lab": "HostName lab.example.com\nUser deploy\nPort 2222\nIdentityFile ~/.ssh/id_lab",
    }
    ```

??? example "WireGuard interface and automatic VPN"

    Replace the example addresses, interface and LAN CIDR. Supply matching privatekey and peers under the encrypted wireguard.home key. With vpn_enabled set to True, deployment starts the configured interface outside the LAN. See [network settings](configuration/system.md#network-and-name-resolution).

    ```python
    wireguard_enabled = True
    wireguard_config = {
        "home": {"interface": {"Address": ["10.10.0.2/32"], "DNS": "10.10.0.1"}},
    }
    wireguard_interface = "home"
    local_network_cidr = "192.168.50.0/24"
    vpn_enabled = True
    ```

??? example "Syncthing"

    The service runs for the configured user. Optional device and folder mappings are documented in [Syncthing configuration](configuration/services.md#syncthing).

    ```python
    syncthing = {"enabled": True, "gui_address": "127.0.0.1:8384"}
    ```

??? example "Music Player Daemon (MPD)"

    Install the server and/or the terminal clients. Both roles are disabled by default; the server listens on loopback unless explicitly configured otherwise.

    ```python
    mpd = {
        "server": {"enabled": True, "music_directory": "/srv/music", "manage_acl": True},
        "client": {"enabled": True},
    }
    ```

    On a desktop with PipeWire, set `"mode": "user"` and use the user's music directory instead. See [MPD configuration](configuration.md#music-player-daemon-mpd) for migration, library permissions and remote access.

??? example "On-demand Samba"

    Configure trusted LAN CIDRs and optionally a preferred adapter. Automatic mode creates an isolated WPA2 hotspot when offline; use fixed mode for an explicitly selected VPN. Use the deployed Samba commands to start and stop sharing. See [Samba](samba.md).

    ```python
    samba = {
        "enabled": True,
        "network_mode": "auto",
        "interface": "enp3s0",
        "ap_ssid": "Samba-Dropbox",
        "allowed_networks": ["192.168.50.0/24"],
        "idle_timeout": 1800,
        "upload": {"path": "/srv/samba/upload"},
        "download": {"path": "/srv/samba/download"},
    }
    ```

??? example "UFW"

    This example allows TCP 2222 from a single management subnet. Adapt the rule to the actual connection before enabling it. See [firewall settings](configuration/services.md#firewall).

    ```python
    ufw = {
        "management-ssh": {"action": "Allow", "rule": "from 192.168.50.0/24 to any port 2222 proto tcp"},
    }
    ```

??? example "AppArmor"

    Use the path of a profile installed on the target. This SSH path is an example and depends on the distribution and packages.

    ```python
    apparmor_enabled = True
    apparmor_profiles = [
        {"path": "/etc/apparmor.d/usr.sbin.sshd", "names": ["/usr/sbin/sshd"]},
    ]
    ```

## User and desktop applications

??? example "Cron"

    Use a stable name and scope to update or remove the entry. See [schedule fields](tasks.md#cron-jobs).

    ```python
    cron_jobs = [
        {"name": "report-disk-space", "command": '/usr/bin/df -h > "$HOME/disk-space.txt"',
         "scope": "user", "hour": "7", "minute": "15"},
    ]
    ```

??? example "Flatpak"

    Flatpak must already be installed on the target; otherwise the task is skipped with a warning. The application is installed in user scope.

    ```python
    flatpak_packages = ["org.gimp.GIMP"]
    ```

??? example "Zsh"

    List only imports present on the host. Review plugin sources before enabling them.

    ```python
    zsh = True
    zshrc_imports = []
    zplug_plugins = ["zsh-users/zsh-autosuggestions"]
    ```

??? example "tmux"

    Enable the managed tmux configuration for the configured user.

    ```python
    tmux = True
    ```

??? example "Powerline"

    Enable the prompt configuration and optionally install patched fonts.

    ```python
    powerline = True
    powerline_fonts = True
    ```

??? example "Mullvad Browser extensions and preferences"

    Replace the illustrative HTTPS XPI URL with the verified download URL for the specified extension ID. Omit the extensions mapping if you only manage preferences. See [Mullvad configuration and sync](configuration/preferences.md#mullvad-browser-reverse-sync).

    ```python
    mullvad_browser_enabled = True
    mullvad_extensions = {
        "uBlock Origin": {
            "id": "uBlock0@raymondhill.net",
            "url": "https://addons.example.org/ublock-origin.xpi",
        },
    }
    mullvad_browser_prefs = {"browser.tabs.warnOnClose": True}
    ```

??? example "VSCodium settings and extensions"

    The task merges these settings into user settings and installs missing extension IDs.

    ```python
    vscodium_enabled = True
    vscodium = {
        "extensions": ["redhat.vscode-yaml"],
        "settings": {"editor.tabSize": 4, "files.trimTrailingWhitespace": True},
    }
    ```

??? example "Proton applications"

    This example selects only Drive CLI. Unspecified application switches default to True when the Proton feature is selected.

    ```python
    proton = {
        "mail": False, "bridge": False, "vpn": False, "pass": False,
        "drive_cli": True, "drive_cli_version": "latest",
    }
    ```
