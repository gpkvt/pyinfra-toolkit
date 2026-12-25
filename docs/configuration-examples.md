# Configuration examples

Use these examples to assemble host and group data for a Debian or Ubuntu target. Edit the existing assignment when a key is already defined in an applicable file.

- **Inventory** — define local and SSH targets.
- **Host data** — set account details, packages and scheduled jobs.
- **Optional features** — configure workstation and server roles, plus Docker endpoints.

MinIO is configured under `docker.minio`; its root username and password belong in the encrypted vault. See [MinIO Docker service](docker/minio.md) for ports, image override, storage and full example.

Open the collapsible samples for [system and user features](system-examples.md), [workstation and COSMIC features](workstation-examples.md), [server services](server-examples.md) or [Docker applications and lifecycle](docker-examples.md).

## Local and remote inventory

For a separate deployment inventory, create `lab.py` in the repository root. This example uses a documentation IP address and an existing remote account with sudo access. Replace those values before connecting.

```python
production = [
    ("@local", {"_sudo": True}),
    (
        "lab-node",
        {
            "ssh_hostname": "192.0.2.20",
            "ssh_port": 22,
            "ssh_user": "deploy",
            "_sudo": True,
        },
    ),
]
workstation = ["@local"]
server = ["lab-node"]
```

| Parameter | Value in this example | Purpose |
| --- | --- | --- |
| Target name | `lab-node` | Inventory alias used by `--limit` and the basename of `group_data/lab-node.py`. |
| `ssh_hostname` | `192.0.2.20` | Address or DNS name used for the connection. |
| `ssh_port` | `22` | Remote SSH port. |
| `ssh_user` | `deploy` | SSH login account. |
| `_sudo` | `True` | Run privileged operations using sudo. |
| `workstation` | `["@local"]` | Load `group_data/workstation.py` for the local target. |
| `server` | `["lab-node"]` | Load `group_data/server.py` for the remote server target. |

Preview only the remote target with `uv run pyinfra lab.py deploy.py --limit lab-node --dry --diff`. Review the applicable data files and test access first. See [Host configuration](configuration.md#which-files-are-used) for loading rules and [Secrets](secrets.md) for target-scoped credentials.

## Basic host data and a user cron job

Place the following in `group_data/lab-node.py` or adapt it in `group_data/@local.py`. Replace the identity with a user, group and home directory that already exist on the target. The deployment SSH account and the user receiving configuration can differ.

```python
hostname = "lab-node"  # System hostname.
username = "deploy"  # Existing account that receives user configuration.
usergroup = "deploy"  # Existing group used for file ownership.
homedir = "/home/deploy"  # Absolute path to the configured user's home.
timezone = "Etc/UTC"  # IANA timezone name.
locale = "en_US.UTF-8"  # Locale to manage, or None to skip.
editor = "nano"  # Default command-line editor.
apt_packages = ["curl", "nano"]  # Additional packages from configured APT sources.

cron_jobs = [
    {
        "name": "report-disk-space",  # Stable name used to update or remove the job.
        "command": "/usr/bin/df -h > /home/deploy/disk-space.txt",  # Command run by cron.
        "scope": "user",  # Use "root" only for jobs requiring elevated privileges.
        "hour": "7",  # Run at 07:15 in the cron daemon's timezone.
        "minute": "15",  # Required schedule field for this example.
    },
]
```

To remove the managed cron entry, set `"present": False` on the same name and scope and deploy. See the [cron field reference](tasks.md#cron-jobs), [system settings](system.md) and [APT repository settings](configuration.md#packages-and-repositories).

## Workstation group and host-only features

Use `group_data/workstation.py` for settings shared by every member of that inventory group:

```python
storage = {"enabled": True}  # Install SMART and NVMe diagnostic tools.
peripherals = {
    "enabled": True,  # Include the peripherals task.
    "printing": True,  # Install printer support and enable CUPS.
    "scanning": False,  # Skip scanner packages.
}
```

For a feature specific to one machine, use that target's data file. This example starts a user-level Syncthing service with a loopback GUI:

```python
syncthing = {
    "enabled": True,  # Include the Syncthing task.
    "gui_address": "127.0.0.1:8384",  # Keep the web GUI local.
    "devices": {},  # Trusted remote device IDs and selected settings.
    "folders": {},  # Selected folder definitions and additive sharing.
}
```

For MPD, choose the server and client roles independently. On a local playback machine:

```python
mpd = {
    "server": {"enabled": True},  # Enable MPD with loopback and default ALSA output.
    "client": {"enabled": True},  # Install mpc and ncmpcpp.
}
```

On a separate client machine, enable only `mpd.client.enabled`. See [MPD configuration](configuration.md#music-player-daemon-mpd) for remote access restrictions and library permissions.

Keep each applicable top-level key in one place. For example, to vary `peripherals` by host, move it out of the shared group and define it per host. See [workstation parameters](configuration/workstation.md#feature-settings), [COSMIC components](feature-reference.md#cosmic-subfeatures) and [backup configuration](configuration.md#restic-backup-to-proton-drive).

## Docker service with a generated endpoint

This example adds a Forgejo service and publishes its web endpoint through the toolkit's generated Caddy configuration. Use a domain you control and configure DNS and the [certificate prerequisites](configuration.md#caddy-and-sablier) before applying it.

```python
docker_install = True  # Install Docker when services are configured.
caddy_enabled = True  # Allow deployment of generated Caddy routes.
docker = {
    "forgejo": {
        "image": "codeberg.org/forgejo/forgejo:17",  # Select the image tag.
        "port": 8027,  # Host HTTP port used by the reverse proxy.
        "domain": "git.example.com",  # Hostname used to derive the web endpoint.
        "ssh_server": False,  # Skip publishing a separate SSH clone port.
        "sablier": {"enabled": False},  # Keep Forgejo available outside on-demand sessions.
    },
}
```

| Parameter | Purpose |
| --- | --- |
| `image` | Service-specific image or tag override where supported. |
| `domain` | Opt into endpoint discovery. Check each application's expected format in [Docker services](docker.md). |
| `port` | Published HTTP port for Forgejo. AdGuard Home uses `web_port` and WG-Easy uses `ui_port`. |
| `hostname` | Set to `False` to skip this endpoint's generated hosts-file mapping. |
| `caddy` | Set to `False` to skip this endpoint's generated proxy, or supply a mapping of directive overrides. |
| `caddy_replace` | Set to `True` with a custom `caddy` mapping to replace the generated directives. |
| `dehydrated` | Set to `False` to skip this endpoint's automatic certificate discovery. |
| `sablier.enabled` | Set to `False` to opt a service out when the global provider is enabled. |

Add the Forgejo entry to your existing `docker` mapping. During a full deployment, cleanup can remove obsolete managed containers for services dropped from that mapping. Persistent data stays in bind mounts below `homedir/.docker/`. See [Docker lifecycle and cleanup](docker.md#how-deployment-works) and [command examples](command-reference.md#deploy-a-selected-task).
