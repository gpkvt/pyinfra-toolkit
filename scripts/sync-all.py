#!/usr/bin/env python3
"""Run the inventory synchronization utilities in a single command."""

import argparse
import os
from pathlib import Path
import subprocess
import sys

from sync_common import add_sync_arguments, destination, repository_root
from preference_discovery import add_discovery_options


COLLECTORS = (
    "apt", "flatpak", "system", "hosts", "udev", "cron", "ssh",
    "usbguard", "ufw", "cosmic", "mullvad-browser", "vscodium", "users", "systemd", "desktop", "git", "mounts", "network", "preferences", "cups", "scanners", "syncthing", "shell", "power", "editor-profiles", "browser-resources", "mpd", "storage",
)


def _add_selection_options(parser):
    """Add mutually exclusive reviewed collector filters."""
    selection = parser.add_mutually_exclusive_group()
    selection.add_argument("--only", action="append", choices=COLLECTORS,
                           help="Run only this collector (repeatable)")
    selection.add_argument("--skip", action="append", choices=COLLECTORS,
                           default=[], help="Skip this collector (repeatable)")


def _add_apt_options(parser):
    """Add APT source and portability review switches."""
    parser.add_argument("--sync-sources", action="store_true", help="Also import supported APT repository definitions")
    parser.add_argument("--exclude-unverified", action="store_true",
                        help="Exclude APT packages with unverified repository portability")


def _add_system_options(parser):
    """Add reviewed native system and systemd file selectors."""
    parser.add_argument("--rule-file", action="append", default=[], metavar="PATH", help="Select a reviewed udev rule file (repeatable)")
    parser.add_argument("--include-command", action="append", default=[], metavar="PATH", help="Select an approved cron executable (repeatable)")
    parser.add_argument("--sync-apt-periodic", action="store_true", help="Import explicit APT refresh and upgrade intervals")
    parser.add_argument("--sysctl-file", action="append", default=[], metavar="PATH", help="Select a persistent sysctl file (repeatable)")
    parser.add_argument("--systemd-config-file", action="append", default=[], metavar="PATH", help="Select a reviewed systemd daemon configuration file (repeatable)")
    parser.add_argument("--boot-loader-file", metavar="PATH", help="Select reviewed systemd-boot loader.conf")
    parser.add_argument("--system-unit-file", action="append", default=[], metavar="PATH", help="Select a reviewed system unit or drop-in")
    parser.add_argument("--user-unit-file", action="append", default=[], metavar="PATH", help="Select a reviewed user unit or drop-in")


def _add_storage_network_options(parser):
    """Add selected network, LUKS and storage controls."""
    parser.add_argument("--crypttab-file", metavar="PATH", help="Select reviewed crypttab file")
    parser.add_argument("--crypttab-name", action="append", default=[], help="Select reviewed LUKS data mapping")
    parser.add_argument("--network-profile", action="append", default=[], metavar="UUID", help="Select a reviewed NetworkManager profile")
    parser.add_argument("--bluetooth-device", nargs=2, action="append", default=[], metavar=("ADAPTER", "DEVICE"), help="Select a paired BlueZ device")
    parser.add_argument("--storage-check", action="append", default=[], metavar="NAME", help="Select generated SMART policy")
    parser.add_argument("--storage-unit-dir", metavar="DIR", help="Directory containing selected SMART service/timer pairs")


def _add_preferences_options(parser):
    """Add explicitly selected desktop, printer, scanner and app preferences."""
    add_discovery_options(parser)
    parser.add_argument("--preference-file", nargs=2, action="append", default=[], metavar=("FAMILY", "PATH"), help="Select a reviewed portable preference file")
    parser.add_argument("--printer-queue", action="append", default=[], help="Select a reviewed IPP Everywhere queue")
    parser.add_argument("--printer-user-options", action="store_true", help="Import explicit user print defaults")
    parser.add_argument("--scanner-net-file", metavar="PATH", help="Select reviewed SANE net.conf")
    parser.add_argument("--scanner-backend-file", metavar="PATH", help="Select reviewed SANE backend list")
    parser.add_argument("--discover-scanners", action="store_true", help="Explicitly list SANE devices without importing their IDs")
    parser.add_argument("--syncthing-device", action="append", default=[], metavar="ID", help="Select a trusted remote Syncthing device")
    parser.add_argument("--syncthing-folder", action="append", default=[], metavar="ID", help="Select a Syncthing folder and its trusted peers")
    parser.add_argument("--desktop-launcher", action="append", default=[], metavar="ID.desktop", help="Select a reviewed user application launcher")
    parser.add_argument("--desktop-autostart", action="append", default=[], metavar="ID.desktop", help="Select a reviewed user autostart entry or mask")
    parser.add_argument("--shell-file", action="append", default=[], metavar="PATH", help="Select reviewed shell definitions")
    parser.add_argument("--tmux-file", action="append", default=[], metavar="PATH", help="Select a reviewed tmux option-only fragment")
    parser.add_argument("--tlp-file", action="append", default=[], metavar="PATH", help="Select a reviewed TLP policy file")
    parser.add_argument("--mpd-config", metavar="PATH", help="Select reviewed managed MPD configuration")
    parser.add_argument("--cosmic-display-file", metavar="PATH", help="Explicit saved COSMIC output layouts; use --target local or --inventory")
    parser.add_argument("--editor-keybindings", action="store_true", help="Import reviewed default VSCodium keybindings")
    parser.add_argument("--editor-snippet", action="append", default=[], metavar="FILE")
    parser.add_argument("--editor-profile", action="append", default=[], metavar="NAME")
    parser.add_argument("--editor-user-dir", metavar="PATH")
    parser.add_argument("--browser-profile", metavar="PATH", help="Explicit closed Mullvad Browser profile")
    parser.add_argument("--bookmark-folder", action="append", default=[], metavar="TITLE_OR_GUID")
    parser.add_argument("--search-engine", action="append", default=[], metavar="NAME")


def _add_flatpak_options(parser):
    """Add explicit Flatpak override and signed remote key selection."""
    parser.add_argument("--sync-overrides", action="store_true", help="Import supported Flatpak overrides")
    parser.add_argument("--remote-key", nargs=2, action="append", default=[], metavar=("NAME", "PUBLIC_KEY"), help="Import selected signed Flatpak remote")


def parser_for_sync():
    """Expose shared options and explicit selection of reviewed inputs."""
    parser = argparse.ArgumentParser(description=__doc__)
    add_sync_arguments(parser, default=None)
    parser.epilog = ("Without --target or --inventory, COSMIC, desktop preferences, CUPS, scanners, power and storage use workstation data "
                     "and other collectors use local data.")
    _add_selection_options(parser)
    _add_apt_options(parser)
    _add_system_options(parser)
    _add_storage_network_options(parser)
    _add_preferences_options(parser)
    _add_flatpak_options(parser)
    return parser


def _append_flatpak_options(command, args):
    """Append explicit Flatpak override and remote key selections."""
    if args.sync_overrides:
        command.append("--sync-overrides")
    for remote, key in args.remote_key:
        command.extend(("--remote-key", remote, key))


def _append_mount_options(command, args):
    """Append selected crypttab file and mapping names."""
    if getattr(args, "crypttab_file", None):
        command.extend(("--crypttab-file", args.crypttab_file))
    for mapping in getattr(args, "crypttab_name", []):
        command.extend(("--crypttab-name", mapping))


def _append_preferences_options(command, args):
    """Append all preference discovery, family, file and device selectors."""
    if args.discover_preferences is not None:
        command.append("--discover-preferences" if args.discover_preferences else "--no-discover-preferences")
    for family in args.preference_family:
        command.extend(("--preference-family", family))
    for family in args.exclude_preference_family:
        command.extend(("--exclude-preference-family", family))
    if args.discover_kdeconnect:
        command.append("--discover-kdeconnect")
    if args.discover_bluetooth:
        command.append("--discover-bluetooth")
    for family, path in args.preference_file:
        command.extend(("--preference-file", family, path))
    for adapter, device in getattr(args, "bluetooth_device", []):
        command.extend(("--bluetooth-device", adapter, device))


def _append_scanner_options(command, args):
    """Append explicit scanner files and optional discovery."""
    for key in ("scanner_net_file", "scanner_backend_file"):
        value = getattr(args, key, None)
        if value:
            command.extend(("--" + key.replace("_", "-"), value))
    if getattr(args, "discover_scanners", False):
        command.append("--discover-scanners")


def _append_editor_options(command, args):
    """Append editor profile and user directory selectors."""
    if args.editor_keybindings:
        command.append("--editor-keybindings")
    if args.editor_user_dir:
        command.extend(("--editor-user-dir", args.editor_user_dir))


def _append_system_options(command, args):
    """Append the optional system task toggle."""
    if getattr(args, "sync_apt_periodic", False):
        command.append("--sync-apt-periodic")


def _append_apt_options(command, args):
    """Append reviewed APT source import controls."""
    if args.sync_sources:
        command.append("--sync-sources")
    if args.exclude_unverified:
        command.append("--exclude-unverified")


def _append_special_options(command, name, args):
    """Append the selected collector's dedicated option set."""
    handlers = {
        "flatpak": _append_flatpak_options,
        "mounts": _append_mount_options,
        "preferences": _append_preferences_options,
        "scanners": _append_scanner_options,
        "editor-profiles": _append_editor_options,
        "system": _append_system_options,
        "apt": _append_apt_options,
    }
    handler = handlers.get(name)
    if handler:
        handler(command, args)
    if name == "systemd" and getattr(args, "boot_loader_file", None):
        command.extend(("--boot-loader-file", args.boot_loader_file))
    if name == "cups" and args.printer_user_options:
        command.append("--user-options")
    if name == "cosmic" and args.cosmic_display_file:
        command.extend(("--display-file", args.cosmic_display_file))
    if name == "browser-resources" and args.browser_profile:
        command.extend(("--browser-profile", args.browser_profile))
    if name == "mpd" and args.mpd_config:
        command.extend(("--mpd-config", args.mpd_config))
    if name == "storage" and args.storage_unit_dir:
        command.extend(("--storage-unit-dir", args.storage_unit_dir))


def _append_repeated_options(command, name, args):
    """Append only repeated options owned by the selected collector."""
    selections = (
        ("udev", "--rule-file", args.rule_file),
        ("cron", "--include-command", args.include_command),
        ("system", "--sysctl-file", args.sysctl_file),
        ("systemd", "--systemd-config-file", args.systemd_config_file),
        ("systemd", "--system-unit-file", args.system_unit_file),
        ("systemd", "--user-unit-file", args.user_unit_file),
        ("network", "--profile", args.network_profile),
        ("cups", "--queue", args.printer_queue),
        ("syncthing", "--device", args.syncthing_device),
        ("syncthing", "--folder", args.syncthing_folder),
        ("desktop", "--launcher", args.desktop_launcher),
        ("desktop", "--autostart", args.desktop_autostart),
        ("shell", "--shell-file", args.shell_file),
        ("shell", "--tmux-file", args.tmux_file),
        ("power", "--tlp-file", args.tlp_file),
        ("storage", "--storage-check", args.storage_check),
        ("editor-profiles", "--editor-snippet", args.editor_snippet),
        ("editor-profiles", "--editor-profile", args.editor_profile),
        ("browser-resources", "--bookmark-folder", args.bookmark_folder),
        ("browser-resources", "--search-engine", args.search_engine),
    )
    for collector, flag, values in selections:
        if name == collector:
            for value in values:
                command.extend((flag, value))


def collector_command(name, args, inventory):
    """Use the current interpreter and pass only the collector's own options."""
    command = [
        sys.executable, str(Path(__file__).resolve().with_name(f"sync-{name}.py")),
        "--inventory", str(inventory), "--target", args.target,
        "--write" if args.write else "--dry-run",
        "--diff" if args.diff else "--no-diff",
        "--verbose" if args.verbose else "--no-verbose",
    ]
    if args.show_secrets:
        command.append("--show-secrets")
    _append_special_options(command, name, args)
    _append_repeated_options(command, name, args)
    return command
def _selected_collectors(args):
    """Select known collectors in canonical order, honoring only filters."""
    return [name for name in COLLECTORS
            if (args.only is None or name in args.only) and name not in args.skip]


def _validate_selection(args, parser, selected):
    """Reject root execution, empty selection and unsupported COSMIC targeting."""
    if os.getuid() == 0:
        parser.exit(1, "Run sync-all as the desktop user, not root.\n")
    if not selected:
        parser.error("No collectors selected")
    if args.cosmic_display_file and "cosmic" in selected and not (args.target == "local" or args.inventory):
        parser.error("COSMIC display layouts require --target local or explicit --inventory")


def _resolve_destinations(selected, args, root):
    """Resolve all destination inventory files before any collector runs."""
    destinations = {}
    for name in selected:
        target = args.target or (
            "workstation" if name in {"cosmic", "desktop", "cups", "scanners", "power", "storage"}
            and not args.inventory else "local")
        options = argparse.Namespace(**{**vars(args), "target": target})
        destinations[name] = (options, destination(options, root).absolute())
    return destinations


def _run_collectors(selected, destinations, args):
    """Run collectors sequentially and stop writes on first failure."""
    failed, completed = [], []
    for name in selected:
        print(f"\n=== {name} ===", flush=True)
        try:
            options, inventory = destinations[name]
            result = subprocess.run(collector_command(name, options, inventory), check=False)
            status = result.returncode
        except OSError:
            status = 1
        if status:
            print(f"{name}: failed (exit {status})", file=sys.stderr, flush=True)
            failed.append(name)
            if args.write:
                break
        else:
            completed.append(name)
    return completed, failed


def _report_collector_results(selected, completed, failed, args):
    """Report completed, failed and skipped collectors and the write safety caveat."""
    remaining = [name for name in selected if name not in completed and name not in failed]
    mode = "write" if args.write else "preview"
    print(f"\nSync-all {mode}: {len(completed)} succeeded, {len(failed)} failed, {len(remaining)} not run.")
    if failed:
        print("Failed: " + ", ".join(failed))
    if remaining:
        print("Not run: " + ", ".join(remaining))
    if args.write and failed:
        print("Earlier successful collectors may already have updated inventory; review before retrying.")
    return int(bool(failed))


def main(argv=None):
    """Preview all selected collectors; stop writes on the first failure."""
    parser = parser_for_sync()
    args = parser.parse_args(argv)
    selected = _selected_collectors(args)
    _validate_selection(args, parser, selected)
    try:
        root = repository_root()
        destinations = _resolve_destinations(selected, args, root)
    except (OSError, ValueError):
        parser.exit(1, "Sync-all requires existing regular inventory files.\n")
    completed, failed = _run_collectors(selected, destinations, args)
    return _report_collector_results(selected, completed, failed, args)


if __name__ == "__main__":
    raise SystemExit(main())
