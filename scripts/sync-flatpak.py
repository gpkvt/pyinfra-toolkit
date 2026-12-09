#!/usr/bin/env python3
"""Import user-installed Flatpak applications, excluding managed apps and runtimes."""

import os
import re

from sync_common import report_discovery
from sync_inventory import configured, merge_additions, read_command, run_sync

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
    return merge_additions(source, "flatpak_packages", additions)


if __name__ == "__main__":
    run_sync(collect)
