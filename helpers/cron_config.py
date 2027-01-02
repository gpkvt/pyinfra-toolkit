"""Shared validation for explicitly named cron jobs."""

SCHEDULE_FIELDS = (
    "minute",
    "hour",
    "month",
    "day_of_week",
    "day_of_month",
    "special_time",
)
ALLOWED_FIELDS = {"name", "command", "scope", "present", *SCHEDULE_FIELDS}


def _validate_schedule(name, schedule, present):
    """Validate schedule completeness and supported single-line field values."""
    if present and not schedule:
        raise ValueError(f"Cron job {name!r} requires a schedule")
    if "special_time" in schedule and len(schedule) > 1:
        raise ValueError(f"Cron job {name!r} cannot combine special_time with a field schedule")
    for field, value in schedule.items():
        if field == "special_time" and not isinstance(value, str):
            raise ValueError(f"Cron job {name!r} special_time must be a string")
        values = value if isinstance(value, list) else [value]
        valid = values and all(
            not isinstance(item, bool) and isinstance(item, (str, int))
            and not (isinstance(item, str) and any(character in item for character in ("\n", "\r")))
            for item in values
        )
        if not valid:
            raise ValueError(f"Invalid cron schedule value for {name}: {field}")


def _validate_job(job, username, seen_jobs):
    """Validate one cron job's identity, command, scope and schedule."""
    if not isinstance(job, dict):
        raise ValueError("Each cron job must be a dictionary")
    unknown_fields = set(job) - ALLOWED_FIELDS
    if unknown_fields:
        raise ValueError(f"Unsupported cron job fields: {', '.join(sorted(unknown_fields))}")
    name, command = job.get("name"), job.get("command")
    scope, present = job.get("scope", "user"), job.get("present", True)
    if not isinstance(name, str) or not name.strip() or any(character in name for character in ("\n", "\r")):
        raise ValueError("Every cron job requires a single-line name")
    if not isinstance(command, str) or not command.strip() or any(character in command for character in ("\n", "\r")):
        raise ValueError(f"Cron job {name!r} requires a single-line command")
    if scope not in ("user", "root"):
        raise ValueError(f"Invalid cron scope for {name}: {scope}")
    if not isinstance(present, bool):
        raise ValueError(f"Cron job present must be a boolean: {name}")
    target_user = "root" if scope == "root" else username
    if not isinstance(target_user, str) or not target_user.strip():
        raise ValueError(f"Cron job {name!r} uses user scope but username is not configured")
    identity = (target_user, name)
    if identity in seen_jobs:
        raise ValueError(f"Duplicate cron job name for {target_user}: {name}")
    seen_jobs.add(identity)
    schedule = {field: job[field] for field in SCHEDULE_FIELDS if field in job}
    _validate_schedule(name, schedule, present)
    return name, command, target_user, present, schedule


def normalize(jobs, username):
    """Validate all selected jobs before planning changes or reading crontabs."""
    if not isinstance(jobs, list):
        raise ValueError("cron_jobs must be a list")
    seen_jobs = set()
    return [_validate_job(job, username, seen_jobs) for job in jobs]


def render_line(command, schedule):
    """Return the crontab line for a validated job."""
    if "special_time" in schedule:
        return f"{schedule['special_time']} {command.strip()}"
    fields = (schedule.get(field, "*") for field in ("minute", "hour", "day_of_month", "month", "day_of_week"))
    return " ".join([*(",".join(map(str, field)) if isinstance(field, list) else str(field) for field in fields), command.strip()])
