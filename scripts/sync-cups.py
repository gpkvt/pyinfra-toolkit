#!/usr/bin/env python3
"""Import reviewed local CUPS queues and supported user printing preferences."""

from pathlib import Path
import subprocess

from sync_common import report_discovery
from sync_inventory import assignment, configured, replace_value, run_sync
from helpers.cups_preferences import OPTIONS, normalize, queue_rows, read_command, user_config, valid_uri


def options(parser):
    """Require explicitly reviewed queue names and opt-in user preference discovery."""
    parser.set_defaults(target="workstation")
    parser.add_argument("--queue", action="append", default=[], help="Select an existing IPP Everywhere queue")
    parser.add_argument("--user-options", action="store_true", help="Import portable explicit user print defaults")


def _collect_queues(desired, selected):
    """Add explicitly selected portable local queue URIs."""
    if not selected:
        return
    try:
        actual = queue_rows(read_command("lpstat", "-h", "localhost", "-v"))
    except subprocess.SubprocessError:
        raise ValueError("Cannot inspect local CUPS queues") from None
    for name in selected:
        if name not in actual or not valid_uri(actual[name]):
            raise ValueError("Selected queue is missing or not a portable plain IPP endpoint")
        desired["queues"].setdefault(name, actual[name])


def _collect_user_options(desired):
    """Add reviewed user printer defaults while retaining existing options."""
    actual = user_config(Path.home() / ".cups/lpoptions")
    if desired["default"] is None:
        desired["default"] = actual["default"]
    for name, settings in actual["options"].items():
        for key, value in settings.items():
            if value in OPTIONS[key]:
                desired["options"].setdefault(name, {}).setdefault(key, value)


def _trim_empty_cups_sections(desired):
    """Remove empty optional sections so a no-op stays source-identical."""
    if desired["default"] is None:
        desired.pop("default")
    if not desired["queues"]:
        desired.pop("queues")
    if not desired["options"]:
        desired.pop("options")
    return desired


def collect(root, inventory, source, args):
    """Import additive CUPS settings only, preserving existing unrelated inventory."""
    if not args.queue and not args.user_options:
        report_discovery(args, "CUPS: select --queue or --user-options to import reviewed printing settings.")
        return source
    current, _ = assignment(source, "peripherals")
    declarations = configured(root, inventory, source, "peripherals")
    if len(declarations) > 1 or (declarations and current is None):
        raise ValueError("Select the inventory declaring peripherals")
    current = {} if current is None else current
    if not isinstance(current, dict):
        raise ValueError("Invalid peripherals mapping")
    desired = normalize(current.get("cups", {}))
    _collect_queues(desired, args.queue)
    if args.user_options:
        _collect_user_options(desired)
    normalize(desired)
    report_discovery(args, "CUPS: imported selected supported settings; credentials, jobs and drivers excluded.")
    desired = _trim_empty_cups_sections(desired)
    return replace_value(source, "peripherals", {**current, "cups": desired}) if desired else source
if __name__ == "__main__":
    run_sync(collect, options=options)
