"""Read-only local drift checks; report fixed categories, never configuration values."""

import ast
import os
from pathlib import Path
import pwd
import re
import shlex
import stat
import subprocess

from helpers import desktop_preferences, flatpak_config, git_preferences, mount_config, network_profiles, portable_preferences, systemd_settings

FIELDS = ("hostname", "timezone", "apt_packages", "supplementary_groups", "flatpak_packages",
          "flatpak_overrides", "flatpak_remotes", "git_settings", "desktop", "mounts",
          "network_profiles", "portable_preferences", "systemd_settings")
USER_FIELDS = {"supplementary_groups", "flatpak_packages", "flatpak_overrides", "flatpak_remotes", "git_settings", "desktop"}
UNKNOWN = object()
ABSENT = object()


def declarations(paths):
    """Select unambiguous literal declarations; never execute Python or include files."""
    result = {}
    selected = set(FIELDS) | {"username", "homedir"}
    for path in paths:
        if path.is_symlink() or not path.is_file():
            raise ValueError("Inventory must be a regular file")
        syntax = ast.parse(path.read_text(encoding="utf-8"))
        for key in selected:
            nodes = [node for node in ast.walk(syntax)
                     if isinstance(node, ast.Name) and node.id == key]
            if not any(isinstance(node.ctx, (ast.Store, ast.Del)) for node in nodes):
                continue
            matches = [node for node in syntax.body if isinstance(node, ast.Assign)
                       and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name)
                       and node.targets[0].id == key]
            if key in result or len(nodes) != 1 or len(matches) != 1:
                result[key] = UNKNOWN
                continue
            try:
                result[key] = ast.literal_eval(matches[0].value)
            except (ValueError, TypeError, SyntaxError):
                result[key] = UNKNOWN
    return result


def query(*args):
    """Run only read-only argument-vector queries, with no input or printed output."""
    return subprocess.run(args, check=True, capture_output=True, text=True, timeout=15,
                          stdin=subprocess.DEVNULL, env={**os.environ, "LC_ALL": "C"}).stdout


def read_lines(path, missing=False):
    """Read regular files only; do not treat unreadable files as empty."""
    if path.is_symlink():
        raise ValueError("Symlinked configuration")
    if missing and not path.exists():
        return []
    if not path.is_file():
        raise ValueError("Nonregular configuration")
    return path.read_text(encoding="utf-8").splitlines()


def check_subset(desired, actual):
    """Compare additive lists or mappings without requiring removal of other values."""
    if isinstance(desired, list):
        if not all(isinstance(item, str) for item in desired):
            raise ValueError("Invalid list")
        return set(desired) <= set(actual)
    return all(key in actual and actual[key] == value for key, value in desired.items())


def apt_current(desired):
    """Check installed dpkg status, not merely package records in the database."""
    if not isinstance(desired, list) or not all(isinstance(item, str) and re.fullmatch(r"[a-z0-9][a-z0-9+.-]*(?::[a-z0-9-]+)?", item) for item in desired):
        raise ValueError("Unsupported APT package expression")
    installed = set()
    for line in query("dpkg-query", "-W", "-f=${Package}\\t${Architecture}\\t${db:Status-Status}\\n").splitlines():
        fields = line.split("\t")
        if len(fields) != 3:
            raise ValueError("Unexpected dpkg response")
        package, architecture, status = fields
        if status == "installed":
            installed.update((package, f"{package}:{architecture}"))
    return check_subset(desired, installed)


def desktop_current(desired, home):
    """Compare persisted MIME and directory settings using the deployment parsers."""
    if not isinstance(desired, dict) or not isinstance(desired.get("enabled", False), bool):
        raise ValueError("Invalid desktop settings")
    if not desired.get("enabled", False):
        return None
    mime = desired.get("mime_defaults", {})
    directories = desired.get("user_dirs", {})
    desktop_preferences.validate(mime, directories)
    launchers = desktop_preferences.validate_launchers(desired.get("launchers", {}))
    autostart = desktop_preferences.validate_launchers(desired.get("autostart", {}), autostart=True)
    if not mime and not directories and not launchers and not autostart:
        return None
    for name, options, discover in (
        ("mimeapps.list", mime, desktop_preferences.discover_mime),
        ("user-dirs.dirs", directories, desktop_preferences.discover_directories),
    ):
        if options and not check_subset(options, discover(read_lines(home / ".config" / name, missing=True))):
            return False
    if launchers and desktop_preferences.launcher_plan(home / ".local/share/applications", launchers):
        return False
    if autostart and desktop_preferences.launcher_plan(home / ".config/autostart", autostart, autostart=True):
        return False
    return True


def network_current(desired):
    """Compare persistent profile properties, never connection credentials or live leases."""
    profiles = network_profiles.normalize(desired)
    actual = network_profiles.profile_rows(query(*shlex.split(network_profiles.PROFILES_QUERY)[1:]))
    for identity, profile in profiles.items():
        if actual.get(identity) != (profile["kind"], profile["name"]):
            return False
        options = profile["settings"]
        if options:
            output = query(*shlex.split(network_profiles.profile_query(identity, tuple(sorted(options))))[1:])
            if network_profiles.parse_properties(output, options) != options:
                return False
    return True


def preferences_current(desired, root, home, same_user):
    """Compare exactly the selected preferences; inaccessible user families stay unknown."""
    desired = portable_preferences.normalize(desired)
    unknown = False
    for family, options in desired.items():
        if not options:
            continue
        scope, path, _ = portable_preferences.FILES[family]
        if scope == "user" and not same_user:
            unknown = True
            continue
        target = home / path if scope == "user" else root / path.lstrip("/")
        try:
            if family == "bluetooth_devices":
                if root != Path("/"):
                    unknown = True
                    continue
                if portable_preferences.reconcile_bluetooth_devices(options):
                    return False
                continue
            if target.is_symlink():
                raise ValueError("Symlinked preference file")
            if family in {"kdeconnect_plugins", "kdeconnect_plugin_settings"}:
                if portable_preferences.reconcile(target, family, options):
                    return False
                continue
            original = "\n".join(read_lines(target)) + "\n" if target.exists() else None
            wanted = portable_preferences.desired_text(family, original, options)
        except (OSError, ValueError):
            unknown = True
            continue
        if wanted != original:
            return False
    return None if unknown else True


def systemd_settings_current(desired, root):
    """Compare managed drop-in contents, not effective or running daemon settings."""
    selected = systemd_settings.normalize(desired)
    checked = False
    unknown = False
    for family, options in selected.items():
        if not options:
            continue
        checked = True
        path = root / 'etc/systemd' / f'{family}.conf.d/90-pyinfra-toolkit.conf'
        try:
            if not stat.S_ISREG(path.lstat().st_mode):
                unknown = True
                continue
            current = path.read_bytes()
        except FileNotFoundError:
            return False
        except OSError:
            unknown = True
            continue
        if current != systemd_settings.render(family, options).encode('utf-8'):
            return False
    return None if unknown or not checked else True


def compare(field, desired, root, home, username, same_user):
    """Check one supported declaration; unknown or unsupported data is never called current."""
    if field == "hostname":
        return isinstance(desired, str) and query("hostnamectl", "--static").strip() == desired
    if field == "timezone":
        return isinstance(desired, str) and query("timedatectl", "show", "-p", "Timezone", "--value").strip() == desired
    if field == "apt_packages":
        return apt_current(desired)
    if field == "supplementary_groups":
        return check_subset(desired, query("id", "-Gn", "--", username).split())
    if field == "flatpak_packages":
        if not isinstance(desired, list):
            raise ValueError("Invalid Flatpak packages")
        return check_subset(desired, query("flatpak", "list", "--user", "--columns=application").splitlines())
    if field == "flatpak_overrides":
        for app, groups in flatpak_config.normalize(desired).items():
            actual = flatpak_config.discover(query("flatpak", "override", "--user", "--show", app))
            if flatpak_config.flags(actual, groups):
                return False
        return True
    if field == "flatpak_remotes":
        actual = flatpak_config.remote_rows(query("flatpak", "remotes", "--user", "--columns=name,url,options"))
        # The supplied public key cannot be compared to installed trust through this query.
        if flatpak_config.remote_additions(actual, desired):
            return False
        return None
    if field == "git_settings":
        git_preferences.validate(desired)
        path = home / ".gitconfig"
        if path.is_symlink():
            raise ValueError("Symlinked Git config")
        if not path.exists():
            return False
        if not path.is_file():
            raise ValueError("Nonregular Git config")
        # Git uses the last occurrence for these scalar values, including overrides appended by deployment.
        actual = {}
        for entry in query("git", "config", "--file", str(path), "--no-includes", "--null", "--list").split("\0"):
            key, separator, value = entry.partition("\n")
            if separator and key in desired:
                actual[key] = value
        return check_subset(desired, actual)
    if field == "desktop":
        return desktop_current(desired, home)
    if field == "mounts":
        lines = read_lines(root / "etc/fstab")
        return check_subset(mount_config.normalize(desired), mount_config.discover(lines))
    if field == "network_profiles":
        return network_current(desired)
    if field == "portable_preferences":
        return preferences_current(desired, root, home, same_user)
    if field == "systemd_settings":
        return systemd_settings_current(desired, root)
    raise ValueError("Unsupported drift field")


def audit(paths, root=Path("/"), home=None, username=None):
    """Compare only local literal data, report fixed labels and no secret-bearing values."""
    home = Path.home() if home is None else home
    username = pwd.getpwuid(os.getuid()).pw_name if username is None else username
    configured = declarations(paths)
    same_user = configured.get("username") == username and configured.get("homedir") == str(home)
    rows = []
    for field in FIELDS:
        desired = configured.get(field, ABSENT)
        if desired is ABSENT:
            status = "not-declared"
        elif desired is UNKNOWN:
            status = "unknown"
        elif desired in ([], {}, None, False, ""):
            status = "not-managed"
        elif field in USER_FIELDS and not same_user:
            status = "unknown"
        else:
            try:
                current = compare(field, desired, root, home, username, same_user)
                status = "current" if current is True else "drift" if current is False else "unknown"
            except (OSError, ValueError, TypeError, KeyError, subprocess.SubprocessError):
                status = "unknown"
        rows.append({"setting": field, "status": status})
    return rows
