#!/usr/bin/env python3
"""Preview or sync Mullvad Browser extensions and managed preferences to inventory.

Only reconstruct add-on URLs from existing inventory or HTTPS sourceURI
metadata. Export portable browser preferences, not private profile state.
"""

import argparse
import configparser
import ast
import json
import math
import os
import pprint
import re
import sys
from pathlib import Path
from urllib.parse import urlsplit


from sync_common import add_sync_arguments, destination as select_inventory, finish, contains_secret, SECRET_KEY, repository_root as find_repository_root, report_discovery, source_lines

DEFAULT_DISTRIBUTION = Path("/usr/lib/mullvad-browser/distribution")
PREF = re.compile(r'^\s*user_pref\(\s*("(?:\\.|[^"\\])*")\s*,\s*(.+?)\s*\);\s*$')
EXTENSION_ID = re.compile(r"(?:[A-Za-z0-9._@+-]+|\{[0-9A-Fa-f-]{36}\})\Z")

# prefs.js mixes settings and private runtime state. Select portable scalar
# settings by family; strings require explicit selection unless known safe.
SAFE_PROFILE_PREFS = frozenset({
    "browser.tabs.warnOnClose", "browser.tabs.loadInBackground",
    "browser.search.suggest.enabled", "browser.urlbar.suggest.searches",
    "privacy.resistFingerprinting", "privacy.trackingprotection.enabled",
    "privacy.donottrackheader.enabled", "privacy.firstparty.isolate",
    "network.cookie.cookieBehavior", "dom.security.https_only_mode",
})
PORTABLE_PREFIXES = (
    "browser.tabs.", "browser.urlbar.", "browser.search.", "browser.download.",
    "browser.display.", "browser.zoom.", "browser.toolbars.", "browser.ctrlTab.",
    "browser.newtabpage.", "browser.link.", "browser.bookmarks.",
    "browser.preferences.", "browser.fullscreen.", "browser.startup.",
    "privacy.", "security.", "dom.", "javascript.", "network.",
    "media.", "gfx.", "layers.", "layout.", "general.", "ui.", "font.",
    "accessibility.", "intl.", "toolkit.", "signon.", "permissions.",
    "apz.", "image.", "webgl.", "reader.", "findbar.", "widget.",
    "extensions.pocket.", "extensions.formautofill.", "pdfjs.",
)
PRIVATE_KEY = re.compile(
    r"password|secret|token|credential|proxy|homepage|username|identity|"
    r"uuid|clientid|client_id|deviceid|device_id|session|telemetry|"
    r"timestamp|last[_\-.]?(?:time|date|update|check|used|seen)|"
    r"first[_\-.]?(?:run|use|seen)|migration|experiment|rollout|"
    r"history|recent|customization|account|(?:^|[._])(?:url|uri|path|dir|"
    r"filename|host|hostname|ip|email|identifier)(?:[._]|$)",
    re.IGNORECASE,
)
# Browser-generated startup bookkeeping is not desired configuration.
# Keep this separate from PRIVATE_KEY: only runtime state is pruned from
# existing inventory mappings, not intentionally managed private settings.
RUNTIME_PREF = re.compile(
    r"^(?:toolkit\.startup\.|browser\.startup\.)"
    r"(?:last|first|previous|coldStartup|startupTime|startupCount)"
    r"|^toolkit\.startup\.recent_crashes$",
    re.IGNORECASE,
)
SAFE_STRING_PREFIXES = ("font.name.", "font.name-list.", "font.default.")
SAFE_STRING_PREFS = frozenset({
    "browser.theme.content-theme", "browser.theme.toolbar-theme",
    "intl.accept_languages", "intl.locale.requested", "general.useragent.locale",
    "browser.contentblocking.category", "layout.css.prefers-color-scheme.content-override",
})


def discover_profile(root):
    """Select one existing default profile; never guess between several."""
    config = configparser.ConfigParser(interpolation=None)
    config.read(root / "profiles.ini", encoding="utf-8")
    installs = []
    defaults = []
    profiles = []
    for section in config.sections():
        if section.startswith("Install") and config.has_option(section, "Default"):
            installs.append(root / config.get(section, "Default"))
        elif section.startswith("Profile") and config.has_option(section, "Path"):
            path = Path(config.get(section, "Path"))
            if config.get(section, "IsRelative", fallback="1") == "1":
                path = root / path
            profiles.append(path)
            if config.get(section, "Default", fallback="0") == "1":
                defaults.append(path)
    for candidates in (installs, defaults, profiles, list(root.glob("*.default-release")),
                       list(root.glob("*.default"))):
        existing = {path.resolve() for path in candidates if path.is_dir()}
        if len(existing) == 1:
            return existing.pop()
        if existing:
            raise ValueError("Multiple Mullvad profiles found; select one with --profile")
    return None


def browser_running(proc_root=Path("/proc")):
    """Detect this user's Mullvad executable without matching the sync script."""
    for entry in proc_root.iterdir():
        if not entry.name.isdigit():
            continue
        try:
            if entry.stat().st_uid != os.getuid():
                continue
            executable = os.readlink(entry / "exe").lower()
            name = (entry / "comm").read_text(encoding="utf-8").strip().lower()
        except (OSError, UnicodeError):
            continue
        if name.startswith("mullvad-browser") or (
            "mullvad" in executable and Path(executable).name.startswith(
                ("firefox", "mullvad-browser")
            )
        ):
            return True
    return False


def literal_assignments(source):
    """Return literal top-level inventory values without executing Python."""
    tree = ast.parse(source)
    values = {}
    for node in tree.body:
        if isinstance(node, ast.Assign) and len(node.targets) == 1:
            target = node.targets[0]
            if isinstance(target, ast.Name) and target.id in {
                "mullvad_extensions", "mullvad_browser_prefs"
            }:
                try:
                    values[target.id] = ast.literal_eval(node.value)
                except (ValueError, TypeError, SyntaxError, MemoryError) as exc:
                    raise ValueError(
                        f"{target.id} must be a literal mapping to sync safely"
                    ) from exc
    return values


def valid_url(url):
    """Only accept plain HTTPS download URLs without embedded credentials."""
    if not isinstance(url, str):
        return False
    parts = urlsplit(url)
    return parts.scheme == "https" and bool(parts.hostname) and not parts.username and not parts.password and not contains_secret(url)


def addon_sources(profile):
    """Read browser-supplied source URLs, without importing profile settings."""
    sources = {}
    if profile is None:
        return sources
    path = profile / "extensions.json"
    if not path.is_file():
        return sources
    data = json.loads(path.read_text(encoding="utf-8"))
    for addon in data.get("addons", []):
        addon_id = addon.get("id")
        url = addon.get("sourceURI")
        if isinstance(addon_id, str) and EXTENSION_ID.fullmatch(addon_id) and valid_url(url):
            sources[addon_id] = url
    return sources


def browser_extensions(directory, profile):
    """Find installed extension IDs in distribution and optional user profile."""
    extension_ids = set()
    locations = [directory / "extensions"]
    if profile is not None:
        locations.append(profile / "extensions")
    for location in locations:
        if location.is_dir():
            extension_ids.update(
                path.stem for path in location.glob("*.xpi")
                if path.is_file() and EXTENSION_ID.fullmatch(path.stem)
            )
    if profile is not None and (profile / "extensions.json").is_file():
        data = json.loads((profile / "extensions.json").read_text(encoding="utf-8"))
        extension_ids.update(
            addon["id"] for addon in data.get("addons", [])
            if isinstance(addon.get("id"), str)
            and EXTENSION_ID.fullmatch(addon["id"])
            and addon.get("active", False)
            and not addon.get("isSystem", False)
            and not addon.get("isBuiltin", False)
        )
    return extension_ids


def valid_preference(key, value):
    """Accept only valid scalar preferences, excluding startup runtime bookkeeping."""
    return (
        isinstance(key, str) and bool(re.fullmatch(r"[A-Za-z0-9._-]+", key))
        and isinstance(value, (str, bool, int, float))
        and (not isinstance(value, float) or math.isfinite(value))
        and not RUNTIME_PREF.search(key)
    )


def withheld_preference(key, value, withheld):
    """Record suspected credential values without importing them."""
    sensitive = bool(SECRET_KEY.search(key)) or contains_secret(value)
    if sensitive and withheld is not None:
        withheld["mullvad_browser_prefs." + key] = value
    return sensitive


def browser_preferences(path, include=(), *, withheld=None):
    """Read portable user preferences, allowing explicitly requested extra keys."""
    if not path.is_file():
        return {}
    result = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        match = PREF.fullmatch(line)
        if not match:
            continue
        try:
            key = json.loads(match.group(1))
            value = json.loads(match.group(2))
        except json.JSONDecodeError:
            continue
        if not valid_preference(key, value):
            continue
        if withheld_preference(key, value, withheld):
            continue
        if PRIVATE_KEY.search(key):
            continue
        if isinstance(value, str) and (
            re.search(r"[\\/\r\n@]|://", value) or len(value) > 512
        ):
            continue
        if path.name == "prefs.js" and key not in include and key not in SAFE_PROFILE_PREFS:
            if not key.startswith(PORTABLE_PREFIXES):
                continue
            if isinstance(value, str) and not (
                key in SAFE_STRING_PREFS or key.startswith(SAFE_STRING_PREFIXES)
            ):
                continue
        result[key] = value
    return result


def replace_assignments(source, changes):
    """Replace only the named top-level assignments, preserving other code."""
    tree = ast.parse(source)
    lines = source_lines(source)
    spans = {}
    for node in tree.body:
        if isinstance(node, ast.Assign) and len(node.targets) == 1:
            target = node.targets[0]
            if isinstance(target, ast.Name) and target.id in changes:
                if target.id in spans:
                    raise ValueError(f"Duplicate assignment: {target.id}")
                spans[target.id] = (node.lineno - 1, node.end_lineno)
    for name, (start, end) in sorted(spans.items(), key=lambda item: item[1][0], reverse=True):
        lines[start:end] = [f"{name} = {pprint.pformat(changes[name], sort_dicts=True)}\n"]
    result = "".join(lines)
    for name in changes:
        if name not in spans:
            result += f"\n{name} = {pprint.pformat(changes[name], sort_dicts=True)}\n"
    return result


def synchronize(directory, profile, preferences_file, destination, prune=False, *, include=(), withheld=None):  # pylint: disable=R0912,R0913,R0914
    """Return updated inventory text and unresolved extension IDs."""
    if not destination.is_file():
        raise FileNotFoundError(f"Inventory file not found: {destination}")
    original = destination.read_bytes().decode("utf-8")
    current = literal_assignments(original)
    installed = browser_extensions(directory, profile)
    existing = current.get("mullvad_extensions", {})
    if not isinstance(existing, dict):
        raise ValueError("mullvad_extensions must be a literal mapping")
    known = {}
    for name, config in existing.items():
        if not isinstance(config, dict) or not isinstance(config.get("id"), str):
            raise ValueError(f"Invalid configured extension: {name}")
        if valid_url(config.get("url")):
            known[config["id"]] = (name, config["url"])
    discovered = addon_sources(profile)
    updated = {} if prune else dict(existing)
    unresolved = []
    for addon_id in sorted(installed):
        if addon_id in known:
            name, url = known[addon_id]
        elif addon_id in discovered:
            name, url = addon_id, discovered[addon_id]
        else:
            unresolved.append(addon_id)
            continue
        updated[name] = {"id": addon_id, "url": url}
    if prune:
        # Never discard entries just because their download URL is unknown.
        updated.update({
            name: config for name, config in existing.items()
            if config.get("id") in unresolved
        })
    prefs = browser_preferences(preferences_file, include, withheld=withheld)
    if profile is not None and preferences_file == profile / "prefs.js":
        # prefs.js reflects last effective values; user.js fills missing keys.
        prefs = {**browser_preferences(profile / "user.js", include, withheld=withheld), **prefs}
    old_prefs = current.get("mullvad_browser_prefs", {})
    if not isinstance(old_prefs, dict):
        raise ValueError("mullvad_browser_prefs must be a literal mapping")
    old_prefs = {key: value for key, value in old_prefs.items()
                 if not RUNTIME_PREF.search(key)}
    # Merge portable profile values with existing inventory preferences,
    # rather than deleting settings the browser does not expose in prefs.js.
    changes = {"mullvad_extensions": updated}
    if preferences_file.is_file() or prefs or old_prefs != current.get("mullvad_browser_prefs", {}):
        changes["mullvad_browser_prefs"] = (
            {**old_prefs, **prefs}
            if preferences_file.name == "prefs.js" else prefs
        )
    return original, replace_assignments(original, changes), unresolved


def main(argv=None):  # pylint: disable=R0912,R0914,R0915
    """Preview by default; write changes only with --write."""
    parser = argparse.ArgumentParser(description=__doc__)
    add_sync_arguments(parser)
    parser.add_argument("--distribution", type=Path, default=DEFAULT_DISTRIBUTION)
    parser.add_argument("--profile", type=Path, help="Override automatic default profile discovery")
    parser.add_argument("--profile-root", type=Path, default=Path.home() / ".mullvad/mullvadbrowser",
                        help="Directory containing profiles.ini")
    parser.add_argument("--include-pref", action="append", default=[], metavar="KEY",
                        help="Include an additional portable about:config key (repeatable)")
    parser.add_argument("--prefs-file", type=Path, help="Explicit user.js or prefs.js source")
    parser.add_argument("--prune", action="store_true", help="Remove absent extensions with known URLs")
    args = parser.parse_args(argv)
    try:
        inventory = select_inventory(args, find_repository_root())
        if browser_running():
            print("WARNING: Mullvad Browser is still running. Settings may not be saved; "
                  "close it and run the sync again.", file=sys.stderr)
        profile = args.profile or discover_profile(args.profile_root)
        prefs_file = args.prefs_file or (
            profile / "prefs.js" if profile else args.distribution / "user.js"
        )
        withheld = {}
        original, updated, unresolved = synchronize(
            args.distribution, profile, prefs_file, inventory, args.prune,
            include=args.include_pref, withheld=withheld,
        )
        for addon_id in unresolved:
            print(f"Skipping {addon_id}: no existing HTTPS XPI URL or sourceURI", file=sys.stderr)
        report_discovery(args, f"Extensions skipped (missing source URL): {len(unresolved)}")
        finish(inventory, original, updated, args.write, diff=args.diff, verbose=args.verbose,
               show_secrets=args.show_secrets, withheld=withheld)
    except (OSError, ValueError, SyntaxError, configparser.Error):
        parser.exit(1, "Sync error: check source files and inventory; values withheld.\n")


if __name__ == "__main__":
    main()
