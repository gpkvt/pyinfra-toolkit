"""Deploy named cron jobs through the target-side reconciliation script."""

import json
from pathlib import Path
import shlex

import pyinfra

from helpers.cron_config import render_line


def reconcile_cron_jobs(validated_jobs, host_module, server_module, label="cron jobs", owned=None):
    """Add, update and remove jobs, and schedule an operation only if something differs.

    Without owned, retired jobs are recognized by the record of deployed cron_jobs.
    With owned, they are recognized by user, name prefix and command instead.
    """
    script = Path("helpers/cron_entries.py").read_text(encoding="utf-8")
    # Commands can contain sensitive arguments, so they are sent through stdin only.
    payload = json.dumps({
        "jobs": [
            {
                "name": name,
                "user": target_user,
                "present": present,
                # A removal is matched by name and needs no schedule.
                "line": render_line(command, schedule),
            }
            for name, command, target_user, present, schedule in validated_jobs
        ],
        "owned": owned,
    })

    def read_status():
        """Compare the target's crontabs with the configuration without changing them."""
        success, output = host_module.run_shell_command(
            shlex.join(["/usr/bin/python3", "-c", script, "status"]),
            _stdin=payload, _sudo=True, print_input=False, print_output=False,
        )
        if not success:
            raise ValueError(f"Cannot inspect {label}: {output.stderr.strip()}")
        return json.loads(output.stdout)

    def changes_needed():
        """Check again immediately before execution."""
        current = read_status()
        return bool(current["changes"] or current["record"])

    status = read_status()
    for job in status["kept"]:
        pyinfra.logger.warning("Keeping retired cron job %s: it was changed on the target", job)
    if status["changes"] or status["record"]:
        summary = ", ".join(status["changes"]) or "update record of deployed jobs"
        server_module.shell(
            name=f"Reconcile {label}: {summary}",
            commands=[shlex.join(["/usr/bin/python3", "-c", script, "apply"])],
            _stdin=payload,
            _sudo=True,
            _if=changes_needed,
        )
