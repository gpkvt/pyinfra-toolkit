#!/usr/bin/env python3
"""Import explicitly selected administrator udev files, excluding managed rules."""

import re
from pathlib import Path

from sync_common import contains_secret, report_detail, report_discovery
from sync_inventory import configured, merge_additions, run_sync


def collect(root, inventory, source, args):
    """Import selected administrator udev rules into the inventory udev mapping.

Select each file explicitly with --rule-file. No files are imported by default.
Package-owned, generated, potentially sensitive and already configured rules
are skipped. Symlinks and files outside --rules-dir are rejected.

Examples:
  python scripts/sync-udev.py --rule-file /etc/udev/rules.d/90-custom.rules
  python scripts/sync-udev.py --rule-file /etc/udev/rules.d/90-custom.rules --write
"""
    if not args.rule_file:
        print("No rule files selected. Use --rule-file PATH (repeatable); see --help.")
        return source
    managed = {key for mapping in configured(root, inventory, source, "udev") for key in mapping}
    owned = set()
    for listing in args.dpkg_info.glob("*.list"):
        owned.update(line for line in listing.read_text(encoding="utf-8").splitlines()
                     if line.startswith("/etc/udev/rules.d/"))
    additions = {}
    for path in args.rule_file:
        if (path.is_symlink() or not path.is_file() or path.parent.resolve() != args.rules_dir.resolve()
                or not re.fullmatch(r"[A-Za-z0-9_.-]+\.rules", path.name)):
            raise ValueError("Expected a regular administrator udev rule file")
        if path.name in managed or str(path.resolve()) in owned:
            report_detail(args, f"  Skip managed/package-owned: {path.name}")
            continue
        content = path.read_text(encoding="utf-8")
        if contains_secret(content) or re.search(r"(?i)password|secret|token|credential", content):
            if hasattr(args, "withheld"):
                args.withheld["udev." + path.name] = content
            report_detail(args, f"  Skip generated or potentially sensitive: {path.name}")
            continue
        if re.search(r"(?i)generated|do not edit|pyinfra", content):
            print(f"  Skip generated or potentially sensitive: {path.name}")
            continue
        additions[path.name] = content
    report_discovery(args, f"Udev: {len(additions)} selected files to import.")
    return merge_additions(source, "udev", additions)


def options(parser):
    """Require explicit file selection because udev rules can execute commands."""
    parser.add_argument("--rules-dir", type=Path, default=Path("/etc/udev/rules.d"), metavar="DIR",
                        help="Allowed directory for selected rule files (default: %(default)s)")
    parser.add_argument("--dpkg-info", type=Path, default=Path("/var/lib/dpkg/info"), metavar="DIR",
                        help="dpkg package file lists used to exclude owned rules (default: %(default)s)")
    parser.add_argument("--rule-file", action="append", type=Path, default=[], metavar="PATH",
                        help="Import this reviewed regular .rules file; repeat to select multiple files")


if __name__ == "__main__":
    run_sync(collect, options=options)
