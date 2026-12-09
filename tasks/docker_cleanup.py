"""Remove obsolete pyinfra-managed Compose projects without deleting data."""

import re
import shlex

from pyinfra import host, logger
from pyinfra.facts.server import Command
from pyinfra.operations import python, server

from common import command_output_text


# Recognize existing generated units, including deployments without a marker.
_CLEANUP = r'''
set -euo pipefail
unit_dir=$1
base=$2
active=$3
mode=$4

[ -d "$unit_dir" ] || exit 0
for unit in "$unit_dir"/*.service; do
    [ -f "$unit" ] && [ ! -L "$unit" ] || continue
    service=${unit##*/}
    service=${service%.service}
    case "$service" in
        ''|*[!a-z0-9_-]*) continue ;;
    esac
    case "$active" in
        *"|$service|"*) continue ;;
    esac
    project="$base/$service"
    grep -Fxq "WorkingDirectory=$project" "$unit" || continue
    grep -Eq '^ExecStart=/usr/bin/docker compose -f docker-compose.yml( -f docker-compose.sablier.yml)? up (--no-start|-d)$' "$unit" || continue
    grep -Fxq 'Type=oneshot' "$unit" || continue
    grep -Fxq 'RemainAfterExit=yes' "$unit" || continue
    grep -Eq '^ExecStop=/usr/bin/docker compose -f docker-compose.yml( -f docker-compose.sablier.yml)? (down|stop [a-zA-Z0-9_-]+( [a-zA-Z0-9_-]+)*)$' "$unit" || continue

    if [ "$mode" = check ]; then
        printf 'stale\n'
        exit 0
    fi
    if [ ! -f "$project/docker-compose.yml" ]; then
        printf 'Refusing to remove %s: Compose file is missing\n' "$service" >&2
        exit 1
    fi
    cd "$project"
    set -- -f docker-compose.yml
    if grep -Eq '^ExecStart=.* -f docker-compose.sablier.yml ' "$unit"; then
        set -- "$@" -f docker-compose.sablier.yml
    fi
    # Resolve the same project as the unit, including its Compose project name.
    project_name=$(docker compose "$@" config --format json | python3 -c 'import json,sys; print(json.load(sys.stdin)["name"])')
    [ -n "$project_name" ] || exit 1
    ids=$(docker ps -aq --filter "label=com.docker.compose.project=$project_name")
    # Refuse name collisions with projects in another working directory.
    for container in $ids; do
        directory=$(docker inspect --format '{{ index .Config.Labels "com.docker.compose.project.working_dir" }}' "$container")
        if [ "$directory" != "$project" ]; then
            printf 'Refusing to remove %s: foreign Compose container %s\n' "$service" "$container" >&2
            exit 1
        fi
    done
    names=()
    for container in $ids; do
        name=$(docker inspect --format '{{.Name}}' "$container")
        names+=("${name#/}")
        if [ "$(docker inspect --format '{{.State.Paused}}' "$container")" = true ]; then
            docker unpause "$container"
        fi
    done
    systemctl --user stop "$service.service"
    systemctl --user disable "$service.service"
    # ExecStop may stop only application containers; remove dependencies too.
    docker compose "$@" down --remove-orphans
    remaining=$(docker ps -aq --filter "label=com.docker.compose.project=$project_name")
    if [ -n "$remaining" ]; then
        printf 'Compose project %s still has containers\n' "$project_name" >&2
        exit 1
    fi
    for name in "${names[@]}"; do
        printf 'Removed Docker container: %s\n' "$name"
    done
    printf 'Persistent data retained: %s/\n' "$project"
    rm -- "$unit"
    systemctl --user daemon-reload
done
'''


def _cleanup_command(homedir, username, user_uid, current_uid, active, *, mode):  # pylint: disable=R0913
    """Run the cleanup under the configured user's identity."""
    argv = [
        "env", f"XDG_RUNTIME_DIR=/run/user/{user_uid}",
        f"DBUS_SESSION_BUS_ADDRESS=unix:path=/run/user/{user_uid}/bus",
        "bash", "-c", _CLEANUP, "pyinfra-docker-cleanup",
        f"{homedir}/.config/systemd/user", f"{homedir}/.docker",
        "|" + "|".join(sorted(active)) + "|", mode,
    ]
    if current_uid != user_uid:
        argv = ["runuser", "-u", username, "--"] + argv
    return shlex.join(argv)


def schedule_cleanup():
    """Only reconcile removed keys, not services with missing prerequisites."""
    homedir = host.data.get("homedir")
    username = host.data.get("username")
    if not homedir or not username:
        return
    configured = host.data.get("docker", {})
    if not isinstance(configured, dict):
        raise ValueError("docker configuration must be a mapping")
    active = set(configured)
    if not all(isinstance(name, str) and re.fullmatch(r"[a-zA-Z0-9_.-]+", name)
               for name in active):
        raise ValueError("Invalid Docker service key")

    user_uid = command_output_text(
        host.get_fact(Command, f"id -u {shlex.quote(username)}", _sudo=False)
    ).strip()
    current_uid = command_output_text(
        host.get_fact(Command, "id -u", _sudo=False)
    ).strip()
    if not user_uid.isdigit():
        raise RuntimeError(f"Cannot determine UID for {username!r}")
    if current_uid not in (user_uid, "0"):
        raise RuntimeError(f"Cannot manage systemd user {username!r} from UID {current_uid}")

    checker = _cleanup_command(homedir, username, user_uid, current_uid, active, mode="check")
    apply = _cleanup_command(homedir, username, user_uid, current_uid, active, mode="apply")
    cleanup = server.shell(
        name="Remove no-longer-configured pyinfra Docker services (preserve data)",
        commands=[apply],
        _sudo=False,
        _if=lambda: "stale" in command_output_text(
            host.get_fact(Command, checker, _sudo=False)
        ).splitlines(),
    )

    # Decorated pyinfra operations return OperationMeta, not the underlying generator.
    python.call(
        name="Report removed Docker containers",
        function=report_cleanup,
        cleanup=cleanup,
        _if=cleanup.did_change,  # pylint: disable=no-member
    )


def report_cleanup(cleanup):
    """Display confirmed removals in normal pyinfra output."""
    for line in cleanup.stdout_lines:
        if line.startswith(("Removed Docker container: ", "Persistent data retained: ")):
            logger.info("[%s] %s", host.name, line)


schedule_cleanup()
