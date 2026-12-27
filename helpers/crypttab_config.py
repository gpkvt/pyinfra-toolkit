"""Stage explicitly selected existing LUKS data mappings; never unlock a device."""

from dataclasses import dataclass
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import tempfile

NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,62}")
UUID = re.compile(r"[a-fA-F0-9]{8}(?:-[a-fA-F0-9]{4}){3}-[a-fA-F0-9]{12}")
REQUIRED = {"luks", "noauto", "nofail"}
OPTIONS = REQUIRED | {"readonly"}


def normalize(settings):
    """Require non-boot-activating LUKS UUID records with unique names and sources."""
    if not isinstance(settings, dict):
        raise ValueError("crypttab must be a mapping")
    result, sources = {}, set()
    for name, entry in settings.items():
        if not isinstance(name, str) or not NAME.fullmatch(name) or name in {"root", "cryptroot", "swap", "cryptswap"}:
            raise ValueError("Unsupported LUKS mapping name")
        if not isinstance(entry, dict) or set(entry) - {"uuid", "options", "keyfile"}:
            raise ValueError("Unsupported crypttab field")
        uuid = entry.get("uuid")
        options = entry.get("options", ["luks", "noauto", "nofail"])
        keyfile = entry.get("keyfile", False)
        if not isinstance(uuid, str) or not UUID.fullmatch(uuid) or uuid.lower() in sources:
            raise ValueError("LUKS mappings require distinct UUIDs")
        if (not isinstance(options, list) or not all(isinstance(item, str) and item in OPTIONS for item in options)
                or len(options) != len(set(options)) or not REQUIRED <= set(options)):
            raise ValueError("LUKS data mappings require luks,noauto,nofail and reviewed options")
        if not isinstance(keyfile, bool):
            raise ValueError("keyfile must be an explicit boolean")
        sources.add(uuid.lower())
        result[name] = {"uuid": uuid.lower(), "options": sorted(options), "keyfile": keyfile}
    return result


def fields(text):
    """Index original crypttab records; reject ambiguous syntax rather than overwriting it."""
    records = {}
    for line in text.splitlines():
        content = line.split("#", 1)[0].split()
        if not content:
            continue
        if not 2 <= len(content) <= 4 or content[0] in records:
            raise ValueError("Ambiguous crypttab records")
        records[content[0]] = content
    return records


def parse_entry(record):
    """Import only supported non-automatic, password-prompt data records."""
    if len(record) != 4 or not record[1].startswith("UUID=") or record[2] != "none":
        raise ValueError("Unsupported or keyfile-backed crypttab record")
    return normalize({record[0]: {"uuid": record[1][5:], "options": record[3].split(",")}})[record[0]]


def discover(text, names, probe=None):
    """Import selected reviewed entries, never keyfile paths or key material."""
    records = fields(text)
    result = {}
    for name in names:
        if name not in records:
            raise ValueError("Selected crypttab mapping is absent")
        result[name] = parse_entry(records[name])
        if probe is not None:
            check_nodes(probe(result[name]["uuid"]), name, True)
    return normalize(result)


def key_paths(settings, secrets):
    """Accept only existing, reviewed keyfile references from the encrypted vault."""
    result = {}
    if not isinstance(secrets, dict):
        raise ValueError("Invalid crypttab secrets")
    for name, entry in settings.items():
        if not entry["keyfile"]:
            result[name] = "none"
            continue
        item = secrets.get(name)
        if not isinstance(item, dict) or set(item) != {"keyfile"}:
            raise ValueError("Missing crypttab keyfile reference in vault")
        path = item["keyfile"]
        if path != f"/etc/cryptsetup-keys.d/{name}.key":
            raise ValueError("Keyfile must use the dedicated cryptsetup keys directory")
        result[name] = path
    return result


def safe_info(path, directory=False, missing=False):
    """Refuse symlinks, foreign owners, special files and writable ancestors."""
    if any(parent.is_symlink() for parent in path.parents):
        raise ValueError("Unsafe crypttab ancestor")
    try:
        info = path.lstat()
    except FileNotFoundError:
        if missing:
            return None
        raise
    kind = stat.S_ISDIR if directory else stat.S_ISREG
    if not kind(info.st_mode) or info.st_uid != os.geteuid() or info.st_mode & 0o022 or (not directory and info.st_nlink != 1):
        raise ValueError("Unsafe crypttab or keyfile path")
    return info


def validate_keyfile(path):
    """Check permissions, never read or export the key itself."""
    if path == "none":
        return
    target = Path(path)
    safe_info(target.parent, directory=True)
    info = safe_info(target)
    if stat.S_IMODE(info.st_mode) not in {0o400, 0o600} or not info.st_size:
        raise ValueError("Unsafe crypttab keyfile permissions")


def query(*args):
    """Read only fixed device metadata commands; suppress raw diagnostics."""
    return subprocess.run(args, check=True, capture_output=True, text=True, timeout=20,
                          stdin=subprocess.DEVNULL, env={**os.environ, "LC_ALL": "C"}).stdout


def device_nodes(uuid):
    """Resolve the selected stable LUKS source and inspect its block hierarchy."""
    source = "/dev/disk/by-uuid/" + uuid
    if query("cryptsetup", "luksUUID", source).strip().lower() != uuid:
        raise ValueError("Selected device is not the expected existing LUKS volume")
    return discover_nodes(uuid)


def discover_nodes(uuid):
    """Read the real LUKS identity and all descendants from lsblk's explicit tree."""
    source = "/dev/disk/by-uuid/" + uuid
    data = json.loads(query("lsblk", "--json", "--tree", "--paths", "--output", "PATH,TYPE,FSTYPE,UUID,MOUNTPOINTS", source))
    nodes = data["blockdevices"]
    if (not isinstance(nodes, list) or len(nodes) != 1 or nodes[0].get("fstype") != "crypto_LUKS"
            or str(nodes[0].get("uuid", "")).lower() != uuid):
        raise ValueError("Cannot verify selected LUKS block hierarchy")
    return nodes


def block_identity(source):
    """Resolve block aliases without reading their content."""
    prefixes = {"UUID=": "by-uuid", "LABEL=": "by-label", "PARTUUID=": "by-partuuid", "PARTLABEL=": "by-partlabel"}
    for prefix, directory in prefixes.items():
        if source.startswith(prefix):
            value = source[len(prefix):]
            if not value or "/" in value or value in {".", ".."}:
                raise ValueError("Unsupported crypttab device identifier")
            source = f"/dev/disk/{directory}/{value}"
            break
    if not source.startswith("/dev/"):
        return None
    try:
        info = Path(source).stat()
    except FileNotFoundError:
        return None
    if not stat.S_ISBLK(info.st_mode):
        raise ValueError("Crypttab source is not a block device")
    return info.st_rdev


def same_mapping(path, name):
    """Handle lsblk output using either mapper aliases or kernel dm paths."""
    expected = "/dev/mapper/" + name
    if path == expected:
        return True
    if not isinstance(path, str):
        return False
    identity = block_identity(path)
    return identity is not None and identity == block_identity(expected)


def check_nodes(nodes, name, existing):
    """Refuse boot/system mounts or active conflicting mappings."""
    for node in nodes:
        mounts = node.get("mountpoints")
        if not isinstance(mounts, list):
            raise ValueError("Cannot verify LUKS mountpoints")
        for mount in mounts:
            if mount is not None and (not isinstance(mount, str) or not mount.startswith(("/mnt/", "/media/", "/srv/"))):
                raise ValueError("Refusing boot, system or swap-backed encrypted volume")
        if node.get("type") == "crypt" and (not existing or not same_mapping(node.get("path"), name)):
            raise ValueError("Existing active LUKS mapping requires manual review")
        check_nodes(node.get("children", []), name, existing)


@dataclass(frozen=True)
class CrypttabHooks:
    """Injectable read-only probes and key checks for isolated plan tests."""

    probe: object = device_nodes
    key_check: object = validate_keyfile
    identity: object = block_identity


def _validate_existing_mapping(record, name, uuid, key, entry):
    """Refuse to replace an existing crypttab record or change its options."""
    if record and (len(record) != 4 or record[1].lower() != "uuid=" + uuid
                   or record[2] != key or set(record[3].split(",")) != set(entry["options"])):
        raise ValueError("Refusing to alter an existing crypttab mapping; review manually")


def _validate_unique_source(records, name, uuid, identity):
    """Refuse UUID/device aliases already assigned to a different mapping."""
    selected_identity = identity("/dev/disk/by-uuid/" + uuid)
    for other, value in records.items():
        if other == name:
            continue
        direct_match = value[1].lower() in {"uuid=" + uuid, "/dev/disk/by-uuid/" + uuid}
        alias_match = selected_identity is not None and identity(value[1]) == selected_identity
        if direct_match or alias_match:
            raise ValueError("LUKS source already has a different crypttab mapping")


def plan(text, settings, keys, hooks=None):
    """Validate every requested mapping before adding anything; never replace an existing record."""
    hooks = CrypttabHooks() if hooks is None else hooks
    records = fields(text)
    additions = []
    for name, entry in settings.items():
        uuid, key = entry["uuid"], keys[name]
        hooks.key_check(key)
        record = records.get(name)
        _validate_existing_mapping(record, name, uuid, key, entry)
        nodes = hooks.probe(uuid)
        check_nodes(nodes, name, record is not None)
        _validate_unique_source(records, name, uuid, hooks.identity)
        if record is None:
            additions.append(f'{name}\tUUID={uuid}\t{key}\t{",".join(entry["options"])}\n')
    return text + ("\n" if additions and text and not text.endswith("\n") else "") + "".join(additions)


def reconcile(path, settings, secrets, apply=False, hooks=None):
    """Read-only plan or guarded atomic update of crypttab; never open/close devices."""
    settings = normalize(settings)
    if not settings:
        return False
    keys = key_paths(settings, secrets)
    safe_info(path.parent, directory=True)
    info = safe_info(path, missing=True)
    original = path.read_bytes() if info else b""
    updated = plan(original.decode("utf-8"), settings, keys, hooks).encode("utf-8")
    if original == updated:
        return False
    if apply:
        with tempfile.NamedTemporaryFile(dir=path.parent, prefix=".pyinfra-crypttab-", delete=False) as handle:
            temporary = Path(handle.name)
            try:
                if info:
                    os.fchown(handle.fileno(), info.st_uid, info.st_gid)
                os.fchmod(handle.fileno(), stat.S_IMODE(info.st_mode) if info else 0o600)
                handle.write(updated)
                handle.flush()
                os.fsync(handle.fileno())
                current = safe_info(path, missing=True)
                if info is None:
                    os.link(temporary, path)
                elif current is None or current.st_ino != info.st_ino or path.read_bytes() != original:
                    raise ValueError("crypttab changed during deployment")
                else:
                    os.replace(temporary, path)
            finally:
                temporary.unlink(missing_ok=True)
    return True

def main():
    """Private status/apply entry point; errors never include keyfile references."""
    try:
        mode, filename = sys.argv[1:]
        if mode not in {"status", "apply"}:
            raise ValueError("Unsupported mode")
        payload = json.load(sys.stdin)
        changed = reconcile(Path(filename), payload["settings"], payload["secrets"], apply=mode == "apply")
        print("needed" if changed else "current")
    except (OSError, ValueError, TypeError, KeyError, subprocess.SubprocessError):
        print("invalid")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
