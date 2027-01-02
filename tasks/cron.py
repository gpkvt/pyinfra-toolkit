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

from pyinfra import host
from pyinfra.operations import apt, server

from helpers.cron_config import normalize
from helpers.cron_deployment import reconcile_cron_jobs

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

reconcile_cron_jobs(validated_jobs, host, server)
