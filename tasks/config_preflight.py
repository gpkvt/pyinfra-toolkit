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

# Feature dictionaries consumed by the workstation dispatcher.
WORKSTATION_FEATURES = (
    "backup", "power", "hardware", "storage", "peripherals", "desktop",
    "maintenance", "limusic", "cosmic",
)
COSMIC_COMPONENTS = (
    "appearance", "window_management", "input", "shortcuts", "workspaces",
    "panel", "dock", "config_files",
)


def mapping_errors(value, path, *, check_enabled=True):
    """Validate a feature mapping without exposing its contents."""
    if not isinstance(value, dict):
        hint = " (check for a trailing comma after the closing brace)" if isinstance(value, tuple) else ""
        return [f"{path}: expected dictionary, got {type(value).__name__}{hint}"]
    if check_enabled and "enabled" in value and not isinstance(value["enabled"], bool):
        return [f"{path}.enabled: expected bool, got {type(value['enabled']).__name__}"]
    return []


def feature_errors(inventory):
    """Validate effective feature settings for every active host before initialization."""
    errors = []
    for target in sorted(inventory.get_active_hosts(), key=lambda item: item.name):
        data = target.data
        prefix = f"Host {ascii(target.name)}: "
        for feature in WORKSTATION_FEATURES:
            value = data.get(feature, {})
            problems = mapping_errors(value, feature)
            if feature == "cosmic" and isinstance(value, dict):
                for component in COSMIC_COMPONENTS:
                    if component in value:
                        problems.extend(mapping_errors(
                            value[component], f"cosmic.{component}",
                            check_enabled=component != "config_files",
                        ))
            errors.extend(prefix + problem for problem in problems)
        # A separate helper variable is harmless if it has already been attached.
        missing = object()
        separate = data.get("cosmic_config_files", missing)
        cosmic = data.get("cosmic", {})
        if separate is not missing and (
            not isinstance(cosmic, dict) or "config_files" not in cosmic
        ):
            errors.append(prefix + "cosmic_config_files is not a standalone setting; move it into cosmic['config_files']")
    return errors
