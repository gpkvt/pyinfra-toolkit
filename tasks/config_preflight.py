"""pyinfra-toolkit | Usage and configuration preflight

Run from the repository root (Debian/Ubuntu targets):
  uv sync                         Install/update Python dependencies
  source .venv/bin/activate       Activate the environment
  make help                       List repository commands

Configuration:
  inventory.py                    Hosts, groups and connection settings
  group_data/@local.py            Local host settings
  group_data/workstation.py       Shared workstation settings
  group_data/server.py            Shared server settings
  group_data/*.py.example         Examples; copy only when missing, then review
  secrets.json.gpg                Encrypted credentials (gpg-vault create/edit)
  Enable only needed features; keep private inventory and secrets out of Git.

Deployment:
  pyinfra inventory.py deploy.py --limit @local --dry --diff
  pyinfra inventory.py deploy.py --limit @local --diff
  Preview first; use the appropriate host limit and privileges for your target.
  Optional partial deployment: PYINFRA_TOOLKIT_TASKS=tasks/system.py
  (prefix the deployment command; normal configuration gates still apply).

Import existing local settings into inventory (run as the desktop user):
  python3 scripts/sync-all.py                   Preview supported collectors
  python3 scripts/sync-all.py --only apt --only flatpak
  python3 scripts/sync-all.py --skip usbguard --skip ufw
  python3 scripts/sync-all.py --write           Write reviewed inventory changes
  python3 scripts/sync-apt.py --sync-sources    Include APT repositories
  python3 scripts/sync-cosmic.py                Preview COSMIC settings
  Individual sync scripts: apt, flatpak, system, hosts, udev, cron, ssh,
  usbguard, ufw, cosmic, mullvad-browser, vscodium (scripts/sync-NAME.py).
  Use --help for collector-specific options, --target local/workstation
  or --inventory PATH for destinations, --no-diff or --no-verbose for less output.
  Default: preview only; COSMIC targets workstation, others local in sync-all.
  --write edits inventory, not the live system; it never triggers deployment.
  Sensitive values are withheld from inventory; manage them in the vault.
  Linkwarden bookmark/icon sync is separate: scripts/sync-linkwarden.py --help.

Other tools:
  make docs       Build searchable local documentation (site/index.html)
  make manager    Build the optional COSMIC deployment manager
  make check      Run developer checks (uv sync --extra dev first)
  gpg-vault edit  Edit the encrypted vault (after installing the helper)
  See README.md, docs/configuration.md and docs/deployment.md for details.

Preflight checks duplicate, obsolete and invalid configuration keys before
loading secrets or preparing operations. Resolve reported errors before retrying.
"""

import re
from collections import defaultdict

from helpers import github_repositories
from helpers.cosmic_preferences import config_files
from helpers.portable_preferences import normalize as normalize_preferences


def print_usage():
    """Display static repository guidance without accessing host data or secrets."""
    print(__doc__, flush=True)


def group_source(group):
    """Describe a loaded group and its conventional configuration filename."""
    return f"group {ascii(group)} ({ascii(f'group_data/{group}.py')})"


def configuration_conflicts(inventory):
    """Find duplicate keys across separate loaded sources for active targets.

    Use pyinfra's unmerged group mappings, not the precedence-resolved host.data.
    CLI overrides are not configuration files and remain explicit overrides.
    Inspect keys only; never render configuration values or read secrets.
    """
    targets = sorted(inventory.get_active_hosts(), key=lambda target: target.name)
    all_keys = tuple(inventory.get_data())
    groups = {group for target in targets for group in target.groups if group != "all"}
    group_keys = {group: tuple(inventory.get_group_data(group)) for group in groups}
    conflicts = []
    for target in targets:
        sources = defaultdict(list)
        for key in all_keys:
            sources[key].append(group_source("all"))
        for group in sorted(set(target.groups) - {"all"}):
            for key in group_keys[group]:
                sources[key].append(group_source(group))
        for key in inventory.get_host_data(target.name):
            sources[key].append("inventory host data")
        for key, origins in sorted(sources.items(), key=lambda item: ascii(item[0])):
            if len(origins) > 1:
                conflicts.append(
                    f"Host {ascii(target.name)}: duplicate key {ascii(key)} in "
                    + ", ".join(origins)
                )
    return conflicts

# Feature dictionaries consumed by role dispatchers.
SERVER_FEATURES = ("firewall", "vpn", "ssh", "nginx")

# Feature dictionaries consumed by the workstation dispatcher.
WORKSTATION_FEATURES = (
    "backup", "power", "hardware", "storage", "peripherals", "desktop",
    "maintenance", "limusic", "cosmic",
)
COSMIC_COMPONENTS = (
    "appearance", "window_management", "input", "shortcuts", "workspaces",
    "panel", "dock", "config_files",
)


def mapping_errors(value, path, *, check_enabled=True):
    """Validate a feature mapping without exposing its contents."""
    if not isinstance(value, dict):
        hint = " (check for a trailing comma after the closing brace)" if isinstance(value, tuple) else ""
        return [f"{path}: expected dictionary, got {type(value).__name__}{hint}"]
    if check_enabled and "enabled" in value and not isinstance(value["enabled"], bool):
        return [f"{path}.enabled: expected bool, got {type(value['enabled']).__name__}"]
    return []


def mpd_mapping_errors(value):
    """Validate the independently opt-in MPD server and client roles."""
    problems = mapping_errors(value, "mpd", check_enabled=False)
    if not problems:
        for role in ("server", "client"):
            problems.extend(mapping_errors(value.get(role, {}), f"mpd.{role}"))
        server = value.get("server", {})
        if isinstance(server, dict):
            if "manage_acl" in server and not isinstance(server["manage_acl"], bool):
                problems.append("mpd.server.manage_acl: expected bool")
            if server.get("mode", "system") not in ("system", "user"):
                problems.append("mpd.server.mode: expected system or user")
    return problems


def server_ssh_errors(data, server, role_enabled):
    """Validate server sshd options and reject competing preference ownership."""
    ssh = server.get("ssh", {})
    if not isinstance(ssh, dict):
        return []
    problems = []
    portable = data.get("portable_preferences", {})
    if role_enabled and ssh.get("enabled", False) and isinstance(portable, dict) and "sshd" in portable:
        problems.append("server.ssh conflicts with portable_preferences.sshd; use server.ssh.options")
    options = ssh.get("options", {})
    if not isinstance(options, dict):
        problems.append("server.ssh.options: expected dictionary")
    elif role_enabled and ssh.get("enabled", False):
        defaults = {
            "PermitRootLogin": "no",
            "PasswordAuthentication": "no",
            "KbdInteractiveAuthentication": "no",
            "PubkeyAuthentication": "yes",
            "PermitEmptyPasswords": "no",
            "X11Forwarding": "no",
            "AllowTcpForwarding": "no",
        }
        try:
            normalize_preferences({"sshd": {**defaults, **options}})
        except ValueError:
            problems.append("server.ssh.options: contains an unsupported or invalid sshd setting")
    return problems


def server_nginx_errors(server, role_enabled):
    """Validate Nginx site names and configuration text before deployment."""
    nginx = server.get("nginx", {})
    if not isinstance(nginx, dict):
        return []
    problems = []
    sites = nginx.get("sites", {})
    if not isinstance(sites, dict):
        return ["server.nginx.sites: expected dictionary"]
    if not role_enabled or not nginx.get("enabled", False):
        return problems
    for name, content in sites.items():
        if not isinstance(name, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,63}", name):
            problems.append("server.nginx.sites: contains an unsafe site filename")
            break
        if not isinstance(content, str) or not content.strip() or any(
            ord(char) < 32 and char not in (chr(10), chr(9), chr(13)) for char in content
        ):
            problems.append("server.nginx.sites: each site must contain non-empty text without control characters")
            break
    return problems


def server_firewall_errors(data, server, role_enabled):
    """Validate server UFW policy ownership and rule mapping."""
    firewall = server.get("firewall", {})
    if not isinstance(firewall, dict):
        return []
    problems = []
    if "rules" in firewall and not isinstance(firewall["rules"], dict):
        problems.append("server.firewall.rules: expected dictionary")
    if role_enabled and firewall.get("enabled", False) and data.get("ufw"):
        problems.append("server.firewall conflicts with top-level ufw; use server.firewall.rules")
    return problems


def server_vpn_errors(data, server, role_enabled):
    """Require a non-empty WireGuard interface mapping for the server VPN role."""
    vpn = server.get("vpn", {})
    if (
        role_enabled
        and isinstance(vpn, dict)
        and vpn.get("enabled", False)
        and (not isinstance(data.get("wireguard_config"), dict) or not data.get("wireguard_config"))
    ):
        return ["server.vpn.enabled requires wireguard_config"]
    return []


def server_role_errors(data):
    """Validate the server role and its independently enabled service mappings."""
    server = data.get("server", {})
    problems = mapping_errors(server, "server")
    if not isinstance(server, dict):
        return problems
    for feature in SERVER_FEATURES:
        if feature in server:
            problems.extend(mapping_errors(server[feature], f"server.{feature}"))
    role_enabled = server.get("enabled") is True
    problems.extend(server_ssh_errors(data, server, role_enabled))
    problems.extend(server_nginx_errors(server, role_enabled))
    problems.extend(server_firewall_errors(data, server, role_enabled))
    problems.extend(server_vpn_errors(data, server, role_enabled))
    return problems


def feature_errors(inventory):
    """Validate effective feature settings for every active host before initialization."""
    errors = []
    for target in sorted(inventory.get_active_hosts(), key=lambda item: item.name):
        data = target.data
        prefix = f"Host {ascii(target.name)}: "
        problems = server_role_errors(data)
        errors.extend(prefix + problem for problem in problems)
        for feature in WORKSTATION_FEATURES:
            value = data.get(feature, {})
            problems = mapping_errors(value, feature)
            if feature == "cosmic" and isinstance(value, dict):
                if "cosmic_config_files" in value:
                    try:
                        config_files(value)
                    except ValueError as error:
                        problems.append(str(error))
                for component in COSMIC_COMPONENTS:
                    if component in value:
                        problems.extend(mapping_errors(
                            value[component], f"cosmic.{component}",
                            check_enabled=component != "config_files",
                        ))
            errors.extend(prefix + problem for problem in problems)
        errors.extend(prefix + problem for problem in mpd_mapping_errors(data.get("mpd", {})))
        try:
            github_repositories.entries(data.get("github_repositories", {}))
        except ValueError as error:
            errors.append(prefix + str(error))
        # A separate helper variable is harmless if it has already been attached.
        missing = object()
        separate = data.get("cosmic_config_files", missing)
        cosmic = data.get("cosmic", {})
        if separate is not missing and (
            not isinstance(cosmic, dict) or not {"config_files", "cosmic_config_files"} & cosmic.keys()
        ):
            errors.append(prefix + "cosmic_config_files is not a standalone setting; move it into cosmic['config_files']")
    return errors


# Only confirmed retired settings belong here. Unknown user variables remain valid.
OBSOLETE_KEYS = {
    ("workstation",): "Migrate the workstation dictionary to independent top-level feature keys",
    ("dehydrated_domains",): "Use hostnames, dehydrated_zones and dehydrated_wildcards",
    ("proton", "drive_cll_version"): "Rename to proton.drive_cli_version",
    ("docker", "firefly-iii", "import_pending_transactions"): "Review docker.firefly-iii.fints_bank_sync instead",
    ("docker", "firefly-iii", "fints_reconcile_balance"): "Remove this retired option; review fints_bank_sync",
    ("docker", "firefly-iii", "fints_auto_adjust_balance"): "Remove this retired option; review fints_bank_sync",
}


# Separate registry: inventory backup remains valid; only the vault key is retired.
OBSOLETE_SECRET_KEYS = {
    "backup": "Rename the encrypted vault key backup to backup_secrets",
}


def validate_secret_keys(data):
    """Reject retired keys in a selected vault scope without exposing values."""
    for key, guidance in OBSOLETE_SECRET_KEYS.items():
        if key in data:
            raise ValueError(f"Obsolete vault key {key}: {guidance}")


def contains_key_path(data, path):
    """Check exact nested dictionary keys, including explicitly empty values."""
    for key in path[:-1]:
        if key not in data or not isinstance(data[key], dict):
            return False
        data = data[key]
    return path[-1] in data


def obsolete_errors(inventory):
    """Report retired settings in loaded sources for active targets only."""
    targets = sorted(inventory.get_active_hosts(), key=lambda target: target.name)
    defaults = inventory.get_data()
    groups = {group for target in targets for group in target.groups if group != "all"}
    group_data = {group: inventory.get_group_data(group) for group in groups}
    errors = []
    for target in targets:
        sources = [(group_source("all"), defaults)]
        sources.extend((group_source(group), group_data[group])
                       for group in sorted(set(target.groups) - {"all"}))
        sources.append(("inventory host data", inventory.get_host_data(target.name)))
        for origin, data in sources:
            for path, guidance in OBSOLETE_KEYS.items():
                if contains_key_path(data, path):
                    errors.append(
                        f"Host {ascii(target.name)}: obsolete key {'.'.join(path)} in {origin}; {guidance}"
                    )
    return errors


def deployment_inventory_error(inventory):
    """Return a preflight error, if any, before any host prepares operations."""
    state = getattr(inventory, "state", None)
    active = state.active_hosts if state is not None else None
    validated = getattr(state, "_toolkit_validated_hosts", None)
    # pyinfra prepares deploy.py for each host against the same loaded data.
    # A host failure may shrink the active set during preparation.
    if validated is not None and active <= validated:
        return None
    for check, heading in (
        (configuration_conflicts, "Duplicate configuration keys detected"),
        (feature_errors, "Invalid feature configuration"),
        (obsolete_errors, "Obsolete configuration keys detected"),
    ):
        errors = check(inventory)
        if errors:
            return f"{heading}; deployment aborted:\n" + "\n".join(errors)
    if state is not None:
        state._toolkit_validated_hosts = frozenset(active)  # pylint: disable=protected-access
    return None
