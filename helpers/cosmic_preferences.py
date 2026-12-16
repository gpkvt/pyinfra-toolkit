"""Render COSMIC values identically for deployment and read-only audits."""

import json


def appearance_values(config):
    """Render the selected appearance values."""
    mode = config.get("mode", "dark").lower()

    if mode not in ("dark", "light"):
        raise ValueError(
            f"Invalid COSMIC appearance mode: {mode}"
        )

    return {
        "com.system76.CosmicTheme.Mode/v1/is_dark":
            "true" if mode == "dark" else "false",
    }


def window_management_values(config):
    """Render the selected window management values."""
    values = {}

    boolean_options = (
        "autotile",
        "focus_follows_cursor",
        "cursor_follows_focus",
        "active_hint",
        "cursor_shake_to_find",
    )

    for option in boolean_options:
        if option in config:
            setting = config[option]
            if not isinstance(setting, bool):
                raise ValueError(f"COSMIC {option} must be a boolean")
            values[f"com.system76.CosmicComp/v1/{option}"] = str(
                setting
            ).lower()

    if "autotile_behavior" in config:
        behavior = config["autotile_behavior"]
        if behavior not in ("PerWorkspace", "Global"):
            raise ValueError(
                f"Invalid COSMIC autotile behavior: {behavior}"
            )
        values["com.system76.CosmicComp/v1/autotile_behavior"] = behavior

    for option, allowed in (
        ("decoration_preference", {"ClientSide", "ServerSide"}),
        ("activation_policy", {"Focus", "FocusIfActiveWorkspace", "Urgent"}),
    ):
        if option in config:
            if config[option] not in allowed:
                raise ValueError("Invalid COSMIC window management option")
            values[f"com.system76.CosmicComp/v1/{option}"] = config[option]

    if "focus_follows_cursor_delay" in config:
        delay = config["focus_follows_cursor_delay"]
        if not isinstance(delay, int) or isinstance(delay, bool) or not 0 <= delay <= 10000:
            raise ValueError("COSMIC focus delay must be an integer from 0 to 10000")
        values["com.system76.CosmicComp/v1/focus_follows_cursor_delay"] = str(delay)

    if "edge_snap_threshold" in config:
        threshold = config["edge_snap_threshold"]
        if not isinstance(threshold, int) or isinstance(threshold, bool) or threshold < 0:
            raise ValueError(
                "COSMIC edge_snap_threshold must be a non-negative integer"
            )
        values["com.system76.CosmicComp/v1/edge_snap_threshold"] = str(
            threshold
        )

    return values


def input_values(config):
    """Render the selected input values."""
    values = {}

    for option in ("default", "touchpad"):
        ron_value = config.get(option)
        if ron_value:
            values[f"com.system76.CosmicComp/v1/input_{option}"] = ron_value

    return values


def shortcuts_values(config):
    """Render the selected shortcuts values."""
    ron_config = config.get("ron")

    if ron_config:
        return {
            "com.system76.CosmicSettings.Shortcuts/v1/custom": ron_config,
        }
    return {}


def panel_values(config):
    """Render the selected panel values."""
    positions = {
        "top": "Top",
        "bottom": "Bottom",
        "left": "Left",
        "right": "Right",
    }

    sizes = {
        "xs": "XS",
        "s": "S",
        "m": "M",
        "l": "L",
        "xl": "XL",
        "extra_small": "XS",
        "small": "S",
        "normal": "M",
        "large": "L",
        "extra_large": "XL",
    }

    position = config.get("position", "top").lower()
    size = config.get("size", "normal").lower()

    if position not in positions:
        raise ValueError(f"Invalid panel position: {position}")

    if size not in sizes:
        raise ValueError(f"Invalid panel size: {size}")

    # Default applet configuration.
    default_applets = {
        "left": [
            "com.system76.CosmicAppletQuickSettings",
        ],
        "center": [],
        "right": [
            "com.system76.CosmicAppletNotifications",
            "com.system76.CosmicAppletTime",
            "com.system76.CosmicAppletTempest",
            "com.system76.CosmicAppletUserSession",
        ],
    }

    # Allow applet configuration to be overridden through host data.
    applets = config.get("applets", default_applets)

    left_applets = applets.get("left", [])
    center_applets = applets.get("center", [])
    right_applets = applets.get("right", [])

    # JSON string/list syntax is compatible with the corresponding
    # RON string/list syntax used by COSMIC.

    plugins_wings = (
        "Some((\n"
        f"    {json.dumps(left_applets, ensure_ascii=False)},\n"
        f"    {json.dumps(right_applets, ensure_ascii=False)},\n"
        "))"
    )

    plugins_center = (
        "Some(\n"
        f"    {json.dumps(center_applets, ensure_ascii=False)}\n"
        ")"
    )

    values = {
        "com.system76.CosmicPanel.Panel/v1/anchor":
            positions[position],

        "com.system76.CosmicPanel.Panel/v1/autohide":
            "OnOverlap" if config.get("autohide") else "Never",

        "com.system76.CosmicPanel.Panel/v1/expand_to_edges":
            str(config.get("extend", True)).lower(),

        "com.system76.CosmicPanel.Panel/v1/size":
            sizes[size],

        # COSMIC exposes this as a boolean; any positive configured value enables it.
        "com.system76.CosmicPanel.Panel/v1/anchor_gap":
            str(config.get("anchor_gap", 0) > 0).lower(),

        "com.system76.CosmicPanel.Panel/v1/plugins_wings":
            plugins_wings,

        "com.system76.CosmicPanel.Panel/v1/plugins_center":
            plugins_center,
    }

    return values


def dock_values(config):
    """Render the selected dock values."""
    positions = {
        "top": "Top",
        "bottom": "Bottom",
        "left": "Left",
        "right": "Right",
    }

    sizes = {
        "small": "S",
        "normal": "M",
        "large": "L",
    }

    position = config.get("position", "bottom").lower()
    size = config.get("size", "normal").lower()

    if position not in positions:
        raise ValueError(f"Invalid dock position: {position}")

    if size not in sizes:
        raise ValueError(f"Invalid dock size: {size}")

    # Default applet placement.
    default_applets = {
        "left": ["com.system76.CosmicAppletWorkspaces"],
        "center": [
            "com.system76.CosmicPanelAppLibraryButton",
            "com.system76.CosmicPanelLauncherButton",
            "com.system76.CosmicAppList",
            "com.system76.CosmicAppletMinimize",
        ],
        "right": [],
    }

    # Allow host-specific overrides.
    applets = config.get("applets", default_applets)

    left_applets = applets.get("left", [])
    center_applets = applets.get("center", [])
    right_applets = applets.get("right", [])

    # COSMIC uses RON syntax. JSON arrays and strings are
    # compatible with the corresponding RON representations.

    plugins_wings = (
        "Some((\n"
        f"    {json.dumps(left_applets, ensure_ascii=False)},\n"
        f"    {json.dumps(right_applets, ensure_ascii=False)},\n"
        "))"
    )

    plugins_center = (
        "Some(\n"
        f"    {json.dumps(center_applets, ensure_ascii=False)}\n"
        ")"
    )

    values = {
        "com.system76.CosmicPanel.Dock/v1/anchor":
            positions[position],

        "com.system76.CosmicPanel.Dock/v1/autohide":
            "OnOverlap" if config.get("autohide") else "Never",

        "com.system76.CosmicPanel.Dock/v1/expand_to_edges":
            str(config.get("extend", False)).lower(),

        "com.system76.CosmicPanel.Dock/v1/size":
            sizes[size],

        # COSMIC exposes this as a boolean; any positive configured value enables it.
        "com.system76.CosmicPanel.Dock/v1/anchor_gap":
            str(config.get("anchor_gap", 0) > 0).lower(),

        "com.system76.CosmicPanel.Dock/v1/plugins_wings":
            plugins_wings,

        "com.system76.CosmicPanel.Dock/v1/plugins_center":
            plugins_center,
    }

    return values


def workspaces_values(config):
    """Render the selected workspaces values."""
    ron_config = config.get("ron")

    if ron_config:
        return {
            "com.system76.CosmicComp/v1/workspaces":
                ron_config,
        }
    return {}


RENDERERS = {
    "appearance": appearance_values,
    "window_management": window_management_values,
    "input": input_values,
    "shortcuts": shortcuts_values,
    "panel": panel_values,
    "dock": dock_values,
    "workspaces": workspaces_values,
}


def config_files(config):
    """Resolve the legacy nested spelling without ignoring conflicting definitions."""
    canonical = config.get("config_files", config.get("cosmic_config_files", {}))
    if not isinstance(canonical, dict):
        raise ValueError("cosmic.config_files must be a mapping")
    if "cosmic_config_files" in config:
        alias = config["cosmic_config_files"]
        if not isinstance(alias, dict):
            raise ValueError("cosmic.cosmic_config_files must be a mapping")
        if alias != canonical:
            raise ValueError("Conflicting cosmic.config_files and cosmic.cosmic_config_files; use config_files")
    return canonical
