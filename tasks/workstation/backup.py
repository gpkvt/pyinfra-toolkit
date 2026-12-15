"""Configure Borgmatic or Restic, including optional Restic schedules and sample restores."""

import builtins
import json
from hashlib import sha256
from io import StringIO
from pathlib import Path, PurePosixPath
import re
import shlex

from jinja2 import StrictUndefined, Template
from pyinfra import host
from pyinfra.facts.files import File, FileContents
from pyinfra.facts.server import Command
from pyinfra.operations import apt, files, server, systemd
from pyinfra.operations.util import any_changed

from common import command_output_text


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


def freshness_case(args, sources, hours):
    """Build the read-only snapshot metadata check, not a local success marker."""
    if hours is None:
        return 'freshness)\n    echo "Configure backup.freshness_max_age_hours first." >&2\n    exit 2\n    ;;\n'
    script = Path("helpers/restic_freshness.py").read_text(encoding="utf-8")
    command = shlex.join(["/usr/bin/python3", "-c", script, str(hours), json.dumps(sources), *args])
    return ('freshness)\n    [ "$#" -eq 1 ] || exit 2\n' + f"    exec {command}\n    ;;\n")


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


def unit_argument(value):
    """Quote a literal systemd ExecStart argument, including dollar and percent signs."""
    return '"' + value.replace("\\", "\\\\").replace('"', '\\"').replace("%", "%%").replace("$", "$") + '"'


def schedule_units(owner, directory, action, calendar, persistent, failure_unit=None):
    """Render a timer and its unprivileged service with a shared scheduled-job lock."""
    prefix = f"pyinfra-restic-{owner}-{action}"
    service = (
        "# Managed by pyinfra-toolkit\n[Unit]\nDescription=Scheduled Restic " + action + "\n"
        + (f"OnFailure={failure_unit}\n" if failure_unit else "") + "[Service]\nType=oneshot\nUser=" + owner + "\nUMask=0077\n"
        "ExecStart=/usr/bin/flock -w 3600 " + unit_argument(directory + "/schedule.lock") + " "
        + unit_argument(directory + "/run") + " " + action + "\n"
    )
    timer = (
        "# Managed by pyinfra-toolkit\n[Unit]\nDescription=Restic " + action + " schedule\n"
        "[Timer]\nOnCalendar=" + calendar + "\nPersistent=" + ("true" if persistent else "false")
        + "\n[Install]\nWantedBy=timers.target\n"
    )
    return {prefix + ".service": service, prefix + ".timer": timer}


def existing_schedule_file(path):
    """Require ownership evidence before managing an existing scheduler unit."""
    info = host.get_fact(File, path=path, _sudo=True)
    if info is None:
        return False
    if not isinstance(info, dict) or info.get("user") != "root":
        raise ValueError("Unsafe existing Restic scheduler unit")
    lines = host.get_fact(FileContents, path=path, _sudo=True)
    if not isinstance(lines, list) or not lines or lines[0] != "# Managed by pyinfra-toolkit":
        raise ValueError("Refusing to overwrite an unmanaged Restic scheduler unit")
    return True


def prepare_schedule(owner, directory, schedule, persistent, failure_unit=None):
    """Check all unit paths before any writes and preserve omitted timers."""
    if not schedule:
        return {}
    if not isinstance(owner, str) or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_.-]*", owner):
        raise ValueError("Restic schedule requires a portable account name")
    plans = {}
    for action, calendar in sorted(schedule.items()):
        timer = f"pyinfra-restic-{owner}-{action}.timer"
        if calendar is False:
            if existing_schedule_file("/etc/systemd/system/" + timer):
                plans[timer] = None
            continue
        units = schedule_units(owner, directory, action, calendar, persistent, failure_unit)
        for unit in units:
            existing_schedule_file("/etc/systemd/system/" + unit)
        plans[timer] = units
    return plans


def deploy_schedule(plans):
    """Install units and reload only on change; never directly start backup services."""
    results = {}
    for timer, units in plans.items():
        if units is None:
            continue
        results[timer] = [
            files.put(name=f"Configure Restic scheduled unit {unit}", src=StringIO(content),
                      dest="/etc/systemd/system/" + unit, user="root", group="root", mode="0644", _sudo=True)
            for unit, content in units.items()
        ]
    changes = [operation for items in results.values() for operation in items]
    if changes:
        systemd.daemon_reload(name="Reload Restic timer definitions", _if=any_changed(*changes), _sudo=True)
    for timer, units in plans.items():
        if units is None:
            systemd.service(name=f"Disable Restic timer {timer}", service=timer, running=False, enabled=False, _sudo=True)
        else:
            systemd.service(name=f"Enable Restic timer {timer}", service=timer, running=True, enabled=True, _sudo=True)
            systemd.service(name=f"Refresh changed Restic timer {timer}", service=timer, running=None, restarted=True,
                            _if=results[timer][-1].did_change, _sudo=True)


def restic_wrapper(args, directory, sources, policy, samples=(), freshness_hours=None):
    """Build a manual CLI with scoped retention and success-based check intervals."""
    caches, compression, retention, checks = policy
    command = shlex.join(args)
    cache_flag = " --exclude-caches" if caches else ""
    # Separate timestamps by configured repository, not by the backup source paths.
    identity = sha256(args[2].encode()).hexdigest()
    state = shlex.quote(f"{directory}/checks-{identity}")
    password = shlex.quote(f"{directory}/password")
    exclusions = shlex.quote(f"{directory}/exclude.txt")
    source_args = shlex.join(sources)
    path_filters = shlex.join([arg for source in sources for arg in ("--path", source)])
    retain = shlex.join(retention)
    if retention:
        forget = (
            '    case "$#" in\n'
            '        0) ;;\n'
            '        1) [ "$1" = --dry-run ] || { echo "Use forget [--dry-run]" >&2; exit 2; } ;;\n'
            '        *) echo "Use forget [--dry-run]" >&2; exit 2 ;;\n'
            '    esac\n'
            f'    exec {command} forget --host "$(hostname)" --group-by host,paths {path_filters} {retain} "$@"\n'
        )
    else:
        forget = '    echo "Retention is disabled; no snapshots removed." >&2\n    exit 2\n'
    return (
        "#!/bin/sh\nset -eu\numask 077\n"
        'if [ "$#" -eq 0 ]; then\n'
        '    echo "Usage: run backup [--dry-run] | forget [--dry-run] | maintenance | verify-restore | freshness | init | snapshots | check | prune | restore ..." >&2\n'
        "    exit 2\nfi\n"
        f"if [ ! -r {password} ]; then\n"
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
        "backup)\n"
        f"    if [ ! -r {exclusions} ]; then\n"
        '        echo "Restic exclusion file missing or unreadable; redeploy backup configuration." >&2\n'
        "        exit 1\n    fi\n"
        "    shift\n"
        f'    exec {command} backup --compression {compression}{cache_flag} --exclude-file {exclusions} "$@" -- {source_args}\n'
        "    ;;\n"
        "forget)\n"
        "    shift\n"
        + forget +
        "    ;;\n"
        "maintenance)\n"
        '    [ "$#" -eq 1 ] || { echo "Use maintenance without arguments" >&2; exit 2; }\n'
        f"    state={state}\n"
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
        + restore_case(command, path_filters, directory, samples) + freshness_case(args, sources, freshness_hours) +
        "*)\n"
        f'    exec {command} "$@"\n'
        "    ;;\n"
        "esac\n"
    )


PROTON_FIELDS = (
    "password", "2fa", "mailbox_password", "username", "client_uid",
    "client_access_token", "client_refresh_token", "client_salted_key_pass",
)


def protondrive_config(config, target, repository):
    """Render the eight vault-backed fields without accepting INI injection."""
    enabled = config.get("configure_rclone", False)
    if not isinstance(enabled, bool):
        raise ValueError("backup.configure_rclone must be a bool")
    if not enabled:
        return None
    if target != "protondrive":
        raise ValueError("backup.configure_rclone requires target protondrive")
    remote = repository.split(":", 2)[1]
    if remote == "DEFAULT":
        raise ValueError("Unsupported Proton Drive remote name")
    backup_secrets = getattr(builtins, "secrets", {}).get("backup_secrets", {})
    values = backup_secrets.get("protondrive", {}) if isinstance(backup_secrets, dict) else {}
    for key in PROTON_FIELDS:
        value = values.get(key) if isinstance(values, dict) else None
        if (not isinstance(value, str) or value != value.strip()
                or any(ord(char) < 32 or ord(char) == 127 for char in value)
                or (key in ("username", "password") and not value)):
            raise ValueError(f"Missing or invalid secrets.backup_secrets.protondrive.{key}")
    template = Path("templates/workstation/rclone.conf.j2").read_text(encoding="utf-8")
    return remote, Template(template, undefined=StrictUndefined, keep_trailing_newline=True).render(
        remote_name=remote, protondrive=values,
    )


def deploy_protondrive(remote_config, home, owner, group):
    """Inspect only status, then send the template over stdin with no content diff."""
    remote, payload = remote_config
    path = f"{home.rstrip('/')}/.config/rclone/rclone.conf"
    script = Path("helpers/rclone_config.py").read_text(encoding="utf-8")

    def command(mode):
        return shlex.join(["/usr/bin/python3", "-c", script, mode, path, remote, group])

    def needs_config():
        result = command_output_text(host.get_fact(
            Command, command("status"), _sudo=True, _sudo_user=owner,
        )).strip()
        if result not in ("needed", "current"):
            raise ValueError("Cannot safely inspect rclone configuration; inspect it privately")
        return result == "needed"

    if needs_config():
        server.shell(
            name="Seed private Proton Drive configuration",
            commands=[command("apply")], _stdin=payload, _sudo=True, _sudo_user=owner,
            _if=needs_config,
        )
    return path


def install_upstream_rclone(version):
    """Resolve the stable release read-only, then install only on version drift."""
    if version == "latest":
        version = command_output_text(host.get_fact(
            Command, "curl -fsSL --max-time 20 https://downloads.rclone.org/version.txt",
        )).strip().removeprefix("rclone ")
    if not re.fullmatch(r"v\d+\.\d+\.\d+", version):
        raise ValueError("Unable to resolve stable upstream rclone version")
    installed = " /usr/local/bin/rclone version 2>/dev/null | head -n 1"
    if command_output_text(host.get_fact(Command, installed)).strip() == f"rclone {version}":
        return
    install = r'''
set -eu
case "$(uname -m)" in
    x86_64) arch=amd64 ;;
    aarch64) arch=arm64 ;;
    armv7l) arch=arm-v7 ;;
    i?86) arch=386 ;;
    *) echo "Unsupported rclone architecture" >&2; exit 1 ;;
esac
tmp=$(mktemp -d)
trap 'rm -rf -- "$tmp"' EXIT
cd "$tmp"
asset="rclone-$version-linux-$arch.zip"
base="https://downloads.rclone.org/$version"
curl -fsSL --max-time 180 "$base/$asset" -o "$asset"
curl -fsSL --max-time 30 "$base/SHA256SUMS" -o SHA256SUMS
grep -E "^[a-fA-F0-9]{64} [ *]$asset$" SHA256SUMS > selected
sha256sum -c selected
unzip -q "$asset" "rclone-$version-linux-$arch/rclone"
install -m 0755 "rclone-$version-linux-$arch/rclone" /usr/local/bin/rclone
'''
    server.shell(name=f"Install upstream rclone {version}",
                 commands=[f"version={shlex.quote(version)}\n" + install],
                 _sudo=True,
                 _if=lambda: command_output_text(host.get_fact(Command, installed)).strip() != f"rclone {version}")


def restic_password():
    """Read optional repository credentials exclusively from the vault."""
    values = getattr(builtins, "secrets", {}).get("backup_secrets", {})
    if not isinstance(values, dict):
        raise ValueError("secrets.backup_secrets must be a mapping")
    if "restic_password" not in values:
        return None
    value = values["restic_password"]
    if (not isinstance(value, str) or not value.strip() or value != value.strip()
            or any(ord(char) < 32 or ord(char) == 127 for char in value)):
        raise ValueError("Invalid secrets.backup_secrets.restic_password: expected a nonempty single-line string")
    return value + "\n"


def deploy_restic_password(payload, path, owner, group):
    """Use private stdin for comparison and creation, never a content diff."""
    script = Path("helpers/restic_password.py").read_text(encoding="utf-8")

    def command(mode):
        return shlex.join(["/usr/bin/python3", "-c", script,
                           f"manual-{mode}" if payload is None else mode, path, group])

    def needs_password():
        success, output = host.run_shell_command(
            command("status"), _sudo=True, _sudo_user=owner,
            _stdin=payload, print_input=False, print_output=False,
        )
        result = output.stdout.strip() if success else "invalid"
        if result == "missing":
            raise ValueError("Restic password missing; set backup_secrets.restic_password in the encrypted secrets "
                             "for this host and redeploy")
        if result == "mismatch":
            raise ValueError("Existing Restic password differs from secrets.backup_secrets.restic_password; verify privately")
        if result not in ("needed", "current"):
            raise ValueError("Cannot safely inspect Restic password file")
        return result == "needed"

    if needs_password():
        server.shell(
            name="Provision private Restic repository password",
            commands=[command("apply")], _stdin=payload, _sudo=True, _sudo_user=owner,
            _if=needs_password,
        )


def deploy_restic(config):
    """Deploy configuration and optional vault credentials; leave repositories alone."""
    home = host.data.get("homedir")
    target, repository, sources, exclude, program, install_rclone, version = restic_settings(config, home)
    policy = restic_policy(config)
    password_payload = restic_password()
    remote_config = protondrive_config(config, target, repository)
    owner = host.data.get("username")
    group = host.data.get("usergroup")
    if not owner or not group:
        raise ValueError("Restic requires username and usergroup")
    directory = f"{home.rstrip('/')}/.config/pyinfra-restic"
    schedule, persistent, samples = scheduled_policy(config, sources, directory)
    freshness_hours, failure_unit = freshness_policy(config, schedule)
    plans = prepare_schedule(owner, directory, schedule, persistent, failure_unit)
    password = f"{directory}/password"
    exclusion_file = f"{directory}/exclude.txt"
    deploy_restic_password(password_payload, password, owner, group)
    packages = ["restic"]
    if target != "local" and install_rclone:
        packages.extend(["curl", "unzip", "ca-certificates"])
    apt.packages(name="Install Restic backup tools", packages=packages, _sudo=True)
    if target != "local" and install_rclone:
        install_upstream_rclone(version)
    files.directory(name="Create Restic configuration directory", path=directory,
                    user=owner, group=group, mode="0700", _sudo=True)
    # Use exact literal patterns; no shell expansion or extra implicit exclusions
    # except the local credential/config directory and rclone's standard config.
    patterns = [*exclude, directory, f"{home.rstrip('/')}/.config/rclone"]
    files.put(name="Configure Restic exclusions", src=StringIO("\n".join(patterns) + "\n"),
              dest=exclusion_file, user=owner, group=group, mode="0600", _sudo=True,
              create_remote_dir=False)
    args = ["/usr/bin/restic", "--repo", repository, "--password-file", password]
    if target != "local":
        args.extend(["-o", f"rclone.program={program}"])
    script = restic_wrapper(args, directory, sources, policy, samples, freshness_hours)
    if remote_config:
        config_path = deploy_protondrive(remote_config, home, owner, group)
        script = script.replace("set -eu\n", f"set -eu\nexport RCLONE_CONFIG={shlex.quote(config_path)}\n", 1)
    files.put(name="Configure Restic backup command", src=StringIO(script),
              dest=f"{directory}/run", user=owner, group=group, mode="0700", _sudo=True,
              create_remote_dir=False)
    deploy_schedule(plans)


backup_config = host.data.get("backup", {})
if backup_config.get("enabled", False):
    backend = backup_config.get("backend", "borgmatic")
    if backend == "restic":
        deploy_restic(backup_config)
    elif backend == "borgmatic":
        if (backup_config.get("schedule") or backup_config.get("restore_verify_paths")
                or "freshness_max_age_hours" in backup_config or "failure_unit" in backup_config):
            raise ValueError("Backup scheduling, notifications, freshness and sample restore verification require Restic")
        apt.packages(
            name="Install workstation backup tools",
            packages=["restic", "borgbackup", "rsync", "borgmatic"],
            present=True,
            _sudo=True,
        )
        files.template(
            name="Create borgmatic config",
            src="templates/workstation/borgmatic.yml.j2",
            dest="/etc/borgmatic/config.yaml",
            mode="600",
            user="root",
            group="root",
            _sudo=True,
        )
    else:
        raise ValueError("backup.backend must be borgmatic or restic")
