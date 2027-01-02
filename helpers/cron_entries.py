"""Reconcile named crontab entries on the target and remove retired ones.

Sent to the target and run with "status" (read-only) or "apply". Entries are
matched by the exact name comment that pyinfra writes, never by their command, so
unrelated entries with similar commands stay untouched. Output names jobs and
users, but never commands.
"""

import hashlib
import json
import os
from pathlib import Path
import pwd
import re
import subprocess
import sys
import tempfile

CRONTAB = "/usr/bin/crontab"
RECORD = "/var/lib/pyinfra-toolkit/cron-jobs.json"
MARKER = "# pyinfra-name="
ENVIRONMENT = re.compile(r"""\s*(?:"[^"]*"|'[^']*'|[A-Za-z_][A-Za-z0-9_]*)\s*=""")


def canonical(line):
    """Return one comparable form of a job line, or None for any other line."""
    line = line.strip()
    if not line or line.startswith("#") or ENVIRONMENT.match(line):
        return None
    parts = line.split(None, 1 if line.startswith("@") else 5)
    if len(parts) != (2 if line.startswith("@") else 6):
        return None
    return " ".join([*(str(int(part)) if part.isdigit() else part for part in parts[:-1]), parts[-1]])


def digest(line):
    """Identify a deployed entry without storing its command."""
    return hashlib.sha256(canonical(line).encode("utf-8", "surrogateescape")).hexdigest()


def find_entries(lines, name):
    """Return (marker, job) line indexes for a name; job is None for a leftover marker."""
    found = []
    for index, line in enumerate(lines):
        if line.strip() != (MARKER + name).strip():
            continue
        job = None
        for position in range(index + 1, len(lines)):
            following = lines[position].strip()
            if canonical(following) is not None:
                job = position
            if not following.startswith("#") or following.startswith(MARKER):
                break
        found.append((index, job))
    return found


def drop(lines, entries):
    """Remove entries together with the blank line that separated each of them."""
    removed = {index for entry in entries for index in entry if index is not None}
    removed |= {marker - 1 for marker, _job in entries if marker and not lines[marker - 1].strip()}
    return [line for index, line in enumerate(lines) if index not in removed]


def set_entry(lines, name, wanted):
    """Keep exactly one entry with this name and return the lines and the action taken."""
    entries = find_entries(lines, name)
    complete = [entry for entry in entries if entry[1] is not None]
    if not complete:
        lines = drop(lines, entries)
        return [*lines, *([""] if lines else []), MARKER + name, wanted], "add"
    if len(entries) == 1 and canonical(lines[complete[0][1]]) == canonical(wanted):
        return lines, None
    lines = list(lines)
    lines[complete[0][1]] = wanted
    return drop(lines, [entry for entry in entries if entry != complete[0]]), "update"


def remove_entry(lines, name, recorded=None):
    """Remove a name, but keep entries that differ from a recorded deployment."""
    entries = find_entries(lines, name)
    edited = [entry for entry in entries
              if recorded is not None and entry[1] is not None and digest(lines[entry[1]]) != recorded]
    removable = [entry for entry in entries if entry not in edited]
    return drop(lines, removable), "remove" if removable else None, bool(edited)


def retired_owned(lines, desired_names, owned):
    """Return retired names that belong to one feature, and those running another command."""
    names = {line.strip()[len(MARKER):] for line in lines if line.strip().startswith(MARKER)}
    retired, foreign = [], []
    for name in sorted(names - desired_names):
        if not name.startswith(tuple(owned["names"])):
            continue
        jobs = [canonical(lines[job]) for _marker, job in find_entries(lines, name) if job is not None]
        commands = [job.split(None, 1 if job.startswith("@") else 5)[-1] for job in jobs]
        (retired if all(command.startswith(owned["command"]) for command in commands) else foreign).append(name)
    return retired, foreign


def read_record(path):
    """Read deployed jobs as {(user, name): digest}, refusing malformed content."""
    try:
        content = Path(path).read_text(encoding="utf-8")
    except FileNotFoundError:
        return {}
    record = {}
    for job in json.loads(content)["jobs"]:
        values = (job["user"], job["name"], job["digest"])
        if not all(isinstance(value, str) and value and "\n" not in value for value in values):
            raise ValueError("Invalid cron job record")
        record[values[:2]] = values[2]
    return record


def write_record(path, record):
    """Atomically replace the record, or remove it when no job is deployed."""
    path = Path(path)
    if not record:
        path.unlink(missing_ok=True)
        return
    path.parent.mkdir(mode=0o755, parents=True, exist_ok=True)
    jobs = [{"user": user, "name": name, "digest": value} for (user, name), value in sorted(record.items())]
    with tempfile.NamedTemporaryFile("w", dir=path.parent, prefix=".cron-jobs-", delete=False, encoding="utf-8") as handle:
        temporary = Path(handle.name)
        try:
            handle.write(json.dumps({"jobs": jobs}, indent=2) + "\n")
            handle.flush()
            os.fsync(handle.fileno())
            os.replace(temporary, path)
        finally:
            temporary.unlink(missing_ok=True)


def run_crontab(user, *arguments, content=None):
    """Run crontab for one user without a shell."""
    return subprocess.run([CRONTAB, "-u", user, *arguments], input=content, capture_output=True,
                          timeout=30, env={"PATH": "/usr/bin:/bin", "LC_ALL": "C"}, check=False)


def read_crontab(user):
    """Return crontab lines; a missing crontab, user or cron package means no entries."""
    try:
        pwd.getpwnam(user)
    except KeyError:
        return []
    if not os.path.exists(CRONTAB):
        return []
    result = run_crontab(user, "-l")
    if result.returncode:
        if b"no crontab for" in result.stderr:
            return []
        raise ValueError(f"Cannot read the crontab of {user}")
    return result.stdout.decode("utf-8", "surrogateescape").splitlines()


def write_crontab(user, lines):
    """Install a complete crontab; crontab itself validates the syntax."""
    content = "".join(line + "\n" for line in lines).encode("utf-8", "surrogateescape")
    if run_crontab(user, "-", content=content).returncode:
        raise ValueError(f"crontab rejected the jobs of {user}; check their schedules")


def reconcile_owned(jobs, owned, apply=False):
    """Plan or apply the jobs of one feature, which are recognizable without a record."""
    user = owned["user"]
    if any(job["user"] != user for job in jobs):
        raise ValueError(f"Owned cron jobs must belong to {user}")
    original = lines = read_crontab(user)
    retired, foreign = retired_owned(lines, {job["name"] for job in jobs}, owned)
    changes = []
    for job in [*({"name": name, "present": False} for name in retired), *jobs]:
        lines, action = apply_job(lines, job)
        changes += [f"{action} {job['name']} ({user})"] if action else []
    if apply and lines != original:
        write_crontab(user, lines)
    return {"changes": changes, "kept": [f"{name} ({user})" for name in foreign], "record": False}


def apply_job(lines, job):
    """Set or remove one configured job and return the lines and the action taken."""
    if not job["present"]:
        return remove_entry(lines, job["name"])[:2]
    if canonical(job["line"]) is None:
        raise ValueError(f"Invalid schedule for cron job {job['name']}")
    return set_entry(lines, job["name"], job["line"])


def reconcile(jobs, apply=False, record_path=RECORD):
    """Plan or apply the configured jobs and return changes, kept jobs and record drift."""
    recorded = read_record(record_path)
    desired = {(job["user"], job["name"]): job for job in jobs}
    for job in jobs:
        if job["present"] and canonical(job["line"]) is None:
            raise ValueError(f"Invalid schedule for cron job {job['name']}")
    deployed = {key: digest(job["line"]) for key, job in desired.items() if job["present"]}
    changes, kept = [], []
    for user in sorted({user for user, _name in [*desired, *recorded]}):
        original = lines = read_crontab(user)
        for (owner, name), value in sorted(recorded.items()):
            if owner == user and (owner, name) not in desired:
                lines, action, edited = remove_entry(lines, name, value)
                changes += [f"{action} {name} ({user})"] if action else []
                kept += [f"{name} ({user})"] if edited else []
        for (owner, name), job in desired.items():
            if owner != user:
                continue
            lines, action = apply_job(lines, job)
            changes += [f"{action} {name} ({user})"] if action else []
        if apply and lines != original:
            write_crontab(user, lines)
    # Last, so that an interrupted removal is retried by the next deployment.
    if apply and deployed != recorded:
        write_record(record_path, deployed)
    return {"changes": changes, "kept": kept, "record": deployed != recorded}


def main():
    """Status/apply protocol; report only job names, users and a generic reason."""
    try:
        mode, = sys.argv[1:]
        if mode not in {"status", "apply"}:
            raise ValueError("Unsupported mode")
        request = json.load(sys.stdin)
        if request["owned"]:
            result = reconcile_owned(request["jobs"], request["owned"], apply=mode == "apply")
        else:
            result = reconcile(request["jobs"], apply=mode == "apply")
        print(json.dumps(result))
    except json.JSONDecodeError:
        print(f"Invalid cron job input or {RECORD}", file=sys.stderr)
        return 1
    except ValueError as error:
        print(error, file=sys.stderr)
        return 1
    except (OSError, KeyError, TypeError, AttributeError, subprocess.SubprocessError) as error:
        print(f"Cannot reconcile cron jobs: {type(error).__name__}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
