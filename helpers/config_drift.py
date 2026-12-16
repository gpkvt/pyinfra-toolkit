"""Read-only local drift checks; report fixed categories, never configuration values."""

import ast
from collections import Counter
from copy import deepcopy
import json
import os
from pathlib import Path
import pwd
import re
import shlex
import stat
import subprocess

from helpers import application_drift, borgmatic_config, caddy_drift
from helpers import browser_resources, cosmic_outputs, cosmic_preferences, desktop_preferences, editor_profiles
from helpers import docker_drift, flatpak_config, git_preferences, media_drift, mount_config, mullvad_config, network_profiles, portable_preferences, service_drift
from helpers import shell_preferences, storage_drift, system_policy_drift, systemd_settings, systemd_units, tmux_preferences, wireguard_config

FIELDS = ("hostname", "timezone", "apt_packages", "supplementary_groups", "flatpak_packages",
          "flatpak_overrides", "flatpak_remotes", "git_settings", "desktop", "mounts",
          "network_profiles", "portable_preferences", "systemd_settings",
          "locale", "editor", "visual_editor", "keyboard", "sysctl", "udev", "systemd_units", "hostnames", "sudoers_rules",
          "shell_preferences", "tmux_settings", "vscodium", "mullvad_resources", "power", "maintenance",
          "peripherals", "cosmic", "usbguard", "crypttab", "rclone_crypt", "apparmor_profiles", "ssh_keys", "systemd_boot",
          "cron_jobs", "ssh_config", "ssh_authorized_keys", "ufw", "syncthing", "apt_sources", "flatpak_package_remotes", "wireguard_config", "docker", "wireguard_interface", "samba", "mpd", "backup", "storage", "mullvad_extensions", "mullvad_browser_prefs")
# These known task inputs must never disappear silently from a drift report.
# Secrets, runtime identity, generated state and unimplemented comparisons stay unknown.
UNSUPPORTED_FIELDS = (
    "ssh_authorized_keys_enabled", "apparmor_enabled",
    "wireguard_enabled", "vpn_enabled",
    "local_network_cidr",
    "mullvad_browser_dir", "mullvad_profile_root", "mullvad_browser_enabled", "vscodium_enabled",
    "caddy_enabled",
)
APPLICATION_FIELDS = ("hardware", "limusic", "proton", "zsh", "zshrc_imports", "zplug_plugins", "powerline", "powerline_fonts", "tmux")
INFRASTRUCTURE_FIELDS = ("docker_install", "docker_power_monitor", "docker_power_save", "caddy_versions", "failure_notifications")
FIELDS += tuple(sorted(caddy_drift.ROUTE_FIELDS | caddy_drift.CERT_FIELDS)) + APPLICATION_FIELDS + INFRASTRUCTURE_FIELDS + UNSUPPORTED_FIELDS
USER_FIELDS = caddy_drift.ROUTE_FIELDS | caddy_drift.CERT_FIELDS | {"supplementary_groups", "flatpak_packages", "flatpak_overrides", "flatpak_remotes", "git_settings",
               "desktop", "shell_preferences", "tmux_settings", "vscodium", "cosmic", "rclone_crypt", "ssh_keys",
               "ssh_config", "ssh_authorized_keys", "syncthing", "flatpak_package_remotes", "docker", "mullvad_extensions", "mullvad_browser_prefs", "limusic", "proton", "zsh", "zshrc_imports", "zplug_plugins", "powerline", "powerline_fonts", "tmux", "caddy_versions"}
UNKNOWN = object()
ABSENT = object()


def checked_literal(node):
    """Refuse duplicate literal dictionary keys at every nesting level."""
    for mapping in (child for child in ast.walk(node) if isinstance(child, ast.Dict)):
        seen = set()
        for key in mapping.keys:
            if key is None:
                raise ValueError("Computed mapping")
            value = ast.literal_eval(key)
            if value in seen:
                raise ValueError("Ambiguous duplicate dictionary key")
            seen.add(value)
    return ast.literal_eval(node)


class IdentityExpressions(ast.NodeTransformer):
    """Substitute only previously resolved, immutable account strings."""

    def __init__(self, identities):
        self.identities = identities

    def visit_Name(self, node):
        if isinstance(node.ctx, ast.Load) and node.id in self.identities:
            return ast.Constant(self.identities[node.id])
        return node

    def visit_BinOp(self, node):
        self.generic_visit(node)
        if isinstance(node.op, ast.Add) and all(
            isinstance(part, ast.Constant) and isinstance(part.value, str)
            for part in (node.left, node.right)
        ):
            return ast.Constant(node.left.value + node.right.value)
        return node

    def visit_JoinedStr(self, node):
        parts = []
        for part in node.values:
            if isinstance(part, ast.FormattedValue) and part.conversion == -1 and part.format_spec is None:
                part = self.visit(part.value)
            if not isinstance(part, ast.Constant) or not isinstance(part.value, str):
                raise ValueError("Unsupported string interpolation")
            parts.append(part.value)
        return ast.Constant("".join(parts))


def declarations(paths):
    """Resolve literal declarations and simple account references without executing inventory."""
    result = {}
    identity_fields = {"username", "homedir"}
    selected = set(FIELDS) | identity_fields | set(borgmatic_config.CONTEXT)
    trees = []
    for path in paths:
        if path.is_symlink() or not path.is_file():
            raise ValueError("Inventory must be a regular file")
        trees.append(ast.parse(path.read_text(encoding="utf-8")))
    identity_stores = Counter(
        node.id for syntax in trees for node in ast.walk(syntax)
        if isinstance(node, ast.Name) and node.id in identity_fields
        and isinstance(node.ctx, (ast.Store, ast.Del))
    )
    for syntax in trees:
        identities = {}
        references = {key: [] for key in selected}
        for node in ast.walk(syntax):
            if isinstance(node, ast.Name) and node.id in references:
                references[node.id].append(node)
        assignments = {
            node.targets[0].id: node for node in syntax.body
            if isinstance(node, ast.Assign) and len(node.targets) == 1
            and isinstance(node.targets[0], ast.Name)
        }
        # A file is executed independently by inventory loading. Resolve only
        # earlier assignments within this file, not names from other files.
        ordered = sorted((assignments[name].lineno if name in assignments else 0, name) for name in selected)
        for _, key in ordered:
            nodes = references[key]
            if not any(isinstance(node.ctx, (ast.Store, ast.Del)) for node in nodes):
                continue
            # Account strings are immutable: ordinary reads cannot mutate them.
            # Keep the existing stricter rule for all other managed declarations.
            unambiguous = identity_stores[key] == 1 if key in identity_fields else len(nodes) == 1
            if key in result or key not in assignments or not unambiguous:
                result[key] = UNKNOWN
                continue
            try:
                expression = IdentityExpressions(identities).visit(deepcopy(assignments[key].value))
                value = checked_literal(expression)
                if key in identity_fields:
                    if not isinstance(value, str):
                        raise ValueError("Invalid account identity")
                    identities[key] = value
                result[key] = value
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
    return check_subset(desired, installed_apt_packages())


def installed_apt_packages():
    """Read installed package identities once per comparison."""
    installed = set()
    for line in query("dpkg-query", "-W", "-f=${Package}\\t${Architecture}\\t${db:Status-Status}\\n").splitlines():
        fields = line.split("\t")
        if len(fields) != 3:
            raise ValueError("Unexpected dpkg response")
        package, architecture, status = fields
        if status == "installed":
            installed.update((package, f"{package}:{architecture}"))
    return installed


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


def regular_text(path, missing=False):
    """Read only regular nonsymlinked files; preserve bytes and line endings."""
    if any(parent.is_symlink() for parent in path.parents) or path.is_symlink():
        raise ValueError("Unsafe configuration path")
    try:
        info = path.lstat()
    except FileNotFoundError:
        if missing:
            return None
        raise
    if not stat.S_ISREG(info.st_mode):
        raise ValueError("Nonregular configuration")
    return path.read_text(encoding="utf-8")


def matches_text(path, desired):
    """Missing managed content is drift; invalid or inaccessible content is unknown."""
    return regular_text(path, missing=True) == desired


def literal_assignments(path):
    """Parse literal configuration assignments without executing shell syntax."""
    result = {}
    content = regular_text(path, missing=True)
    for line in (content or "").splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith(("#", ";")):
            continue
        key, separator, raw = stripped.partition("=")
        key = key.strip()
        if not separator or key in result:
            raise ValueError("Ambiguous persistent assignment")
        raw = raw.strip()
        if len(raw) >= 2 and raw[0] == raw[-1] and raw[0] in ('"', "'"):
            raw = raw[1:-1]
        result[key] = raw
    return result


def unit_lifecycle_current(scope, unit, entry, root):
    """Report unknown for manager states that cannot be compared reliably."""
    if root != Path("/"):
        return None
    try:
        args = ["systemctl", "--user"] if scope == "user" else ["systemctl"]
        raw = query(*args, "show", "--property=LoadState,UnitFileState,ActiveState", "--", unit)
    except (OSError, ValueError, subprocess.SubprocessError):
        return None
    state = dict(line.split("=", 1) for line in raw.splitlines() if "=" in line)
    if state.get("LoadState") != "loaded":
        return None
    unknown = False
    for key, prop, positive, negative in (
        ("enabled", "UnitFileState", "enabled", {"disabled"}),
        ("running", "ActiveState", "active", {"inactive", "failed"}),
    ):
        if key not in entry:
            continue
        value = state.get(prop)
        if value not in negative | {positive}:
            unknown = True
        elif (value == positive) != entry[key]:
            return False
    return None if unknown else True


def systemd_units_current(desired, root, home, same_user):
    """Reuse unit reconciliation and avoid mistaking inaccessible state for current."""
    normalized = systemd_units.normalize(desired)
    unknown = False
    checked = False
    for scope, units in normalized.items():
        if scope == "user" and not same_user:
            unknown = True
            continue
        base = home / ".config/systemd/user" if scope == "user" else root / "etc/systemd/system"
        for unit, entry in units.items():
            for relative, wanted in systemd_units.desired_files(unit, entry).items():
                checked = True
                try:
                    current = regular_text(base / relative, missing=True)
                    if systemd_units.reconcile(current, wanted) is not None:
                        return False
                except (OSError, ValueError):
                    unknown = True
            if "enabled" in entry or "running" in entry:
                current = unit_lifecycle_current(scope, unit, entry, root)
                if current is False:
                    return False
                unknown |= current is None
                checked |= current is not None
    return None if unknown or not checked else True


def vscodium_current(desired, home, repository=None):
    """Compare saved resources only; never invoke the application during inspection."""
    if not isinstance(desired, dict):
        raise ValueError("Invalid VSCodium settings")
    unknown = False
    settings = desired.get("settings", {})
    if not isinstance(settings, dict):
        raise ValueError("Invalid editor settings")
    if settings:
        path = Path(desired.get("settings_path", home / ".config/VSCodium/User/settings.json"))
        if not path.is_absolute() or ".." in path.parts or not path.is_relative_to(home):
            return None
        source = regular_text(path, missing=True)
        if source is None or not check_subset(settings, editor_profiles.parse_jsonc(source)):
            return False
    profiles = {key: desired[key] for key in ("keybindings", "snippets", "profiles", "create_profiles") if key in desired}
    excluded = application_drift.repository_extensions(repository) if desired.get("extensions") or desired.get("profiles") else None
    if desired.get("extensions"):
        current = application_drift.default_extensions_current(desired["extensions"], home, excluded)
        if current is False:
            return False
        unknown |= current is None
    editor_profiles.normalize(profiles)
    if isinstance(profiles.get("profiles"), dict) and excluded is not None:
        profiles["profiles"] = {name: {**entry, "extensions": [identifier for identifier in entry["extensions"] if identifier.lower() not in excluded]}
                                if isinstance(entry, dict) and isinstance(entry.get("extensions"), list) else entry
                                for name, entry in profiles["profiles"].items()}
    if any(profiles.values()):
        root = Path(desired.get("profile_user_dir", home / ".config/VSCodium/User"))
        if not root.is_absolute() or ".." in root.parts or not root.is_relative_to(home):
            return None
        if editor_profiles.reconcile(root, profiles):
            return False
    if set(desired) - {"settings", "settings_path", "extensions", "keybindings", "snippets", "profiles",
                       "profile_user_dir", "create_profiles"}:
        unknown = True
    return None if unknown else True


def peripherals_current(desired, home, same_user, root):
    """Compare selected peripheral packages, service and saved configuration."""
    return system_policy_drift.peripherals_current(desired, home, same_user, root, apt_current,
                                                  unit_lifecycle_current, regular_text)


def ssh_keys_current(desired, home):
    """Check managed keypair presence and mode without opening private key files."""
    if not isinstance(desired, list):
        raise ValueError("Invalid SSH key selection")
    seen = set()
    for entry in desired:
        if not isinstance(entry, dict):
            raise ValueError("Invalid SSH key selection")
        name = entry.get("name")
        if (not isinstance(name, str) or not re.fullmatch(r"[a-zA-Z0-9._-]+", name)
                or name in {".", ".."} or name in seen or entry.get("type", "ed25519") not in {"ed25519", "rsa"}):
            raise ValueError("Invalid SSH key selection")
        seen.add(name)
        for suffix, mode in (("", 0o600), (".pub", 0o644)):
            path = home / ".ssh" / (name + suffix)
            if path.is_symlink() or any(parent.is_symlink() for parent in path.parents):
                raise ValueError("Unsafe SSH key path")
            try:
                info = path.lstat()
            except FileNotFoundError:
                return False
            if not stat.S_ISREG(info.st_mode):
                raise ValueError("Unsafe SSH key file")
            if info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) != mode:
                return False
    # Existing keys are preserved by deployment. This does not read key
    # contents or verify private/public correspondence, algorithm or passphrase.
    return True if seen else None


def apparmor_current(desired, root, deep=False):
    """Compare selected active enforcement state, not the contents of policy files."""
    if not isinstance(desired, list):
        raise ValueError("Invalid AppArmor selection")
    names = set()
    for entry in desired:
        if not isinstance(entry, dict) or not isinstance(entry.get("names"), list) or not all(
                isinstance(name, str) and name for name in entry["names"]):
            raise ValueError("Invalid AppArmor profile")
        names.update(entry["names"])
    if root != Path("/") or not names:
        return None
    profiles = json.loads(query("aa-status", "--json"))["profiles"]
    if not isinstance(profiles, dict):
        raise ValueError("Invalid AppArmor response")
    if not all(profiles.get(name) == "enforce" for name in names):
        return False
    if not deep:
        return True
    properties = dict(line.split("=", 1) for line in query(
        "systemctl", "show", "--property=LoadState,UnitFileState,ActiveState", "apparmor.service"
    ).splitlines() if "=" in line)
    if properties.get("LoadState") != "loaded":
        return None
    if properties.get("UnitFileState") == "disabled" or properties.get("ActiveState") in {"inactive", "failed"}:
        return False
    if properties.get("UnitFileState") != "enabled" or properties.get("ActiveState") != "active":
        return None
    return True


def editor_current(desired, path, name):
    """Compare the selected persisted editor setting."""
    return system_policy_drift.editor_current(desired, path, name, regular_text)


def power_current(desired, root):
    """Compare power package, policy and service state."""
    return system_policy_drift.power_current(desired, root, installed_apt_packages, matches_text, unit_lifecycle_current)


def maintenance_current(desired, root):
    """Compare maintenance packages and policy."""
    return system_policy_drift.maintenance_current(desired, root, apt_current, matches_text)


def cosmic_current(desired, home, repository=None):
    """Compare saved values and additive source files without contacting COSMIC."""
    if not isinstance(desired, dict) or not isinstance(desired.get("enabled", False), bool):
        raise ValueError("Invalid COSMIC configuration")
    if not desired.get("enabled", False):
        return None
    expected = {}
    unknown = bool(set(desired) - set(cosmic_preferences.RENDERERS) - {
        "enabled", "config_files", "display_layouts", "display_seed_edids",
    })
    for name, render in cosmic_preferences.RENDERERS.items():
        config = desired.get(name, {})
        if not isinstance(config, dict) or not isinstance(config.get("enabled", False), bool):
            raise ValueError("Invalid COSMIC component")
        if not config.get("enabled", False):
            continue
        try:
            values = render(config)
        except AttributeError as error:
            raise ValueError("Invalid COSMIC component values") from error
        for relative, value in values.items():
            if not isinstance(value, str):
                raise ValueError("Invalid COSMIC value")
            expected[Path(".config/cosmic") / relative] = (value + "\n").encode("utf-8")
    entries = desired.get("config_files", {})
    if not isinstance(entries, dict):
        raise ValueError("Invalid COSMIC configuration directories")
    uncertain = set()
    conflicts = set()
    for entry in entries.values():
        if not isinstance(entry, dict) or not all(isinstance(entry.get(key), str) and entry[key]
                                                   for key in ("src", "dest")):
            raise ValueError("Invalid COSMIC configuration directory")
        source, target = Path(entry["src"]), Path(entry["dest"])
        if any(path.is_absolute() or ".." in path.parts for path in (source, target)):
            raise ValueError("Unsafe COSMIC configuration directory")
        directory = repository / source if repository is not None else None
        files = application_drift.tree_files(directory) if directory is not None else None
        if not files:
            uncertain.add(target)
            continue
        for filename in files:
            relative = target / filename.relative_to(directory)
            content = storage_drift.regular_bytes(filename)
            if content is None or relative in expected and expected[relative] != content:
                conflicts.add(relative)
            else:
                expected[relative] = content
    checked = False
    for relative, value in expected.items():
        if relative in conflicts or any(relative.is_relative_to(target) for target in uncertain):
            continue
        if storage_drift.regular_bytes(home / relative) != value:
            return False
        checked = True
    layouts = desired.get("display_layouts", [])
    cosmic_outputs.reviewed(layouts)
    fingerprints = desired.get("display_seed_edids")
    if fingerprints is not None:
        cosmic_outputs.validate_seed(layouts, fingerprints)
    if layouts:
        relative = Path(".local/state/cosmic-comp/outputs.ron")
        if relative in expected or relative in conflicts or any(relative.is_relative_to(target) for target in uncertain):
            unknown = True
        else:
            try:
                _, source = cosmic_outputs.safe_read(home / relative)
            except FileNotFoundError:
                return False
            if cosmic_outputs.merge(source.decode("utf-8"), layouts).encode("utf-8") != source:
                return False
            checked = True
    return None if unknown or uncertain or conflicts or not checked else True


def extra_current(field, desired, root, home, same_user):
    """Compare reviewed persistent file and preference families with deployment semantics."""
    if field in {"power", "maintenance", "cosmic", "usbguard"} and not isinstance(desired, dict):
        raise ValueError("Invalid persistent configuration mapping")
    if field == "systemd_boot":
        return storage_drift.boot_current(desired, root)
    if field == "ssh_keys":
        return ssh_keys_current(desired, home)
    if field == "apparmor_profiles":
        return apparmor_current(desired, root)
    if field == "locale":
        if not isinstance(desired, str):
            raise ValueError("Invalid locale")
        return literal_assignments(root / "etc/default/locale").get("LANG") == desired
    if field in {"editor", "visual_editor"}:
        name = "EDITOR" if field == "editor" else "VISUAL"
        return editor_current(desired, root / "etc/environment", name)
    if field == "keyboard":
        if not isinstance(desired, dict) or set(desired) - {"layout", "model", "variant", "options"}:
            raise ValueError("Invalid keyboard")
        settings = {"XKBMODEL": desired.get("model", "pc105"), "XKBLAYOUT": desired.get("layout", "us"),
                    "XKBVARIANT": desired.get("variant", ""), "XKBOPTIONS": desired.get("options", ""),
                    "BACKSPACE": "guess"}
        return check_subset(settings, literal_assignments(root / "etc/default/keyboard"))
    if field == "sysctl":
        if not isinstance(desired, dict):
            raise ValueError("Invalid sysctl")
        actual = literal_assignments(root / "etc/sysctl.d/99-local.conf")
        for key, value in desired.items():
            values = value if isinstance(value, list) else [value]
            if not values or not all(isinstance(item, (str, int)) and not isinstance(item, bool) for item in values):
                raise ValueError("Invalid sysctl value")
            if actual.get(key, "").split() != " ".join(map(str, values)).split():
                return False
        return True
    if field == "udev":
        if not isinstance(desired, dict):
            raise ValueError("Invalid udev rules")
        for filename, content in desired.items():
            if not isinstance(filename, str) or not re.fullmatch(r"[0-9]{2}-[a-zA-Z0-9_.-]+\.rules", filename) or not isinstance(content, str):
                raise ValueError("Invalid udev rule")
            if not matches_text(root / "etc/udev/rules.d" / filename, content.rstrip() + "\n"):
                return False
        return True
    if field == "hostnames":
        if not isinstance(desired, dict):
            raise ValueError("Invalid host mappings")
        actual = {}
        for line in read_lines(root / "etc/hosts"):
            fields = line.split("#", 1)[0].split()
            if len(fields) >= 2:
                actual.setdefault(fields[0], set()).update(fields[1:])
        for address, names in desired.items():
            if not isinstance(address, str) or not isinstance(names, list) or not all(isinstance(name, str) for name in names):
                raise ValueError("Invalid host mapping")
            if names and not set(names) <= actual.get(address, set()) or not names and address in actual:
                return False
        return True
    if field == "sudoers_rules":
        if not isinstance(desired, list) or not all(isinstance(rule, str) and rule.strip() and "\n" not in rule and "\r" not in rule for rule in desired):
            raise ValueError("Invalid sudoers rules")
        return matches_text(root / "etc/sudoers.d/99-local", "# Managed by pyinfra - do not edit manually\n" + "\n".join(rule.strip() for rule in desired) + "\n")
    if field == "systemd_units":
        return systemd_units_current(desired, root, home, same_user)
    if field == "shell_preferences":
        source = regular_text(home / ".zshrc", missing=True)
        return source is not None and shell_preferences.render(desired).strip() in source
    if field == "tmux_settings":
        if not matches_text(home / ".config/tmux/90-pyinfra-toolkit.conf", tmux_preferences.render(desired)):
            return False
        return "source-file ~/.config/tmux/90-pyinfra-toolkit.conf" in (regular_text(home / ".tmux.conf", missing=True) or "").splitlines()
    if field == "vscodium":
        return vscodium_current(desired, home)
    if field == "mullvad_resources":
        path = root / "usr/lib/mullvad-browser/distribution/policies.json"
        # Custom policy paths are accounted for separately by audit().
        return not browser_resources.reconcile(path, desired)
    if field == "power":
        return power_current(desired, root)
    if field == "maintenance":
        return maintenance_current(desired, root)
    if field == "peripherals":
        return peripherals_current(desired, home, same_user, root)
    if field == "cosmic":
        return cosmic_current(desired, home)
    if field == "usbguard":
        if not desired.get("enabled", False):
            return None
        rules = desired.get("rules")
        if not isinstance(rules, list) or not rules or not all(isinstance(rule, str) for rule in rules):
            raise ValueError("Invalid USBGuard rules")
        if not matches_text(root / "etc/usbguard/rules.conf", "\n".join(rules) + "\n"):
            return False
        config = literal_assignments(root / "etc/usbguard/usbguard-daemon.conf")
        return check_subset({"RuleFile": "/etc/usbguard/rules.conf", "ImplicitPolicyTarget": desired.get("implicit_policy", "block"),
                             "PresentDevicePolicy": desired.get("present_device_policy", "apply-policy"),
                             "PresentControllerPolicy": "keep", "InsertedDevicePolicy": "apply-policy",
                             "IPCAllowedUsers": "root"}, config)
    return None


def compare(field, desired, root, home, username, same_user):
    """Check one supported declaration; unknown or unsupported data is never called current."""
    if field == "cron_jobs":
        return service_drift.cron_current(desired, root, username, same_user)
    if field == "ssh_config":
        return service_drift.ssh_current(desired, home)
    if field == "ssh_authorized_keys":
        return service_drift.authorized_keys_current(desired, home, username)
    if field == "ufw":
        return service_drift.ufw_current(desired, root, query)
    if field == "syncthing":
        return service_drift.syncthing_current(desired, root, home)
    if field == "apt_sources":
        return service_drift.apt_sources_current(desired, root)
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
    return extra_current(field, desired, root, home, same_user)



def samba_audit_current(desired, root, repository, deep=False):
    """Combine static policy and on-demand lifecycle without starting Samba."""
    current = media_drift.samba_current(desired, root)
    if current is False or not isinstance(desired, dict) or desired.get("enabled") is not True:
        return current
    if not all(isinstance(desired.get(role, {}), dict) for role in ("upload", "download")):
        return None
    if not all(isinstance(desired.get(key, ""), str) for key in ("workgroup", "server_string")):
        return None
    if media_drift.samba_aux_current(desired, root, repository, apt_current) is False:
        return False
    if root != Path("/"):
        return None
    if deep and media_drift.samba_upload_current(desired, query) is False:
        return False
    if media_drift.samba_apparmor_current(root, query) is False:
        return False
    marker = (root / "run/samba-started").exists()
    states = []
    for name in ("smbd.service", "samba-idle.timer"):
        states.append(dict(line.split("=", 1) for line in query(
            "systemctl", "show", "--property=UnitFileState,ActiveState", "--", name
        ).splitlines() if "=" in line))
    # Avoid mistaking a concurrent on-demand start/stop for a broken firewall.
    if marker != (root / "run/samba-started").exists():
        return None
    lifecycle = media_drift.samba_lifecycle_current(marker, states[0], states[1])
    if lifecycle is False:
        return False
    if (marker and states[0].get("ActiveState") == "active") or (
            not marker and states[0].get("ActiveState") == "inactive"):
        firewall = media_drift.samba_firewall_current(desired, marker, query)
        if marker == (root / "run/samba-started").exists() and firewall is False:
            return False
    return None


def mpd_audit_current(desired, root, home, username, same_user, repository, deep=False):
    """Combine saved MPD policy with scan marker and explicit lifecycle evidence."""
    current = media_drift.mpd_current(desired, root, home, username, same_user, apt_current)
    if current is False or not isinstance(desired, dict):
        return current
    server = desired.get("server", {})
    client = desired.get("client", {})
    if not all(isinstance(role, dict) and isinstance(role.get("enabled", False), bool) for role in (server, client)):
        return None
    if server.get("enabled") is not True or not isinstance(server.get("manage_acl", False), bool):
        return current
    settings = media_drift.mpd_settings(server, str(home))
    current = media_drift.mpd_aux_current(settings, root, home, same_user, repository, unit_lifecycle_current)
    if current is False:
        return False
    if deep and root == Path("/") and media_drift.mpd_acl_current(settings, repository, query) is False:
        return False
    return current


def backup_audit_current(desired, configured, root, home, username, same_user, repository, secrets):
    """Use selected home and literal legacy context for private Borgmatic policy."""
    context = {key: configured[key] for key in borgmatic_config.CONTEXT if key in configured}
    if isinstance(desired, dict) and desired.get("backend", "borgmatic") == "borgmatic":
        selected_home = configured.get("homedir")
        if not isinstance(selected_home, str) or any(value is UNKNOWN for value in context.values()):
            return None
        home = Path(selected_home)
    return storage_drift.backup_current(desired, root, home, username, same_user, query, apt_current,
                                        repository_root=repository, secrets=None if secrets is None else secrets.get("backup_secrets"),
                                        context=context)


SELECTOR_FIELDS = {
    "ssh_authorized_keys_enabled": ("ssh_authorized_keys",),
    "apparmor_enabled": ("apparmor_profiles",),
    "wireguard_enabled": ("wireguard_config",),
    "vpn_enabled": ("wireguard_interface",),
    "local_network_cidr": ("wireguard_interface",),
    "mullvad_browser_dir": ("mullvad_resources", "mullvad_extensions", "mullvad_browser_prefs"),
    "mullvad_profile_root": ("mullvad_extensions", "mullvad_browser_prefs"),
    "mullvad_browser_enabled": ("mullvad_resources", "mullvad_extensions", "mullvad_browser_prefs"),
    "vscodium_enabled": ("vscodium",),
    "caddy_enabled": tuple(sorted((caddy_drift.ROUTE_FIELDS - {"docker_sablier"}) | caddy_drift.CERT_FIELDS | {"caddy_versions"})),
}
FIELD_GATES = {field: selector for selector, fields in SELECTOR_FIELDS.items()
               if selector.endswith("_enabled") for field in fields}
FIELD_GATES.update({"shell_preferences": "zsh", "tmux_settings": "tmux",
                    "zshrc_imports": "zsh", "zplug_plugins": "zsh"})


def selector_status(field, desired, configured):
    """Return a gate status without interpreting disabled features as removal requests."""
    gate = FIELD_GATES.get(field)
    if gate is not None:
        value = configured.get(gate, gate.endswith("_enabled"))
        if value is False:
            return "not-managed"
        if value is not True:
            return "unknown"
    if isinstance(desired, dict):
        if field in {"ufw", "syncthing"} and desired.get("enabled", True) is False:
            return "not-managed"
        if field in {"power", "maintenance", "peripherals", "backup", "hardware", "storage",
                     "desktop", "limusic", "cosmic", "samba", "usbguard"} and desired.get("enabled", False) is False:
            return "not-managed"
        if field == "mpd" and all(isinstance(desired.get(role, {}), dict)
                                  and desired.get(role, {}).get("enabled", False) is False
                                  for role in ("server", "client")):
            return "not-managed"
        if (field == "peripherals" and desired.get("enabled") is True
                and all(desired.get(key, False) is False for key in ("printing", "scanning"))):
            return "not-managed"
    return None


def context_rows(rows, configured):
    """Report selectors through their actual selected dependent checks."""
    statuses = {row["setting"]: row["status"] for row in rows}
    for row in rows:
        field = row["setting"]
        if field not in SELECTOR_FIELDS or field not in configured or configured[field] is UNKNOWN:
            continue
        if row["status"] == "not-managed":
            continue
        if field.endswith("_enabled") and configured[field] is not True:
            continue
        selected = [statuses[name] for name in SELECTOR_FIELDS[field] if statuses.get(name) not in {"not-declared", "not-managed", None}]
        if "drift" in selected:
            row["status"] = "drift"
        elif selected and all(value == "current" for value in selected):
            row["status"] = "current"
        elif not selected:
            row["status"] = "not-managed"
    return rows


def unknown_error_reason(error):
    """Classify failures without exposing exception messages, paths or command output."""
    if isinstance(error, PermissionError):
        return "permission-denied"
    if isinstance(error, subprocess.TimeoutExpired):
        return "query-timeout"
    if isinstance(error, FileNotFoundError):
        return "file-or-command-unavailable"
    if isinstance(error, subprocess.CalledProcessError) and isinstance(error.cmd, (list, tuple)) and error.cmd:
        if error.cmd[0] == "aa-status" and error.returncode == 4:
            return "permission-denied"
        if error.cmd[0] == "ufw" and isinstance(error.stderr, str) and "you need to be root" in error.stderr.lower():
            return "permission-denied"
    if isinstance(error, subprocess.SubprocessError):
        return "query-failed"
    if isinstance(error, OSError):
        return "read-failed"
    return "invalid-or-unsupported-data"


def audit(paths, root=Path("/"), home=None, username=None, secrets=None, repository=None, deep=False, reasons=False):
    """Compare only local literal data, report fixed labels and no secret-bearing values."""
    home = Path.home() if home is None else home
    username = pwd.getpwuid(os.getuid()).pw_name if username is None else username
    configured = declarations(paths)
    same_user = configured.get("username") == username and configured.get("homedir") == str(home)
    rows = []
    for field in FIELDS:
        reason = None
        desired = configured.get(field, ABSENT)
        if desired is ABSENT:
            status = "not-declared"
        elif desired is UNKNOWN:
            status = "unknown"
            reason = "unresolved-declaration"
        elif desired in ([], {}, None, False, "") and not (field == "docker" and isinstance(desired, dict)) and field not in caddy_drift.CERT_FIELDS | {"zshrc_imports", "zplug_plugins", "docker_power_save"}:
            status = "not-managed"
        elif gate_status := selector_status(field, desired, configured):
            status = gate_status
            reason = "unresolved-selector"
        elif field in USER_FIELDS and not same_user:
            status = "unknown"
            reason = "account-mismatch-or-unresolved"
        else:
            try:
                if field in {"shell_preferences", "tmux_settings", "vscodium", "mullvad_resources"} and configured.get({"shell_preferences": "zsh", "tmux_settings": "tmux", "vscodium": "vscodium_enabled", "mullvad_resources": "mullvad_browser_enabled"}[field]) is False:
                    current = None
                elif field == "ssh_authorized_keys" and configured.get("ssh_authorized_keys_enabled", True) is not True:
                    current = None
                elif field == "apparmor_profiles":
                    current = apparmor_current(desired, root, deep)
                elif field == "ufw":
                    current = service_drift.ufw_current(desired, root, query, deep)
                elif field == "mullvad_resources":
                    current = (mullvad_config.resources_current(desired, configured, root, home, same_user)
                               if configured.get("mullvad_browser_enabled", True) is True else None)
                elif field in {"mullvad_extensions", "mullvad_browser_prefs"}:
                    current = (mullvad_config.current(field, desired, configured, root, home)
                               if configured.get("mullvad_browser_enabled", True) is True else None)
                elif field == "vscodium":
                    current = vscodium_current(desired, home, repository) if configured.get("vscodium_enabled", True) is True else None
                elif field == "cosmic":
                    current = cosmic_current(desired, home, repository)
                elif field == "hardware":
                    current = application_drift.hardware_current(desired, apt_current)
                elif field == "limusic":
                    current = application_drift.limusic_current(desired, home)
                elif field == "proton":
                    current = application_drift.proton_current(desired, root, apt_current, query)
                elif field in {"zshrc_imports", "zplug_plugins"}:
                    current = application_drift.shell_selection_current(field, desired, home) if configured.get("zsh") is True else None
                elif field in {"zsh", "tmux", "powerline", "powerline_fonts"}:
                    current = application_drift.shell_current(field, configured, home, username, root, repository, apt_current, query) if desired is True else None
                elif field == "flatpak_remotes":
                    current = flatpak_config.remotes_current(desired, home, root, query)
                elif field == "failure_notifications":
                    current = service_drift.notifications_current(desired, root, repository, None if secrets is None else secrets.get("notification_secrets"))
                elif field == "flatpak_package_remotes":
                    current = flatpak_config.package_origins_current(desired, configured.get("flatpak_packages"), query)
                elif field == "docker_install":
                    current = apt_current(["docker-ce", "docker-ce-cli", "docker-ce-rootless-extras"]) if desired is True and isinstance(configured.get("docker"), dict) and configured["docker"] else None
                elif field in {"docker_power_monitor", "docker_power_save"}:
                    current = docker_drift.power_policy_current(configured, root, repository, query)
                elif field == "caddy_versions":
                    current = caddy_drift.versions_current(desired, home) if configured.get("caddy_enabled", True) is True else None
                elif field in caddy_drift.ROUTE_FIELDS | caddy_drift.CERT_FIELDS:
                    current = caddy_drift.current(field, configured, home, UNKNOWN)
                    if (field == "docker_sablier" and current is not False and isinstance(configured.get("docker"), dict)
                            and configured["docker"] and docker_drift.provider_current(desired, home, repository, query) is False):
                        current = False
                elif field == "docker":
                    current = docker_drift.projects_current(desired, configured.get("docker_sablier", {}), home, query,
                                                            repository=repository, timezone=configured.get("timezone", "UTC"),
                                                            secrets=None if secrets is None else secrets.get("docker", {}))
                elif field == "storage":
                    current = storage_drift.storage_current(desired, root, query, apt_current, repository)
                elif field == "backup":
                    current = backup_audit_current(desired, configured, root, home, username, same_user, repository, secrets)
                elif field == "samba":
                    current = samba_audit_current(desired, root, repository, deep)
                elif field == "mpd":
                    current = mpd_audit_current(desired, root, home, username, same_user, repository, deep)
                elif field == "wireguard_interface":
                    current = (wireguard_config.vpn_current(desired, configured.get("local_network_cidr"), query)
                               if root == Path("/") and configured.get("vpn_enabled", True) is True else None)
                elif field == "wireguard_config":
                    current = (service_drift.wireguard_current(desired, root, None if secrets is None else secrets.get("wireguard"))
                               if configured.get("wireguard_enabled", True) is True else None)
                elif field == "crypttab":
                    current = storage_drift.crypttab_current(desired, root, None if secrets is None else secrets.get("crypttab_secrets", {}))
                elif field == "rclone_crypt":
                    current = storage_drift.rclone_current(desired, home, None if secrets is None else secrets.get("rclone_crypt_secrets", {}))
                else:
                    current = compare(field, desired, root, home, username, same_user)
                status = "current" if current is True else "drift" if current is False else "unknown"
            except (OSError, ValueError, TypeError, KeyError, subprocess.SubprocessError) as error:
                status = "unknown"
                reason = unknown_error_reason(error)
        row = {"setting": field, "status": status}
        if reasons and status == "unknown":
            row["reason"] = reason or "incomplete-evidence"
        rows.append(row)
    rows = context_rows(rows, configured)
    if reasons:
        for row in rows:
            if row["status"] != "unknown":
                row.pop("reason", None)
    return rows
