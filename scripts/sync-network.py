#!/usr/bin/env python3
"""Import selected non-secret persistent NetworkManager profile properties."""

import shlex

from sync_common import report_discovery
from sync_inventory import assignment, configured, read_command, replace_value, run_sync
from helpers.network_profiles import PROFILES_QUERY, FIELDS, normalize, profile_rows, profile_query, parse_properties, export_properties


def query(command):
    """Run nmcli without a shell or the show-secrets option."""
    return read_command("env", *shlex.split(command))


def collect(root, inventory, source, args):
    """Discover profile IDs and import only explicitly selected supported profiles."""
    profiles = profile_rows(query(PROFILES_QUERY))
    if not args.profile:
        report_discovery(args, f"NetworkManager: {len(profiles)} profiles found; select UUIDs with --profile.")
        return source
    current, _ = assignment(source, "network_profiles")
    declarations = configured(root, inventory, source, "network_profiles")
    if len(declarations) > 1 or (declarations and current is None):
        raise ValueError("Select the inventory declaring network_profiles")
    current = {} if current is None else current
    normalize(current)
    updated = dict(current)
    for identity in args.profile:
        if identity not in profiles or profiles[identity][0] not in {"wifi", "ethernet"}:
            raise ValueError("Select an existing Ethernet or Wi-Fi UUID")
        kind, name = profiles[identity]
        data = export_properties(parse_properties(query(profile_query(identity)), FIELDS))
        previous = updated.get(identity, {"name": name, "kind": kind})
        if (previous["kind"], previous["name"]) != (kind, name):
            raise ValueError("NetworkManager profile identity conflicts with inventory")
        updated[identity] = {**previous, "settings": {**data, **previous.get("settings", {})}}
    normalize(updated)
    report_discovery(args, "Selected persistent profile properties imported; secrets and live network state excluded.")
    return replace_value(source, "network_profiles", updated)


def add_options(parser):
    """Require reviewed UUID selection."""
    parser.add_argument("--profile", action="append", default=[], metavar="UUID", help="Select a persistent Ethernet or Wi-Fi profile")


if __name__ == "__main__":
    run_sync(collect, options=add_options)
