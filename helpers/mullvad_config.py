"""Shared Mullvad policy rendering and read-only saved-profile inspection."""

import configparser
import hashlib
import json
import math
from pathlib import Path
import re
import stat
from urllib.parse import urlsplit

from helpers import browser_resources
from helpers.storage_drift import regular_bytes


def extension_entries(extensions, extensions_dir):
    """Validate the selected extension IDs and HTTPS sources exactly as deployment."""
    if not isinstance(extensions, dict):
        raise ValueError("mullvad_extensions must be a dictionary")
    extension_specs = []
    for name, extension in extensions.items():
        if not isinstance(extension, dict):
            raise ValueError(f"Invalid Mullvad extension configuration: {name}")
        extension_id = extension.get("id")
        url = extension.get("url")
        if (
            not isinstance(extension_id, str)
            or not re.fullmatch(
                r"(?:[A-Za-z0-9._@+-]+|\{[0-9A-Fa-f-]{36}\})",
                extension_id,
            )
        ):
            raise ValueError(f"Invalid Mullvad extension ID: {extension_id!r}")

        try:
            parsed_url = urlsplit(url) if isinstance(url, str) else None
            valid_url = (
                parsed_url is not None
                and parsed_url.scheme == "https"
                and bool(parsed_url.hostname)
                and not parsed_url.username
                and not parsed_url.password
            )
        except ValueError:
            valid_url = False

        if not valid_url:
            raise ValueError(f"Invalid Mullvad extension URL for {name!r}")

        if any(existing_id == extension_id for _, existing_id, *_ in extension_specs):
            raise ValueError(f"Duplicate Mullvad extension ID: {extension_id!r}")

        extension_path = f"{extensions_dir}/{extension_id}.xpi"
        source_marker = f"{extension_path}.source-sha256"
        source_hash = hashlib.sha256(url.encode("utf-8")).hexdigest()
        extension_specs.append(
            (name, extension_id, url, extension_path, source_marker, source_hash)
        )
    return extension_specs


def render_preferences(prefs):
    """Render the distribution preference file shared with deployment."""
    if not isinstance(prefs, dict):
        raise ValueError("mullvad_browser_prefs must be a dictionary")
    managed_prefs = {"extensions.installDistroAddons": True, **prefs}
    lines = ["// Managed Mullvad Browser user.js (pyinfra)"]
    for key, value in sorted(managed_prefs.items()):
        if not isinstance(key, str) or not re.fullmatch(r"[A-Za-z0-9._-]+", key):
            raise ValueError(f"Invalid Mullvad Browser preference name: {key!r}")
        if (
            not isinstance(value, (str, int, float, bool))
            or isinstance(value, float) and not math.isfinite(value)
        ):
            raise ValueError(f"Unsupported Mullvad Browser preference value: {key!r}")
        lines.append(f"user_pref({json.dumps(key)}, {json.dumps(value)});")
    return "\n".join(lines) + "\n"


def safe_location(value, default, home, root, distribution=False):
    """Restrict audit paths to the configured account or known system distribution."""
    path = Path(value or default)
    if not path.is_absolute() or ".." in path.parts:
        raise ValueError("Unsafe Mullvad configuration path")
    if path.is_relative_to(home):
        target = path
    elif distribution and (path.is_relative_to(Path("/usr/lib/mullvad-browser"))
                           or (path.name == "distribution" and any(path.is_relative_to(Path(base))
                               for base in ("/opt", "/usr/local/lib")))):
        target = root / path.relative_to("/")
    else:
        return None
    if target.is_symlink() or any(parent.is_symlink() for parent in target.parents):
        raise ValueError("Unsafe Mullvad configuration path")
    if distribution and not path.is_relative_to(home) and target.exists():
        info = target.stat()
        if not stat.S_ISDIR(info.st_mode) or info.st_uid != 0 or info.st_mode & 0o022:
            return None
    return target


def profiles(root, home, preferences=False):
    """Read the default profile registry, rejecting unsafe or ambiguous paths."""
    raw = regular_bytes(root / "profiles.ini")
    config = configparser.ConfigParser(interpolation=None)
    if raw is not None:
        config.read_string(raw.decode("utf-8"))
    installs, defaults, all_profiles = [], [], []
    for section in config.sections():
        if section.startswith("Install") and config.has_option(section, "Default"):
            installs.append(root / config.get(section, "Default"))
        elif section.startswith("Profile") and config.has_option(section, "Path"):
            path = Path(config.get(section, "Path"))
            if config.get(section, "IsRelative", fallback="1") == "1":
                path = root / path
            all_profiles.append(path)
            if config.get(section, "Default", fallback="0") == "1":
                defaults.append(path)
    groups = [installs, defaults]
    if preferences:
        groups.append(all_profiles)
    groups.append(list(root.glob("*.default-release")))
    if preferences:
        groups.append(list(root.glob("*.default")))
    for group in groups:
        selected = set()
        for path in group:
            if not path.is_absolute() or ".." in path.parts or not path.is_relative_to(home):
                raise ValueError("Unsafe Mullvad profile location")
            if path.is_symlink() or any(parent.is_symlink() for parent in path.parents):
                raise ValueError("Unsafe Mullvad profile location")
            if path.is_dir():
                selected.add(path)
            elif not preferences:
                raise ValueError("Unresolved default Mullvad profile")
        if selected:
            return sorted(selected)
    return []


def nonempty_file(path):
    """Check XPI presence and size without opening or reading the archive."""
    if path.is_symlink() or any(parent.is_symlink() for parent in path.parents):
        raise ValueError("Unsafe extension path")
    try:
        info = path.lstat()
    except FileNotFoundError:
        return False
    if not stat.S_ISREG(info.st_mode):
        raise ValueError("Nonregular extension path")
    return info.st_size > 0


def installed_extension(profile, identifier):
    """Inspect saved registration or XPI presence; never start the browser."""
    if nonempty_file(profile / "extensions" / (identifier + ".xpi")):
        return True
    raw = regular_bytes(profile / "extensions.json")
    if raw is None:
        return None
    data = json.loads(raw.decode("utf-8"))
    if not isinstance(data, dict) or not isinstance(data.get("addons"), list):
        return None
    return any(isinstance(addon, dict) and addon.get("id") == identifier
               and addon.get("type") == "extension" and not addon.get("pendingUninstall", False)
               and addon.get("location") in ("app-profile", "app-builtin", "app-system-defaults", "app-system-addons")
               for addon in data["addons"])


def extensions_current(desired, distribution, profile_root, home):
    """Compare the source marker or all selected default profiles, matching deployment."""
    entries = extension_entries(desired, str(distribution / "extensions"))
    selected = None
    unknown = False
    for _, identifier, _, path, marker, digest in entries:
        if nonempty_file(Path(path)) and (regular_bytes(Path(marker)) or b"").strip() == digest.encode():
            continue
        if selected is None:
            selected = profiles(profile_root, home)
        if not selected:
            return False
        results = [installed_extension(profile, identifier) for profile in selected]
        if False in results:
            return False
        unknown |= None in results
    return None if unknown else True


def preferences_current(desired, distribution, profile_root, home):
    """Check the distribution file and the exact managed block at the end of user.js."""
    rendered = render_preferences(desired)
    if regular_bytes(distribution / "user.js") != rendered.encode():
        return False
    selected = profiles(profile_root, home, preferences=True)
    if len(selected) > 1:
        return None
    for profile in selected:
        raw = regular_bytes(profile / "user.js")
        text = (raw or b"").decode("utf-8")
        begin = "// BEGIN PYINFRA MULLVAD PREFERENCES"
        end = "// END PYINFRA MULLVAD PREFERENCES"
        lines = text.splitlines()
        starts = [i for i, line in enumerate(lines) if line.strip() == begin]
        ends = [i for i, line in enumerate(lines) if line.strip() == end]
        if starts or ends:
            if len(starts) != 1 or len(ends) != 1 or starts[0] >= ends[0]:
                return None
        if not desired:
            return not starts
        return bool(starts) and text.endswith(begin + "\n" + rendered + end + "\n")
    return True


def current(field, desired, configured, root, home):
    """Resolve reviewed local locations and compare only explicitly selected browser policy."""
    distribution = safe_location(configured.get("mullvad_browser_dir"),
                                 "/usr/lib/mullvad-browser/distribution", home, root, distribution=True)
    profile_root = safe_location(configured.get("mullvad_profile_root"),
                                 home / ".mullvad/mullvadbrowser", home, root)
    if distribution is None or profile_root is None:
        return None
    try:
        if field == "mullvad_extensions":
            return extensions_current(desired, distribution, profile_root, home)
        return preferences_current(desired, distribution, profile_root, home)
    except configparser.Error:
        return None


def resources_current(desired, configured, root, home, same_user):
    """Use the same reviewed distribution location for bookmark/search policy."""
    directory = safe_location(configured.get("mullvad_browser_dir"),
                              "/usr/lib/mullvad-browser/distribution", home, root, distribution=True)
    if directory is None or (directory.is_relative_to(home) and not same_user):
        return None
    return not browser_resources.reconcile(directory / "policies.json", desired)
