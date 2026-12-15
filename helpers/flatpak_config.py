"""Validate explicit Flatpak user permission overrides and signed remote definitions."""

import configparser
import os
import re
import stat
from pathlib import Path, PurePosixPath
from urllib.parse import urlsplit

APP = re.compile(r"[A-Za-z0-9_-]+(?:\.[A-Za-z0-9_-]+){2,}")
REMOTE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]*")
PERMISSIONS = {
    "shared": ("share", "unshare", {"network", "ipc"}),
    "sockets": ("socket", "nosocket", {"x11", "wayland", "fallback-x11", "pulseaudio", "system-bus", "session-bus", "ssh-auth", "pcsc", "cups", "gpg-agent"}),
    "devices": ("device", "nodevice", {"dri", "all", "kvm", "shm"}),
}
FILESYSTEM = re.compile(r"(?:host|host-os|host-etc|home|xdg-(?:desktop|documents|download|music|pictures|public-share|templates|videos|config|cache|data|run)(?:/[A-Za-z0-9_.+ -]+)*|~(?:/[A-Za-z0-9_.+ -]+)+)(?::(?:ro|create|rw))?")


def fs_base(value):
    """Treat filesystem access modes as one permission identity."""
    return re.sub(r":(?:ro|rw|create)$", "", value)


def supported(group, value, enabled):
    """Recognize portable permissions; arbitrary environment and D-Bus rules are excluded."""
    if not isinstance(value, str) or not isinstance(enabled, bool):
        return False
    if group == "filesystems":
        return bool(FILESYSTEM.fullmatch(value)) and ".." not in fs_base(value).split("/") and (enabled or value == fs_base(value))
    return group in PERMISSIONS and value in PERMISSIONS[group][2]


def normalize(settings):
    """Reject ambiguous or unsupported permissions before scheduling any commands."""
    if not isinstance(settings, dict):
        raise ValueError("flatpak_overrides must be a mapping")
    result = {}
    for app, groups in settings.items():
        if not isinstance(app, str) or not APP.fullmatch(app) or not isinstance(groups, dict):
            raise ValueError("Invalid Flatpak application override")
        result[app] = {}
        for group, values in groups.items():
            if group not in {*PERMISSIONS, "filesystems"} or not isinstance(values, dict):
                raise ValueError("Invalid Flatpak permission group")
            if not all(supported(group, value, enabled) for value, enabled in values.items()):
                raise ValueError("Invalid Flatpak permission value")
            if group == "filesystems" and len({fs_base(value) for value in values}) != len(values):
                raise ValueError("Conflicting Flatpak filesystem access modes")
            result[app][group] = {value.removesuffix(":rw") if group == "filesystems" else value: enabled for value, enabled in values.items()}
    return result


def discover(text):
    """Read supported explicit Context entries without importing environment values."""
    parser = configparser.ConfigParser(interpolation=None, strict=True)
    try:
        parser.read_string(text)
    except configparser.Error:
        raise ValueError("Invalid Flatpak override file") from None
    result = {}
    if not parser.has_section("Context"):
        return result
    for group in (*PERMISSIONS, "filesystems"):
        values = {}
        identities = set()
        for item in parser.get("Context", group, fallback="").split(";"):
            enabled = not item.startswith("!")
            value = item.removeprefix("!")
            if not supported(group, value, enabled):
                continue
            if group == "filesystems":
                value = value.removesuffix(":rw")
            identity = fs_base(value) if group == "filesystems" else value
            if identity in identities:
                raise ValueError("Ambiguous Flatpak override")
            identities.add(identity)
            values[value] = enabled
        if values:
            result[group] = values
    return result


def flags(actual, desired):
    """Return CLI flags only for explicit permissions that differ."""
    args = []
    for group, values in sorted(desired.items()):
        for value, enabled in sorted(values.items()):
            if actual.get(group, {}).get(value) is enabled:
                continue
            positive, negative = ("filesystem", "nofilesystem") if group == "filesystems" else PERMISSIONS[group][:2]
            args.append(f"--{positive if enabled else negative}={value}")
    return args


def normalize_remotes(settings):
    """Require HTTPS endpoints and a separately supplied public GPG key on the target."""
    if not isinstance(settings, dict):
        raise ValueError("flatpak_remotes must be a mapping")
    for name, entry in settings.items():
        if not isinstance(name, str) or not REMOTE.fullmatch(name) or not isinstance(entry, dict):
            raise ValueError("Invalid Flatpak remote name or definition")
        if set(entry) != {"url", "gpg_key_file"}:
            raise ValueError("Flatpak remote requires URL and public GPG key file")
        url, key = entry["url"], entry["gpg_key_file"]
        if not isinstance(url, str) or not re.fullmatch(r"https://[A-Za-z0-9.:-]+/[A-Za-z0-9_./~+-]*", url):
            raise ValueError("Flatpak remote requires a plain HTTPS repository URL")
        parsed = urlsplit(url)
        if not parsed.hostname or parsed.username or parsed.password:
            raise ValueError("Invalid Flatpak remote URL")
        if not isinstance(key, str) or not re.fullmatch(r"/[A-Za-z0-9_./+ -]+", key):
            raise ValueError("Flatpak remote requires an absolute public key file")
        if ".." in PurePosixPath(key).parts:
            raise ValueError("Invalid Flatpak public key path")
    return settings


def remote_rows(text):
    """Parse noninteractive remote listing; fail on ambiguous records."""
    result = {}
    for line in text.splitlines():
        if not line.strip():
            continue
        fields = line.split(maxsplit=2)
        if len(fields) < 2 or not REMOTE.fullmatch(fields[0]) or fields[0] in result:
            raise ValueError("Unexpected Flatpak remote listing")
        result[fields[0]] = (fields[1], [option.strip() for option in fields[2].split(",")] if len(fields) == 3 else [])
    return result


def remote_additions(current, desired):
    """Never silently change remote identity or adopt unsigned remotes."""
    missing = {}
    for name, entry in normalize_remotes(desired).items():
        if name not in current:
            missing[name] = entry
            continue
        url, options = current[name]
        if url.rstrip("/") != entry["url"].rstrip("/") or "no-gpg-verify" in options:
            raise ValueError("Existing Flatpak remote URL or verification policy conflicts; review manually")
    return missing


def normalize_package_remotes(settings):
    """Validate explicit package origin selections without resolving any remotes."""
    if not isinstance(settings, dict) or not all(
        isinstance(app, str) and APP.fullmatch(app)
        and isinstance(remote, str) and REMOTE.fullmatch(remote)
        for app, remote in settings.items()
    ):
        raise ValueError("Invalid flatpak_package_remotes mapping")
    return settings


def package_origins_current(settings, packages, query):
    """Compare only selected installed refs; ambiguous origins stay unknown."""
    settings = normalize_package_remotes(settings)
    if not isinstance(packages, list) or not all(isinstance(app, str) for app in packages):
        raise ValueError("Invalid Flatpak package selection")
    desired = {app: remote for app, remote in settings.items() if app in packages}
    if not desired:
        return None
    actual = {}
    for line in query("flatpak", "list", "--user", "--columns=application,origin").splitlines():
        if not line.strip():
            continue
        fields = line.split()
        if len(fields) not in (1, 2) or not APP.fullmatch(fields[0]):
            raise ValueError("Unexpected Flatpak origin listing")
        origin = fields[1] if len(fields) == 2 else "-"
        if origin != "-" and not REMOTE.fullmatch(origin):
            raise ValueError("Unexpected Flatpak origin")
        actual.setdefault(fields[0], set()).add(origin)
    unknown = False
    for app, remote in desired.items():
        origins = actual.get(app, set())
        if not origins or ("-" not in origins and remote not in origins):
            return False
        if origins != {remote}:
            unknown = True
    return None if unknown else True


KEY_QUERY = ("/usr/bin/gpg", "--no-options", "--homedir", "/dev/null", "--batch",
             "--no-default-keyring", "--no-keyring", "--no-auto-check-trustdb", "--no-autostart",
             "--trust-model", "always", "--with-colons", "--show-keys")


def public_fingerprints(path, query):
    """Inspect only public fingerprint metadata without creating a keyring."""
    if path.is_symlink() or any(parent.is_symlink() for parent in path.parents) or not path.is_file() or path.stat().st_size > 16 * 1024 * 1024:
        return None
    records = query(*KEY_QUERY, str(path)).splitlines()
    result = set()
    pending = False
    for row in records:
        fields = row.split(":")
        if fields[0] in {"sec", "ssb"}:
            return None
        if fields[0] in {"pub", "sub"}:
            if pending:
                return None
            pending = True
        elif fields[0] == "fpr":
            if not pending or len(fields) <= 9 or not re.fullmatch(r"[A-Fa-f0-9]{40}|[A-Fa-f0-9]{64}", fields[9]):
                return None
            result.add(fields[9].upper())
            pending = False
    return result if result and not pending else None


def safe_key_path(path):
    """Reject symlinks and special files before inspecting a keyring."""
    return not path.is_symlink() and not any(parent.is_symlink() for parent in path.parents)


def keyring_set(directory, query, global_keys=False):
    """Collect fingerprints from OSTree's supported key directory layout."""
    if not safe_key_path(directory):
        return None
    if not directory.exists():
        return set() if global_keys else None
    if not directory.is_dir():
        return None
    keys = set()
    for index, path in enumerate(sorted(directory.iterdir())):
        if index >= 128:
            return None
        if global_keys and (path.suffix != ".gpg" or path.name == "trustdb.gpg"):
            continue
        if not safe_key_path(path):
            return None
        if not stat.S_ISREG(path.stat().st_mode):
            continue
        fingerprints = public_fingerprints(path, query)
        if fingerprints is None:
            return None
        keys.update(fingerprints)
    return keys


def repo_config(repo):
    """Read the explicit repository configuration without following links."""
    path = repo / "config"
    if not safe_key_path(path) or not path.is_file() or path.stat().st_size > 1024 * 1024:
        return None
    parser = configparser.ConfigParser(interpolation=None, strict=True)
    try:
        parser.read_string(path.read_text(encoding="utf-8"))
        if parser.get("core", "parent", fallback="") or parser.getboolean("core", "add-remotes-config-dir", fallback=False):
            return None
    except (configparser.Error, ValueError):
        return None
    return parser


def effective_fingerprints(repo, name, root, home, query):
    """Apply OSTree's per-remote keyring precedence and additional key paths."""
    parser = repo_config(repo)
    section = f'remote "{name}"'
    if parser is None or not parser.has_section(section):
        return None
    if not parser.getboolean(section, "gpg-verify", fallback=True):
        return set()
    installed = repo / (name + ".trustedkeys.gpg")
    if not safe_key_path(installed):
        return None
    if installed.exists():
        keys = public_fingerprints(installed, query)
    else:
        # A per-remote ring suppresses OSTree's deprecated global fallback.
        # An environment override may select a different, unreviewed directory.
        if os.environ.get("OSTREE_GPG_HOME"):
            return None
        keys = keyring_set(root / "usr/share/ostree/trusted.gpg.d", query, global_keys=True)
    if keys is None:
        return None
    for value in re.split("[;,]", parser.get(section, "gpgkeypath", fallback="")):
        if not value.strip():
            continue
        path = Path(value.strip())
        if not path.is_absolute() or ".." in path.parts:
            return None
        if path.is_relative_to(home):
            target = path
        elif any(path.is_relative_to(Path(base)) for base in ("/etc/ostree", "/usr/share/ostree", "/etc/flatpak", "/usr/share/flatpak")):
            target = root / path.relative_to("/")
        else:
            return None
        if not safe_key_path(target):
            return None
        extra = keyring_set(target, query) if target.is_dir() else public_fingerprints(target, query)
        if extra is None:
            return None
        keys.update(extra)
    return keys


def remotes_current(desired, home, root, query):
    """Compare selected signed remote definitions and supported effective trust sources."""
    settings = normalize_remotes(desired)
    actual = remote_rows(query("flatpak", "remotes", "--user", "--columns=name,url,options"))
    xdg = Path(os.environ.get("XDG_DATA_HOME") or home / ".local/share")
    if not xdg.is_absolute() or ".." in xdg.parts or not xdg.is_relative_to(home):
        return None
    unknown = False
    repo = xdg / "flatpak/repo"
    for name, entry in settings.items():
        if name not in actual:
            return False
        url, options = actual[name]
        if url.rstrip("/") != entry["url"].rstrip("/") or "no-gpg-verify" in options:
            return False
        source = root / entry["gpg_key_file"].lstrip("/")
        expected = public_fingerprints(source, query)
        observed = effective_fingerprints(repo, name, root, home, query)
        if expected is not None and observed is not None:
            if expected != observed:
                return False
        else:
            # Even without complete configuration evidence, additional keys
            # in an installed remote ring are a confirmed trust mismatch.
            installed = public_fingerprints(repo / (name + ".trustedkeys.gpg"), query)
            if expected is not None and installed is not None and installed - expected:
                return False
            unknown = True
    return None if unknown else True
