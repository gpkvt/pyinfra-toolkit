#!/usr/bin/env python3
"""Import supported non-system fstab entries without mounting anything."""

from pathlib import Path

from sync_common import report_discovery
from sync_inventory import assignment, configured, merge_additions, run_sync
from helpers.mount_config import discover, normalize
from helpers.crypttab_config import discover as discover_crypttab, normalize as normalize_crypttab, discover_nodes


def collect(root, inventory, source, args):
    """Add supported persistent mounts, excluding root, swap and unsafe entries."""
    current, _ = assignment(source, "mounts")
    declarations = configured(root, inventory, source, "mounts")
    if len(declarations) > 1:
        raise ValueError("Duplicate mounts declarations")
    if declarations and current is None:
        print("Mount settings belong to another inventory file; select that file explicitly.")
        return source
    normalize(current if current is not None else {})
    path = args.fstab_file
    if path.is_symlink() or not path.is_file():
        raise ValueError("Select an existing regular fstab file")
    found = discover(path.read_text(encoding="utf-8").splitlines())
    additions = {target: entry for target, entry in found.items() if target not in (current or {})}
    report_discovery(args, f"Persistent data mounts: {len(additions)} additions; unsupported and existing records excluded.")
    updated = merge_additions(source, "mounts", additions)
    return collect_crypttab(root, inventory, updated, args)


def collect_crypttab(root, inventory, source, args):
    """Import explicitly selected safe password-prompt entries; never export keyfiles."""
    names = getattr(args, "crypttab_name", [])
    if not names:
        return source
    current, _ = assignment(source, "crypttab")
    declarations = configured(root, inventory, source, "crypttab")
    if len(declarations) > 1 or (declarations and current is None):
        raise ValueError("Select the inventory declaring crypttab")
    normalize_crypttab(current or {})
    path = args.crypttab_file
    if path.is_symlink() or any(parent.is_symlink() for parent in path.parents) or not path.is_file():
        raise ValueError("Select an existing regular crypttab file")
    found = discover_crypttab(path.read_text(encoding="utf-8"), names, probe=discover_nodes)
    report_discovery(args, f"Crypttab: {len(found)} reviewed password-prompt mappings; keyfiles excluded.")
    return merge_additions(source, "crypttab", found)


def collector_options(parser):
    """Select an alternate reviewed fstab file for discovery."""
    parser.add_argument("--fstab-file", type=Path, default=Path("/etc/fstab"))
    parser.add_argument("--crypttab-file", type=Path, default=Path("/etc/crypttab"))
    parser.add_argument("--crypttab-name", action="append", default=[], help="Select an existing non-automatic password-prompt LUKS mapping")


if __name__ == "__main__":
    run_sync(collect, options=collector_options)
