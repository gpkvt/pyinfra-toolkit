# On-demand Samba file exchange

Deploy and configure Samba shares with host-specific settings, controlled access and repeatable service management.

- **Shares:** Define exported paths
- **Access:** Manage users and permissions
- **Service:** Apply configuration safely


The optional Samba task provides two guest-accessible SMB shares for quick local file exchange over a trusted LAN/Wi-Fi connection or a temporary private hotspot:

- **Upload** is a shared dropbox. Guests can upload and write files, but cannot delete or rename files. The directory uses the sticky bit and uploaded files inherit its root ownership. All guest connections use the same Unix identity (nobody), so this is not a private per-device inbox and users are not isolated from one another. Do not use it for confidential uploads.
- **Download** is guest-readable and read-only. Publish files by copying them into the configured download directory on the server.

The task installs both the Samba server and `smbclient`, which provides a command-line client for testing guest share access directly from the server (for example, `smbclient -N //127.0.0.1/Upload -c 'ls'`). The service is deliberately **not enabled at boot**. On its first deployment, the task stops Samba and masks smbd.service; it does not start Samba or open the firewall. Starting Samba with `samba-start` creates a runtime marker so subsequent pyinfra deployments preserve that explicitly started session. `samba-stop` (including an idle-timeout stop) removes the marker, stops Samba and masks the service. The marker is stored under `/run`, so it is cleared on reboot. Run the deployed scripts when file exchange is needed:

    sudo samba-start
    # Connect from a client to \\server-address\Upload or \\server-address\Download
    sudo samba-stop

On systems that provide `/usr/share/samba/update-apparmor-samba-profile` and the `samba/smbd-shares` AppArmor profile include, the task adds a systemd drop-in to run the helper before `smbd` starts. This regenerates the AppArmor permissions for the configured share paths without disabling AppArmor. Systems without this integration are left unchanged.

## Automatic network selection

When you run `sudo samba-start`, the default `network_mode: "auto"`:

1. Reads NetworkManager device state and assigned addresses without performing an Internet reachability test. A connected Ethernet/Wi-Fi adapter is eligible only when its assigned address belongs to an explicitly allowed CIDR. If several qualify, the configured interface is preferred, then interface name order is used.
2. Binds Samba to the selected local addresses plus loopback. Incoming SMB is restricted to that adapter, those destination addresses and the intersection of the attached subnet and configured allowed networks.
3. If no physical LAN is connected or busy, selects a disconnected AP-capable Wi-Fi adapter and creates a temporary WPA2 hotspot. The default SSID is `Samba-Dropbox`; the default server address is `10.77.0.1`. The command prints SMB URLs and shows the new randomly generated Wi-Fi password only when invoked in a terminal.
4. Removes its exact temporary NetworkManager profile, DHCP unit, runtime firewall rules and Samba binding on stop, idle shutdown, orderly shutdown or a failed start. Repeated starts reuse the existing session and password; repeated stops are no-ops.

The hotspot is local-only: manual IPv4 addressing, an isolated DHCP-only dnsmasq process, no default gateway or DNS supplied to clients, no Internet forwarding, and no IPv6. NetworkManager does not use connection sharing. A dedicated nftables input/forward guard restricts hotspot access to DHCP and SMB; client isolation is requested from the AP driver. It does not expose other host services. The temporary PSK is kept in a root-only NetworkManager keyfile under /run, not in inventory, command arguments or service logs.

Automatic mode needs a running NetworkManager, an AP-capable managed Wi-Fi adapter with the radio available for fallback, systemd and active UFW. The task installs the supporting DHCP, nftables and iptables tools, but does not install/start NetworkManager or change existing network configuration. It never deliberately disconnects a connected adapter, turns on a blocked radio, changes your default route or adopts another hotspot. A connected but untrusted LAN, a busy adapter, an unavailable AP, an overlapping private subnet or inaccessible firewall causes a clear refusal rather than an unrestricted guest service. CIDRs are not proof of network identity; only start on trusted networks.

Automatic mode appends uniquely tagged, interface/destination-scoped runtime rules to the existing UFW user chains. Earlier configured deny rules remain in force. It does not write persistent UFW allowances. The session monitor checks for lost network identity, address, DHCP service or firewall rules and stops the session if those checks fail; a UFW reload may close access and trigger shutdown. Do not flush the firewall during a session. The monitor does not roam between networks during a transfer; start a new session after stopping the old one.

The explicit `network_mode: "fixed"` retains the earlier interface and configured LAN/VPN CIDR behavior, including the original UFW allow/remove commands. Use it for VPNs or hosts without NetworkManager. Stop an existing fixed-mode session using the previous installed stop command before upgrading to automatic mode; changing the mode while a session is active is refused. No AP or network connection is activated during deployment or a deployment dry run.

## Configuration

Set a top-level samba mapping in host data:

    samba = {
        "enabled": True,
        "network_mode": "auto",
        "interface": "enp3s0",
        "ap_interface": None,
        "ap_ssid": "Samba-Dropbox",
        "ap_network": "10.77.0.0/24",
        "allowed_networks": ["192.168.1.0/24", "10.20.0.0/24"],
        "idle_timeout": 3600,  # 0 disables automatic shutdown
        "workgroup": "WORKGROUP",
        "server_string": "On-demand file exchange",
        "upload": {"path": "/srv/samba/upload"},
        "download": {"path": "/srv/samba/download"},
    }

| Key | Default | Description |
| --- | --- | --- |
| enabled | False | Opts into installation and configuration. |
| network_mode | auto | Automatic trusted LAN detection and offline hotspot fallback; fixed retains explicit LAN/VPN behavior. |
| interface | lo | Preferred LAN adapter in auto mode (lo means no preference); exact interface binding in fixed mode. |
| ap_interface | None | Optional specific disconnected AP-capable Wi-Fi adapter. |
| ap_ssid | Samba-Dropbox | Simple Wi-Fi name (1–32 ASCII letters, digits, spaces, dots, underscores or hyphens; no trailing space). |
| ap_network | 10.77.0.0/24 | Non-overlapping RFC1918 IPv4 /24; server uses its first host address. |
| allowed_networks | required | Non-empty list of trusted IPv4/IPv6 CIDRs; in auto mode intersected with the selected attached subnet. The isolated AP uses its own subnet. |
| idle_timeout | 1800 | Stop Samba after this many seconds without incoming SMB packets from allowed networks; any non-negative integer is accepted, and 0 disables idle shutdown. Automatic mode continues checking network and firewall safety. Checks run every 60 seconds. |
| workgroup | WORKGROUP | SMB workgroup. |
| server_string | On-demand file exchange | Server description. |
| upload.path | /srv/samba/upload | Persistent upload directory. |
| download.path | /srv/samba/download | Persistent download directory. |

Both paths must be distinct absolute paths. The task creates them if absent and never deletes their contents. Upload files and directories are owned by root with group `nogroup`; the upload directory and its subdirectories have the sticky bit set. This allows guests to create and write uploads while preventing the guest identity from deleting or renaming entries owned by root. Deployment conditionally migrates existing upload contents to these ownership and sticky-bit rules without changing file contents. Download files are not modified by Samba. Place files in the download directory using normal server-side tools and ensure they are world-readable.

Automatic mode counts incoming SMB traffic only on the selected interface and allowed source/destination addresses. The systemd timer checks every 60 seconds and stops the complete session after the configured idle period (default 30 minutes), or when a required network/firewall resource disappears. A timeout of zero disables idle-based shutdown, not network safety checks. Fixed mode retains its dedicated nftables traffic counter and optional idle timer.

The scripts are installed as /usr/local/sbin/samba-start and /usr/local/sbin/samba-stop. If /usr/local/sbin is not in the invoking user's PATH, call them by absolute path.

## Security

Use only a trusted LAN/VPN or the temporary WPA2 hotspot. Anyone given the Wi-Fi password may access both guest shares. Guest upload is intentionally frictionless, but all guests share one Unix identity and can write uploaded files. They cannot delete or rename entries protected by the sticky bit. Anyone with network access to TCP 445 can read the Download share and upload to Upload. Restrict allowed_networks to trusted CIDRs, do not forward TCP 445 from the internet, and stop the service when it is not needed. The firewall rules are temporary operational state: deployment does not open them, and automatic-mode stop removes only session-owned rules. If cleanup fails, the guard and runtime journal are retained and an error is reported; retry samba-stop. Inspect failures with `sudo journalctl -u pyinfra-samba-session.service -n 30 --no-pager`. UFW reverse synchronization excludes incoming Samba allowances, including unrestricted TCP 445 and legacy NetBIOS service ports, so temporary access is not imported as permanent configuration. Existing inventory rules are preserved for manual review.

The task does not create Samba user accounts, perform automatic cleanup, or automatically start the service after reboot.
