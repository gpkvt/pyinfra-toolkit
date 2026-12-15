#!/usr/bin/env python3
"""Explicit anonymous upstream freshness report; never install or update anything."""

import argparse
import json
import os
from pathlib import Path
import pwd

from sync_common import repository_root
from helpers.config_drift import declarations, query
from helpers.upstream_freshness import freshness


def main(argv=None):
    """Require explicit public selections before disclosing image or plugin names."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--inventory", action="append", type=Path, help="Local inventory file; repeat for applicable groups")
    parser.add_argument("--public-image", action="append", default=[], help="Explicitly public Docker Hub, GHCR or Codeberg image reference")
    parser.add_argument("--public-plugin", action="append", default=[], help="Explicitly public selected GitHub owner/repository")
    parser.add_argument("--json", action="store_true", help="Emit machine-readable results")
    args = parser.parse_args(argv)
    repository = repository_root()
    paths = args.inventory or [path for name in ("@local.py", "workstation.py")
                               if (path := repository / "group_data" / name).is_file()]
    try:
        if not paths:
            raise ValueError("No inventory selected")
        rows = freshness(declarations(paths), Path.home(), pwd.getpwuid(os.getuid()).pw_name, repository,
                         args.public_image, args.public_plugin, query)
    except (OSError, ValueError, SyntaxError):
        parser.exit(1, "Freshness audit failed: select readable local inventory and reviewed public references.\n")
    if args.json:
        print(json.dumps(rows, indent=2))
    else:
        print("Public upstream metadata only; different does not imply older; pinned is not checked for upgrades.")
        for row in rows:
            print(f"{row['setting']}: {row['status']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
