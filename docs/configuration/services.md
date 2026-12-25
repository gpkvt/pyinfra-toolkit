# Service configuration

Shared service integrations and non-Docker service configuration. Docker applications have dedicated operator pages in the [Docker service catalog](../docker-services.md).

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

`docker` service configuration is independent of encrypted credentials. Put Miniflux credentials and the optional Vaultwarden admin-token hash in the encrypted secrets file; see [Secrets management](../secrets.md).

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

Set `hostname`, `caddy` or `dehydrated` to `False` independently; set `sablier: {"enabled": False}` for always-running services. Use `docker_caddy_defaults` for shared directives, and `caddy_replace: True` with a custom Caddy dictionary for full replacement. Firefly III supports `fints_domain`, `fints_port` and corresponding `fints_hostname`, `fints_caddy`, `fints_dehydrated` overrides. Its opt-in `fints_bank_sync` setting is `"off"` (default), `"booked"` (preview provisional entries) or `"effective"` (import provisional entries); both enabled modes use the reported provisional net amount directly as the final balance, as supplied by ING; see [Firefly III in Docker services](../docker.md) for bank snapshot and ledger behavior. AdGuard Home uses `web_port`; WG-Easy uses `ui_port`. Certificate discovery respects the existing zone allowlist and blacklist.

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
