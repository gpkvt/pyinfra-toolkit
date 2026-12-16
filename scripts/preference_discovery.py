"""Discover conservative saved portable preference sources without changing the host."""

from argparse import BooleanOptionalAction
from pathlib import Path
import stat
import sys
import xml.etree.ElementTree as ET

from sync_common import report_detail, report_discovery, safe_label
from sync_inventory import read_selected_text
from helpers import fontconfig_preferences, kdeconnect_preferences
from helpers import portable_preferences as prefs


SAFE_FAMILIES = ("pipewire", "wireplumber", "fontconfig", "gtk3", "gtk4", "mc")


def add_discovery_options(parser):
    """Use identical discovery controls in the standalone and combined collectors."""
    parser.add_argument("--discover-preferences", action=BooleanOptionalAction, default=None,
                        help="Discover safe saved preferences (default without explicit file/device selections)")
    parser.add_argument("--preference-family", choices=SAFE_FAMILIES, action="append", default=[],
                        help="Limit automatic discovery to this safe family (repeatable)")
    parser.add_argument("--exclude-preference-family", choices=SAFE_FAMILIES, action="append", default=[],
                        help="Skip this family during automatic discovery (repeatable)")
    parser.add_argument("--discover-kdeconnect", action="store_true",
                        help="Opt in to discovery of saved trusted KDE Connect devices and supported plugins")
    parser.add_argument("--discover-bluetooth", action="store_true",
                        help="Opt in to reading paired BlueZ devices and their trust settings")


def warn(family, message):
    """Report actionable warnings without echoing raw file contents or exceptions."""
    print(f"Warning: {family}: {message}", file=sys.stderr)


def present(path):
    """Distinguish absent paths from inaccessible or unsafe existing paths."""
    if any(parent.is_symlink() for parent in path.parents):
        raise ValueError("Symlinked preference source ancestor")
    try:
        return path.lstat()
    except FileNotFoundError:
        return None


def fragments(directory, family, args):
    """Inspect only direct administrator/user fragments, never follow distro symlinks."""
    info = present(directory)
    if info is None:
        return []
    if not stat.S_ISDIR(info.st_mode):
        raise ValueError("Unsafe preference fragment directory")
    result = []
    skipped = 0
    for path in sorted(directory.iterdir()):
        if path.suffix != ".conf" or path.name.startswith("."):
            continue
        if path.is_symlink():
            skipped += 1
        else:
            result.append(path)
    if skipped:
        warn(family, f"{skipped} symlinked fragments excluded; effective precedence is not inferred.")
    report_detail(args, f"{family}: {len(result)} regular fragment candidates in {safe_label(str(directory))}.")
    return result


def candidates(family, home, etc, args):
    """Find only standard saved user files and administrator locations, not vendor defaults."""
    if family in {"gtk3", "gtk4", "mc"}:
        return [home / prefs.FILES[family][1]]
    if family == "fontconfig":
        user = home / ".config/fontconfig"
        return [etc / "fonts/local.conf", home / ".fonts.conf", user / "fonts.conf",
                *fragments(etc / "fonts/conf.d", family, args), *fragments(user / "conf.d", family, args)]
    system, user = etc / family, home / ".config" / family
    return [system / (family + ".conf"), user / (family + ".conf"),
            *fragments(system / (family + ".conf.d"), family, args),
            *fragments(user / (family + ".conf.d"), family, args)]


def merge_values(current, additions):
    """Merge disjoint leaves; reject conflicting values rather than guessing precedence."""
    result = dict(current)
    for key, value in additions.items():
        if key not in result:
            result[key] = value
        elif isinstance(value, dict) and isinstance(result[key], dict):
            result[key] = merge_values(result[key], value)
        elif result[key] != value or key == "rules":
            raise ValueError("Conflicting saved preference files")
    return result


def validate_source(family, text):
    """Refuse ambiguous syntax that the selected-field parser cannot safely represent."""
    if family in prefs.SECTIONS:
        active = False
        seen = False
        section = prefs.SECTIONS[family]
        for line in text.splitlines():
            stripped = line.split("#", 1)[0].strip()
            if stripped.partition("=")[0].strip() == section:
                if active or seen or stripped != section + " = {":
                    raise ValueError("Ambiguous audio section")
                seen = active = True
                continue
            if active:
                if stripped == "}":
                    active = False
                elif stripped and ("=" not in stripped or "{" in stripped or "}" in stripped):
                    raise ValueError("Unsupported nested or multiline audio setting")
        if active:
            raise ValueError("Unclosed audio section")
    elif family == "fontconfig":
        try:
            root = ET.fromstring(text)
        except ET.ParseError:
            raise ValueError("Invalid Fontconfig XML") from None
        if root.tag != "fontconfig":
            raise ValueError("Unsupported Fontconfig root")
        names = [edit.get("name") for match in root.findall("match")
                 if not match.findall("test") for edit in match.findall("edit")
                 if edit.get("name") in fontconfig_preferences.FONT_EDITS]
        if len(names) != len(set(names)):
            raise ValueError("Ambiguous Fontconfig defaults")


def unrepresented(family, text, values):
    """Recognize additional saved directives without exposing their names or values."""
    if family == "fontconfig":
        root = ET.fromstring(text)
        total = sum(len(child) if child.tag == "match" and not child.findall("test") else 1 for child in root)
        represented = len(values.keys() - {"rules", "aliases"}) + len(values.get("rules", [])) + len(values.get("aliases", {}))
    else:
        lines = [line.strip() for line in text.splitlines() if line.strip() and not line.lstrip().startswith(("#", ";"))]
        if family in prefs.SECTIONS:
            total = sum("=" in line and line.split("#", 1)[0].strip() != prefs.SECTIONS[family] + " = {" for line in lines)
        else:
            total = sum(not line.startswith("[") for line in lines)
        represented = len(values)
    return total > represented


def discover_family(family, home, etc, args):
    """Import a family atomically from readable supported saved sources."""
    result = {}
    count = 0
    omitted = False
    try:
        for path in candidates(family, home, etc, args):
            if present(path) is None:
                continue
            text = read_selected_text(path)
            validate_source(family, text)
            values = prefs.selected_preferences(family, text)
            prefs.normalize({family: values})
            result = merge_values(result, values)
            omitted |= not values or unrepresented(family, text, values)
            count += 1
            report_detail(args, f"{family}: {safe_label(str(path))}: {len(values)} supported options.")
    except (OSError, ValueError, TypeError):
        warn(family, "conflicting, unsupported or inaccessible source; entire automatic family skipped. Select reviewed files explicitly.")
        return {}
    if count:
        if family == "mc":
            warn(family, "close Midnight Commander before discovery; a running session may have unsaved preferences.")
        report_discovery(args, f"{family}: {count} saved files reviewed; only supported literal options imported.")
        if omitted:
            warn(family, "some saved directives or values are not represented in inventory; review before deployment.")
    else:
        report_discovery(args, f"{family}: no standard saved configuration found.")
    return result


def discover_safe(args, explicit, home=None, etc=Path("/etc")):
    """Discover only safe families, respecting explicit files and family filters."""
    home = Path.home() if home is None else home
    include = set(getattr(args, "preference_family", [])) or set(SAFE_FAMILIES)
    exclude = set(getattr(args, "exclude_preference_family", [])) | explicit
    selected = include - exclude
    return {family: values for family in SAFE_FAMILIES if family in selected
            and (values := discover_family(family, home, etc, args))}


def kde_sources(home, args):
    """Enumerate only existing trusted KDE Connect device configuration files."""
    root = home / ".config/kdeconnect"
    if present(root) is None:
        report_discovery(args, "KDE Connect: no standard saved directory found.")
        return []
    prefs.safe_info(root, directory=True)
    warn("KDE Connect", "close KDE Connect before discovery; saved configuration may otherwise be stale. Review privacy settings.")
    sources = []
    config = root / "config"
    if present(config) is not None:
        sources.append(("kdeconnect", config))
    registry = root / "trusted_devices"
    if present(registry) is None:
        warn("KDE Connect", "no trusted-device registry; device and plugin discovery skipped.")
        return sources
    prefs.safe_info(registry)
    groups = [line.strip()[1:-1] for line in read_selected_text(registry).splitlines()
              if line.startswith("[") and line.strip().endswith("]")]
    devices = [group for group in groups if prefs.kde_device_id(group)]
    if len(devices) != len(set(devices)):
        raise ValueError("Ambiguous KDE Connect trust registry")
    for device in sorted(devices):
        directory = root / device
        if present(directory) is None:
            warn("KDE Connect", "a trusted device has no saved configuration directory; skipped.")
            continue
        prefs.safe_info(directory, directory=True)
        config = directory / "config"
        if present(config) is not None:
            sources.append(("kdeconnect_plugins", config))
        for plugin in sorted(kdeconnect_preferences.SCHEMAS):
            config = directory / plugin / "config"
            if present(config) is not None:
                sources.append(("kdeconnect_plugin_settings", config))
    report_discovery(args, f"KDE Connect: {len(devices)} trusted records; {len(sources)} selected saved files.")
    return sources


def discover_paired_bluetooth():
    """Read one authoritative BlueZ snapshot; never scan, connect or read pairing keys."""
    objects = prefs.bluez_objects()
    result = {}
    for path, interfaces in objects.items():
        if not isinstance(interfaces, dict):
            raise ValueError("Invalid BlueZ object")
        properties = interfaces.get("org.bluez.Device1")
        if properties is None:
            continue
        if not isinstance(properties, dict):
            raise ValueError("Invalid BlueZ device")
        if not prefs.bluez_value(properties, "Paired", "b"):
            continue
        device = prefs.bluez_value(properties, "Address", "s")
        adapter_path = prefs.bluez_value(properties, "Adapter", "o")
        if adapter_path != path.rsplit("/", 1)[0]:
            raise ValueError("Inconsistent BlueZ adapter path")
        adapter = prefs.bluez_value(objects.get(adapter_path, {}).get("org.bluez.Adapter1", {}), "Address", "s")
        found_path, found = prefs.paired_bluez_device(objects, adapter, device)
        if found_path != path:
            raise ValueError("Ambiguous BlueZ device")
        values = {name: prefs.bluez_value(found, name, signature)
                  for name, signature in prefs.BLUETOOTH_PROPERTIES.items()}
        result.setdefault(adapter, {})[device] = values
    return prefs.normalize_bluetooth_devices(result)
