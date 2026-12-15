"""Read-only checks for selected encrypted-storage settings, without revealing values."""

import configparser
import json
from pathlib import Path
import stat

from helpers import crypttab_config, rclone_crypt, systemd_boot


def regular_bytes(path):
    """Distinguish a missing file from an unsafe or unreadable path."""
    if any(parent.is_symlink() for parent in path.parents) or path.is_symlink():
        raise ValueError("Unsafe storage configuration path")
    try:
        info = path.lstat()
    except FileNotFoundError:
        return None
    if not stat.S_ISREG(info.st_mode):
        raise ValueError("Not a regular storage configuration")
    return path.read_bytes()


def crypttab_current(desired, root, secrets=None):
    """Compare saved UUID, mapping, options and keyfile references; never inspect key bytes."""
    settings = crypttab_config.normalize(desired)
    if not settings:
        return None
    raw = regular_bytes(root / "etc/crypttab")
    records = crypttab_config.fields((raw or b"").decode("utf-8"))
    keys = crypttab_config.key_paths(settings, secrets) if secrets is not None else None
    unknown = False
    for name, entry in settings.items():
        record = records.get(name)
        uuid = entry["uuid"]
        if record is None:
            return False
        if len(record) != 4 or record[1].lower() != "uuid=" + uuid:
            return False
        options = record[3].split(",")
        if len(options) != len(set(options)) or set(options) != set(entry["options"]):
            return False
        if any(other != name and value[1].lower() in {"uuid=" + uuid, "/dev/disk/by-uuid/" + uuid}
               for other, value in records.items()):
            return False
        expected = f"/etc/cryptsetup-keys.d/{name}.key" if entry["keyfile"] else "none"
        if record[2] != expected:
            return False
        if entry["keyfile"]:
            # The deployment accepts only this path; the vault reference and its
            # private metadata must also be verified before reporting current.
            if keys is None:
                unknown = True
                continue
            if keys[name] != expected:
                return False
            if root != Path("/"):
                unknown = True
                continue
            crypttab_config.validate_keyfile(expected)
    return None if unknown else True


def rclone_current(desired, home, secrets=None):
    """Check selected remote definitions; decrypt only with explicitly supplied credentials."""
    settings = rclone_crypt.normalize(desired)
    if not settings["remotes"]:
        return None
    path = home / ".config/rclone" / settings["config_file"]
    raw = rclone_crypt.read_config(path)
    if not raw:
        return False
    headers = [line.strip() for line in raw.splitlines() if line.strip().startswith(b"RCLONE_ENCRYPT_V")]
    if headers and headers != [rclone_crypt.HEADER]:
        return None
    encrypted = bool(headers)
    if encrypted != settings["encrypted"]:
        return False
    passwords, master = (None, None) if secrets is None else rclone_crypt.credentials(settings, secrets)
    if encrypted:
        if master is None:
            return None
        # Do not execute an inventory-provided program in a diagnostic.
        actual = json.loads(rclone_crypt.config_command("/usr/bin/rclone", path, master, "dump"))
    else:
        try:
            actual = rclone_crypt.parse(raw)
        except configparser.Error:
            return None
    if not isinstance(actual, dict) or not all(isinstance(value, dict) for value in actual.values()):
        raise ValueError("Invalid rclone configuration")
    for name, wanted in settings["remotes"].items():
        old = actual.get(name)
        if old is None or not rclone_crypt.definition_matches(old, wanted):
            return False
        if not isinstance(old.get("password"), str) or not old["password"]:
            return False
        if passwords is not None and not rclone_crypt.passwords_match(old, passwords[name]):
            return False
    try:
        rclone_crypt.validate_dependencies(actual, settings["remotes"])
    except ValueError:
        return False
    return None if passwords is None else True


def boot_current(desired, root):
    """Inspect selected existing boot policy, never firmware variables or boot binaries."""
    settings = systemd_boot.normalize(desired)
    if root != Path("/") or not any(settings.values()):
        return None
    # Discover only the installed, validated local boot partitions. Inaccessible
    # or unmounted partitions raise and are reported unknown by the caller.
    esp, boot = systemd_boot.boot_paths()
    try:
        return not systemd_boot.plan(esp, boot, settings)
    except FileNotFoundError:
        return False
