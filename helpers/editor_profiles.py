"""Privately manage reviewed VSCodium keybindings, snippets and existing named profiles."""

import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import tempfile

JSONC_TOKEN = re.compile(r'"(?:\\.|[^"\\])*"|//[^\r\n]*|/\*[\s\S]*?\*/')
TRAILING_COMMA = re.compile(r'"(?:\\.|[^"\\])*"|,(?=\s*[}\]])')
SENSITIVE = re.compile(r"(?i)password|passwd|passphrase|secret|credential|api[._-]?key|access[._-]?token|private[._-]?key")
SECRET_VALUE = re.compile(r"(?i)-----BEGIN [^-]*PRIVATE KEY-----|[a-z][a-z0-9+.-]*://[^/\s@]+:[^/\s@]+@|"
                          r"(?:gh[pousr]_|github_pat_|sk-)[A-Za-z0-9_-]{8,}|\bBearer\s+[A-Za-z0-9._~-]+|"
                          r"(?:password|passwd|secret|token|api[_-]?key)\s*=")
SNIPPET_FILE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.+-]{0,119}\.(?:json|code-snippets)")


def unique_object(pairs):
    """Reject duplicate keys in any JSON object."""
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate VSCodium JSON key")
        result[key] = value
    return result


def parse_jsonc(source):
    """Parse saved JSONC data without running editor code."""
    cleaned = JSONC_TOKEN.sub(lambda match: match[0] if match[0].startswith('"') else " ", source.lstrip("\ufeff"))
    cleaned = TRAILING_COMMA.sub(lambda match: "" if match[0] == "," else match[0], cleaned)
    value = json.loads(cleaned, object_pairs_hook=unique_object)
    json.dumps(value, allow_nan=False)
    return value


def private_value(value):
    """Reject common credential patterns recursively; do not print any values."""
    if isinstance(value, dict):
        return any(not isinstance(key, str) or SENSITIVE.search(key) or private_value(item) for key, item in value.items())
    if isinstance(value, list):
        return any(private_value(item) for item in value)
    return isinstance(value, str) and bool(SECRET_VALUE.search(value))


def key_identity(rule):
    """Identify a keybinding by key, command and condition; preserve rule order."""
    if not isinstance(rule, dict) or set(rule) - {"key", "command", "when", "args"}:
        raise ValueError("Unsupported VSCodium keybinding")
    for key in ("key", "command"):
        if not isinstance(rule.get(key), str) or not rule[key].strip() or not rule[key].isprintable():
            raise ValueError("Invalid VSCodium keybinding")
    condition = rule.get("when", "")
    if not isinstance(condition, str) or not condition.isprintable() and condition != "":
        raise ValueError("Invalid VSCodium keybinding condition")
    return (rule["key"], rule["command"], condition)


def binding_index(rules):
    """Index ordered rules, refusing ambiguous duplicate identities."""
    if not isinstance(rules, list):
        raise ValueError("VSCodium keybindings must be a list")
    result = {}
    for index, rule in enumerate(rules):
        identity = key_identity(rule)
        if identity in result:
            raise ValueError("Duplicate VSCodium keybinding identity")
        result[identity] = index
    return result


EXTENSION_ID = re.compile(r"[A-Za-z0-9_-]+\.[A-Za-z0-9_.-]+")


def extension_ids(values):
    """Validate unversioned extension IDs; no VSIX paths or command options."""
    if not isinstance(values, list) or not all(isinstance(value, str) and EXTENSION_ID.fullmatch(value) for value in values):
        raise ValueError("Invalid named-profile extension IDs")
    return sorted({value.lower() for value in values})


def normalize_entry(entry, named=False):
    """Validate a reviewed profile's supported configuration families."""
    allowed = {"keybindings", "snippets"} | ({"settings", "extensions"} if named else set())
    if not isinstance(entry, dict) or set(entry) - allowed:
        raise ValueError("Unsupported VSCodium profile configuration")
    if private_value(entry):
        raise ValueError("Potential credential in VSCodium configuration")
    json.dumps(entry, allow_nan=False)
    if "keybindings" in entry:
        binding_index(entry["keybindings"])
    if "extensions" in entry:
        extension_ids(entry["extensions"])
    snippets = entry.get("snippets", {})
    if not isinstance(snippets, dict):
        raise ValueError("VSCodium snippets must be a mapping")
    for filename, definitions in snippets.items():
        if not isinstance(filename, str) or not SNIPPET_FILE.fullmatch(filename) or not isinstance(definitions, dict):
            raise ValueError("Invalid VSCodium snippet file")
        for name, definition in definitions.items():
            if not isinstance(name, str) or not name or not isinstance(definition, dict):
                raise ValueError("Invalid VSCodium snippet definition")
            if set(definition) - {"prefix", "body", "description", "scope", "isFileTemplate"} or "body" not in definition:
                raise ValueError("Unsupported VSCodium snippet field")
            for key, value in definition.items():
                if key == "isFileTemplate":
                    if not isinstance(value, bool):
                        raise ValueError("Invalid VSCodium snippet flag")
                elif not isinstance(value, str) and not (key in {"body", "prefix"} and isinstance(value, list)
                                                        and all(isinstance(item, str) for item in value)):
                    raise ValueError("Invalid VSCodium snippet value")
    if not isinstance(entry.get("settings", {}), dict):
        raise ValueError("Profile settings must be a mapping")
    return entry


def normalize(settings):
    """Validate default and named profile selections."""
    if not isinstance(settings, dict) or set(settings) - {"keybindings", "snippets", "profiles"}:
        raise ValueError("Invalid VSCodium profile settings")
    normalize_entry({key: value for key, value in settings.items() if key != "profiles"})
    profiles = settings.get("profiles", {})
    if not isinstance(profiles, dict):
        raise ValueError("VSCodium profiles must be a mapping")
    for name, entry in profiles.items():
        if not isinstance(name, str) or not name.strip() or not name.isprintable() or len(name) > 128:
            raise ValueError("Invalid VSCodium profile name")
        normalize_entry(entry, named=True)
    return settings


def safe_info(path, directory=False):
    """Refuse symlinks, nonregular files, foreign owners and unsafe directories."""
    if any(parent.is_symlink() for parent in path.parents):
        raise ValueError("Unsafe VSCodium path")
    try:
        info = path.lstat()
    except FileNotFoundError:
        return None
    valid = stat.S_ISDIR(info.st_mode) if directory else stat.S_ISREG(info.st_mode)
    if not valid or info.st_uid != os.getuid() or (not directory and info.st_nlink != 1):
        raise ValueError("Unsafe VSCodium file")
    if directory and info.st_mode & 0o022:
        raise ValueError("Unsafe VSCodium directory")
    if not directory and info.st_size > 4 * 1024 * 1024:
        raise ValueError("VSCodium file too large")
    return info


def read(path, default):
    """Read a regular saved file; distinguish absence from invalid state."""
    info = safe_info(path)
    original = path.read_bytes() if info else None
    value = parse_jsonc(original.decode("utf-8")) if original is not None else default
    return info, original, value


def profile_directory(root, name, families):
    """Resolve existing named profiles by name, never copy generated profile IDs."""
    _, _, state = read(root / "globalStorage/storage.json", {})
    if not isinstance(state, dict) or not isinstance(state.get("userDataProfiles"), list):
        raise ValueError("VSCodium profile registry is unavailable")
    records = [entry for entry in state["userDataProfiles"] if isinstance(entry, dict) and entry.get("name") == name]
    if len(records) != 1:
        raise ValueError("Create the unique named profile in VSCodium first")
    record = records[0]
    location = record.get("location")
    if isinstance(location, dict) and location.get("scheme") == "file":
        absolute = Path(location.get("path", ""))
        if absolute.parent != root / "profiles":
            raise ValueError("Unsupported VSCodium profile location")
        location = absolute.name
    if not isinstance(location, str) or not re.fullmatch(r"[A-Za-z0-9_-]+", location):
        raise ValueError("Unsupported VSCodium profile directory")
    shared = record.get("useDefaultFlags") or {}
    if not isinstance(shared, dict) or any(shared.get(family) for family in families):
        raise ValueError("Selected VSCodium profile inherits default resources")
    directory = root / "profiles" / location
    if safe_info(directory, directory=True) is None:
        raise ValueError("VSCodium profile directory is absent")
    return directory


def merge_bindings(current, wanted):
    """Replace matching identities in place and append missing rules."""
    previous = binding_index(current)
    binding_index(wanted)
    result = list(current)
    for rule in wanted:
        identity = key_identity(rule)
        if identity in previous:
            result[previous[identity]] = rule
        else:
            result.append(rule)
    return result


def resources(entry):
    """Return file-relative selected resources and typed desired contents."""
    result = []
    for family, filename in (("settings", "settings.json"), ("keybindings", "keybindings.json")):
        if entry.get(family):
            result.append((family, filename, entry[family]))
    for filename, definitions in sorted(entry.get("snippets", {}).items()):
        if definitions:
            result.append(("snippets", "snippets/" + filename, definitions))
    return result


def plan(root, settings):
    """Compare all selected resources before performing any write."""
    normalize(settings)
    groups = [(root, {key: value for key, value in settings.items() if key != "profiles"})]
    for name, entry in settings.get("profiles", {}).items():
        if resources(entry):
            groups.append((profile_directory(root, name, entry.keys()), entry))
    changes = []
    for directory, entry in groups:
        for family, filename, wanted in resources(entry):
            path = directory / filename
            info, original, actual = read(path, [] if family == "keybindings" else {})
            if family == "keybindings":
                merged = merge_bindings(actual, wanted)
            else:
                if not isinstance(actual, dict):
                    raise ValueError("Invalid VSCodium JSON object")
                merged = {**actual, **wanted}
            if merged != actual:
                content = (json.dumps(merged, ensure_ascii=False, indent=4, allow_nan=False) + "\n").encode("utf-8")
                changes.append((path, info, original, content))
    return changes


def write_change(path, info, original, content):
    """Atomically replace only changed files, preserving mode/group and concurrent writes."""
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    safe_info(path.parent, directory=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, prefix=".pyinfra-editor-", delete=False) as handle:
        temporary = Path(handle.name)
        try:
            os.fchmod(handle.fileno(), stat.S_IMODE(info.st_mode) if info else 0o600)
            if info and os.fstat(handle.fileno()).st_gid != info.st_gid:
                os.fchown(handle.fileno(), -1, info.st_gid)
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
            current = safe_info(path)
            if current is None and info is not None:
                raise ValueError("VSCodium file changed")
            if current is not None and (info is None or current.st_ino != info.st_ino or path.read_bytes() != original):
                raise ValueError("VSCodium file changed")
            if info is None:
                os.link(temporary, path)
            else:
                os.replace(temporary, path)
        finally:
            temporary.unlink(missing_ok=True)


def saved_extensions(directory):
    """Read the saved extension index without invoking the editor CLI."""
    info, _, records = read(directory / "extensions.json", [])
    if not isinstance(records, list):
        raise ValueError("Invalid VSCodium profile extension index")
    identifiers = []
    for record in records:
        if not isinstance(record, dict) or not isinstance(record.get("identifier"), dict):
            raise ValueError("Invalid VSCodium profile extension record")
        identifiers.append(record["identifier"].get("id"))
    return info, extension_ids(identifiers)


def extension_plan(root, settings):
    """Resolve existing independently managed profiles and missing extension IDs."""
    pending = {}
    for name, entry in settings.get("profiles", {}).items():
        if not entry.get("extensions"):
            continue
        if name.startswith("-") or name != name.strip():
            raise ValueError("Unsafe VSCodium CLI profile name")
        if root.name != "User":
            raise ValueError("VSCodium profile extensions require a standard User directory")
        directory = profile_directory(root, name, ("extensions",))
        _, installed = saved_extensions(directory)
        missing = sorted(set(extension_ids(entry["extensions"])) - set(installed))
        if missing:
            pending[name] = missing
    return pending


def install_profile_extensions(root, settings):
    """Apply via the supported editor CLI only, then verify the saved index."""
    for name, missing in extension_plan(root, settings).items():
        command = ["codium", "--user-data-dir", str(root.parent), "--profile", name]
        for identifier in missing:
            command.extend(("--install-extension", identifier))
        result = subprocess.run(command, capture_output=True, check=False, timeout=600)
        if result.returncode:
            raise ValueError("VSCodium profile extension installation failed")
    if extension_plan(root, settings):
        raise ValueError("VSCodium profile extension installation could not be verified")


def reconcile(root, settings, apply=False):
    """Preview without mutations; apply all verified selected changes."""
    changes = plan(root, settings)
    pending = extension_plan(root, settings)
    if apply:
        for change in changes:
            write_change(*change)
        if pending:
            install_profile_extensions(root, settings)
    return bool(changes or pending)


def discover(root, bindings=False, snippets=(), profiles=()):
    """Read explicitly selected saved resources and named profile configuration only."""
    result = {}
    if bindings:
        _, _, result["keybindings"] = read(root / "keybindings.json", [])
    for filename in snippets:
        if not SNIPPET_FILE.fullmatch(filename):
            raise ValueError("Invalid VSCodium snippet filename")
        _, _, value = read(root / "snippets" / filename, None)
        if value is None:
            raise ValueError("Selected snippet file is absent")
        result.setdefault("snippets", {})[filename] = value
    for name in profiles:
        directory = profile_directory(root, name, ("settings", "keybindings", "snippets"))
        entry = {}
        for family, filename in (("settings", "settings.json"), ("keybindings", "keybindings.json")):
            _, _, value = read(directory / filename, None)
            if value is not None:
                entry[family] = value
        snippet_dir = directory / "snippets"
        if safe_info(snippet_dir, directory=True):
            for path in sorted(snippet_dir.iterdir()):
                if SNIPPET_FILE.fullmatch(path.name):
                    _, _, value = read(path, None)
                    entry.setdefault("snippets", {})[path.name] = value
        # An absent index is not evidence that the default profile is inherited.
        # Only import an existing independently managed extension index.
        if safe_info(directory / "extensions.json") is not None:
            profile_directory(root, name, ("extensions",))
            _, entry["extensions"] = saved_extensions(directory)
        result.setdefault("profiles", {})[name] = entry
    normalize(result)
    return result


def main():
    """Report only needed/current; raw configuration and errors stay private."""
    try:
        mode, directory = sys.argv[1:]
        if mode not in {"status", "apply"}:
            raise ValueError("Invalid editor reconciliation mode")
        changed = reconcile(Path(directory), json.load(sys.stdin), apply=mode == "apply")
        print("needed" if changed else "current")
    except (OSError, ValueError, TypeError, KeyError, subprocess.SubprocessError):
        print("Cannot safely manage selected VSCodium profile resources.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
