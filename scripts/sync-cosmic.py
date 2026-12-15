#!/usr/bin/env python3
"""Export supported live COSMIC settings into the cosmic block."""

import argparse
import ast
import json
import re
import sys
from pathlib import Path
from pprint import pformat

from sync_common import add_sync_arguments, destination, finish, repository_root, contains_secret
from helpers.cosmic_outputs import discover as discover_displays, reviewed, safe_read


COMPONENTS = {
    "appearance": {
        "com.system76.CosmicTheme.Mode/v1/is_dark": ("mode", "mode"),
    },
    "dock": {
        "com.system76.CosmicPanel.Dock/v1/anchor": ("position", "position"),
        "com.system76.CosmicPanel.Dock/v1/autohide": ("autohide", "autohide"),
        "com.system76.CosmicPanel.Dock/v1/expand_to_edges": ("extend", "bool"),
        "com.system76.CosmicPanel.Dock/v1/size": ("size", "dock-size"),
        "com.system76.CosmicPanel.Dock/v1/plugins_wings": ("applets", "wings"),
        "com.system76.CosmicPanel.Dock/v1/plugins_center": ("applets", "center"),
    },
    "panel": {
        "com.system76.CosmicPanel.Panel/v1/anchor": ("position", "position"),
        "com.system76.CosmicPanel.Panel/v1/autohide": ("autohide", "autohide"),
        "com.system76.CosmicPanel.Panel/v1/expand_to_edges": ("extend", "bool"),
        "com.system76.CosmicPanel.Panel/v1/size": ("size", "panel-size"),
        "com.system76.CosmicPanel.Panel/v1/plugins_wings": ("applets", "wings"),
        "com.system76.CosmicPanel.Panel/v1/plugins_center": ("applets", "center"),
    },
    "input": {
        "com.system76.CosmicComp/v1/input_default": ("default", "ron"),
        "com.system76.CosmicComp/v1/input_touchpad": ("touchpad", "ron"),
    },
    "shortcuts": {
        "com.system76.CosmicSettings.Shortcuts/v1/custom": ("ron", "ron"),
    },
    "workspaces": {
        "com.system76.CosmicComp/v1/workspaces": ("ron", "ron"),
    },
    "window_management": {
        "com.system76.CosmicComp/v1/autotile": ("autotile", "bool"),
        "com.system76.CosmicComp/v1/focus_follows_cursor": ("focus_follows_cursor", "bool"),
        "com.system76.CosmicComp/v1/cursor_follows_focus": ("cursor_follows_focus", "bool"),
        "com.system76.CosmicComp/v1/active_hint": ("active_hint", "bool"),
        "com.system76.CosmicComp/v1/cursor_shake_to_find": ("cursor_shake_to_find", "bool"),
        "com.system76.CosmicComp/v1/focus_follows_cursor_delay": ("focus_follows_cursor_delay", "integer"),
        "com.system76.CosmicComp/v1/decoration_preference": ("decoration_preference", "decoration"),
        "com.system76.CosmicComp/v1/activation_policy": ("activation_policy", "activation"),
        "com.system76.CosmicComp/v1/autotile_behavior": ("autotile_behavior", "behavior"),
        "com.system76.CosmicComp/v1/edge_snap_threshold": ("edge_snap_threshold", "integer"),
    },
}


def read_value(root, relative_path):
    """Read one deployed COSMIC value, returning None when it is absent."""
    path = root.joinpath(*relative_path.split("/"))
    try:
        return path.read_text(encoding="utf-8").strip()
    except FileNotFoundError:
        return None


def parse_bool(value):
    """Parse COSMIC's textual boolean representation."""
    if value not in ("true", "false"):
        raise ValueError(f"Expected true or false, got {value!r}")
    return value == "true"


def parse_string_list(value):
    """Parse a RON list containing strings, including RON trailing commas."""
    # COSMIC writes valid RON, which permits trailing commas that JSON rejects.
    normalized = re.sub(r",\s*(?=])", "", value)
    try:
        items = json.loads(normalized)
    except json.JSONDecodeError as error:
        raise ValueError(f"Unsupported COSMIC applet list: {error}") from error
    if not isinstance(items, list) or not all(isinstance(item, str) for item in items):
        raise ValueError("Applet lists must contain strings")
    return items


def parse_applets(value):
    """Parse the string-list tuple used by COSMIC panel and dock applets."""
    match = re.fullmatch(
        r"\s*Some\s*\(\s*\(\s*(\[.*?\])\s*,\s*(\[.*?\])\s*,?\s*\)\s*\)\s*",
        value,
        re.DOTALL,
    )
    if not match:
        raise ValueError("Unsupported COSMIC plugins_wings RON representation")
    left, right = (parse_string_list(item) for item in match.groups())
    return {"left": left, "right": right}


def parse_center(value):
    """Parse the JSON-compatible RON list emitted for center applets."""
    match = re.fullmatch(r"\s*Some\s*\(\s*(\[.*\])\s*\)\s*", value, re.DOTALL)
    if not match:
        raise ValueError("Unsupported COSMIC plugins_center RON representation")
    return parse_string_list(match.group(1))


# pylint: disable=too-many-return-statements,too-many-branches
def convert_value(value, kind):
    """Convert a supported on-disk value to its host-data representation."""
    if kind == "mode":
        return {"true": "dark", "false": "light"}[value]
    if kind == "position":
        result = value.lower()
        if result not in {"top", "bottom", "left", "right"}:
            raise ValueError(f"Unsupported COSMIC position: {value}")
        return result
    if kind == "autohide":
        if value == "OnOverlap":
            return True
        if value == "Never":
            return False
        raise ValueError(f"Unsupported COSMIC autohide value: {value}")
    if kind == "bool":
        return parse_bool(value)
    if kind == "dock-size":
        try:
            return {"S": "small", "M": "normal", "L": "large"}[value]
        except KeyError as error:
            raise ValueError(f"Unsupported COSMIC dock size: {value}") from error
    if kind == "panel-size":
        try:
            return {"XS": "xs", "S": "s", "M": "m", "L": "l", "XL": "xl"}[value]
        except KeyError as error:
            raise ValueError(f"Unsupported COSMIC panel size: {value}") from error
    if kind == "decoration" and value in {"ClientSide", "ServerSide"}:
        return value
    if kind == "activation" and value in {"Focus", "FocusIfActiveWorkspace", "Urgent"}:
        return value
    if kind == "behavior":
        if value not in {"PerWorkspace", "Global"}:
            raise ValueError(f"Unsupported COSMIC autotile behavior: {value}")
        return value
    if kind == "integer":
        result = int(value)
        if result < 0:
            raise ValueError("COSMIC edge snap threshold cannot be negative")
        return result
    if kind == "ron":
        return value
    raise ValueError(f"Unknown conversion type: {kind}")


def export_supported(config_root):
    """Collect only known keys and preserve unknown or unavailable settings."""
    result = {}
    for component, settings in COMPONENTS.items():
        values = {}
        for relative_path, (option, kind) in settings.items():
            raw = read_value(config_root, relative_path)
            if raw is None:
                continue
            if kind == "wings":
                applets = parse_applets(raw)
                values.setdefault("applets", {}).update(applets)
            elif kind == "center":
                values.setdefault("applets", {})["center"] = parse_center(raw)
            else:
                values[option] = convert_value(raw, kind)
        if values:
            result[component] = values
    return result


def find_cosmic_expression(source):
    """Locate a unique literal COSMIC assignment without evaluating inventory."""
    tree = ast.parse(source)
    if any(isinstance(node, ast.Name) and node.id == "workstation" for node in ast.walk(tree)):
        raise ValueError("Migrate the workstation dictionary before synchronizing COSMIC")
    candidates = []
    for node in tree.body:
        if isinstance(node, ast.Assign) and len(node.targets) == 1:
            target = node.targets[0]
        elif isinstance(node, ast.AnnAssign):
            target = node.target
        else:
            continue
        if isinstance(target, ast.Name) and target.id == "cosmic":
            candidates.append(node.value)
    references = [node for node in ast.walk(tree) if isinstance(node, ast.Name) and node.id == "cosmic"]
    if len(candidates) != 1 or len(references) != 1 or not isinstance(candidates[0], ast.Dict):
        raise ValueError("cosmic must be a unique, existing literal dictionary")
    return candidates[0], ast.literal_eval(candidates[0])


def update_local_config(source, exported):
    """Merge exported settings into the literal top-level cosmic dictionary."""
    node, existing = find_cosmic_expression(source)
    merged = dict(existing)
    for component, values in exported.items():
        if component == "display_layouts":
            previous = merged.get(component, [])
            existing_groups = reviewed(previous)
            merged[component] = previous + [entry for entry in values if not set(reviewed([entry])) & existing_groups.keys()]
            continue
        current = merged.get(component, {})
        if not isinstance(current, dict):
            raise ValueError(f"cosmic.{component} must be a dictionary")
        merged[component] = {**current, **values}
    if merged == existing:
        return source
    replacement = pformat(merged, sort_dicts=False, width=88)
    raw = source.encode("utf-8")
    lines = raw.splitlines(keepends=True)
    start = sum(map(len, lines[:node.lineno - 1])) + node.col_offset
    end = sum(map(len, lines[:node.end_lineno - 1])) + node.end_col_offset
    return (raw[:start] + replacement.encode("utf-8") + raw[end:]).decode("utf-8")


def main(argv=None):
    """Run the COSMIC exporter and optionally preview the proposed change."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--config-dir", type=Path,
        default=Path.home() / ".config" / "cosmic",
        help="COSMIC configuration directory (default: ~/.config/cosmic)",
    )
    parser.add_argument("--display-file", type=Path, help="Explicit saved COSMIC outputs.ron (hardware-specific)")
    add_sync_arguments(parser, default="workstation", aliases=("--workstation-file", "--local-file"))
    args = parser.parse_args(argv)

    try:
        if not args.config_dir.is_dir() and args.display_file is None:
            raise ValueError(f"COSMIC config directory does not exist: {args.config_dir}")
        path = destination(args, repository_root())
        original = path.read_bytes().decode("utf-8")
        exported = export_supported(args.config_dir) if args.config_dir.is_dir() else {}
        if args.display_file:
            if args.target != "local" and args.inventory is None:
                raise ValueError("Select local inventory explicitly for hardware-specific layouts")
            _, saved = safe_read(args.display_file)
            layouts = discover_displays(saved.decode("utf-8"))
            if contains_secret(layouts):
                raise ValueError("Potential credential in display data")
            exported["display_layouts"] = layouts
        if not exported:
            if args.verbose:
                print("No supported COSMIC settings found; local configuration unchanged.")
            finish(path, original, original, args.write, diff=args.diff, verbose=args.verbose, show_secrets=args.show_secrets)
            return 0
        updated = update_local_config(original, exported)
        finish(path, original, updated, args.write, diff=args.diff, verbose=args.verbose, show_secrets=args.show_secrets)
        return 0
    except (OSError, SyntaxError, ValueError, TypeError, KeyError):
        print("COSMIC export failed; check configuration and inventory.", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
