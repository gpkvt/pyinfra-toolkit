#!/usr/bin/env python3
"""Preview selected simple user cron jobs without importing arbitrary commands."""

import hashlib
import re
import subprocess

from sync_common import contains_secret, report_discovery
from sync_inventory import configured, merge_additions, run_sync

FIELDS = ("minute", "hour", "day_of_month", "month", "day_of_week")


def parse_jobs(text, allowed, managed):
    """Accept only explicitly selected command paths, without shell arguments."""
    additions = []
    for raw in text.splitlines():
        fields = raw.split(maxsplit=5)
        if len(fields) != 6:
            continue
        command = fields[5]
        if command not in allowed or command in managed:
            continue
        if not re.fullmatch(r"/[A-Za-z0-9_./+-]+", command):
            continue
        if not all(re.fullmatch(r"[0-9*/,-]+", field) for field in fields[:5]):
            continue
        name = "manual-" + hashlib.sha256(raw.strip().encode()).hexdigest()[:16]
        job = {"name": name, "command": command, "scope": "user", **dict(zip(FIELDS, fields[:5]))}
        if job not in additions:
            additions.append(job)
    return additions


def collect(root, inventory, source, args):
    """Read the current user's crontab; only explicitly approved commands qualify."""
    managed = {job["command"] for jobs in configured(root, inventory, source, "cron_jobs") for job in jobs}
    result = subprocess.run(["crontab", "-l"], capture_output=True, text=True, timeout=30,
                            env={"PATH": "/usr/bin:/bin", "LC_ALL": "C"}, check=False)
    if result.returncode and "no crontab for" not in result.stderr:
        result.check_returncode()
    if hasattr(args, 'withheld'):
        for number, line in enumerate(result.stdout.splitlines(), 1):
            if not line.lstrip().startswith('#') and contains_secret(line):
                args.withheld[f'cron_jobs.source_line_{number}'] = line
    additions = parse_jobs(result.stdout, set(args.include_command), managed)
    report_discovery(args, f"Cron: {len(additions)} approved jobs to import; other jobs excluded.")
    return merge_additions(source, "cron_jobs", additions)


def options(parser):
    """Require explicit absolute command paths; arguments and root jobs are excluded."""
    parser.add_argument("--include-command", action="append", default=[], metavar="PATH",
                        help="Import jobs running this exact absolute executable path without arguments "
                             "(repeatable; none by default)")


if __name__ == "__main__":
    run_sync(collect, options=options)
