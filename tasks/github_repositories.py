"""Clone selected GitHub repositories once as the configured user."""

import json
from pathlib import Path

from pyinfra import host
from pyinfra.facts.server import Command
from pyinfra.operations import apt, server

from common import command_output_text
from helpers import github_repositories


def provision(config, home, username):
    """Read all checkout states before scheduling only missing clones."""
    selected = github_repositories.entries(config)
    if not selected:
        return
    source = (Path(__file__).resolve().parents[1] / "helpers/github_repositories.py").read_text(encoding="utf-8")
    command = github_repositories.target_command(source, "status", home, username, config)
    result = host.get_fact(Command, command=command, _sudo=False)
    try:
        states = json.loads(command_output_text(result))
    except (TypeError, ValueError):
        raise ValueError("Cannot safely inspect GitHub checkout destinations") from None
    if not isinstance(states, dict) or set(states) != set(selected) or any(
            state not in ("missing", "current", "conflict") for state in states.values()):
        raise ValueError("Invalid GitHub checkout status")
    conflicts = [name for name, state in states.items() if state == "conflict"]
    if conflicts:
        raise ValueError("GitHub checkout conflicts; existing data preserved: " + ", ".join(sorted(conflicts)))
    missing = [name for name in selected if states[name] == "missing"]
    if not missing:
        return
    apt.packages(name="Install Git for repository checkouts", packages=["git"], _sudo=True)
    for name in missing:
        server.shell(
            name=f"Check out GitHub repository {name}",
            commands=[github_repositories.target_command(source, "apply", home, username, {name: config[name]})],
            _sudo=False,
        )


provision(host.data.get("github_repositories", {}), host.data.get("homedir"), host.data.get("username"))
