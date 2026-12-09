#!/usr/bin/env python3
"""Import additional administrator hostname mappings, excluding managed addresses."""

import ipaddress
import re
from pathlib import Path

from sync_common import report_discovery
from sync_inventory import configured, merge_additions, run_sync


def parse_hosts(text, excluded):
    """Exclude loopback defaults, managed addresses and generated Docker blocks."""
    result = {}
    inside = False
    for raw in text.splitlines():
        if raw.strip() == "# BEGIN PYINFRA DOCKER HOSTS":
            if inside:
                raise ValueError("Duplicate Docker hosts marker")
            inside = True
            continue
        if raw.strip() == "# END PYINFRA DOCKER HOSTS":
            if not inside:
                raise ValueError("Unmatched Docker hosts marker")
            inside = False
            continue
        fields = raw.split("#", 1)[0].split()
        if inside or not fields:
            continue
        address = ipaddress.ip_address(fields[0])
        if address.is_loopback or address.is_multicast or address.is_unspecified or str(address) in excluded:
            continue
        if len(fields) < 2 or any(not re.fullmatch(r"[A-Za-z0-9_.-]+", name) for name in fields[1:]):
            raise ValueError("Invalid hosts entry")
        names = result.setdefault(str(address), [])
        names.extend(name for name in fields[1:] if name not in names)
    if inside:
        raise ValueError("Unterminated Docker hosts block")
    return result


def collect(root, inventory, source, args):
    """Import only addresses not already managed in any inventory file."""
    excluded = {str(ipaddress.ip_address(key))
                for mapping in configured(root, inventory, source, "hostnames") for key in mapping}
    additions = parse_hosts(args.hosts_file.read_text(encoding="utf-8"), excluded)
    report_discovery(args, f"Hosts: {len(additions)} address mappings to import.")
    return merge_additions(source, "hostnames", additions)


def options(parser):
    """Allow an alternate hosts file."""
    parser.add_argument("--hosts-file", type=Path, default=Path("/etc/hosts"), help="Read mappings from this file (default: %(default)s)")


if __name__ == "__main__":
    run_sync(collect, options=options)
