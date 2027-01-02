# pylint: disable=line-too-long, undefined-variable

"""
Configure and execute local infrastructure provisioning tasks using pyinfra.

Task execution: Core tasks are always included:
    - apt
    - hosts
    - scripts
    - mc
    - git

Optional tasks are included depending on available software,
host configuration, and configured secrets.
"""

import os
from pathlib import Path

from pyinfra import host, local, logger
from pyinfra.api.exceptions import PyinfraError
from pyinfra.facts.server import Which

from common import VaultError, host_secrets, initialize
from helpers.task_selection import selectable_tasks
from helpers.docker_config import resolve_docker_config
from tasks.config_preflight import deployment_inventory_error, print_usage

print_usage()

remote_inventory_marker = Path(__file__).resolve().parent / ".pyinfra-remote-inventory"
if remote_inventory_marker.exists() or remote_inventory_marker.is_symlink():
    raise PyinfraError("Remote-only inventory: use make dry-run/deploy INVENTORY=protondrive or scripts/config-backup.py run")

# Static selection interface for independent frontends. The project still validates
# selections against its own orchestration at execution time.
PYINFRA_MANAGER_TASKS = (
    "tasks/apparmor.py",
    "tasks/apt.py",
    "tasks/caddy.py",
    "tasks/cron.py",
    "tasks/docker.py",
    "tasks/docker/adguard_home.py",
    "tasks/docker/appflowy.py",
    "tasks/docker/firefly-iii.py",
    "tasks/docker/forgejo.py",
    "tasks/docker/grav.py",
    "tasks/docker/homeassistant.py",
    "tasks/docker/homepage.py",
    "tasks/docker/huginn.py",
    "tasks/docker/linkwarden.py",
    "tasks/docker/mdmesh.py",
    "tasks/docker/miniflux.py",
    "tasks/docker/minio.py",
    "tasks/docker/nextcloud.py",
    "tasks/docker/nocodb.py",
    "tasks/docker/paperless.py",
    "tasks/docker/portainer.py",
    "tasks/docker/snipe-it.py",
    "tasks/docker/tasmoadmin.py",
    "tasks/docker/timetagger.py",
    "tasks/docker/vaultwarden.py",
    "tasks/docker/wallabag.py",
    "tasks/docker/wg-easy.py",
    "tasks/docker/grafana.py",
    "tasks/docker/prometheus.py",
    "tasks/docker/redis.py",
    "tasks/docker/rabbitmq.py",
    "tasks/docker/icinga.py",
    "tasks/docker/munin.py",
    "tasks/docker/postfix.py",
    "tasks/docker/mosquitto.py",
    "tasks/docker/dnscrypt_proxy.py",
    "tasks/fail2ban.py",
    "tasks/dropbear.py",
    "tasks/docker_cleanup.py",
    "tasks/docker_container.py",
    "tasks/docker_power.py",
    "tasks/docker_sablier.py",
    "tasks/flatpak.py",
    "tasks/fonts.py",
    "tasks/git.py",
    "tasks/github_repositories.py",
    "tasks/hosts.py",
    "tasks/mc.py",
    "tasks/mpd.py",
    "tasks/mullvad_extensions.py",
    "tasks/powerline.py",
    "tasks/proton.py",
    "tasks/samba.py",
    "tasks/scripts.py",
    "tasks/server/deploy.py",
    "tasks/server/firewall.py",
    "tasks/server/nginx.py",
    "tasks/server/ssh.py",
    "tasks/server/vpn.py",
    "tasks/ssh_config.py",
    "tasks/ssh_keys.py",
    "tasks/sudo.py",
    "tasks/syncthing.py",
    "tasks/system.py",
    "tasks/tmux.py",
    "tasks/ufw.py",
    "tasks/vpn.py",
    "tasks/vscodium.py",
    "tasks/wireguard.py",
    "tasks/workstation/backup.py",
    "tasks/workstation/cosmic/appearance.py",
    "tasks/workstation/cosmic/config_files.py",
    "tasks/workstation/cosmic/deploy.py",
    "tasks/workstation/cosmic/dock.py",
    "tasks/workstation/cosmic/input.py",
    "tasks/workstation/cosmic/panel.py",
    "tasks/workstation/cosmic/shortcuts.py",
    "tasks/workstation/cosmic/window_management.py",
    "tasks/workstation/cosmic/workspaces.py",
    "tasks/workstation/desktop.py",
    "tasks/workstation/hardware.py",
    "tasks/workstation/limusic.py",
    "tasks/workstation/maintenance.py",
    "tasks/workstation/peripherals.py",
    "tasks/workstation/power.py",
    "tasks/workstation/storage.py",
    "tasks/zfs.py",
    "tasks/zsh.py",
)

# Discover selectable entrypoints from the orchestration itself.
selection = os.environ.get("PYINFRA_TOOLKIT_TASKS")
selected_tasks = set(selection.split(",")) if selection is not None else None
if selected_tasks is not None and not selected_tasks <= selectable_tasks(Path(__file__).resolve().parent):
    raise ValueError("Unsupported partial deployment task")


def include_selected(path):
    """Preserve the normal configuration gates and order for selected tasks."""
    if path == "tasks/server/deploy.py":
        if server_ssh_enabled and (selected_tasks is None or server_ssh_selection):
            local.include(path)
    elif path == "tasks/server/firewall.py":
        if selected_tasks is None or path in selected_tasks or (server_firewall_enabled and server_ufw_selection):
            local.include(path)
    elif path == "tasks/system.py":
        if selected_tasks is None or path in selected_tasks or (server_ssh_enabled and server_ssh_selection):
            local.include(path)
    elif selected_tasks is None or path in selected_tasks:
        local.include(path)
    elif path in ("tasks/docker.py", "tasks/docker_sablier.py", "tasks/docker_container.py"):
        if (any(task.startswith("tasks/docker/") for task in selected_tasks)
                or ("tasks/docker_container.py" in selected_tasks and path != "tasks/docker_container.py")
                or (path == "tasks/docker.py" and selected_tasks.intersection(
                    {"tasks/caddy.py", "tasks/docker_sablier.py", "tasks/docker_power.py"}
                ))):
            local.include(path)
    elif path == "tasks/workstation/cosmic/deploy.py":
        if any(task.startswith("tasks/workstation/cosmic/") for task in selected_tasks):
            local.include(path)


# Mandatory read-only preflight, including partial deployments and dry runs.
# Check every active target before any initialization or operation preparation.
if preflight_error := deployment_inventory_error(host.inventory):
    raise PyinfraError(preflight_error)
try:
    initialize(host)
except VaultError as error:
    raise PyinfraError(str(error)) from None
server_config = host.data.get("server", {})
server_role_enabled = server_config.get("enabled", False)
server_firewall_enabled = server_role_enabled and server_config.get("firewall", {}).get("enabled", False)
server_vpn_enabled = server_role_enabled and server_config.get("vpn", {}).get("enabled", False)
server_ssh_enabled = server_role_enabled and server_config.get("ssh", {}).get("enabled", False)
server_ufw_selection = selected_tasks is not None and "tasks/ufw.py" in selected_tasks
server_ssh_selection = selected_tasks is not None and "tasks/server/ssh.py" in selected_tasks
server_manages_wireguard = server_vpn_enabled and (selected_tasks is None or "tasks/server/vpn.py" in selected_tasks)
server_manages_ufw = server_firewall_enabled and (
    selected_tasks is None or "tasks/server/firewall.py" in selected_tasks or server_ufw_selection
)


local_network_cidr = host.data.get("local_network_cidr")
wireguard_interface = host.data.get("wireguard_interface")

# Tasks
include_selected("tasks/apt.py")
include_selected("tasks/hosts.py")
include_selected("tasks/sudo.py")
include_selected("tasks/server/deploy.py")
include_selected("tasks/system.py")
if host.data.get("fail2ban", {}).get("enabled", False) or (selected_tasks and "tasks/fail2ban.py" in selected_tasks):
    include_selected("tasks/fail2ban.py")
if host.data.get("dropbear", {}).get("enabled", False) or (selected_tasks and "tasks/dropbear.py" in selected_tasks):
    include_selected("tasks/dropbear.py")
if host.data.get("zfs", {}).get("enabled", False) or (selected_tasks and "tasks/zfs.py" in selected_tasks):
    include_selected("tasks/zfs.py")

# Server services are opt-in and run after shared SSH policy reconciliation.
if server_role_enabled:
    if server_config.get("firewall", {}).get("enabled", False):
        include_selected("tasks/server/firewall.py")
    if server_config.get("vpn", {}).get("enabled", False):
        include_selected("tasks/server/vpn.py")
    if server_config.get("ssh", {}).get("enabled", False):
        include_selected("tasks/server/ssh.py")
    if server_config.get("nginx", {}).get("enabled", False):
        include_selected("tasks/server/nginx.py")
    if server_config.get("wg_easy", {}).get("enabled", False):
        # WG-Easy remains a Docker service; enable it through the server role
        # while preserving any service-specific docker.wg-easy options.
        docker_services = dict(host.data.get("docker", {}))
        docker_services.setdefault("wg-easy", {})
        host.data.docker = docker_services
    if server_config.get("samba", {}).get("enabled", False):
        # Reuse the standalone Samba task and preserve its detailed host config.
        samba_config = dict(host.data.get("samba", {}))
        samba_config["enabled"] = True
        host.data.samba = samba_config
include_selected("tasks/ssh_keys.py")
include_selected("tasks/git.py")
include_selected("tasks/fonts.py")
include_selected("tasks/scripts.py")
include_selected("tasks/mc.py")

# Always included, because an empty list removes previously deployed jobs.
include_selected("tasks/cron.py")

# Look on the target, not on the machine running pyinfra, and only if it matters.
if selected_tasks is None or "tasks/flatpak.py" in selected_tasks:
    if host.get_fact(Which, command="flatpak", _sudo=False):
        include_selected("tasks/flatpak.py")
    elif host.data.get("flatpak_packages"):
        logger.warning("Skipping flatpak_packages: Flatpak is not installed on %s", host.name)

if host.data.ssh_config:
    include_selected("tasks/ssh_config.py")

if host.data.get("github_repositories"):
    include_selected("tasks/github_repositories.py")

if (
    host.data.get("wireguard_config")
    and host_secrets(host).get("wireguard")
    and host.data.get("wireguard_enabled", True)
    and not server_manages_wireguard
):
    include_selected("tasks/wireguard.py")

if (
    local_network_cidr
    and wireguard_interface
    and host.data.get("vpn_enabled", True)
    and not (server_vpn_enabled and (selected_tasks is None or "tasks/server/vpn.py" in selected_tasks))
):
    include_selected("tasks/vpn.py")

syncthing_config = host.data.get("syncthing", {})
if syncthing_config and syncthing_config.get("enabled", True):
    include_selected("tasks/syncthing.py")

mpd_config = host.data.get("mpd", {})
if mpd_config.get("server", {}).get("enabled", False) or mpd_config.get("client", {}).get("enabled", False):
    include_selected("tasks/mpd.py")

if host.data.get("zsh"):
    include_selected("tasks/zsh.py")

if host.data.get("tmux"):
    include_selected("tasks/tmux.py")

if host.data.get("powerline"):
    include_selected("tasks/powerline.py")

samba_config = host.data.get("samba", {})
if samba_config and samba_config.get("enabled", False):
    include_selected("tasks/samba.py")

ufw_config = host.data.get("ufw", {})
if (
    ufw_config and ufw_config.get("enabled", True)
    and not server_manages_ufw
):
    include_selected("tasks/ufw.py")

if host.data.get("docker"):
    include_selected("tasks/docker.py")
    # Sablier must be available before app containers are created for on-demand
    # startup. The battery saver is mutually exclusive with Sablier.
    if host.data.get("docker_power_monitor", True):
        include_selected("tasks/docker_power.py")
    if host.data.get("docker_sablier", {}).get("enabled", False):
        include_selected("tasks/docker_sablier.py")
    include_selected("tasks/docker_container.py")

if host.data.get("caddy_enabled", True):
    if resolve_docker_config(host.data)[2] and not host.data.get("docker"):
        include_selected("tasks/docker.py")
    include_selected("tasks/caddy.py")

# Reconcile retired Docker services even if the last configured key was removed.
include_selected("tasks/docker_cleanup.py")

if host.data.get("apparmor_profiles") and host.data.get("apparmor_enabled", True):
    include_selected("tasks/apparmor.py")

if (host.data.get("mullvad_extensions") or host.data.get("mullvad_browser_prefs") or host.data.get("mullvad_resources")) and host.data.get("mullvad_browser_enabled", True):
    include_selected("tasks/mullvad_extensions.py")

if host.data.get("vscodium") and host.data.get("vscodium_enabled", True):
    include_selected("tasks/vscodium.py")

if host.data.get("proton"):
    include_selected("tasks/proton.py")

# Optional workstation features. All are disabled unless explicitly enabled
# in the applicable host or group data.
for feature, task in (
    ("backup", "backup.py"),
    ("power", "power.py"),
    ("hardware", "hardware.py"),
    ("storage", "storage.py"),
    ("peripherals", "peripherals.py"),
    ("desktop", "desktop.py"),
    ("maintenance", "maintenance.py"),
    ("limusic", "limusic.py"),
    ("cosmic", "cosmic/deploy.py"),
):
    if host.data.get(feature, {}).get("enabled", False):
        include_selected(f"tasks/workstation/{task}")
