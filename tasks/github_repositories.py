"""Clone selected GitHub repositories once as the configured user."""

from functools import partial
import json
from pathlib import Path

from pyinfra import host
from pyinfra.facts.server import Command
from pyinfra.operations import apt, server

from common import command_output_text
from helpers import github_repositories


def parse_states(result, selected):
    """Reject missing, malformed or conflicting evidence without scheduling writes."""
    try:
        states = json.loads(command_output_text(result))
    except (TypeError, ValueError):
        raise ValueError("Cannot safely inspect GitHub checkout destinations") from None
    if not isinstance(states, dict) or set(states) != set(selected) or any(
            state not in ("missing", "current", "conflict", "unavailable") for state in states.values()):
        raise ValueError("Invalid GitHub checkout status")
    conflicts = [name for name, state in states.items() if state == "conflict"]
    if conflicts:
        raise ValueError("GitHub checkout conflicts; existing data preserved: " + ", ".join(sorted(conflicts)))
    return states


def needs_checkout(command, name):
    """Recheck live state rather than a cached fact immediately before cloning."""
    success, output = host.run_shell_command(command, _sudo=False, print_input=False, print_output=False)
    if not success:
        raise ValueError("Cannot safely recheck GitHub checkout destination")
    state = parse_states(output.stdout, [name])[name]
    if state == "unavailable":
        raise ValueError("Git is unavailable after package installation")
    return state == "missing"


def provision(config, home, username):
    """Read all checkout states before scheduling only missing clones."""
    selected = github_repositories.entries(config)
    if not selected:
        return
    source = (Path(__file__).resolve().parents[1] / "helpers/github_repositories.py").read_text(encoding="utf-8")
    command = github_repositories.target_command(source, "status", home, username, config)
    states = parse_states(host.get_fact(Command, command=command, _sudo=False), selected)
    pending = [name for name in selected if states[name] in {"missing", "unavailable"}]
    if not pending:
        return
    apt.packages(name="Install Git for repository checkouts", packages=["git"], _sudo=True)
    for name in pending:
        selected_config = {name: config[name]}
        check = github_repositories.target_command(source, "status", home, username, selected_config)
        server.shell(
            name=f"Check out GitHub repository {name}",
            commands=[github_repositories.target_command(source, "apply", home, username, selected_config)],
            _sudo=False,
            _timeout=930,
            _if=partial(needs_checkout, check, name),
        )


provision(host.data.get("github_repositories", {}), host.data.get("homedir"), host.data.get("username"))
