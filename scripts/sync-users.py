#!/usr/bin/env python3
"""Import the desktop account's persistent supplementary group memberships."""

import os
import pwd
import re

from sync_common import report_discovery
from sync_inventory import assignment, configured, merge_additions, read_command, run_sync


def discover_groups(username):
    """Use NSS-backed id queries rather than transient process credentials."""
    groups = read_command("id", "-Gn", "--", username).split()
    primary = read_command("id", "-gn", "--", username).strip()
    if not primary or primary not in groups or not all(
        re.fullmatch(r"[A-Za-z_][A-Za-z0-9_.-]*\$?", group) for group in groups
    ):
        raise ValueError("Unsupported group membership response")
    return sorted(set(groups) - {primary})


def collect(root, inventory, source, args):
    """Add only unconfigured supplementary memberships for the local account."""
    uid = os.getuid()
    if uid == 0:
        raise ValueError("Run as desktop user")
    username = pwd.getpwuid(uid).pw_name
    if set(configured(root, inventory, source, "username")) != {username}:
        raise ValueError("Inventory username must match the current local account")
    current, _ = assignment(source, "supplementary_groups")
    declarations = configured(root, inventory, source, "supplementary_groups")
    if len(declarations) > 1:
        raise ValueError("Duplicate supplementary_groups declarations")
    if declarations and current is None:
        print("Supplementary groups: setting belongs to another inventory file; select that file explicitly.")
        return source
    if current is not None and (not isinstance(current, list) or not all(isinstance(group, str) for group in current)):
        raise ValueError("Invalid supplementary_groups setting")
    additions = sorted(set(discover_groups(username)) - set(current or []))
    report_discovery(args, f"Supplementary groups: {len(additions)} additions; existing declarations retained.")
    if additions:
        print("Review group privileges before importing or deploying, especially root-equivalent groups.")
    return merge_additions(source, "supplementary_groups", additions)


if __name__ == "__main__":
    run_sync(collect)
