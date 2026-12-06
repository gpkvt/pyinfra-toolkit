"""Reject ambiguous top-level configuration before preparing deployment tasks."""

from collections import defaultdict


def group_source(group):
    """Describe a loaded group and its conventional configuration filename."""
    return f"group {ascii(group)} ({ascii(f'group_data/{group}.py')})"


def configuration_conflicts(inventory):
    """Find duplicate keys across separate loaded sources for active targets.

    Use pyinfra's unmerged group mappings, not the precedence-resolved host.data.
    CLI overrides are not configuration files and remain explicit overrides.
    Inspect keys only; never render configuration values or read secrets.
    """
    targets = sorted(inventory.get_active_hosts(), key=lambda target: target.name)
    all_keys = tuple(inventory.get_data())
    groups = {group for target in targets for group in target.groups if group != "all"}
    group_keys = {group: tuple(inventory.get_group_data(group)) for group in groups}
    conflicts = []
    for target in targets:
        sources = defaultdict(list)
        for key in all_keys:
            sources[key].append(group_source("all"))
        for group in sorted(set(target.groups) - {"all"}):
            for key in group_keys[group]:
                sources[key].append(group_source(group))
        for key in inventory.get_host_data(target.name):
            sources[key].append("inventory host data")
        for key, origins in sorted(sources.items(), key=lambda item: ascii(item[0])):
            if len(origins) > 1:
                conflicts.append(
                    f"Host {ascii(target.name)}: duplicate key {ascii(key)} in "
                    + ", ".join(origins)
                )
    return conflicts
