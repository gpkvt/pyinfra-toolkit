#!/usr/bin/env python3
"""Import simple SSH client Host blocks, excluding generated defaults and secrets."""

import re
from pathlib import Path

from sync_common import report_discovery
from sync_inventory import configured, merge_additions, run_sync

SAFE_OPTIONS = {"hostname", "user", "port", "identityfile", "identitiesonly", "serveraliveinterval",
                "serveralivecountmax", "connecttimeout", "addressfamily"}


def parse_hosts(text):
    """Read simple host blocks without Include, Match or executable directives."""
    result = {}
    name = None
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.split(maxsplit=1)
        if len(parts) != 2:
            raise ValueError("Unsupported SSH configuration")
        key, value = parts
        if key.lower() == "host":
            name = value if re.fullmatch(r"[A-Za-z0-9_.-]+", value) else None
            if name in result:
                raise ValueError("Duplicate SSH Host block")
            if name:
                result[name] = []
        elif key.lower() in {"match", "include"}:
            raise ValueError("SSH Match and Include require manual review")
        elif name:
            if key.lower() not in SAFE_OPTIONS or not re.fullmatch(r"[A-Za-z0-9_./~:%@+-]+", value):
                result[name] = None
            elif result[name] is not None:
                result[name].append("    " + key + " " + value)
    return {name: "\n".join(lines) for name, lines in result.items() if lines}


def collect(root, inventory, source, args):
    """Import missing SSH host aliases only, never key contents or authorization."""
    managed = {key for mapping in configured(root, inventory, source, "ssh_config") for key in mapping}
    additions = {key: value for key, value in parse_hosts(args.config.read_text(encoding="utf-8")).items()
                 if key not in managed}
    report_discovery(args, f"SSH: {len(additions)} simple host entries to import; existing entries preserved.")
    return merge_additions(source, "ssh_config", additions)


def options(parser):
    """Choose an SSH client configuration file."""
    parser.add_argument("--config", type=Path, default=Path.home() / ".ssh/config", help="Read client Host blocks from this file (default: %(default)s)")


if __name__ == "__main__":
    run_sync(collect, options=options)
