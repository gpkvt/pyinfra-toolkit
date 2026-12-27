#!/usr/bin/env python3
"""Import reviewed, supported systemd daemon settings without changing live services."""

from pathlib import Path

from sync_common import report_discovery
from sync_inventory import assignment, configured, replace_value, run_sync
from helpers.systemd_settings import SETTINGS, normalize, parse_selected
from helpers.systemd_units import UNIT, DROPIN, normalize as normalize_units, validate_content
from helpers.systemd_boot import discover_loader, normalize as normalize_boot


def selected_settings(paths):
    """Read explicit regular files, rejecting ambiguity rather than guessing precedence."""
    result = {}
    for path in paths:
        family = path.name.removesuffix(".conf") if path.name in {f"{name}.conf" for name in SETTINGS} else path.parent.name.removesuffix(".conf.d")
        if family not in SETTINGS or not path.name.endswith(".conf") or path.is_symlink() or not path.is_file():
            raise ValueError("Select a regular supported systemd configuration file")
        if path.name == "90-pyinfra-toolkit.conf":
            raise ValueError("Select administrator files, not the toolkit-managed drop-in")
        options = parse_selected(family, path.read_text(encoding="utf-8"))
        current = result.setdefault(family, {})
        if any(key in current and current[key] != value for key, value in options.items()):
            raise ValueError("Conflicting selected systemd settings; review file precedence")
        current.update(options)
    return {family: options for family, options in result.items() if options}


def collect_daemon_settings(root, inventory, source, args):
    """Import missing supported options while preserving existing desired state."""
    if not args.systemd_config_file:
        for family in SETTINGS:
            base = Path("/etc/systemd")
            candidates = int((base / f"{family}.conf").is_file()) + sum(
                path.name != "90-pyinfra-toolkit.conf" for path in (base / f"{family}.conf.d").glob("*.conf")
            )
            report_discovery(args, f"Systemd {family}: {candidates} candidate files; select with --systemd-config-file.")
        return source
    additions = selected_settings(args.systemd_config_file)
    if not additions:
        report_discovery(args, "No supported systemd settings found in selected files.")
        return source
    old, _ = assignment(source, "systemd_settings")
    declarations = configured(root, inventory, source, "systemd_settings")
    if len(declarations) > 1:
        raise ValueError("Duplicate systemd_settings declarations")
    if declarations and old is None:
        print("Systemd settings belong to another inventory file; select that file explicitly.")
        return source
    updated = {} if old is None else old
    normalize(updated)
    for family, options in additions.items():
        current = updated.setdefault(family, {})
        for key, value in options.items():
            current.setdefault(key, value)
    report_discovery(args, "Selected systemd settings reviewed; existing desired values retained.")
    return replace_value(source, "systemd_settings", updated)


def selected_units(paths):
    """Read only explicitly selected regular unit or drop-in files."""
    result = {}
    for path in paths:
        if path.is_symlink() or not path.is_file():
            raise ValueError("Select regular systemd files")
        if UNIT.fullmatch(path.name):
            unit, dropin = path.name, None
        elif DROPIN.fullmatch(path.name) and path.parent.name.endswith(".d") and UNIT.fullmatch(path.parent.name[:-2]):
            unit, dropin = path.parent.name[:-2], path.name
        else:
            raise ValueError("Select a supported service, timer, socket, path or drop-in")
        entry = result.setdefault(unit, {})
        value = validate_content(path.read_text(encoding="utf-8"), unit if dropin is None else None)
        target = entry if dropin is None else entry.setdefault("dropins", {})
        key = "content" if dropin is None else dropin
        if key in target and target[key] != value:
            raise ValueError("Conflicting selected systemd unit files")
        target[key] = value
    return result


def _merge_selected_units(updated, additions):
    """Add reviewed unit content and drop-ins without replacing existing definitions."""
    for scope, units in additions.items():
        current = updated.setdefault(scope, {})
        for unit, entry in units.items():
            definition = current.setdefault(unit, {})
            if "content" in entry:
                definition.setdefault("content", entry["content"])
            if entry.get("dropins"):
                dropins = definition.setdefault("dropins", {})
                for name, value in entry["dropins"].items():
                    dropins.setdefault(name, value)


def _current_unit_inventory(root, inventory, source):
    """Resolve the single selected systemd_units declaration without executing it."""
    old, _ = assignment(source, "systemd_units")
    declarations = configured(root, inventory, source, "systemd_units")
    if len(declarations) > 1:
        raise ValueError("Duplicate systemd_units declarations")
    if declarations and old is None:
        print("Systemd units belong to another inventory file; select that file explicitly.")
        return None
    return {} if old is None else old


def collect_units(root, inventory, source, args):
    """Import reviewed unit definitions, never transient running state."""
    additions = {scope: selected_units(paths) for scope, paths in (
        ("system", getattr(args, "system_unit_file", [])), ("user", getattr(args, "user_unit_file", []))
    ) if paths}
    if not additions:
        report_discovery(args, "Custom units: select reviewed files using --system-unit-file or --user-unit-file.")
        return source
    updated = _current_unit_inventory(root, inventory, source)
    if updated is None:
        return source
    normalize_units(updated)
    _merge_selected_units(updated, additions)
    normalize_units(updated)
    report_discovery(args, "Selected systemd unit files imported additively; lifecycle state not inferred.")
    return replace_value(source, "systemd_units", updated)


def collect_boot(root, inventory, source, args):
    """Import explicitly selected loader presentation policy, never boot IDs."""
    path = getattr(args, "boot_loader_file", None)
    if path is None:
        return source
    if path.name != "loader.conf" or path.is_symlink() or any(parent.is_symlink() for parent in path.parents) or not path.is_file():
        raise ValueError("Select a regular loader.conf")
    additions = discover_loader(path.read_text(encoding="utf-8"))
    if not additions:
        return source
    old, _ = assignment(source, "systemd_boot")
    declarations = configured(root, inventory, source, "systemd_boot")
    if len(declarations) > 1 or (declarations and old is None):
        raise ValueError("Select the inventory declaring systemd_boot")
    desired = normalize_boot(old or {})
    desired["loader"] = {**additions, **desired.get("loader", {})}
    report_discovery(args, "systemd-boot: selected portable loader policy; boot IDs and firmware state excluded.")
    return replace_value(source, "systemd_boot", desired)


def collect(root, inventory, source, args):
    """Collect daemon settings and explicitly selected custom unit files."""
    updated = collect_daemon_settings(root, inventory, source, args)
    updated = collect_units(root, inventory, updated, args)
    return collect_boot(root, inventory, updated, args)


def add_options(parser):
    """Require explicit review of administrator files before importing settings."""
    parser.add_argument("--systemd-config-file", action="append", type=Path, default=[], metavar="PATH",
                        help="Select a journald, timesyncd, sleep, coredump or logind configuration file (repeatable)")
    parser.add_argument("--boot-loader-file", type=Path, help="Select a reviewed systemd-boot loader.conf")
    parser.add_argument("--system-unit-file", action="append", type=Path, default=[], metavar="PATH", help="Select a reviewed system unit or drop-in")
    parser.add_argument("--user-unit-file", action="append", type=Path, default=[], metavar="PATH", help="Select a reviewed user unit or drop-in")


if __name__ == "__main__":
    run_sync(collect, options=add_options)
