# System and network configuration

This page covers host-level settings outside the workstation role and Docker service catalog.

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
- `flatpak_packages`: list of Flatpak application IDs. `tasks/flatpak.py` is included only when Flatpak is already installed on the target. Otherwise it is skipped, with a warning if `flatpak_packages` is not empty. Flatpak installations and updates retry failures three times with five seconds between retries, then allow the remaining deployment tasks to continue if the remote remains unavailable. Errors remain visible; unsuccessful packages are not considered installed and must be retried later.

Example:

```python
apt_packages = ["curl", "git", "rsync"]
flatpak_packages = ["org.mozilla.firefox"]
```

Review third-party repository URLs, distributions, architectures and signing-key sources before enabling them.

## System hardening and access

| Setting | Consumed by | Purpose |
| --- | --- | --- |
| `sysctl` | `tasks/system.py` | Kernel parameters, applied immediately and persisted in `/etc/sysctl.d/99-local.conf`. Removed entries are [removed from that file](../system.md#removed-parameters-and-rules). |
| `udev` | `tasks/system.py` | Mapping of `.rules` filenames to rule contents. Files of removed entries are [deleted](../system.md#removed-parameters-and-rules). |
| `usbguard` | `tasks/system.py` | Daemon policy and explicit device authorization rules; import active policy with `sync-usbguard.py` (see [System configuration](../system.md)). |
| `sudoers_rules` | `tasks/sudo.py` | Custom sudoers lines installed after `visudo` validation. An empty or missing list revokes previously deployed rules; a `99-local` file without the managed header is kept. |
| `ssh_keys` | `tasks/ssh_keys.py` | SSH keypair definitions to generate when absent. |
| `ssh_authorized_keys` | `tasks/ssh_keys.py` | Mapping of users to authorized public keys. |
| `ssh_config` | `tasks/ssh_config.py` | SSH client configuration rendered from a template. |
| `apparmor_profiles` | `tasks/apparmor.py` | Profiles to enforce. |

For detailed validation, file paths and safety considerations, see [System configuration](../system.md) and [Task reference](../tasks.md).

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

## On-demand Samba file exchange

The optional top-level `samba` mapping enables a guest-accessible file exchange server with a shared writable `Upload` dropbox and a read-only `Download` share. The task leaves Samba stopped and masked. By default, `sudo samba-start` selects a connected trusted wired/Wi-Fi subnet; if no physical LAN is connected, it starts a temporary WPA2 access point with local DHCP and no Internet sharing. The AP requires a running NetworkManager, a disconnected AP-capable Wi-Fi adapter and active UFW. Configure trusted CIDRs explicitly; set `network_mode: "fixed"` to retain the previous explicit LAN/VPN binding. Stop an existing legacy session before upgrading. `samba-stop` and idle shutdown remove the owned session network and firewall resources. Upload guests share one Unix identity and can write one another's files; this is not private per-device storage. See [Samba documentation](../samba.md) for the full configuration and security model.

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
  See the [Linkwarden sync commands](../command-reference.md#linkwarden-bookmarks) for preview and write modes.
- Homepage can receive widget API keys through `secrets.docker.homepage.environment`, which override matching host-data environment defaults.
- Vaultwarden optionally uses `secrets.docker.vaultwarden.admin_token` for its Argon2 PHC admin-token hash.

The absence of `secrets.json.gpg` does not stop the whole deployment; the host then has an empty secrets dictionary. See [Secrets management](../secrets.md) for the supported structure.

## Adding a host

See [local and remote inventory examples](../configuration-examples.md#local-and-remote-inventory) for a complete inventory snippet.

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
