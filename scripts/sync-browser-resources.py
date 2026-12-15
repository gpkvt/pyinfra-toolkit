#!/usr/bin/env python3
"""Import reviewed saved Mullvad Browser bookmark folders and user search engines."""

import os
from pathlib import Path
import sqlite3

from sync_common import contains_secret, report_discovery
from sync_inventory import assignment, configured, replace_value, run_sync
from helpers.browser_resources import discover_bookmarks, discover_search, normalize, safe_file


def collect(root, inventory, source, args):
    """Read selected persistent resources only; preserve declared definitions."""
    if not (args.bookmark_folder or args.search_engine):
        report_discovery(args, "Browser resources: select bookmark folders or user search engines explicitly.")
        return source
    if os.getuid() == 0 or args.browser_profile is None:
        raise ValueError("Run as the browser user with an explicit closed browser profile")
    current, _ = assignment(source, "mullvad_resources")
    declarations = configured(root, inventory, source, "mullvad_resources")
    if len(declarations) > 1 or (declarations and current is None):
        raise ValueError("Select the inventory declaring mullvad_resources")
    current = {} if current is None else current
    normalize(current)
    result = dict(current)
    profile = args.browser_profile
    print("WARNING: Close Mullvad Browser before discovery; only saved resources can be imported.")
    try:
        if args.bookmark_folder:
            found = discover_bookmarks(profile / "places.sqlite", args.bookmark_folder)
            existing = current.get("bookmarks", [])
            names = {entry["name"] for entry in existing}
            result["bookmarks"] = existing + [entry for entry in found if entry["name"] not in names]
        if args.search_engine:
            path = profile / "search.json.mozlz4"
            safe_file(path)
            found = discover_search(path.read_bytes(), args.search_engine)
            result["search_engines"] = {**found, **current.get("search_engines", {})}
    except (sqlite3.Error, AttributeError, IndexError):
        raise ValueError("Unsupported saved browser resource data") from None
    normalize(result)
    if contains_secret(result):
        raise ValueError("Potential credentials in browser resources; review privately")
    report_discovery(args, "Browser resources: existing declarations retained; history, cookies and login data excluded.")
    return replace_value(source, "mullvad_resources", result) if result != current else source


def options(parser):
    """Select the closed profile and explicit resource names."""
    parser.add_argument("--browser-profile", type=Path, metavar="PATH")
    parser.add_argument("--bookmark-folder", action="append", default=[], metavar="TITLE_OR_GUID")
    parser.add_argument("--search-engine", action="append", default=[], metavar="NAME")


if __name__ == "__main__":
    run_sync(collect, options=options)
