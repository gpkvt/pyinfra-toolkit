#!/usr/bin/env python3
"""Import reviewed VSCodium keybindings, snippets and named profile resources."""

import os
from pathlib import Path

from sync_common import contains_secret, report_discovery
from sync_inventory import assignment, configured, replace_value, run_sync
from helpers.editor_profiles import binding_index, discover, extension_ids, normalize


def merge_missing(current, additions):
    """Keep all declared resource values; append only new rule identities."""
    result = dict(current)
    for key, value in additions.items():
        if key not in result:
            result[key] = value
        elif key == "keybindings":
            known = binding_index(result[key])
            result[key] = result[key] + [value[index] for identity, index in binding_index(value).items() if identity not in known]
        elif key == "extensions":
            existing = set(extension_ids(result[key]))
            result[key] = result[key] + [identifier for identifier in extension_ids(value) if identifier not in existing]
        elif isinstance(value, dict) and isinstance(result[key], dict):
            result[key] = merge_missing(result[key], value)
    return result


def collect(root, inventory, source, args):
    """Import only selected resources; do not start an editor or inspect runtime state."""
    if not (args.editor_keybindings or args.editor_snippet or args.editor_profile):
        report_discovery(args, "VSCodium profiles: select keybindings, snippets or named profiles explicitly.")
        return source
    if os.getuid() == 0:
        raise ValueError("Run as the editor account")
    current, _ = assignment(source, "vscodium")
    declarations = configured(root, inventory, source, "vscodium")
    if len(declarations) > 1 or (declarations and current is None):
        raise ValueError("Select the inventory declaring vscodium")
    current = {} if current is None else current
    if not isinstance(current, dict):
        raise ValueError("Invalid VSCodium mapping")
    directory = args.editor_user_dir or Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "VSCodium/User"
    found = discover(directory, args.editor_keybindings, args.editor_snippet, args.editor_profile)
    if contains_secret(found):
        raise ValueError("Selected VSCodium data contains potentially sensitive values")
    desired = merge_missing(current, found)
    normalize({key: desired[key] for key in ("keybindings", "snippets", "profiles") if key in desired})
    report_discovery(args, "VSCodium: imported selected saved resources; existing declarations retained. Close the editor for a stable snapshot.")
    return replace_value(source, "vscodium", desired) if desired != current else source


def options(parser):
    """Select reviewed resources rather than generated profile IDs."""
    parser.add_argument("--editor-keybindings", action="store_true")
    parser.add_argument("--editor-snippet", action="append", default=[], metavar="FILE")
    parser.add_argument("--editor-profile", action="append", default=[], metavar="NAME")
    parser.add_argument("--editor-user-dir", type=Path, metavar="PATH")


if __name__ == "__main__":
    run_sync(collect, options=options)
