#!/usr/bin/env python3
"""Import user-installed Flatpak applications, excluding managed apps and runtimes."""

import os
import re
from pathlib import Path

from sync_common import report_discovery
from sync_inventory import assignment, configured, merge_additions, read_command, replace_value, run_sync
from helpers.flatpak_config import discover, normalize, normalize_remotes, remote_rows

PROTON_APPS = {"me.proton.Mail", "ch.protonmail.protonmail-bridge", "me.proton.Pass"}


def collect(root, inventory, source, args):
    """Read user applications from the same installation scope as deployment."""
    if os.getuid() == 0:
        raise ValueError("Run as desktop user")
    managed = {item for values in configured(root, inventory, source, "flatpak_packages")
               for item in values}
    managed.update(PROTON_APPS)
    installed = set(read_command("flatpak", "list", "--user", "--app",
                                 "--columns=application").splitlines())
    valid = {item for item in installed if re.fullmatch(r"[A-Za-z0-9_-]+(?:\.[A-Za-z0-9_-]+){2,}", item)}
    additions = sorted(valid - managed)
    report_discovery(args, f"Flatpak: {len(additions)} to import, {len(valid & managed)} managed/excluded, "
          f"{len(installed - valid)} unsupported.")
    updated = merge_additions(source, "flatpak_packages", additions)
    if getattr(args, "sync_overrides", False):
        updated = collect_overrides(root, inventory, updated, args, valid)
    if getattr(args, "remote_key", []):
        updated = collect_remotes(root, inventory, updated, args)
    return updated


def selected_mapping(root, inventory, source, name):
    """Refuse duplicate declarations or writing a setting in the wrong file."""
    current, _ = assignment(source, name)
    declarations = configured(root, inventory, source, name)
    if len(declarations) > 1 or (declarations and current is None):
        raise ValueError("Select the inventory file declaring the Flatpak setting")
    return {} if current is None else current


def _flatpak_override(app, directory):
    """Read one explicit installed-app override file without following symlinks."""
    path = directory / app
    if path.is_symlink():
        raise ValueError("Flatpak override symlink needs manual review")
    if not path.is_file():
        return None
    discovered = discover(read_command("flatpak", "override", "--user", "--show", app))
    return discovered or None


def _merge_flatpak_override(updated, app, discovered):
    """Merge discovered permissions additively without broadening existing rules."""
    target = updated.setdefault(app, {})
    for group, values in discovered.items():
        existing = target.setdefault(group, {})
        for value, enabled in values.items():
            duplicate_path = group == "filesystems" and any(
                key.split(":")[0] == value.split(":")[0] for key in existing)
            if not duplicate_path:
                existing.setdefault(value, enabled)


def collect_overrides(root, inventory, source, args, installed):
    """Read only installed user apps with explicit override files."""
    current = normalize(selected_mapping(root, inventory, source, "flatpak_overrides"))
    directory = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share") / "flatpak/overrides"
    updated = {app: {group: dict(values) for group, values in groups.items()} for app, groups in current.items()}
    for app in sorted(installed):
        discovered = _flatpak_override(app, directory)
        if discovered:
            _merge_flatpak_override(updated, app, discovered)
    report_discovery(args, "Flatpak: imported supported explicit permissions; environment and unsupported rules excluded.")
    return replace_value(source, "flatpak_overrides", updated) if updated != current else source


def collect_remotes(root, inventory, source, args):
    """Import only selected signed remotes with explicitly supplied public key paths."""
    current = normalize_remotes(selected_mapping(root, inventory, source, "flatpak_remotes"))
    actual = remote_rows(read_command("flatpak", "remotes", "--user", "--columns=name,url,options"))
    additions = {}
    for name, key in args.remote_key:
        if name not in actual or "no-gpg-verify" in actual[name][1] or name in additions:
            raise ValueError("Select unique existing signed Flatpak remotes")
        key_path = Path(key)
        if key_path.is_symlink() or not key_path.is_file():
            raise ValueError("Select a regular public GPG key file")
        additions[name] = {"url": actual[name][0], "gpg_key_file": str(key_path.resolve())}
    normalize_remotes(additions)
    report_discovery(args, "Flatpak: selected signed remotes; existing declarations retained.")
    return merge_additions(source, "flatpak_remotes", {name: entry for name, entry in additions.items() if name not in current})


def add_options(parser):
    """Expose optional permission and trusted remote imports."""
    parser.add_argument("--sync-overrides", action="store_true", help="Import supported explicit application overrides")
    parser.add_argument("--remote-key", nargs=2, action="append", default=[], metavar=("NAME", "PUBLIC_KEY"), help="Import a selected signed remote with a reviewed public GPG key file")


if __name__ == "__main__":
    run_sync(collect, options=add_options)
