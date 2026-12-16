"""Resolve encrypted vault data without importing the deployment runtime."""

from tasks.config_preflight import validate_secret_keys


def merge_secrets(shared, host_secrets):
    """Recursively merge host secrets over shared secrets."""
    result = dict(shared)

    for key, value in host_secrets.items():
        if isinstance(value, dict) and isinstance(result.get(key), dict):
            result[key] = merge_secrets(result[key], value)
        else:
            # Lists and scalar values are replaced, never concatenated.
            result[key] = value

    return result


def select_host_secrets(data, hostname, inventory_name=None):
    """
    Resolve secrets using the configured hostname, then inventory alias.

    The legacy flat structure remains supported. In the multi-host
    structure, shared values are inherited by every host. An explicit
    hostname entry takes precedence over the inventory-name fallback.
    """
    if not isinstance(data, dict):
        raise ValueError("Invalid secrets.json structure: expected a JSON object")

    # Preserve compatibility with existing flat secrets.json files.
    validate_secret_keys(data)
    if "shared" not in data and "hosts" not in data:
        return data

    shared = data.get("shared", {})
    hosts = data.get("hosts", {})

    if not isinstance(shared, dict):
        raise ValueError("Invalid secrets.json structure: 'shared' must be an object")
    if not isinstance(hosts, dict):
        raise ValueError("Invalid secrets.json structure: 'hosts' must be an object")

    if hostname in hosts:
        host_secrets = hosts[hostname]
        selected_name = hostname
    elif inventory_name and inventory_name in hosts:
        host_secrets = hosts[inventory_name]
        selected_name = inventory_name
    else:
        host_secrets = {}
        selected_name = hostname

    if not isinstance(host_secrets, dict):
        raise ValueError(f"Invalid secrets for host: {selected_name}")

    validate_secret_keys(shared)
    validate_secret_keys(host_secrets)
    return merge_secrets(shared, host_secrets)


def select_audit_secrets(data, hostname, inventory_name="@local"):
    """Keep only the host's supported comparison credentials, not unrelated vault values."""
    selected = select_host_secrets(data, hostname, inventory_name)
    keys = ("crypttab_secrets", "rclone_crypt_secrets", "wireguard", "notification_secrets", "docker")
    result = {key: selected[key] for key in keys if key in selected}
    backup = selected.get("backup_secrets")
    if isinstance(backup, dict):
        passwords = {key: backup[key] for key in ("borgmatic_passphrase", "restic_password") if key in backup}
        if passwords:
            result["backup_secrets"] = passwords
    return result
