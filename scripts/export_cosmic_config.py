#!/usr/bin/env python3
"""Compatibility entry point for sync-cosmic.py (preview is now the default)."""

import runpy
import sys
from pathlib import Path

if __name__ == "__main__":
    print("Deprecated: use scripts/sync-cosmic.py; pass --write to apply.", file=sys.stderr)
    runpy.run_path(str(Path(__file__).with_name("sync-cosmic.py")), run_name="__main__")
