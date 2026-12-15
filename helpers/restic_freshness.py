"""Read Restic snapshot metadata and report freshness without exposing repository contents."""

from datetime import datetime, timezone
import json
from pathlib import PurePosixPath
import socket
import subprocess
import sys


def fresh(snapshots, hostname, sources, max_hours, now):
    """Require a non-future snapshot for the exact host and source set."""
    if snapshots is None:
        return False
    if not isinstance(snapshots, list):
        raise ValueError("Invalid snapshot list")
    wanted = {str(PurePosixPath(path)) for path in sources}
    for entry in snapshots:
        if not isinstance(entry, dict):
            raise ValueError("Invalid snapshot record")
        if entry.get("hostname") != hostname:
            continue
        paths = entry.get("paths")
        if not isinstance(paths, list) or not all(isinstance(path, str) for path in paths):
            raise ValueError("Invalid snapshot paths")
        if {str(PurePosixPath(path)) for path in paths} != wanted:
            continue
        timestamp = entry.get("time")
        if not isinstance(timestamp, str):
            raise ValueError("Invalid snapshot timestamp")
        stamp = datetime.fromisoformat(timestamp)
        if stamp.tzinfo is None:
            raise ValueError("Snapshot timestamp lacks timezone")
        age = (now - stamp).total_seconds()
        if 0 <= age <= max_hours * 3600:
            return True
    return False


def main():
    """Query the configured repository; emit only a generic health status."""
    try:
        max_hours = int(sys.argv[1])
        sources = json.loads(sys.argv[2])
        hostname = socket.gethostname()
        result = subprocess.run([*sys.argv[3:], "snapshots", "--json", "--host", hostname],
                                capture_output=True, check=True, timeout=600)
        current = fresh(json.loads(result.stdout), hostname, sources, max_hours, datetime.now(timezone.utc))
    except (OSError, ValueError, TypeError, IndexError, subprocess.SubprocessError):
        print("Restic freshness check unavailable: cannot verify snapshot metadata.", file=sys.stderr)
        return 2
    if not current:
        print("Restic freshness check failed: no recent matching snapshot.", file=sys.stderr)
        return 1
    print("Restic freshness check passed.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
