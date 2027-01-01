"""Manage configured user and root crontab entries.

Configuration uses host.data["cron_jobs"], a list of jobs with a stable
name, command, scope ("user" or "root"), and a cron schedule. User-scoped
jobs are installed in the configured deployment user's crontab; root-scoped
jobs are installed in root's crontab. The cron daemon is installed and kept
running whenever at least one job is configured.

Jobs removed from the configuration are removed from the target. Deployed jobs
are recorded in /var/lib/pyinfra-toolkit/cron-jobs.json; jobs that were never
recorded, or were edited on the target, are kept.
"""

import json
import shlex
from pathlib import Path

from pyinfra import host, logger
from pyinfra.operations import apt, server

from helpers.cron_config import normalize, render_line

validated_jobs = normalize(host.data.get("cron_jobs", []), host.data.get("username"))

if validated_jobs:
    # The crontab executable is required for both installs and removals.
    apt.packages(
        name="Install cron",
        packages=["cron"],
        present=True,
        _sudo=True,
    )


if any(
    present
    for _name, _command, _target_user, present, _schedule in validated_jobs
):
    server.service(
        name="Ensure cron daemon is enabled and running",
        service="cron",
        running=True,
        enabled=True,
        _sudo=True,
    )

script = Path("helpers/cron_entries.py").read_text(encoding="utf-8")
# Commands can contain sensitive arguments, so they are sent through stdin only.
payload = json.dumps([
    {
        "name": name,
        "user": target_user,
        "present": present,
        # A removal is matched by name and needs no schedule.
        "line": render_line(command, schedule),
    }
    for name, command, target_user, present, schedule in validated_jobs
])


def cron_status():
    """Compare the target's crontabs with the configuration without changing them."""
    success, output = host.run_shell_command(
        shlex.join(["/usr/bin/python3", "-c", script, "status"]),
        _stdin=payload, _sudo=True, print_input=False, print_output=False,
    )
    if not success:
        raise ValueError(f"Cannot inspect cron jobs: {output.stderr.strip()}")
    return json.loads(output.stdout)


def cron_changes_needed():
    """Check again immediately before execution."""
    current = cron_status()
    return bool(current["changes"] or current["record"])


status = cron_status()
for job in status["kept"]:
    logger.warning("Keeping retired cron job %s: it was changed on the target", job)

if status["changes"] or status["record"]:
    summary = ", ".join(status["changes"]) or "update record of deployed jobs"
    server.shell(
        name=f"Reconcile cron jobs: {summary}",
        commands=[shlex.join(["/usr/bin/python3", "-c", script, "apply"])],
        _stdin=payload,
        _sudo=True,
        _if=cron_changes_needed,
    )
