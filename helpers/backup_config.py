"""Shared Restic configuration validation and systemd schedule rendering."""

from dataclasses import dataclass
from hashlib import sha256
import json
from pathlib import PurePosixPath
import re
import shlex


def absolute_path(value):
    """Validate a non-root absolute path without traversal or control characters."""
    return (isinstance(value, str) and value.startswith("/") and value != "/"
            and not any(ord(char) < 32 or ord(char) == 127 for char in value)
            and ".." not in PurePosixPath(value).parts
            and PurePosixPath(value) != PurePosixPath("/"))


def restic_settings(config, home):
    """Validate repository and source settings before scheduling operations."""
    if not absolute_path(home):
        raise ValueError("Restic requires an absolute homedir")
    target = config.get("target", "local")
    repository = config.get("repository")
    sources = config.get("sources", [home])
    exclude = config.get("exclude", [])
    if target == "local":
        if not absolute_path(repository):
            raise ValueError("Restic local repository must be an absolute path")
    elif target in ("rclone", "protondrive"):
        if (not isinstance(repository, str)
                or not re.fullmatch(r"rclone:[A-Za-z0-9_-]+:[^:\x00-\x1f\x7f]+", repository)
                or not repository.split(":", 2)[2].strip("/ ")
                or ".." in PurePosixPath(repository.split(":", 2)[2]).parts):
            raise ValueError("Restic rclone repository must use rclone:remote:path")
    else:
        raise ValueError("Restic target must be local, rclone or protondrive")
    if not isinstance(sources, list) or not sources or not all(absolute_path(path) for path in sources):
        raise ValueError("Restic sources must be a nonempty list of absolute paths")
    if target == "local" and any(
        PurePosixPath(repository).is_relative_to(PurePosixPath(path))
        or PurePosixPath(path).is_relative_to(PurePosixPath(repository)) for path in sources
    ):
        raise ValueError("Restic local repository and backup sources must not overlap")
    if not isinstance(exclude, list) or not all(
        isinstance(pattern, str) and pattern.strip()
        and not any(ord(char) < 32 or ord(char) == 127 for char in pattern)
        for pattern in exclude
    ):
        raise ValueError("Restic exclude must be a list of nonempty single-line patterns")
    program = config.get("rclone_program", "/usr/local/bin/rclone")
    install_rclone = config.get("install_rclone", True)
    if not absolute_path(program) or not isinstance(install_rclone, bool):
        raise ValueError("Invalid Restic rclone_program or install_rclone")
    version = config.get("rclone_version", "latest")
    if not isinstance(version, str) or not re.fullmatch(r"latest|v\d+\.\d+\.\d+", version):
        raise ValueError("Invalid Restic rclone_version")
    if install_rclone and target != "local" and program != "/usr/local/bin/rclone":
        raise ValueError("Managed rclone uses /usr/local/bin/rclone; disable installation for custom paths")
    return target, repository, sources, exclude, program, install_rclone, version


def check_interval(value, key):
    """Parse fixed-duration check intervals; zero disables the check."""
    if isinstance(value, int) and not isinstance(value, bool) and value == 0:
        return 0
    match = re.fullmatch(r"([1-9]\d{0,5}) (day|week|month)s?", value) if isinstance(value, str) else None
    if not match:
        raise ValueError(f"backup.{key} must be 0 or a positive day, week or month interval")
    return int(match[1]) * {"day": 86400, "week": 604800, "month": 2592000}[match[2]]


def restic_policy(config):
    """Validate opt-in backup policy before any deployment operations."""
    caches = config.get("exclude_caches", True)
    compression = config.get("compression", "auto")
    if not isinstance(caches, bool):
        raise ValueError("backup.exclude_caches must be a bool")
    if compression not in ("auto", "max", "off"):
        raise ValueError("backup.compression must be auto, max or off")
    retention = []
    for period, default in (("daily", 7), ("weekly", 4), ("monthly", 6), ("yearly", 2)):
        key = f"keep_{period}"
        count = config.get(key, default)
        if not isinstance(count, int) or isinstance(count, bool) or count < 0:
            raise ValueError(f"backup.{key} must be a nonnegative integer")
        if count:
            retention.extend([f"--keep-{period}", str(count)])
    checks = (
        check_interval(config.get("check_frequency", "1 week"), "check_frequency"),
        check_interval(config.get("read_data_frequency", "1 month"), "read_data_frequency"),
    )
    return caches, compression, retention, checks


def scheduled_policy(config, sources, directory):
    """Validate opt-in timers and explicit sample files before any target discovery."""
    schedule = config.get("schedule", {})
    if not isinstance(schedule, dict) or set(schedule) - {"backup", "maintenance", "verify-restore", "freshness"}:
        raise ValueError("Invalid Restic schedule")
    for value in schedule.values():
        if value is False:
            continue
        if not isinstance(value, str) or not re.fullmatch(r"(?:hourly|daily|weekly|monthly|(?:Mon |Tue |Wed |Thu |Fri |Sat |Sun )?\*-\*-\* (?:[01]\d|2[0-3]):[0-5]\d:[0-5]\d)", value):
            raise ValueError("Restic schedule must use a supported systemd calendar or false")
    persistent = config.get("schedule_persistent", False)
    if not isinstance(persistent, bool):
        raise ValueError("backup.schedule_persistent must be a bool")
    samples = config.get("restore_verify_paths", [])
    if not isinstance(samples, list):
        raise ValueError("backup.restore_verify_paths must be a list of sample files")
    for sample in samples:
        if not absolute_path(sample) or str(PurePosixPath(sample)) != sample or any(char in sample for char in "*?[]\\"):
            raise ValueError("Restore verification requires literal absolute sample file paths")
        path = PurePosixPath(sample)
        if path.is_relative_to(PurePosixPath(directory)) or not any(path.is_relative_to(PurePosixPath(source)) for source in sources):
            raise ValueError("Restore verification samples must be inside backed-up sources, not private configuration")
    if len(samples) != len(set(samples)):
        raise ValueError("Duplicate restore verification sample")
    if schedule.get("verify-restore") and not samples:
        raise ValueError("Restore verification schedule requires sample paths")
    return schedule, persistent, samples


def freshness_policy(config, schedule):
    """Validate opt-in freshness and existing failure-handler unit selection."""
    hours = config.get("freshness_max_age_hours")
    if hours is not None and (not isinstance(hours, int) or isinstance(hours, bool) or not 1 <= hours <= 8760):
        raise ValueError("backup.freshness_max_age_hours must be 1–8760")
    if schedule.get("freshness") and hours is None:
        raise ValueError("Freshness schedule requires backup.freshness_max_age_hours")
    unit = config.get("failure_unit")
    if unit is not None and (not isinstance(unit, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.@-]{0,180}\.service", unit)
                             or unit.startswith("pyinfra-restic-") or "@." in unit):
        raise ValueError("backup.failure_unit must name an existing non-Restic service")
    return hours, unit


def unit_argument(value):
    """Quote a literal systemd ExecStart argument, including dollar and percent signs."""
    return '"' + value.replace("\\", "\\\\").replace('"', '\\"').replace("%", "%%").replace("$", "$") + '"'


@dataclass(frozen=True)
class ScheduleOptions:
    """Related systemd schedule values passed as one cohesive configuration."""

    calendar: str
    persistent: bool
    failure_unit: str | None = None


def schedule_units(owner, directory, action, options):
    """Render a timer and its unprivileged service with a shared scheduled-job lock."""
    prefix = f"pyinfra-restic-{owner}-{action}"
    service = (
        "# Managed by pyinfra-toolkit\n[Unit]\nDescription=Scheduled Restic " + action + "\n"
        + (f"OnFailure={options.failure_unit}\n" if options.failure_unit else "") + "[Service]\nType=oneshot\nUser=" + owner + "\nUMask=0077\n"
        "ExecStart=/usr/bin/flock -w 3600 " + unit_argument(directory + "/schedule.lock") + " "
        + unit_argument(directory + "/run") + " " + action + "\n"
    )
    timer = (
        "# Managed by pyinfra-toolkit\n[Unit]\nDescription=Restic " + action + " schedule\n"
        "[Timer]\nOnCalendar=" + options.calendar + "\nPersistent=" + ("true" if options.persistent else "false")
        + "\n[Install]\nWantedBy=timers.target\n"
    )
    return {prefix + ".service": service, prefix + ".timer": timer}


def freshness_case(args, sources, hours, source):
    """Build the read-only snapshot metadata check, not a local success marker."""
    if hours is None:
        return 'freshness)\n    echo "Configure backup.freshness_max_age_hours first." >&2\n    exit 2\n    ;;\n'
    if not isinstance(source, str) or not source:
        raise ValueError("Restic freshness source is unavailable")
    script = source
    command = shlex.join(["/usr/bin/python3", "-c", script, str(hours), json.dumps(sources), *args])
    return 'freshness)\n    [ "$#" -eq 1 ] || exit 2\n' + f"    exec {command}\n    ;;\n"


def restore_case(command, path_filters, directory, samples):
    """Generate an isolated, verified restore test; never restore over live data."""
    if not samples:
        return 'verify-restore)\n    echo "Configure backup.restore_verify_paths first." >&2\n    exit 2\n    ;;\n'
    includes = shlex.join([arg for path in samples for arg in ("--include", path)])
    return (
        'verify-restore)\n'
        '    [ "$#" -eq 1 ] || { echo "Use verify-restore without arguments" >&2; exit 2; }\n'
        f'    temporary=$(mktemp -d -- {shlex.quote(directory + "/restore-XXXXXX")})\n'
        '    trap \'rm -rf -- "$temporary"\' EXIT\n'
        '    trap \'exit 1\' HUP INT TERM\n'
        f'    {command} restore latest --host "$(hostname)" {path_filters} {includes} --verify --target "$temporary"\n'
        + "".join(
            f'    restored="$temporary"{shlex.quote(path)}\n'
            '    [ -f "$restored" ] && [ ! -L "$restored" ] || { echo "Restore sample missing or not a regular file." >&2; exit 1; }\n'
            '    resolved=$(realpath -e -- "$restored")\n'
            '    case "$resolved" in "$temporary"/*) ;; *) echo "Unsafe restored path." >&2; exit 1;; esac\n'
            for path in samples
        )
        + '    echo "Selected restore samples verified."\n    ;;\n'
    )


@dataclass(frozen=True)
class ResticWrapperOptions:
    """Optional restore samples and freshness helper source for the manual wrapper."""

    samples: tuple | list = ()
    freshness_hours: int | None = None
    freshness_source: str | None = None


def _wrapper_forget(state):
    """Render a guarded retention command or an explicit no-retention refusal."""
    if not state["retention"]:
        return '    echo "Retention is disabled; no snapshots removed." >&2\n    exit 2\n'
    command, path_filters, retain = state["command"], state["path_filters"], state["retain"]
    return (
        '    case "$#" in\n'
        '        0) ;;\n'
        '        1) [ "$1" = --dry-run ] || { echo "Use forget [--dry-run]" >&2; exit 2; } ;;\n'
        '        *) echo "Use forget [--dry-run]" >&2; exit 2 ;;\n'
        '    esac\n'
        f'    exec {command} forget --host "$(hostname)" --group-by host,paths {path_filters} {retain} "$@"\n'
    )


def _wrapper_maintenance(state):
    """Render success-based Restic integrity check scheduling with a shared lock."""
    command, checks, path = state["command"], state["checks"], state["state"]
    return (
        "maintenance)\n"
        '    [ "$#" -eq 1 ] || { echo "Use maintenance without arguments" >&2; exit 2; }\n'
        f"    state={path}\n"
        '    mkdir -p -- "$state"\n'
        '    exec 9>"$state/lock"\n'
        '    flock -n 9 || { echo "Restic maintenance already running or lock unavailable" >&2; exit 1; }\n'
        f'    if due "$state/data" {checks[1]}; then\n'
        f"        {command} check --read-data\n"
        '        touch -- "$state/data" "$state/repository"\n'
        f'    elif due "$state/repository" {checks[0]}; then\n'
        f"        {command} check\n"
        '        touch -- "$state/repository"\n'
        "    else\n"
        '        echo "No Restic integrity checks due."\n'
        "    fi\n"
        "    ;;\n"
    )


def _wrapper_backup(state):
    """Render a backup command with validated compression, exclusions and sources."""
    return (
        "backup)\n"
        f"    if [ ! -r {state['exclusions']} ]; then\n"
        '        echo "Restic exclusion file missing or unreadable; redeploy backup configuration." >&2\n'
        "        exit 1\n    fi\n"
        "    shift\n"
        f'    exec {state["command"]} backup --compression {state["compression"]}{state["cache_flag"]} '
        f'--exclude-file {state["exclusions"]} "$@" -- {state["source_args"]}\n'
        "    ;;\n"
    )


def _wrapper_state(args, directory, sources, policy, options):
    """Precompute all safely quoted wrapper values and optional subcommands."""
    caches, compression, retention, checks = policy
    command = shlex.join(args)
    identity = sha256(args[2].encode()).hexdigest()
    state = {
        "args": args, "directory": directory, "sources": sources, "options": options,
        "command": command, "compression": compression, "retention": retention, "checks": checks,
        "cache_flag": " --exclude-caches" if caches else "",
        "state": shlex.quote(f"{directory}/checks-{identity}"),
        "password": shlex.quote(f"{directory}/password"),
        "exclusions": shlex.quote(f"{directory}/exclude.txt"),
        "source_args": shlex.join(sources),
        "path_filters": shlex.join([arg for source in sources for arg in ("--path", source)]),
        "retain": shlex.join(retention),
    }
    state["forget"] = _wrapper_forget(state)
    state["backup"] = _wrapper_backup(state)
    state["maintenance"] = _wrapper_maintenance(state)
    state["restore"] = restore_case(command, state["path_filters"], directory, options.samples)
    state["freshness"] = freshness_case(args, sources, options.freshness_hours, options.freshness_source)
    return state


def _render_wrapper(state):
    """Assemble the wrapper's fixed command dispatch from reviewed fragments."""
    return (
        "#!/bin/sh\nset -eu\numask 077\n"
        'if [ "$#" -eq 0 ]; then\n'
        '    echo "Usage: run backup [--dry-run] | forget [--dry-run] | maintenance | verify-restore | freshness | init | snapshots | check | prune | restore ..." >&2\n'
        "    exit 2\nfi\n"
        f"if [ ! -r {state['password']} ]; then\n"
        '    echo "Restic password file missing or unreadable; set secrets.backup_secrets.restic_password and redeploy." >&2\n'
        "    exit 1\nfi\n"
        "due() {\n"
        '    [ "$2" -gt 0 ] || return 1\n'
        '    [ -f "$1" ] || return 0\n'
        '    last=$(stat -c %Y -- "$1") || exit 1\n'
        '    now=$(date +%s) || exit 1\n'
        '    [ "$last" -gt "$now" ] || [ "$((now - last))" -ge "$2" ]\n'
        "}\n"
        'case "$1" in\n'
        + state["backup"]
        + "forget)\n    shift\n" + state["forget"] + "    ;;\n"
        + state["maintenance"]
        + state["restore"] + state["freshness"] +
        "*)\n"
        f'    exec {state["command"]} "$@"\n'
        "    ;;\n"
        "esac\n"
    )


def restic_wrapper(args, directory, sources, policy, options=None):
    """Build a manual CLI with scoped retention and success-based check intervals."""
    options = ResticWrapperOptions() if options is None else options
    return _render_wrapper(_wrapper_state(args, directory, sources, policy, options))
